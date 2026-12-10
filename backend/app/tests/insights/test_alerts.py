"""Alerts: the notify step creates and de-duplicates them; the endpoints are scoped and track read state."""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Alert, StockoutRisk
from app.engines import notify
from app.tests.conftest import login
from app.tests.insights.world import build_world, ctx_for


def test_notify_creates_and_dedupes(db_session: Session) -> None:
    w = build_world(db_session)
    s1 = notify.run_step(ctx_for(db_session))
    db_session.commit()
    alerts = list(db_session.scalars(select(Alert)))
    types = [a.type for a in alerts]
    assert types.count("STOCKOUT_RISK") == 3  # 2 CRITICAL + 1 HIGH
    assert types.count("EXPIRY") == 1  # only the batch within 30 days
    assert types.count("OUTBREAK") == 1 and types.count("DATA_GAP") == 1
    assert s1["created"] == len(alerts)
    assert all(a.message and a.message_key and isinstance(a.params, dict) for a in alerts)
    # second identical run: no new alerts
    s2 = notify.run_step(ctx_for(db_session))
    db_session.commit()
    assert s2["created"] == 0 and s2["refreshed"] == len(alerts)
    assert len(list(db_session.scalars(select(Alert)))) == len(alerts)
    # severity change replaces the older unread alert
    r = db_session.scalars(select(StockoutRisk).where(StockoutRisk.id == w["risks"][2])).one()
    r.level = "CRITICAL"
    db_session.commit()
    s3 = notify.run_step(ctx_for(db_session))
    db_session.commit()
    assert s3["created"] == 1 and s3["replaced"] == 1
    assert len(list(db_session.scalars(select(Alert)))) == len(alerts)


def test_alert_endpoints_scope_and_read(client: TestClient, db_session: Session) -> None:
    w = build_world(db_session)
    notify.run_step(ctx_for(db_session))
    db_session.commit()
    ho = login(client, "officer@medrelay.demo")
    all_rows = client.get("/api/v1/alerts", headers=ho).json()
    assert len(all_rows) == len(list(db_session.scalars(select(Alert))))
    hp = login(client, "pharmacist.a@medrelay.demo")
    mine = client.get("/api/v1/alerts", headers=hp).json()
    assert mine and all(a["facility"] is None or a["facility"]["id"] == w["fac"]["A"] for a in mine)
    assert any(a["type"] == "OUTBREAK" for a in mine)
    aid = mine[0]["id"]
    r = client.post(f"/api/v1/alerts/{aid}/read", headers=hp)
    assert r.status_code == 200 and r.json()["read"] is True
    unread = client.get("/api/v1/alerts?unread_only=true", headers=hp).json()
    assert aid not in {a["id"] for a in unread}
    other = next(a for a in all_rows if a["facility"] and a["facility"]["id"] == w["fac"]["C"])
    assert client.post(f"/api/v1/alerts/{other['id']}/read", headers=hp).status_code == 404
