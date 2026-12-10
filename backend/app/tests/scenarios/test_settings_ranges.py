"""PUT /settings range checks: out-of-range / malformed values are rejected with 422 and nothing is saved."""

from __future__ import annotations

from dataclasses import fields

import pytest
from sqlalchemy import select

from app.api.v1.settings import RANGES, validate_value
from app.db.demo_accounts import seed_demo_users
from app.db.models import AppSetting
from app.engines.params import EngineParams
from app.tests.conftest import login

API = "/api/v1/settings"

# (key, below min, at min, at max, above max) for the ranges the plan asks for
BOUNDS = [
    ("mc_paths", 99, 100, 5000, 5001),
    ("forecast_horizon_days", 13, 14, 120, 121),
    ("backtest_horizon_days", 6, 7, 28, 29),
    ("backtest_folds", 0, 1, 8, 9),
    ("z", 0.49, 0.5, 3.5, 3.51),
    ("service_level", 0.49, 0.5, 0.999, 0.9995),
    ("review_period_days", 0, 1, 30, 31),
    ("facility_lead_time_days", 0.5, 1, 60, 60.5),
    ("max_transfer_km", 4.9, 5, 300, 300.1),
    ("min_remaining_shelf_days", -1, 0, 180, 181),
    ("max_cold_chain_hours", 0.4, 0.5, 24, 24.1),
    ("proposal_expiry_hours", 0, 1, 720, 721),
    ("opt_time_limit_s", 0.4, 0.5, 30, 30.5),
]
NO_UPPER = ["officer_approval_threshold_inr", "default_budget_inr"]


@pytest.fixture
def admin(client, db_session):  # type: ignore[no-untyped-def]
    seed_demo_users(db_session)
    db_session.commit()
    return login(client, "admin@medrelay.demo")


def test_every_param_has_a_range_and_defaults_are_valid() -> None:
    names = {f.name for f in fields(EngineParams)}
    assert set(RANGES) == names
    for k in names:
        assert validate_value(k, getattr(EngineParams(), k)) == getattr(EngineParams(), k)


@pytest.mark.parametrize(("key", "below", "lo", "hi", "above"), BOUNDS)
def test_range_bounds(client, admin, key, below, lo, hi, above) -> None:  # type: ignore[no-untyped-def]
    for bad in (below, above):
        r = client.put(API, json={key: bad}, headers=admin)
        assert r.status_code == 422, (key, bad, r.text)
        assert key in r.json()["detail"]
    for good in (lo, hi):
        r = client.put(API, json={key: good}, headers=admin)
        assert r.status_code == 200, (key, good, r.text)
        assert r.json()["params"][key] == pytest.approx(good)


@pytest.mark.parametrize("key", NO_UPPER)
def test_money_params_non_negative(client, admin, key) -> None:  # type: ignore[no-untyped-def]
    assert client.put(API, json={key: -1}, headers=admin).status_code == 422
    for good in (0, 12345678.5):
        r = client.put(API, json={key: good}, headers=admin)
        assert r.status_code == 200, r.text
        assert r.json()["params"][key] == pytest.approx(good)


@pytest.mark.parametrize("bad", ["1000", True, None, [1], {"v": 1}, 1000.5])
def test_malformed_values_rejected(client, admin, bad) -> None:  # type: ignore[no-untyped-def]
    r = client.put(API, json={"mc_paths": bad}, headers=admin)
    assert r.status_code == 422, (bad, r.text)


def test_invalid_batch_saves_nothing(client, admin, db_session) -> None:  # type: ignore[no-untyped-def]
    r = client.put(API, json={"mc_paths": 2000, "z": 9.0, "unknown_key": 1}, headers=admin)
    assert r.status_code == 422
    r = client.put(API, json={"mc_paths": 2000, "z": 9.0}, headers=admin)
    assert r.status_code == 422
    assert "z must be between 0.5 and 3.5" in r.json()["detail"]
    db_session.expire_all()
    assert db_session.scalars(select(AppSetting)).all() == []
    assert client.get(API, headers=admin).json()["params"]["mc_paths"] == EngineParams().mc_paths


def test_valid_update_is_stored_with_the_right_type(client, admin) -> None:  # type: ignore[no-untyped-def]
    r = client.put(API, json={"mc_paths": 2000.0, "z": 2, "facility_lead_time_days": 10}, headers=admin)
    assert r.status_code == 200, r.text
    p = r.json()["params"]
    assert p["mc_paths"] == 2000 and isinstance(p["mc_paths"], int)
    assert p["z"] == 2.0 and p["facility_lead_time_days"] == 10.0


def test_non_admin_cannot_put(client, admin, db_session) -> None:  # type: ignore[no-untyped-def]
    h = login(client, "officer@medrelay.demo")
    assert client.put(API, json={"mc_paths": 2000}, headers=h).status_code == 403
    assert client.put(API, json={"mc_paths": 1}, headers=h).status_code == 403
