"""The efficiency measures (docs/evaluation/efficiency.md) keep working as designed."""

from __future__ import annotations

from datetime import date

from sqlalchemy import event, inspect, select, text
from sqlalchemy.orm import Session

from app.db.models import AuditLog, ForecastEval, StockLedger, StockoutRisk


def _risk(run_id: str = "R1") -> StockoutRisk:
    return StockoutRisk(
        run_id=run_id,
        facility_id=1,
        medicine_id=1,
        on_hand=5,
        incoming_qty=0,
        daily_p50=1.0,
        days_of_cover=5.0,
        lead_time_days=7.0,
        p_stockout_7d=0.5,
        p_stockout_14d=0.6,
        p_stockout_30d=0.7,
        level="CRITICAL",
        sort_score=1.0,
        projected_stock=[{"date": "2026-12-09", "p10": 1.0, "p50": 2.0, "p90": 3.0}],
    )


def test_projected_stock_is_deferred_but_still_readable(db_session: Session) -> None:
    db_session.add(_risk())
    db_session.commit()
    db_session.expunge_all()
    row = db_session.scalars(select(StockoutRisk)).one()
    assert "projected_stock" in inspect(row).unloaded  # list queries no longer decode the 60-day JSON paths
    assert row.projected_stock[0]["p50"] == 2.0  # lazy load on access (GET /forecasts)


def test_new_indexes_are_declared_and_used(db_session: Session) -> None:
    assert "ix_ledger_ref" in {ix.name for ix in StockLedger.__table__.indexes}
    assert "ix_audit_entity" in {ix.name for ix in AuditLog.__table__.indexes}
    plan = " ".join(
        str(r[-1])
        for r in db_session.execute(
            text(
                "EXPLAIN QUERY PLAN SELECT * FROM stock_ledger WHERE ref_type = 'TRANSFER' AND ref_id = 5 "
                "AND txn_type = 'TRANSFER_OUT'"
            )
        )
    )
    assert "ix_ledger_ref" in plan, plan


def test_methodology_reads_only_scalar_forecast_eval_columns(db_session: Session) -> None:
    from app.api.v1 import methodology

    db_session.add(
        ForecastEval(
            run_id="R1",
            facility_id=1,
            medicine_id=1,
            selected_model="ets",
            pinball_p10=1.0,
            pinball_p50=2.0,
            pinball_p90=3.0,
            crps=1.5,
            coverage_p10=0.1,
            coverage_p50=0.5,
            coverage_p90=0.9,
            fva_pct=10.0,
            candidates=[{"model": "ets"}],
            details={"folds": [{"actual": [1] * 50}]},
        )
    )
    db_session.commit()
    seen: list[str] = []
    eng = db_session.get_bind()

    def grab(_conn, _cur, statement, *_a) -> None:
        seen.append(statement)

    event.listen(eng, "before_cursor_execute", grab)
    try:
        out = methodology._forecasting(db_session, "R1", {}, _Params())
    finally:
        event.remove(eng, "before_cursor_execute", grab)
    fe = [q for q in seen if "forecast_eval" in q]
    assert fe and not any("details" in q or "candidates" in q for q in fe)
    pe = out["live"]["probabilistic_evaluation"]
    assert pe["series"] == 1 and pe["mean_pinball"] == {"p10": 1.0, "p50": 2.0, "p90": 3.0}
    assert pe["mean_crps"] == 1.5 and pe["median_fva_pct"] == 10.0


class _Params:
    forecast_horizon_days = 60
    backtest_folds = 4
    backtest_horizon_days = 14


def test_dates_are_plain_dates() -> None:  # guard for the bench / docs examples (simulated clock)
    assert date(2026, 12, 9).isoformat() == "2026-12-09"


def test_models_eval_pages_in_sql_with_the_same_total_and_order(db_session: Session) -> None:
    from app.api.v1.models import eval_rows
    from app.db.models import SimState, User

    db_session.add(SimState(id=1, current_sim_date=date(2026, 12, 9), seed=42, active_scenarios=[], latest_run_id="R1"))
    for fid, mid, model in ((2, 1, "c"), (1, 2, "b"), (1, 1, "a")):
        db_session.add(
            ForecastEval(
                run_id="R1", facility_id=fid, medicine_id=mid, selected_model=model, details={"demand_class": "SMOOTH"}
            )
        )
    db_session.add(ForecastEval(run_id="R0", facility_id=1, medicine_id=1, selected_model="ets"))  # older run
    db_session.commit()
    admin = User(id=1, email="a@x", name="A", role="ADMIN", password_hash="-")
    out = eval_rows(facility_id=None, medicine_id=None, limit=2, user=admin, db=db_session)
    assert out["total"] == 3  # all rows of the latest run, not just the page
    assert [i["selected_model"] for i in out["items"]] == ["a", "b"]  # (facility, medicine) order, first page
    one = eval_rows(facility_id=1, medicine_id=2, limit=100, user=admin, db=db_session)
    assert one["total"] == 1 and [i["selected_model"] for i in one["items"]] == ["b"]
