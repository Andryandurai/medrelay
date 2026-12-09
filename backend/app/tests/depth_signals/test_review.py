"""Adversarial review tests for the signals package: prospectivity (no future data in the baseline,
the scan statistic or its alarm p-value), evaluation matching rules, and known failure modes."""

from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace

import numpy as np
import pytest

from app.engines import scan
from app.tests.depth_signals.test_detectors import START, grid_world, nb_counts, null_mu


def test_pooled_p_value_uses_only_past_and_current_days() -> None:
    rng = np.random.default_rng(1)
    T, R = 120, 49
    lam = rng.gamma(2.0, 3.0, T)
    null_max = rng.gamma(2.0, 3.0, (R, T))
    p = scan.pooled_p_values(lam, null_max)
    for j in (0, 10, 45, 100):
        future = null_max.copy()
        future[:, j + 1:] = 1e6  # any change after day j must not move p[j]
        assert np.array_equal(scan.pooled_p_values(lam, future)[: j + 1], p[: j + 1])
    # 31-day trailing pool once enough history exists: resolution 1 / (31 R + 1)
    j = 60
    assert scan.pooled_p_values(np.array([1e9] * T), null_max)[j] == pytest.approx(1.0 / (31 * R + 1))
    manual = (1.0 + float((null_max[:, j - 30: j + 1] >= lam[j]).sum())) / (31 * R + 1.0)
    assert p[j] == pytest.approx(manual)


@pytest.mark.parametrize("cut", [70, 90, 150])
def test_baseline_is_prospective(cut: int) -> None:
    """B, phi and validity on days <= cut must not change when anything after cut changes
    (includes the first weeks after warm-up, where phi used to be back-filled from later residuals)."""
    rng = np.random.default_rng(4)
    T = 200
    X = nb_counts(rng, null_mu(6, T))
    Y = X.copy()
    Y[:, cut + 1:] = nb_counts(rng, 5.0 * null_mu(6, T))[:, cut + 1:]  # a very different future
    a, b = scan.baseline(X, START), scan.baseline(Y, START)
    sl = slice(0, cut + 1)
    assert np.array_equal(a.valid[:, sl], b.valid[:, sl])
    assert np.array_equal(a.expected[:, sl], b.expected[:, sl])
    v = a.valid[:, sl]
    assert np.array_equal(a.phi[:, sl][v], b.phi[:, sl][v])
    # no cell is tested before phi has PHI_MIN_RESIDUALS past residuals
    first = int(np.flatnonzero(a.valid.any(axis=0))[0])
    assert first == scan.WARMUP_DAYS + scan.GUARD_DAYS + scan.PHI_MIN_RESIDUALS


def test_scan_statistic_is_prospective() -> None:
    ids, coords = grid_world()
    rng = np.random.default_rng(8)
    T, cut = 160, 120
    X = nb_counts(rng, null_mu(len(ids), T))
    Y = X.copy()
    Y[:, cut + 1:] *= 4.0  # a huge future outbreak everywhere
    ra = scan.space_time_scan(X, scan.baseline(X, START), ids, coords, np.random.default_rng(2), R=19, start=START)
    rb = scan.space_time_scan(Y, scan.baseline(Y, START), ids, coords, np.random.default_rng(2), R=19, start=START)
    sl = slice(0, cut + 1)
    for f in ("lam", "observed", "expected", "zone", "window"):
        assert np.array_equal(getattr(ra, f)[sl], getattr(rb, f)[sl]), f


def test_evaluation_matching_edges() -> None:
    e = SimpleNamespace(id=1, start_date=date(2026, 5, 1), end_date=date(2026, 5, 10), facility_ids=[1, 2, 3],
                        therapeutic_group="fever")

    def ev(sigs: list[dict]) -> dict:
        return scan.evaluate_signals(sigs, [e], date(2026, 3, 1), date(2026, 8, 31))

    def sig(d: date, fac: list[int], group: str = "fever") -> dict:
        return {"group": group, "date": d, "facility_ids": fac}

    early = ev([sig(date(2026, 4, 30), [1])])  # the day before onset: a false alarm, event missed
    assert early["recall"] == 0.0 and early["false_alarms"] == 1
    late_ok = ev([sig(date(2026, 5, 15), [2])])  # end + 5 days: still a detection, lag 14
    assert late_ok["recall"] == 1.0 and late_ok["detection_lag_days"] == 14.0
    too_late = ev([sig(date(2026, 5, 16), [2])])  # end + 6 days: a false alarm
    assert too_late["recall"] == 0.0 and too_late["precision"] == 0.0
    elsewhere = ev([sig(date(2026, 5, 3), [7, 8])])  # right time, no shared facility
    assert elsewhere["recall"] == 0.0 and elsewhere["false_alarms"] == 1
    dup = ev([sig(date(2026, 5, 4), [1]), sig(date(2026, 5, 2), [3])])  # two signals, one event
    assert dup["recall"] == 1.0 and dup["precision"] == 1.0 and dup["detection_lag_days"] == 1.0
    outside = ev([sig(date(2026, 9, 2), [1])])  # outside the evaluated period: ignored
    assert outside["n_signals"] == 0


def gap_world() -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(21)
    T = 200
    X = nb_counts(rng, null_mu(9, T))
    observed = np.ones_like(X, dtype=bool)
    X[4, 110:150] = 0.0  # facility 5 stops reporting for 40 days (no rows: zeros in the history) ...
    observed[4, 110:150] = False  # ... then resumes at its usual level on day 150
    return X, observed


def test_internal_reporting_gap_is_read_as_zero_without_the_observed_mask() -> None:
    """The failure mode the observed mask fixes: without it, the gap collapses the baseline (E = 0)."""
    ids, coords = grid_world()
    X, _obs = gap_world()
    res = scan.space_time_scan(X, scan.baseline(X, START), ids, coords, np.random.default_rng(5), R=99, start=START)
    sigs = scan.scan_signals(res, "fever", START, 1.0 / scan.RECURRENCE_DAYS)
    assert [s for s in sigs if s["date"] >= START + timedelta(days=150) and 5 in s["facility_ids"]]


def test_internal_reporting_gap_does_not_alarm() -> None:
    ids, coords = grid_world()
    X, observed = gap_world()
    base = scan.baseline(X, START, observed=observed)
    assert not base.valid[4, 110:150].any()  # unreported days are never tested
    res = scan.space_time_scan(X, base, ids, coords, np.random.default_rng(5), R=99, start=START)
    sigs = scan.scan_signals(res, "fever", START, 1.0 / scan.RECURRENCE_DAYS)
    assert not [s for s in sigs if s["date"] >= START + timedelta(days=150)], sigs
    z = scan.standardised_residuals(X, base)
    alarm, _ = scan.cusum(z, scan.cusum_h(1440.0))
    assert not alarm[4, 150:].any()  # CUSUM on the resumed series is not fooled either


def test_observed_mask_all_true_is_identical() -> None:
    rng = np.random.default_rng(6)
    X = nb_counts(rng, null_mu(5, 180))
    a = scan.baseline(X, START)
    b = scan.baseline(X, START, observed=np.ones_like(X, dtype=bool))
    assert np.array_equal(a.expected, b.expected) and np.array_equal(a.phi, b.phi)
    assert np.array_equal(a.valid, b.valid) and b.observed is None
