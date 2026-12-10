"""Adversarial review of the impact depth package: independence of replications, paired (not unpaired)
intervals, cache keys, what-if = risk engine at multiplier 1.0, monotonicity on every output, RBAC."""

from __future__ import annotations

import math
from datetime import timedelta

import numpy as np
from scipy import stats
from sqlalchemy import select

from app.api.v1 import whatif
from app.db.models import Facility, Medicine
from app.engines import risk
from app.engines.common import rng_for
from app.sim import demand, impact
from app.tests.conftest import login
from app.tests.impact_whatif.test_whatif import _ctx, _rows, _wi

API = "/api/v1"
POL = ("REACTIVE", "STATIC_MAXMIN", "MEDRELAY")


# ---------------------------------------------------------------- replications


def test_replication0_demand_is_the_original_generator(depth_session) -> None:  # type: ignore[no-untyped-def]
    """Replication 0 must be the ORIGINAL single-run demand (demand.sample_day with rng_for('impact', seed,
    date)), not only equal to the new code's own R = 1 run."""
    base = impact._load_base(depth_session, 21)
    profiles = demand.build_profiles(list(base.facs.values()), list(base.meds.values()))
    assert tuple(p.key for p in profiles) == base.keys
    for t in range(base.days):
        d = base.start + timedelta(days=t)
        assert np.array_equal(
            demand.sample_day(rng_for("impact", base.seed, d.isoformat()), profiles, d), base.demand[:, t]
        )


def test_replications_are_independent_draws(depth_session) -> None:  # type: ignore[no-untyped-def]
    """Not just 'different': the noise of two replications is uncorrelated (a reused or shifted stream would
    give a correlation near 1), while every replication keeps the model's expected level."""
    base = impact._load_base(depth_session, 90)
    reps = [base.demand] + [impact._demand_paths(base, r) for r in range(1, 6)]
    resid = [(d - base.mus).ravel() for d in reps]
    for i in range(len(resid)):
        for j in range(i + 1, len(resid)):
            assert abs(float(np.corrcoef(resid[i], resid[j])[0, 1])) < 0.05, (i, j)
    expected = float(base.mus.sum())
    for d in reps:
        assert abs(float(d.sum()) / expected - 1.0) < 0.05


def test_policies_share_the_demand_of_a_replication(depth_session) -> None:  # type: ignore[no-untyped-def]
    base = impact._load_base(depth_session, 14)
    rep = impact._with_demand(base, impact._demand_paths(base, 3))
    out = impact._run_jobs([(rep, k, False) for k in (*POL, impact.ABLATION_KEY)])
    assert len({r["_extra"]["demand_units"] for r in out}) == 1  # common random numbers inside a replication
    assert out[0]["_extra"]["demand_units"] == int(rep.demand.sum())


def test_intervals_are_paired_and_labelled(rep_run) -> None:  # type: ignore[no-untyped-def]
    """Recompute every interval from the raw replication values: the mean CI is a t-interval of the MEAN, the
    paired CI is a t-interval of the per-replication DIFFERENCES (narrower than the unpaired Welch interval
    whenever common random numbers remove variance), p05/p95 are percentiles, the sign test is exact."""
    res = rep_run["result"]
    vals = res["replications"]["values"]
    n = res["replications"]["count"]
    tq = float(stats.t.ppf(0.975, n - 1))
    for key in POL:
        for kpi in impact.KPI_KEYS:
            x = np.asarray(vals[key][kpi], float)
            u = res["uncertainty"][key][kpi]
            half = tq * float(x.std(ddof=1)) / math.sqrt(n)
            assert math.isclose(u["mean_ci95_low"], round(float(x.mean()) - half, 4), abs_tol=2e-4)
            assert math.isclose(u["mean_ci95_high"], round(float(x.mean()) + half, 4), abs_tol=2e-4)
            assert math.isclose(u["p05"], round(float(np.percentile(x, 5)), 4), abs_tol=1e-9)
    for ref in ("REACTIVE", "STATIC_MAXMIN"):
        for kpi in impact.KPI_KEYS:
            p = res["paired"][f"MEDRELAY_vs_{ref}"][kpi]
            a, b = np.asarray(vals["MEDRELAY"][kpi], float), np.asarray(vals[ref][kpi], float)
            d = a - b
            half = tq * float(d.std(ddof=1)) / math.sqrt(n)
            assert math.isclose(p["ci95_low"], round(float(d.mean()) - half, 4), abs_tol=2e-4)
            assert math.isclose(p["ci95_high"], round(float(d.mean()) + half, 4), abs_tol=2e-4)
            assert math.isclose(p["p05"], round(float(np.percentile(d, 5)), 4), abs_tol=1e-9)
            assert math.isclose(p["p95"], round(float(np.percentile(d, 95)), 4), abs_tol=1e-9)
            welch_half = tq * math.sqrt(float(a.var(ddof=1) + b.var(ddof=1)) / n)
            if (p["crn_variance_reduction"] or 0) > 0.05:
                assert half < welch_half, (ref, kpi)
            better = impact.KPI_BETTER[kpi]
            if better:
                signed = d * better
                wins, losses = int((signed > 0).sum()), int((signed < 0).sum())
                assert math.isclose(p["win_share"], round(wins / n, 4))
                if wins + losses:
                    assert math.isclose(
                        p["sign_test_p"], stats.binomtest(wins, wins + losses, 0.5).pvalue, rel_tol=1e-3
                    )


# ---------------------------------------------------------------- cache


def test_impact_cache_follows_settings_changes(depth_client) -> None:  # type: ignore[no-untyped-def]
    """Review finding (fixed): PUT /settings changes the replay's inputs without a new engine run, and the
    cached result computed under the old settings used to be served."""
    impact.clear_cache()
    admin = login(depth_client, "admin@medrelay.demo")
    url = f"{API}/sim/impact?days=14&replications=1"

    def body() -> dict:
        r = depth_client.post(url, headers=admin)
        assert r.status_code == 200, r.text
        return {k: v for k, v in r.json().items() if k != "runtime"}

    try:
        before = body()
        assert depth_client.put(f"{API}/settings", json={"max_transfer_km": 10.0}, headers=admin).status_code == 200
        served = body()
        impact.clear_cache()
        fresh = body()
        assert served == fresh  # the cache never serves a result computed under other settings
        mr = {p["key"]: p["kpis"] for p in before["policies"]}["MEDRELAY"]
        mr_new = {p["key"]: p["kpis"] for p in fresh["policies"]}["MEDRELAY"]
        assert mr_new != mr  # and the setting matters on this seed (fewer feasible transfer pairs)
    finally:
        impact.clear_cache()


def test_fingerprint_covers_medicine_and_facility_edits(depth_session) -> None:  # type: ignore[no-untyped-def]
    fp0 = impact.state_fingerprint(depth_session)
    med = depth_session.scalars(select(Medicine).order_by(Medicine.id)).first()
    med.ved_class = "D" if med.ved_class != "D" else "V"  # PATCH /medicines (no engine run)
    depth_session.flush()
    fp1 = impact.state_fingerprint(depth_session)
    assert fp1 != fp0
    fac = depth_session.scalars(select(Facility).where(Facility.has_cold_chain.is_(True)).order_by(Facility.id)).first()
    fac.fridge_online = not fac.fridge_online
    depth_session.flush()
    assert impact.state_fingerprint(depth_session) != fp1
    depth_session.rollback()
    assert impact.state_fingerprint(depth_session) == fp0


# ---------------------------------------------------------------- what-if


def test_whatif_at_multiplier_one_is_the_risk_engine(depth_session) -> None:  # type: ignore[no-untyped-def]
    """demand_mult = 1.0 with every other input at its baseline value is EXACTLY risk.assess on the same series
    inputs and the risk step's RNG key (baseline and scenario alike)."""
    run_id, sd, paths = _ctx(depth_session)
    for r in _rows(depth_session)[1::10]:
        fac = depth_session.get(Facility, r.facility_id)
        inp = whatif.load_series(depth_session, run_id, sd, fac, r.medicine_id)
        ref = risk.assess(
            inp.p10,
            inp.p50,
            inp.p90,
            inp.batches,
            inp.incoming,
            inp.lead_time,
            paths,
            rng_for(sd, "risk", r.facility_id, r.medicine_id),
        )
        out = _wi(depth_session, r, demand_mult=1.0, lead_time_days=inp.lead_time, on_hand_delta=0, incoming_delta=0)
        assert out["baseline"] == out["scenario"]
        b = out["baseline"]
        assert b["level"] == ref["level"]
        assert (b["p_stockout_7d"], b["p_stockout_14d"], b["p_stockout_30d"]) == (
            round(ref["p7"], 4),
            round(ref["p14"], 4),
            round(ref["p30"], 4),
        )
        assert (b["days_p10"], b["days_p50"], b["days_p90"]) == (ref["days_p10"], ref["days_p50"], ref["days_p90"])


def test_whatif_demand_multiplier_is_unbiased(depth_session, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Review finding (fixed): round-half-up scaling floor(m x D + 0.5) of the small daily counts of most series
    realised demand x0.5 as x0.66 (median series) and x1.2 as x1.13 (x1.0 on some series), while the scenario's
    daily rate and CRITICAL rule used exactly m x mean. The scenario paths must carry m x the baseline demand."""
    seen: list[float] = []
    real_evaluate = whatif.evaluate

    def spy(paths, *a, **k):  # type: ignore[no-untyped-def]
        seen.append(float(np.asarray(paths).sum()))
        return real_evaluate(paths, *a, **k)

    monkeypatch.setattr(whatif, "evaluate", spy)
    low = [r for r in _rows(depth_session) if 0.2 < r.daily_p50 < 3][::6]
    assert len(low) >= 10
    for m in (0.5, 0.8, 1.2, 1.5):
        ratios = []
        for r in low:
            seen.clear()
            _wi(depth_session, r, demand_mult=m)
            base_sum, scen_sum = seen[0], seen[1]  # evaluate(baseline paths), then evaluate(scenario paths)
            ratios.append(scen_sum / (m * base_sum))
        assert 0.98 <= float(np.median(ratios)) <= 1.02, (m, ratios)
        assert all(0.93 <= x <= 1.07 for x in ratios), (m, ratios)


def _inf(x: float | None) -> float:
    return math.inf if x is None else float(x)


def test_whatif_monotone_on_every_output(depth_session) -> None:  # type: ignore[no-untyped-def]
    """More demand never lowers the level, the probabilities, the sort score or the units needed, and never
    moves the stockout-day quantiles later (None = beyond the horizon)."""
    for r in _rows(depth_session)[5::12]:
        prev = None
        for m in (0.0, 0.3, 0.8, 1.0, 1.25, 2.0, 4.0):
            out = _wi(depth_session, r, demand_mult=m)
            s = out["scenario"]
            cur = (
                risk.LEVEL_RANK[s["level"]],
                s["p_stockout_7d"],
                s["p_stockout_14d"],
                s["p_stockout_30d"],
                s["sort_score"],
                out["units_for_target"]["scenario_extra_units"],
                -_inf(s["days_p10"]),
                -_inf(s["days_p50"]),
                -_inf(s["days_p90"]),
            )
            if prev is not None:
                assert all(c >= p - 1e-9 for c, p in zip(cur, prev, strict=True)), (r.facility_id, r.medicine_id, m)
            prev = cur


# ---------------------------------------------------------------- RBAC


def test_rbac_every_role(depth_client) -> None:  # type: ignore[no-untyped-def]
    impact.clear_cache()
    url = f"{API}/sim/impact?days=7&replications=1"
    for email in ("warehouse@medrelay.demo", "auditor@medrelay.demo", "pharmacist.b@medrelay.demo"):
        assert depth_client.post(url, headers=login(depth_client, email)).status_code == 403, email
    s_rows = depth_client.get(f"{API}/whatif/risk?facility_id=1&medicine_id=1").status_code
    assert s_rows == 401
    for email in ("warehouse@medrelay.demo", "auditor@medrelay.demo"):  # network roles see every facility
        h = login(depth_client, email)
        assert depth_client.get(f"{API}/whatif/risk?facility_id=2&medicine_id=3", headers=h).status_code == 200
    ph_b = login(depth_client, "pharmacist.b@medrelay.demo")
    me = depth_client.get(f"{API}/auth/me", headers=ph_b)
    own = me.json().get("facility_id") if me.status_code == 200 else None
    other = 2 if own != 2 else 3
    assert depth_client.get(f"{API}/whatif/risk?facility_id={other}&medicine_id=3", headers=ph_b).status_code == 403
    impact.clear_cache()
