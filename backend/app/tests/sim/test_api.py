"""Simulation-slice endpoints: shapes, scope and RBAC on the seeded database."""

from __future__ import annotations

from app.db.demo_accounts import DEMO_ACCOUNTS
from app.tests.conftest import login

API = "/api/v1"


def test_all_demo_accounts_log_in(seeded_client) -> None:  # type: ignore[no-untyped-def]
    for acc in DEMO_ACCOUNTS:
        h = login(seeded_client, str(acc["email"]))
        r = seeded_client.get(f"{API}/auth/me", headers=h)
        assert r.status_code == 200 and r.json()["role"] == acc["role"]


def test_facilities_and_detail(seeded_client) -> None:  # type: ignore[no-untyped-def]
    h = login(seeded_client, "admin@medrelay.demo")
    r = seeded_client.get(f"{API}/facilities", headers=h)
    assert r.status_code == 200
    rows = r.json()
    assert len(rows) == 13
    keys = {"id", "code", "name", "label", "type", "block", "lat", "lon", "has_cold_chain", "fridge_online",
            "last_data_update", "freshness_days", "freshness", "risk_counts", "worst_level", "value_at_risk_inr"}
    assert keys <= set(rows[0])
    assert set(rows[0]["risk_counts"]) == {"CRITICAL", "HIGH", "MEDIUM", "LOW"}
    assert all(x["freshness"] == "OK" for x in rows)
    a = next(x for x in rows if x["label"] == "A")
    d = seeded_client.get(f"{API}/facilities/{a['id']}", headers=h).json()
    assert "inventory" in d and len(d["inventory"]) > 0
    row = d["inventory"][0]
    assert {"facility", "medicine", "on_hand", "batches", "daily_p50", "days_of_cover", "lead_time_days",
            "risk_level", "idle"} <= set(row)


def test_pharmacist_scope(seeded_client) -> None:  # type: ignore[no-untyped-def]
    h = login(seeded_client, "pharmacist.a@medrelay.demo")
    me = seeded_client.get(f"{API}/auth/me", headers=h).json()
    rows = seeded_client.get(f"{API}/facilities", headers=h).json()
    assert [x["id"] for x in rows] == [me["facility_id"]]
    inv = seeded_client.get(f"{API}/inventory", headers=h).json()
    assert inv and all(x["facility"]["id"] == me["facility_id"] for x in inv)
    other = next(i for i in range(1, 14) if i != me["facility_id"])
    assert seeded_client.get(f"{API}/facilities/{other}", headers=h).status_code == 403
    assert seeded_client.get(f"{API}/inventory?facility_id={other}", headers=h).status_code == 403


def test_inventory_scenario0_values(seeded_client) -> None:  # type: ignore[no-untyped-def]
    h = login(seeded_client, "officer@medrelay.demo")
    meds = seeded_client.get(f"{API}/medicines", headers=h).json()
    assert len(meds) == 20
    assert {"generic_name", "strength", "nlem_section", "level", "abc_class", "unit_cost_inr", "pack_size",
            "min_remaining_shelf_days", "therapeutic_group", "display_name", "ved_class"} <= set(meds[0])
    x = next(m for m in meds if m["label"] == "X")
    inv = seeded_client.get(f"{API}/inventory?medicine_id={x['id']}", headers=h).json()
    by_label = {r["facility"]["label"]: r for r in inv if r["facility"]["label"]}
    assert by_label["A"]["on_hand"] == 5 and by_label["B"]["on_hand"] == 100 and by_label["C"]["on_hand"] == 20
    assert by_label["B"]["batches"][0]["days_to_expiry"] == 30


def test_availability(seeded_client) -> None:  # type: ignore[no-untyped-def]
    h = login(seeded_client, "pharmacist.a@medrelay.demo")
    meds = seeded_client.get(f"{API}/medicines", headers=h).json()
    x = next(m for m in meds if m["label"] == "X")
    r = seeded_client.get(f"{API}/availability?medicine_id={x['id']}", headers=h)
    assert r.status_code == 200
    rows = r.json()
    assert rows
    assert {"facility", "shareable_units", "on_hand", "distance_km", "travel_minutes", "earliest_expiry",
            "cold_chain_ok"} <= set(rows[0])
    tm = [row["travel_minutes"] for row in rows]
    assert tm == sorted(tm)


def test_medicine_patch_rbac_and_audit(seeded_client) -> None:  # type: ignore[no-untyped-def]
    h_off = login(seeded_client, "officer@medrelay.demo")
    h_adm = login(seeded_client, "admin@medrelay.demo")
    assert seeded_client.patch(f"{API}/medicines/1", json={"ved_class": "E"}, headers=h_off).status_code == 403
    assert seeded_client.patch(f"{API}/medicines/1", json={"ved_class": "Q"}, headers=h_adm).status_code == 422
    r = seeded_client.patch(f"{API}/medicines/1", json={"ved_class": "E"}, headers=h_adm)
    assert r.status_code == 200 and r.json()["ved_class"] == "E"


def test_sim_state_and_rbac(seeded_client) -> None:  # type: ignore[no-untyped-def]
    h_ph = login(seeded_client, "pharmacist.b@medrelay.demo")
    st = seeded_client.get(f"{API}/sim/state", headers=h_ph).json()
    assert st["current_sim_date"] == "2026-12-09" and st["scenario0_loaded"] is True
    assert {s["key"] for s in st["scenarios"]} == {"fever_outbreak", "supplier_delay", "flood",
                                                   "cold_chain_failure", "data_gap"}
    assert seeded_client.post(f"{API}/sim/advance?days=1", headers=h_ph).status_code == 403
    h_aud = login(seeded_client, "auditor@medrelay.demo")
    assert seeded_client.post(f"{API}/sim/scenarios/flood?active=true", headers=h_aud).status_code == 403
    assert seeded_client.post(f"{API}/sim/reset", headers=h_aud).status_code == 403
    h_adm = login(seeded_client, "admin@medrelay.demo")
    assert seeded_client.post(f"{API}/sim/advance?days=31", headers=h_adm).status_code == 422
    assert seeded_client.post(f"{API}/sim/scenarios/nope?active=true", headers=h_adm).status_code == 404


def test_advance_and_scenario_endpoints(seeded_client) -> None:  # type: ignore[no-untyped-def]
    h = login(seeded_client, "admin@medrelay.demo")
    r = seeded_client.post(f"{API}/sim/advance?days=1", headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["state"]["current_sim_date"] == "2026-12-10"
    assert body["run"]["trigger"] == "advance" and isinstance(body["events"], list)
    r = seeded_client.post(f"{API}/sim/scenarios/data_gap?active=true", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["state"]["active_scenarios"] == ["data_gap"]
    rows = seeded_client.get(f"{API}/facilities", headers=h).json()
    assert sum(1 for x in rows if x["freshness"] == "STALE") == 1
    r = seeded_client.post(f"{API}/sim/scenarios/data_gap?active=false", headers=h)
    assert r.json()["state"]["active_scenarios"] == []


def test_reset_without_seed_is_409(seeded_client) -> None:  # type: ignore[no-untyped-def]
    h = login(seeded_client, "admin@medrelay.demo")
    r = seeded_client.post(f"{API}/sim/reset", headers=h)
    assert r.status_code == 409 and "seed" in r.json()["detail"].lower()


def test_routers_registered(seeded_client) -> None:  # type: ignore[no-untyped-def]
    h = seeded_client.get(f"{API}/health").json()
    for name in ("facilities", "medicines", "inventory", "availability", "sim"):
        assert name in h["routers"], h
        assert name not in h["routers_failed"]
    assert seeded_client.get(f"{API}/facilities").status_code == 401


def test_reset_restores_seed(seed_info, tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Full reset path against the global engine: advance, then POST /sim/reset re-copies the seed."""
    import shutil

    from fastapi.testclient import TestClient

    from app.core.config import get_settings
    from app.db.session import reset_database
    from app.main import app

    seed_copy = tmp_path / "seed.db"
    shutil.copyfile(seed_info["path"], seed_copy)
    monkeypatch.setattr(get_settings(), "seed_db_path", str(seed_copy))
    assert reset_database() is True
    app.dependency_overrides.clear()
    with TestClient(app) as c:
        h = login(c, "admin@medrelay.demo")
        r = c.post(f"{API}/sim/advance?days=1", headers=h)
        assert r.status_code == 200 and r.json()["state"]["current_sim_date"] == "2026-12-10"
        r = c.post(f"{API}/sim/reset", headers=h)
        assert r.status_code == 200, r.text
        assert r.json()["current_sim_date"] == "2026-12-09" and r.json()["scenario0_loaded"] is True
        h = login(c, "admin@medrelay.demo")
        assert c.get(f"{API}/sim/state", headers=h).json()["current_sim_date"] == "2026-12-09"
