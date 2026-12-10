"""Regressions of the database optimisations that the other quality tests do not cover.

1. Indexes added to the models later (ix_ledger_ref, ix_audit_entity) must reach an EXISTING database (a working
   copy of an older seed): `metadata.create_all` skips existing tables together with their indexes.
2. Deferring `StockoutRisk.projected_stock` must not turn list endpoints into N+1 lazy loads, and the queries
   behind the risk list, the briefing and the dashboard must not select the column at all.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from fastapi.testclient import TestClient
from sqlalchemy import Engine, event, text
from sqlalchemy.orm import Session

from app.db.models import Base, StockoutRisk
from app.db.session import create_all, make_engine
from app.tests.conftest import login
from app.tests.insights.world import RUN, build_world

NEW_INDEXES = {"ix_ledger_ref", "ix_audit_entity"}


def _index_names(eng: Engine) -> set[str]:
    with eng.connect() as c:
        return {r[0] for r in c.execute(text("SELECT name FROM sqlite_master WHERE type = 'index'"))}


def test_create_all_adds_new_indexes_to_an_existing_database(tmp_path) -> None:
    eng = make_engine("sqlite:///" + (tmp_path / "older-seed.db").as_posix())
    try:
        Base.metadata.create_all(eng)
        with eng.begin() as c:  # what a DB built before these indexes existed looks like
            for name in sorted(NEW_INDEXES):
                c.execute(text(f"DROP INDEX {name}"))
        Base.metadata.create_all(eng)
        assert not NEW_INDEXES & _index_names(eng)  # the gap: metadata.create_all alone never adds them
        create_all(eng)  # what ensure_database() / reset_database() run at start-up and on "Reset demo"
        declared = {ix.name for t in Base.metadata.sorted_tables for ix in t.indexes}
        assert NEW_INDEXES <= declared <= _index_names(eng)
        create_all(eng)  # idempotent (IF NOT EXISTS)
        assert NEW_INDEXES <= _index_names(eng)
    finally:
        eng.dispose()


@contextmanager
def _statements(eng: Engine) -> Iterator[list[str]]:
    seen: list[str] = []

    def grab(_conn, _cur, statement, *_a) -> None:
        seen.append(statement)

    event.listen(eng, "before_cursor_execute", grab)
    try:
        yield seen
    finally:
        event.remove(eng, "before_cursor_execute", grab)


def _add_risks(s: Session, n: int, fid: int, mids: list[int]) -> None:
    """n more risk rows of the world's run (real facility / medicines), each with a 60-day stock path."""
    for k in range(n):
        s.add(
            StockoutRisk(
                run_id=RUN,
                facility_id=fid,
                medicine_id=mids[k % len(mids)],
                on_hand=5,
                incoming_qty=0,
                daily_p50=1.0,
                days_of_cover=5.0,
                lead_time_days=7.0,
                p_stockout_7d=0.5,
                p_stockout_14d=0.6,
                p_stockout_30d=0.7,
                level="LOW",
                sort_score=0.0,
                projected_stock=[{"date": "2026-06-01", "p10": 1.0, "p50": 2.0, "p90": 3.0}] * 60,
            )
        )
    s.commit()


def test_deferred_stock_paths_are_never_selected_by_list_reads(client: TestClient, db_session: Session) -> None:
    w = build_world(db_session)
    db_session.commit()
    h = login(client, "admin@medrelay.demo")
    eng = db_session.get_bind()
    assert isinstance(eng, Engine)
    paths = ("/api/v1/risks?limit=10000", "/api/v1/briefing", "/api/v1/dashboard/summary")

    def measure() -> dict[str, list[str]]:
        out: dict[str, list[str]] = {}
        for path in paths:
            assert client.get(path, headers=h).status_code == 200  # warm-up: explanation caches etc.
            with _statements(eng) as seen:
                r = client.get(path, headers=h)
            assert r.status_code == 200, r.text
            out[path] = list(seen)
        return out

    small = measure()
    _add_risks(db_session, 25, w["fac"]["B"], [w["med"]["X"], w["med"]["Y"]])
    big = measure()
    for path in paths:
        for seen in (small[path], big[path]):
            assert not any("projected_stock" in q for q in seen), path
    # the risk list reads every row of the run: its statement count must not grow with the row count
    assert len(small[paths[0]]) == len(big[paths[0]]), (small[paths[0]], big[paths[0]])
    assert len(client.get(paths[0], headers=h).json()) >= 25
