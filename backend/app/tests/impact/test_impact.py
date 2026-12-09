"""Impact simulator (plan 6.9): shape, determinism, the MedRelay-vs-reactive claim, no DB writes, RBAC."""

from __future__ import annotations

import time
from datetime import date

from app.sim import impact
from app.tests.conftest import login

API = "/api/v1"
KPI_KEYS = {"stockout_days", "unmet_units", "units_expired", "value_wasted_inr", "transfers", "transport_cost_inr",
            "service_level"}


def _by_key(res: dict) -> dict[str, dict]:
    return {p["key"]: p for p in res["policies"]}


def test_shape_and_label(impact_run) -> None:  # type: ignore[no-untyped-def]
    res = impact_run["result"]
    assert res["days"] == 90
    assert isinstance(res["seed"], int)
    assert res["label"] == "Simulated outcome on simulated data"
    assert [p["key"] for p in res["policies"]] == ["REACTIVE", "STATIC_MAXMIN", "MEDRELAY"]
    start = date.fromisoformat(res["start_date"])
    for p in res["policies"]:
        assert p["name"]
        k = p["kpis"]
        assert set(k) == KPI_KEYS
        assert all(isinstance(k[x], int) for x in ("stockout_days", "unmet_units", "units_expired", "transfers"))
        assert all(k[x] >= 0 for x in KPI_KEYS)
        assert 0.0 <= k["service_level"] <= 1.0
        demand = p["details"]["demand_units"]
        assert demand > 0
        assert abs(k["service_level"] - round(1 - k["unmet_units"] / demand, 4)) < 1e-9
        series = p["series"]
        assert len(series) == 90
        assert series[0]["date"] == start.isoformat()
        assert {"date", "stockout_series_count", "stock_value_inr"} <= set(series[0])
        assert sum(x["stockout_series_count"] for x in series) == k["stockout_days"]
        assert all(x["stock_value_inr"] >= 0 for x in series)
    # all policies face the same demand paths
    assert len({p["details"]["demand_units"] for p in res["policies"]}) == 1


def test_only_medrelay_transfers(impact_run) -> None:  # type: ignore[no-untyped-def]
    by = _by_key(impact_run["result"])
    for key in ("REACTIVE", "STATIC_MAXMIN"):
        assert by[key]["kpis"]["transfers"] == 0
        assert by[key]["kpis"]["transport_cost_inr"] == 0.0
    mr = by["MEDRELAY"]["kpis"]
    assert mr["transfers"] > 0 and mr["transport_cost_inr"] > 0


def test_medrelay_not_worse_than_reactive(impact_run) -> None:  # type: ignore[no-untyped-def]
    by = _by_key(impact_run["result"])
    mr, re_ = by["MEDRELAY"]["kpis"], by["REACTIVE"]["kpis"]
    assert mr["stockout_days"] <= re_["stockout_days"]
    assert mr["unmet_units"] <= re_["unmet_units"]
    assert mr["service_level"] >= re_["service_level"]
    # transfers move soon-expiring stock to where it is used before expiry (plan 9.1 step 6)
    assert mr["units_expired"] <= re_["units_expired"]


def test_runtime_under_30s(impact_run) -> None:  # type: ignore[no-untyped-def]
    assert impact_run["elapsed_s"] < 30.0


def test_deterministic_and_read_only(impact_session) -> None:  # type: ignore[no-untyped-def]
    fp0 = impact.state_fingerprint(impact_session)
    a = impact.simulate(impact_session, 21)
    b = impact.simulate(impact_session, 21)
    assert a == b
    assert not impact_session.new and not impact_session.dirty and not impact_session.deleted
    assert impact.state_fingerprint(impact_session) == fp0


def test_days_bounds(impact_session) -> None:  # type: ignore[no-untyped-def]
    import pytest

    for bad in (6, 181):
        with pytest.raises(ValueError):
            impact.simulate(impact_session, bad)


def test_cache_returns_same_result_fast(impact_session) -> None:  # type: ignore[no-untyped-def]
    impact.clear_cache()
    first = impact.cached_simulate(impact_session, 14)
    t0 = time.perf_counter()
    second = impact.cached_simulate(impact_session, 14)
    assert time.perf_counter() - t0 < 0.5
    assert first == second
    second["policies"][0]["kpis"]["stockout_days"] = -1  # callers get a copy, not the cached object
    assert impact.cached_simulate(impact_session, 14) == first
    impact.clear_cache()


def test_world_fefo_and_write_off() -> None:
    w = impact._World(lots={}, arrivals={}, pending={}, next_bid=0)  # type: ignore[arg-type]
    w.add_lot(1, 1, 5, exp=10)
    w.add_lot(1, 1, 5, exp=3)
    assert w.on_hand((1, 1), 0) == 10 and w.on_hand((1, 1), 3) == 5
    taken = w.issue((1, 1), 7, t=0)
    assert taken == [(3, 5), (10, 2)]  # earliest expiry first
    assert w.on_hand((1, 1), 0) == 3
    assert w.issue((1, 1), 5, t=10) == []  # expired lots are never issued


def test_api_rbac_and_response(impact_client) -> None:  # type: ignore[no-untyped-def]
    assert impact_client.post(f"{API}/sim/impact?days=14").status_code == 401
    officer = login(impact_client, "officer@medrelay.demo")
    assert impact_client.post(f"{API}/sim/impact?days=14", headers=officer).status_code == 403
    admin = login(impact_client, "admin@medrelay.demo")
    r = impact_client.post(f"{API}/sim/impact?days=14", headers=admin)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["days"] == 14 and body["label"] == "Simulated outcome on simulated data"
    assert [p["key"] for p in body["policies"]] == ["REACTIVE", "STATIC_MAXMIN", "MEDRELAY"]
    assert set(body["policies"][0]["kpis"]) == KPI_KEYS
    assert impact_client.post(f"{API}/sim/impact?days=5", headers=admin).status_code == 422
    assert impact_client.post(f"{API}/sim/impact?days=181", headers=admin).status_code == 422
    impact.clear_cache()


def test_receive_from_warehouse_and_write_off() -> None:
    from collections import defaultdict
    from types import SimpleNamespace

    base = SimpleNamespace(wh_id=99, meds={1: SimpleNamespace(unit_cost_inr=2.5)})
    w = impact._World(lots={}, arrivals=defaultdict(list), pending=defaultdict(list), next_bid=0)
    w.add_lot(1, 1, 4, exp=2)  # facility lot expiring on day 2
    w.add_lot(99, 1, 10, exp=20)  # warehouse lot too short-dated to supply (< 30 days left on day 1)
    w.add_lot(99, 1, 50, exp=200)
    w.schedule(1, impact._Arrival(1, 1, 8))  # replenishment: taken FEFO from the warehouse on arrival
    assert w.pending_total((1, 1)) == 8
    impact._receive(base, w, 1)  # type: ignore[arg-type]
    assert w.pending_total((1, 1)) == 0
    assert w.on_hand((1, 1), 1) == 12 and w.on_hand((99, 1), 1) == 52
    impact._write_off(base, w, 2)  # type: ignore[arg-type]
    assert w.kpi["units_expired"] == 4 and w.kpi["value_wasted_inr"] == 10.0
    assert w.on_hand((1, 1), 2) == 8


def test_cache_follows_state_changes(impact_session) -> None:  # type: ignore[no-untyped-def]
    from sqlalchemy import select

    from app.db.models import Batch

    impact.clear_cache()
    fp0 = impact.state_fingerprint(impact_session)
    impact.cached_simulate(impact_session, 7)
    b = impact_session.scalars(select(Batch).where(Batch.qty_on_hand > 5).order_by(Batch.id)).first()
    b.qty_on_hand -= 5  # e.g. a dispense or an approved transfer changed the stock
    impact_session.commit()
    assert impact.state_fingerprint(impact_session) != fp0
    impact.cached_simulate(impact_session, 7)
    assert len(impact._CACHE) == 2  # recomputed for the new state, not served stale
    impact.clear_cache()
