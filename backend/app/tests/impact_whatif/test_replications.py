"""Impact depth: replications, paired differences, cost-effectiveness, sensitivity, runtime, API (docs/engines/impact.md)."""

from __future__ import annotations

import math

import numpy as np
import pytest

from app.sim import impact
from app.tests.conftest import login

API = "/api/v1"
POL = ("REACTIVE", "STATIC_MAXMIN", "MEDRELAY")


def _by_key(res: dict) -> dict[str, dict]:
    return {p["key"]: p for p in res["policies"]}


def test_replication0_is_the_single_replay(rep_run) -> None:  # type: ignore[no-untyped-def]
    res, single = rep_run["result"], rep_run["single"]
    assert res["policies"] == single["policies"]  # top-level fields unchanged (current UI keeps working)
    for k in ("days", "seed", "label", "start_date", "end_date", "notes"):
        assert res[k] == single[k]
    assert res["replications"]["count"] == 20 and single["replications"]["count"] == 1
    for key, p in _by_key(res).items():
        for kpi, v in p["kpis"].items():
            assert res["replications"]["values"][key][kpi][0] == v


def test_replications_differ_and_share_demand_within_a_replication(depth_session) -> None:  # type: ignore[no-untyped-def]
    base = impact._load_base(depth_session, 14)
    d1, d2 = impact._demand_paths(base, 1), impact._demand_paths(base, 2)
    assert not np.array_equal(d1, d2) and not np.array_equal(d1, base.demand)
    assert np.array_equal(d1, impact._demand_paths(base, 1))  # deterministic per replication
    # same expected level: replications are draws from the same demand model
    assert abs(d1.sum() / base.demand.sum() - 1.0) < 0.1


def test_uncertainty_intervals(rep_run) -> None:  # type: ignore[no-untyped-def]
    res = rep_run["result"]
    vals = res["replications"]["values"]
    for key in POL:
        for kpi in impact.KPI_KEYS:
            u = res["uncertainty"][key][kpi]
            x = np.asarray(vals[key][kpi], float)
            assert len(x) == 20
            assert u["min"] <= u["p05"] <= u["p50"] <= u["p95"] <= u["max"]
            assert u["min"] <= u["mean"] <= u["max"] and u["std"] >= 0
            assert u["min"] <= x[0] <= u["max"]  # the replication-0 value lies in the replication range
            assert math.isclose(u["mean"], round(float(x.mean()), 4), abs_tol=1e-9)
            assert math.isclose(u["p95"], round(float(np.percentile(x, 95)), 4), abs_tol=1e-9)
            assert u["mean_ci95_low"] <= u["mean"] <= u["mean_ci95_high"]
            # the interval of the mean is narrower than the spread of outcomes (sqrt(20) ~ 4.5x)
            assert u["mean_ci95_high"] - u["mean_ci95_low"] <= u["max"] - u["min"] + 1e-9
    # the headline numbers: replication 0 inside the 90% replication interval (measured on the seed)
    for key in POL:
        u = res["uncertainty"][key]["stockout_days"]
        assert u["p05"] <= vals[key]["stockout_days"][0] <= u["p95"]


def test_paired_differences(rep_run) -> None:  # type: ignore[no-untyped-def]
    res = rep_run["result"]
    vals = res["replications"]["values"]
    for ref in ("REACTIVE", "STATIC_MAXMIN"):
        block = res["paired"][f"MEDRELAY_vs_{ref}"]
        for kpi in impact.KPI_KEYS:
            p = block[kpi]
            d = np.asarray(vals["MEDRELAY"][kpi], float) - np.asarray(vals[ref][kpi], float)
            assert math.isclose(p["diff_mean"], round(float(d.mean()), 4), abs_tol=1e-9)
            assert p["ci95_low"] <= p["diff_mean"] <= p["ci95_high"]
            assert p["p05"] <= p["p95"]
            if impact.KPI_BETTER[kpi]:
                assert math.isclose(p["win_share"] + p["tie_share"] + p["loss_share"], 1.0, abs_tol=1e-3)
            else:
                assert p["win_share"] is None
            a, b = np.asarray(vals["MEDRELAY"][kpi], float), np.asarray(vals[ref][kpi], float)
            indep = a.var(ddof=1) + b.var(ddof=1)
            if indep > 0:
                assert math.isclose(p["crn_variance_reduction"], round(1 - d.var(ddof=1) / indep, 4), abs_tol=1e-9)
    # common random numbers pay off against static max-min (measured: 45% less variance on stockout days)
    assert res["paired"]["MEDRELAY_vs_STATIC_MAXMIN"]["stockout_days"]["crn_variance_reduction"] > 0.2


def test_medrelay_wins_on_stockout_days(rep_run) -> None:  # type: ignore[no-untyped-def]
    """Target: MedRelay has fewer stockout days than Reactive in >= 80% of replications (measured: 100%)."""
    res = rep_run["result"]
    vs_re = res["paired"]["MEDRELAY_vs_REACTIVE"]["stockout_days"]
    assert vs_re["win_share"] >= 0.8
    assert vs_re["ci95_high"] < 0  # the whole 95% interval of the mean difference is an improvement
    assert vs_re["sign_test_p"] < 0.01
    vs_st = res["paired"]["MEDRELAY_vs_STATIC_MAXMIN"]["stockout_days"]
    assert vs_st["win_share"] >= 0.8 and vs_st["ci95_high"] < 0
    # service level is higher in every replication too
    assert res["paired"]["MEDRELAY_vs_REACTIVE"]["service_level"]["win_share"] >= 0.8


def test_cost_effectiveness(rep_run) -> None:  # type: ignore[no-untyped-def]
    res = rep_run["result"]
    vals = res["replications"]["values"]
    for ref in ("REACTIVE", "STATIC_MAXMIN"):
        ce = res["cost_effectiveness"][f"MEDRELAY_vs_{ref}"]
        avoided = np.asarray(vals[ref]["stockout_days"], float) - np.asarray(vals["MEDRELAY"]["stockout_days"], float)
        cost = np.asarray(vals["MEDRELAY"]["transport_cost_inr"], float) - np.asarray(vals[ref]["transport_cost_inr"],
                                                                                   float)
        waste = np.asarray(vals[ref]["value_wasted_inr"], float) - np.asarray(vals["MEDRELAY"]["value_wasted_inr"],
                                                                            float)
        icer = ce["inr_per_stockout_day_avoided"]
        assert math.isclose(icer["estimate"], round(float(cost.mean() / avoided.mean()), 4), abs_tol=1e-6)
        assert icer["ci95_low"] <= icer["estimate"] <= icer["ci95_high"]
        assert math.isclose(ce["waste_inr_avoided"]["mean"], round(float(waste.mean()), 4), abs_tol=1e-9)
        net = ce["net_inr_per_stockout_day_avoided"]["estimate"]
        assert math.isclose(net, round(float((cost - waste).mean() / avoided.mean()), 4), abs_tol=1e-6)


def test_runtime_r20(rep_run) -> None:  # type: ignore[no-untyped-def]
    """Target ~25 s for 90 days x R = 20 (measured 6.8 s on an idle 12-thread machine, 17-24 s while other jobs
    kept the CPU at 100%). The limit has a margin so the suite does not flake on a shared machine."""
    assert rep_run["elapsed_s"] < 45.0


def test_attribution_forecasting_vs_transfers(rep_run) -> None:  # type: ignore[no-untyped-def]
    res = rep_run["result"]
    att = res["attribution"]
    assert att["ablation_policy"]["key"] == impact.ABLATION_KEY
    assert impact.ABLATION_KEY not in {p["key"] for p in res["policies"]}  # not shown as a policy
    vals = res["replications"]["values"]
    for kpi in impact.ATTRIBUTION_KPIS:
        a = att[kpi]
        # the paired effects add up: (no-transfers - static) + (MedRelay - no-transfers) = MedRelay - static
        assert abs(a["forecasting"]["diff_mean"] + a["transfers"]["diff_mean"] - a["total"]["diff_mean"]) < 1e-3
        assert a["total"] == res["paired"]["MEDRELAY_vs_STATIC_MAXMIN"][kpi]
        if a["share_forecasting"] is not None:
            assert abs(a["share_forecasting"] + a["share_transfers"] - 1.0) < 1e-3
    # measured on the seed: the whole stockout gain over static max-min comes from transfers (20 / 20)
    assert att["stockout_days"]["transfers"]["win_share"] >= 0.8
    assert att["stockout_days"]["transfers"]["ci95_high"] < 0
    nt = att["ablation_policy"]["uncertainty"]["stockout_days"]["mean"]
    assert nt >= float(np.mean(vals["MEDRELAY"]["stockout_days"]))


def test_deterministic_and_independent_of_thread_count(depth_session, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    a = impact.simulate(depth_session, 14, replications=4, with_series=False)
    b = impact.simulate(depth_session, 14, replications=4, with_series=False)
    assert a == b
    monkeypatch.setattr(impact, "MAX_WORKERS", 1)
    c = impact.simulate(depth_session, 14, replications=4, with_series=False)
    assert a == c
    assert not depth_session.new and not depth_session.dirty and not depth_session.deleted


def test_replications_bounds(depth_session) -> None:  # type: ignore[no-untyped-def]
    for bad in (0, 51):
        with pytest.raises(ValueError):
            impact.simulate(depth_session, 14, replications=bad)


def test_stat_helpers() -> None:
    s = impact.summarize([1, 2, 3, 4])
    assert s["mean"] == 2.5 and s["min"] == 1 and s["max"] == 4 and s["p50"] == 2.5
    assert math.isclose(s["std"], round(float(np.std([1, 2, 3, 4], ddof=1)), 4))
    p = impact.paired_diff([1, 1, 2, 5], [2, 2, 2, 3], better=-1)  # lower is better
    assert p["win_share"] == 0.5 and p["tie_share"] == 0.25 and p["loss_share"] == 0.25
    assert p["diff_mean"] == 0.0
    assert math.isclose(p["sign_test_p"], 1.0)  # 2 wins vs 1 loss: no evidence
    one = impact.paired_diff([1.0], [2.0], better=-1)
    assert one["ci95_low"] is None and one["diff_std"] == 0.0 and one["win_share"] == 1.0


def test_sensitivity_tornado(sens_run) -> None:  # type: ignore[no-untyped-def]
    res = sens_run["result"]
    sens = res["sensitivity"]
    assert sens["replications"] == 5
    rows = sens["rows"]
    assert {r["parameter"] for r in rows} == {"facility_lead_time_days", "demand_multiplier", "service_level",
                                             "max_transfer_km"}
    swings = [r["swing_medrelay_stockout_days"] for r in rows]
    assert swings == sorted(swings, reverse=True)  # tornado order
    assert sens["ranking_medrelay"] == [r["parameter"] for r in rows]
    vals = res["replications"]["values"]
    base_mr = float(np.mean(vals["MEDRELAY"]["stockout_days"][:5]))
    base_re = float(np.mean(vals["REACTIVE"]["stockout_days"][:5]))
    assert math.isclose(sens["baseline"]["medrelay_stockout_days"], round(base_mr, 4))
    by = {r["parameter"]: r for r in rows}
    for r in rows:
        for side in ("low", "high"):
            x = r[side]
            assert math.isclose(x["delta_medrelay_stockout_days"], round(x["medrelay_stockout_days"] - base_mr, 4),
                                abs_tol=1e-3)
            assert math.isclose(x["gap_stockout_days"],
                                round(x["reactive_stockout_days"] - x["medrelay_stockout_days"], 4), abs_tol=1e-3)
    # Reactive ignores safety stock and transfers: those variants leave it exactly unchanged
    for name in ("service_level", "max_transfer_km"):
        for side in ("low", "high"):
            assert by[name][side]["reactive_stockout_days"] == round(base_re, 4)
    # more demand never helps (common random numbers: every cell of the x1.2 path >= the x0.8 path)
    dm = by["demand_multiplier"]
    assert dm["high"]["medrelay_stockout_days"] >= dm["low"]["medrelay_stockout_days"]
    assert dm["high"]["reactive_stockout_days"] >= dm["low"]["reactive_stockout_days"]
    # MedRelay still beats Reactive under every one-at-a-time variant
    for r in rows:
        assert r["low"]["gap_stockout_days"] > 0 and r["high"]["gap_stockout_days"] > 0


def test_scaled_demand_is_monotone(depth_session) -> None:  # type: ignore[no-untyped-def]
    base = impact._load_base(depth_session, 14)
    lo = impact._scaled_demand(base, base.demand, 0, 0.8)
    hi = impact._scaled_demand(base, base.demand, 0, 1.2)
    assert (hi >= lo).all() and (lo >= 0).all()
    assert impact._scaled_demand(base, base.demand, 0, 1.0) is base.demand
    assert abs(hi.sum() / (1.2 * base.demand.sum()) - 1.0) < 0.02  # unbiased stochastic rounding


def test_api_replications_and_rbac(depth_client) -> None:  # type: ignore[no-untyped-def]
    impact.clear_cache()
    url = f"{API}/sim/impact?days=14&replications=3"
    assert depth_client.post(url).status_code == 401
    assert depth_client.post(url, headers=login(depth_client, "officer@medrelay.demo")).status_code == 403
    assert depth_client.post(url, headers=login(depth_client, "pharmacist.a@medrelay.demo")).status_code == 403
    admin = login(depth_client, "admin@medrelay.demo")
    r = depth_client.post(url, headers=admin)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["replications"]["count"] == 3
    assert {"uncertainty", "paired", "cost_effectiveness", "runtime"} <= set(body)
    assert "sensitivity" not in body
    assert body["runtime"]["main_s"] > 0 and body["runtime"]["workers"] >= 1
    assert set(body["paired"]) == {"MEDRELAY_vs_REACTIVE", "MEDRELAY_vs_STATIC_MAXMIN"}
    for bad in (0, 51):
        assert depth_client.post(f"{API}/sim/impact?days=14&replications={bad}", headers=admin).status_code == 422
    r2 = depth_client.post(f"{API}/sim/impact?days=7&replications=2&sensitivity=true", headers=admin)
    assert r2.status_code == 200, r2.text
    assert r2.json()["sensitivity"]["replications"] == 2 and len(r2.json()["sensitivity"]["rows"]) == 4
    impact.clear_cache()
