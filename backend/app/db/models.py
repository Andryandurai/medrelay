"""MedRelay data model.

This file is the shared contract between all engines, routers and the simulator.
Rules: additive changes only (new columns / tables). Never rename or remove.
All dates called `*_date` / `date` are SIMULATED dates (see SimState.current_sim_date).
`ts` / `*_at` columns are real wall-clock UTC timestamps.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


class Base(DeclarativeBase):
    """Declarative base of every table."""


# ---------------------------------------------------------------- network


class Facility(Base):
    """A health facility in the simulated district network (warehouse, hospital, CHC or PHC)."""

    __tablename__ = "facilities"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(16), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    type: Mapped[str] = mapped_column(String(24))  # WAREHOUSE / DISTRICT_HOSPITAL / CHC / PHC
    scenario_label: Mapped[str | None] = mapped_column(String(4), nullable=True)  # "A"/"B"/"C"
    block: Mapped[str | None] = mapped_column(String(60), nullable=True)  # fictional block/taluk
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)
    has_cold_chain: Mapped[bool] = mapped_column(Boolean, default=False)
    storage_capacity: Mapped[int] = mapped_column(Integer, default=10000)
    last_data_update: Mapped[date | None] = mapped_column(Date, nullable=True)
    fridge_online: Mapped[bool] = mapped_column(Boolean, default=True)  # cold-chain failure scenario


class Medicine(Base):
    """A catalogue medicine with its VED/ABC class, unit cost and cold-chain need."""

    __tablename__ = "medicines"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(24), unique=True)
    generic_name: Mapped[str] = mapped_column(String(120))
    strength: Mapped[str] = mapped_column(String(60))
    dosage_form: Mapped[str] = mapped_column(String(60))
    unit: Mapped[str] = mapped_column(String(24))  # tablet / capsule / vial / sachet / bottle ...
    nlem_section: Mapped[str] = mapped_column(String(120))
    level: Mapped[str] = mapped_column(String(8))  # P / S / T (or combos like "P,S,T")
    ved_class: Mapped[str] = mapped_column(String(1))  # V / E / D
    abc_class: Mapped[str | None] = mapped_column(String(1), nullable=True)  # A / B / C (by annual value)
    cold_chain: Mapped[bool] = mapped_column(Boolean, default=False)
    unit_cost_inr: Mapped[float] = mapped_column(Float)  # SIMULATED
    pack_size: Mapped[int] = mapped_column(Integer, default=10)
    min_remaining_shelf_days: Mapped[int] = mapped_column(Integer, default=15)
    therapeutic_group: Mapped[str] = mapped_column(
        String(24), default="general"
    )  # fever/diarrhoea/chronic/maternal/...
    scenario_label: Mapped[str | None] = mapped_column(String(4), nullable=True)  # "X"/"Y"/"Z"


class Supplier(Base):
    """A medicine supplier and its on-time delivery share."""

    __tablename__ = "suppliers"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    reliability: Mapped[float] = mapped_column(Float, default=0.9)  # share of on-time deliveries


class LeadTime(Base):
    """Supplier lead time per medicine (mean, spread and scenario delay, in days)."""

    __tablename__ = "lead_times"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    supplier_id: Mapped[int] = mapped_column(ForeignKey("suppliers.id"))
    medicine_id: Mapped[int] = mapped_column(ForeignKey("medicines.id"))
    mean_lead_days: Mapped[float] = mapped_column(Float)
    sd_lead_days: Mapped[float] = mapped_column(Float)
    delay_days: Mapped[float] = mapped_column(Float, default=0.0)  # supplier-delay scenario adds here


class Route(Base):
    """A road link between two facilities: distance, travel time, cost, cold-chain and availability."""

    __tablename__ = "routes"
    from_facility_id: Mapped[int] = mapped_column(ForeignKey("facilities.id"), primary_key=True)
    to_facility_id: Mapped[int] = mapped_column(ForeignKey("facilities.id"), primary_key=True)
    distance_km: Mapped[float] = mapped_column(Float)
    base_travel_minutes: Mapped[float] = mapped_column(Float)
    travel_minutes: Mapped[float] = mapped_column(Float)  # current (scenarios may change it)
    cold_chain_ok: Mapped[bool] = mapped_column(Boolean, default=False)
    cost_per_trip_inr: Mapped[float] = mapped_column(Float)
    available: Mapped[bool] = mapped_column(Boolean, default=True)  # flood / road closure


class Vehicle(Base):
    """A delivery vehicle based at a facility (capacity in units, cold-chain capable or not)."""

    __tablename__ = "vehicles"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(24))
    base_facility_id: Mapped[int] = mapped_column(ForeignKey("facilities.id"))
    cold_chain: Mapped[bool] = mapped_column(Boolean, default=False)
    capacity_units: Mapped[int] = mapped_column(Integer)


# ---------------------------------------------------------------- stock


class Batch(Base):
    """A lot of one medicine at one facility, with its expiry date and quantity on hand."""

    __tablename__ = "batches"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    medicine_id: Mapped[int] = mapped_column(ForeignKey("medicines.id"), index=True)
    facility_id: Mapped[int] = mapped_column(ForeignKey("facilities.id"), index=True)
    lot_no: Mapped[str] = mapped_column(String(32))
    expiry_date: Mapped[date] = mapped_column(Date)
    qty_on_hand: Mapped[int] = mapped_column(Integer)
    received_on: Mapped[date] = mapped_column(Date)
    supplier_id: Mapped[int | None] = mapped_column(ForeignKey("suppliers.id"), nullable=True)


class StockLedger(Base):
    """Every movement of stock. Invariant: per batch, sum(qty) == batches.qty_on_hand."""

    __tablename__ = "stock_ledger"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    sim_date: Mapped[date] = mapped_column(Date, index=True)
    facility_id: Mapped[int] = mapped_column(ForeignKey("facilities.id"))
    medicine_id: Mapped[int] = mapped_column(ForeignKey("medicines.id"))
    batch_id: Mapped[int | None] = mapped_column(ForeignKey("batches.id"), nullable=True, index=True)
    # RECEIPT / ISSUE / TRANSFER_OUT / TRANSFER_IN / ADJUSTMENT / EXPIRY_WRITEOFF / RETURN
    txn_type: Mapped[str] = mapped_column(String(20))
    qty: Mapped[int] = mapped_column(Integer)  # signed
    ref_type: Mapped[str | None] = mapped_column(String(20), nullable=True)  # TRANSFER / PO / SIM
    ref_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    note: Mapped[str | None] = mapped_column(String(200), nullable=True)

    # transfers.receive looks up a transfer's TRANSFER_OUT rows by reference (full scan of ~51k rows without it)
    __table_args__ = (Index("ix_ledger_ref", "ref_type", "ref_id"),)


class ConsumptionDaily(Base):
    """Daily issues per facility x medicine, with the simulated true demand and unmet quantity."""

    __tablename__ = "consumption_daily"
    facility_id: Mapped[int] = mapped_column(ForeignKey("facilities.id"), primary_key=True)
    medicine_id: Mapped[int] = mapped_column(ForeignKey("medicines.id"), primary_key=True)
    date: Mapped[date] = mapped_column(Date, primary_key=True)
    qty_issued: Mapped[int] = mapped_column(Integer)
    demand: Mapped[int] = mapped_column(Integer)  # simulator ground truth (issued + unmet)
    stockout_flag: Mapped[bool] = mapped_column(Boolean, default=False)
    unmet_qty: Mapped[int] = mapped_column(Integer, default=0)


class IncomingShipment(Base):
    """Confirmed future receipts: warehouse replenishment, POs, approved transfers."""

    __tablename__ = "incoming_shipments"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    facility_id: Mapped[int] = mapped_column(ForeignKey("facilities.id"), index=True)
    medicine_id: Mapped[int] = mapped_column(ForeignKey("medicines.id"), index=True)
    qty: Mapped[int] = mapped_column(Integer)
    expected_date: Mapped[date] = mapped_column(Date)
    source: Mapped[str] = mapped_column(String(16))  # REPLENISHMENT / PO / TRANSFER
    ref_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="PENDING")  # PENDING / RECEIVED / CANCELLED
    lot_no: Mapped[str | None] = mapped_column(String(32), nullable=True)
    expiry_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    supplier_id: Mapped[int | None] = mapped_column(ForeignKey("suppliers.id"), nullable=True)


# ---------------------------------------------------------------- engine outputs


class EngineRun(Base):
    """One run of the engine pipeline: trigger, status, timing and per-step summaries."""

    __tablename__ = "engine_runs"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)  # run_id
    sim_date: Mapped[date] = mapped_column(Date)
    trigger: Mapped[str] = mapped_column(String(24))  # seed / recompute / advance / scenario / reset
    status: Mapped[str] = mapped_column(String(16))  # RUNNING / OK / PARTIAL / FAILED
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    engine_version: Mapped[str] = mapped_column(String(16))
    steps: Mapped[list[Any]] = mapped_column(JSON, default=list)  # [{name,status,ms,summary,error}]


class Forecast(Base):
    """Daily demand forecast quantiles (P10/P50/P90) per run, facility, medicine and date."""

    __tablename__ = "forecasts"
    run_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    facility_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    medicine_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    date: Mapped[date] = mapped_column(Date, primary_key=True)
    p10: Mapped[float] = mapped_column(Float)
    p50: Mapped[float] = mapped_column(Float)
    p90: Mapped[float] = mapped_column(Float)
    model: Mapped[str] = mapped_column(String(24))


class ForecastMetric(Base):
    """Per-series classification + rolling-origin backtest results."""

    __tablename__ = "forecast_metrics"
    run_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    facility_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    medicine_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    demand_class: Mapped[str] = mapped_column(String(16))  # SMOOTH / ERRATIC / INTERMITTENT / LUMPY
    adi: Mapped[float] = mapped_column(Float)
    cv2: Mapped[float] = mapped_column(Float)
    model: Mapped[str] = mapped_column(String(24))
    mean_daily: Mapped[float] = mapped_column(Float)
    sd_daily: Mapped[float] = mapped_column(Float)
    trend_pct: Mapped[float] = mapped_column(Float, default=0.0)  # last 14d vs previous 28d, %
    seasonal_factor: Mapped[float] = mapped_column(Float, default=1.0)
    mase: Mapped[float | None] = mapped_column(Float, nullable=True)
    wape: Mapped[float | None] = mapped_column(Float, nullable=True)
    p90_coverage: Mapped[float | None] = mapped_column(Float, nullable=True)
    naive_mase: Mapped[float | None] = mapped_column(Float, nullable=True)
    beats_naive: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    low_confidence: Mapped[bool] = mapped_column(Boolean, default=False)  # e.g. data gap


class StockoutRisk(Base):
    """Monte-Carlo stockout risk per run, facility and medicine."""

    __tablename__ = "stockout_risk"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[str] = mapped_column(String(40), index=True)
    facility_id: Mapped[int] = mapped_column(Integer, index=True)
    medicine_id: Mapped[int] = mapped_column(Integer, index=True)
    on_hand: Mapped[int] = mapped_column(Integer)
    incoming_qty: Mapped[int] = mapped_column(Integer, default=0)
    daily_p50: Mapped[float] = mapped_column(Float)
    days_of_cover: Mapped[float | None] = mapped_column(Float, nullable=True)  # on_hand / daily_p50
    lead_time_days: Mapped[float] = mapped_column(Float)
    p_stockout_7d: Mapped[float] = mapped_column(Float)
    p_stockout_14d: Mapped[float] = mapped_column(Float)
    p_stockout_30d: Mapped[float] = mapped_column(Float)
    days_p10: Mapped[float | None] = mapped_column(Float, nullable=True)  # None = no stockout in horizon
    days_p50: Mapped[float | None] = mapped_column(Float, nullable=True)
    days_p90: Mapped[float | None] = mapped_column(Float, nullable=True)
    level: Mapped[str] = mapped_column(String(10))  # CRITICAL / HIGH / MEDIUM / LOW
    sort_score: Mapped[float] = mapped_column(Float, default=0.0)  # VED-weighted urgency
    # [{date,p10,p50,p90}] stock level paths (60 days). Deferred: only GET /forecasts reads it (one row), while
    # list endpoints, explanations and the briefing load every row of a run; decoding these JSON blobs was the
    # largest cost of those requests (docs/evaluation/efficiency.md). Accessing it still works (lazy load).
    projected_stock: Mapped[list[Any]] = mapped_column(JSON, default=list, deferred=True)


class ExpiryRisk(Base):
    """FEFO expiry projection per batch: units and value at risk, and the suggested action."""

    __tablename__ = "expiry_risk"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[str] = mapped_column(String(40), index=True)
    batch_id: Mapped[int] = mapped_column(Integer, index=True)
    facility_id: Mapped[int] = mapped_column(Integer, index=True)
    medicine_id: Mapped[int] = mapped_column(Integer, index=True)
    expiry_date: Mapped[date] = mapped_column(Date)
    days_to_expiry: Mapped[int] = mapped_column(Integer)
    qty_on_hand: Mapped[int] = mapped_column(Integer)
    expected_consumed_before_expiry: Mapped[float] = mapped_column(Float)
    units_at_risk: Mapped[int] = mapped_column(Integer)
    value_at_risk_inr: Mapped[float] = mapped_column(Float)
    action: Mapped[str] = mapped_column(String(12))  # NONE / USE_FIRST / TRANSFER / RETURN / WRITE_OFF


class Surplus(Base):
    """Stock a facility can share without going below its safety stock."""

    __tablename__ = "surplus"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[str] = mapped_column(String(40), index=True)
    facility_id: Mapped[int] = mapped_column(Integer, index=True)
    medicine_id: Mapped[int] = mapped_column(Integer, index=True)
    batch_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    shareable_units: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(String(12))  # EXCESS / NEAR_EXPIRY
    idle_days: Mapped[int | None] = mapped_column(Integer, nullable=True)  # days without issues


class Signal(Base):
    """Demand-spike and outbreak signals."""

    __tablename__ = "signals"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[str] = mapped_column(String(40), index=True)
    kind: Mapped[str] = mapped_column(String(10))  # SPIKE / OUTBREAK
    facility_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    medicine_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    therapeutic_group: Mapped[str | None] = mapped_column(String(24), nullable=True)
    date: Mapped[date] = mapped_column(Date)
    score: Mapped[float] = mapped_column(Float, default=0.0)
    details: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class OutbreakEvent(Base):
    """Simulator ground truth for spike/outbreak evaluation."""

    __tablename__ = "outbreak_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    facility_ids: Mapped[list[Any]] = mapped_column(JSON)
    therapeutic_group: Mapped[str] = mapped_column(String(24))
    multiplier: Mapped[float] = mapped_column(Float)
    source: Mapped[str] = mapped_column(String(16), default="HISTORY")  # HISTORY / SCENARIO


# ---------------------------------------------------------------- workflow


class TransferProposal(Base):
    """A proposal AND the transfer it becomes (one row, status lifecycle).

    PROPOSED -> APPROVED -> DISPATCHED -> IN_TRANSIT -> RECEIVED -> CLOSED
    also REJECTED, CANCELLED, EXPIRED_PROPOSAL, SUPERSEDED (replaced by a newer engine run).
    """

    __tablename__ = "transfer_proposals"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    medicine_id: Mapped[int] = mapped_column(ForeignKey("medicines.id"), index=True)
    batch_id: Mapped[int | None] = mapped_column(ForeignKey("batches.id"), nullable=True)
    from_facility_id: Mapped[int] = mapped_column(ForeignKey("facilities.id"))
    to_facility_id: Mapped[int] = mapped_column(ForeignKey("facilities.id"))
    qty: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), default="PROPOSED", index=True)
    score: Mapped[float] = mapped_column(Float, default=0.0)
    value_inr: Mapped[float] = mapped_column(Float, default=0.0)
    waste_avoided_inr: Mapped[float] = mapped_column(Float, default=0.0)
    shortfall_covered_units: Mapped[int] = mapped_column(Integer, default=0)
    distance_km: Mapped[float] = mapped_column(Float, default=0.0)
    travel_minutes: Mapped[float] = mapped_column(Float, default=0.0)
    constraint_checks: Mapped[list[Any]] = mapped_column(JSON, default=list)  # [{key,label,passed,detail,values}]
    solver: Mapped[str | None] = mapped_column(String(12), nullable=True)  # CP-SAT / GREEDY / USER
    source: Mapped[str] = mapped_column(String(8), default="ENGINE")  # ENGINE / USER
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    created_sim_date: Mapped[date] = mapped_column(Date)
    approved_sim_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    dispatched_sim_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    eta_sim_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    received_sim_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    received_qty: Mapped[int | None] = mapped_column(Integer, nullable=True)
    mismatch: Mapped[bool] = mapped_column(Boolean, default=False)


class PurchaseSuggestion(Base):
    """A reorder suggestion from the procurement step (order-up-to policy)."""

    __tablename__ = "purchase_suggestions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[str] = mapped_column(String(40), index=True)
    facility_id: Mapped[int] = mapped_column(ForeignKey("facilities.id"))
    medicine_id: Mapped[int] = mapped_column(ForeignKey("medicines.id"))
    qty: Mapped[int] = mapped_column(Integer)
    packs: Mapped[int] = mapped_column(Integer)
    reorder_point: Mapped[float] = mapped_column(Float)
    max_level: Mapped[float] = mapped_column(Float)
    safety_stock: Mapped[float] = mapped_column(Float)
    projected_position: Mapped[float] = mapped_column(Float)
    mean_daily: Mapped[float] = mapped_column(Float)
    lead_time_days: Mapped[float] = mapped_column(Float)
    value_inr: Mapped[float] = mapped_column(Float)
    priority: Mapped[int] = mapped_column(Integer)  # 1 = highest
    risk_level: Mapped[str | None] = mapped_column(String(10), nullable=True)
    transfer_covered_qty: Mapped[int] = mapped_column(Integer, default=0)  # need already met by transfers
    budget_ok: Mapped[bool] = mapped_column(Boolean, default=True)
    status: Mapped[str] = mapped_column(String(12), default="SUGGESTED")  # SUGGESTED / IN_PO


class PurchaseOrder(Base):
    """A purchase order built from suggestions, with its lines and budget check."""

    __tablename__ = "purchase_orders"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    po_number: Mapped[str] = mapped_column(String(32), unique=True)
    status: Mapped[str] = mapped_column(String(12), default="DRAFT")  # DRAFT / APPROVED / SENT / RECEIVED
    supplier_id: Mapped[int | None] = mapped_column(ForeignKey("suppliers.id"), nullable=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    created_sim_date: Mapped[date] = mapped_column(Date)
    budget_inr: Mapped[float | None] = mapped_column(Float, nullable=True)
    total_inr: Mapped[float] = mapped_column(Float, default=0.0)
    lines: Mapped[list[Any]] = mapped_column(
        JSON, default=list
    )  # [{facility_id,medicine_id,qty,packs,value_inr,suggestion_id}]


class Explanation(Base):
    """A plain-language explanation of a risk, proposal, expiry or suggestion, cached by its facts hash."""

    __tablename__ = "explanations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    subject_type: Mapped[str] = mapped_column(String(16))  # risk / proposal / expiry / suggestion / briefing
    subject_id: Mapped[str] = mapped_column(String(40))
    run_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    facts: Mapped[dict[str, Any]] = mapped_column(JSON)
    text_en: Mapped[str] = mapped_column(Text)
    text_ta: Mapped[str | None] = mapped_column(Text, nullable=True)
    text_hi: Mapped[str | None] = mapped_column(Text, nullable=True)
    method: Mapped[str] = mapped_column(String(10))  # TEMPLATE / LLM
    facts_hash: Mapped[str] = mapped_column(String(64), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    __table_args__ = (Index("ix_expl_subject", "subject_type", "subject_id"),)


class Alert(Base):
    """A notification for one facility (or the whole network), with its read state per user."""

    __tablename__ = "alerts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    type: Mapped[str] = mapped_column(
        String(20)
    )  # STOCKOUT_RISK / EXPIRY / SPIKE / OUTBREAK / DATA_GAP / TRANSFER / PO
    severity: Mapped[str] = mapped_column(String(10))  # CRITICAL / HIGH / MEDIUM / LOW / INFO
    facility_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    medicine_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    subject_type: Mapped[str | None] = mapped_column(String(16), nullable=True)
    subject_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    message_key: Mapped[str] = mapped_column(String(60))
    message: Mapped[str] = mapped_column(Text)  # rendered English text
    params: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_sim_date: Mapped[date] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    read_by: Mapped[list[Any]] = mapped_column(JSON, default=list)  # user ids


# ---------------------------------------------------------------- people, audit, state


class User(Base):
    """A user account with its role and, for facility roles, its facility."""

    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(120), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    title: Mapped[str] = mapped_column(String(120), default="")
    role: Mapped[str] = mapped_column(String(16))  # ADMIN / OFFICER / PHARMACIST / WAREHOUSE / AUDITOR
    facility_id: Mapped[int | None] = mapped_column(ForeignKey("facilities.id"), nullable=True)
    password_hash: Mapped[str] = mapped_column(String(200))
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)


class AuditLog(Base):
    """Append-only audit record of a user or system action, with before and after images."""

    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    sim_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    action: Mapped[str] = mapped_column(String(40))
    entity: Mapped[str] = mapped_column(String(40))
    entity_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    before: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    after: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    # GET /audit?entity=&entity_id= filters by subject; the log only grows
    __table_args__ = (Index("ix_audit_entity", "entity", "entity_id"),)


class SimState(Base):
    """Singleton row id=1."""

    __tablename__ = "sim_state"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    current_sim_date: Mapped[date] = mapped_column(Date)
    seed: Mapped[int] = mapped_column(Integer)
    active_scenarios: Mapped[list[Any]] = mapped_column(JSON, default=list)
    scenario0_loaded: Mapped[bool] = mapped_column(Boolean, default=False)
    latest_run_id: Mapped[str | None] = mapped_column(String(40), nullable=True)


class AppSetting(Base):
    """Overrides for engine parameters; key = EngineParams field name."""

    __tablename__ = "app_settings"
    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    value: Mapped[Any] = mapped_column(JSON)


# ---------------------------------------- model evaluation, data quality, optimiser alternatives, audit chain,
# uploads and copilot log. New tables (not new columns) so existing SQLite files keep working: create_all adds
# missing tables.


class ForecastEval(Base):
    """Probabilistic forecast evaluation per series (pinball loss, calibration, model selection)."""

    __tablename__ = "forecast_eval"
    run_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    facility_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    medicine_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    selected_model: Mapped[str] = mapped_column(String(24))
    pinball_p10: Mapped[float | None] = mapped_column(Float, nullable=True)
    pinball_p50: Mapped[float | None] = mapped_column(Float, nullable=True)
    pinball_p90: Mapped[float | None] = mapped_column(Float, nullable=True)
    crps: Mapped[float | None] = mapped_column(Float, nullable=True)
    coverage_p10: Mapped[float | None] = mapped_column(Float, nullable=True)  # share of actuals <= P10 (ideal 0.10)
    coverage_p50: Mapped[float | None] = mapped_column(Float, nullable=True)
    coverage_p90: Mapped[float | None] = mapped_column(Float, nullable=True)
    fva_pct: Mapped[float | None] = mapped_column(Float, nullable=True)  # forecast value added vs seasonal-naive, %
    candidates: Mapped[list[Any]] = mapped_column(JSON, default=list)  # [{model, pinball_mean, mase}]
    details: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class DataQualityIssue(Base):
    """Ledger / consumption anomalies found by the validate step."""

    __tablename__ = "data_quality_issues"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[str] = mapped_column(String(40), index=True)
    facility_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    medicine_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    kind: Mapped[str] = mapped_column(String(32))
    severity: Mapped[str] = mapped_column(String(10))  # HIGH / MEDIUM / LOW
    date: Mapped[date | None] = mapped_column(Date, nullable=True)
    details: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class ProposalAlternative(Base):
    """Other donors the optimiser considered for a proposal, and why they were not chosen."""

    __tablename__ = "proposal_alternatives"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    proposal_id: Mapped[int] = mapped_column(Integer, index=True)
    run_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    facility_id: Mapped[int] = mapped_column(Integer)
    batch_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    available_units: Mapped[int] = mapped_column(Integer, default=0)
    distance_km: Mapped[float | None] = mapped_column(Float, nullable=True)
    reason_key: Mapped[str] = mapped_column(
        String(40)
    )  # e.g. SAFETY_STOCK / DISTANCE / COLD_CHAIN / SHELF_LIFE / HIGHER_COST / ROUTE_CLOSED / OWN_RISK
    reason: Mapped[str] = mapped_column(Text)
    details: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class AuditChain(Base):
    """Tamper-evident hash chain over audit_log rows (one row per audit entry)."""

    __tablename__ = "audit_chain"
    audit_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64))


class UploadBatch(Base):
    """A CSV/Excel upload: dry-run validation report and (optionally) its application."""

    __tablename__ = "upload_batches"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(24))  # stock_count / consumption / batches
    filename: Mapped[str] = mapped_column(String(200))
    uploaded_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    status: Mapped[str] = mapped_column(String(12))  # VALIDATED / REJECTED / APPLIED
    rows_total: Mapped[int] = mapped_column(Integer, default=0)
    rows_ok: Mapped[int] = mapped_column(Integer, default=0)
    rows_error: Mapped[int] = mapped_column(Integer, default=0)
    report: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class CopilotLog(Base):
    """Questions asked to the copilot and the tools it used (read-only), for audit and evaluation."""

    __tablename__ = "copilot_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    question: Mapped[str] = mapped_column(Text)
    lang: Mapped[str] = mapped_column(String(4), default="en")
    intent: Mapped[str] = mapped_column(String(40))
    method: Mapped[str] = mapped_column(String(10))  # RULES / LLM
    tools: Mapped[list[Any]] = mapped_column(JSON, default=list)
    answer: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
