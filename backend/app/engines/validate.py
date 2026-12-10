"""Pipeline step "validate": data freshness per facility + data-quality detectors.

Outputs:
  ctx.cache["stale_facilities"]  set of facility ids whose data is older than params.stale_after_days
  data_quality_issues rows       one row per anomaly (run_id, facility, medicine, kind, severity, details)

Detectors (all vectorised; HIGH = the numbers cannot be right, MEDIUM = probably wrong, LOW = check):
  NEGATIVE_BALANCE        running stock of a facility x medicine (ledger in date order) goes below 0   HIGH
  ISSUE_EXCEEDS_STOCK     an ISSUE larger than the batch's balance just before it                     HIGH
  BALANCE_MISMATCH        sum of a batch's ledger rows != batches.qty_on_hand (ledger invariant)       HIGH
  EXPIRY_BEFORE_RECEIPT   batch expiry_date <= received_on                                            HIGH
  LARGE_ADJUSTMENT        robust z of log(1 + |qty| / mean daily demand) over all ADJUSTMENT rows
                          (median / MAD, z = 0.6745 (x - med) / MAD) > 3.5 (MEDIUM), > 7 (HIGH)
  CONSUMPTION_OUTLIER     last 90 days: z = (x - median) / max(1.4826 MAD, sqrt(max(median, 1))) of the
                          series' own 90 days; z > 8 LOW, > 15 MEDIUM; negative quantities HIGH
  STALE_FACILITY          no data for > stale_after_days (MEDIUM), > 2x that or never (HIGH)
  FUTURE_DATED            rows dated after the simulated today (count per table)                      MEDIUM
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import TYPE_CHECKING, Any

import numpy as np
from sqlalchemy import func, insert, or_, select
from sqlalchemy.orm import Session

from app.db.models import Batch, ConsumptionDaily, DataQualityIssue, Facility, StockLedger
from app.engines.params import EngineParams

if TYPE_CHECKING:
    from app.engines.pipeline import PipelineContext

ADJ_Z_MEDIUM = 3.5  # Iglewicz-Hoaglin modified z cut-off
ADJ_Z_HIGH = 7.0
OUTLIER_DAYS = 90
OUTLIER_Z_LOW = 8.0
OUTLIER_Z_MEDIUM = 15.0
MAX_ROWS_PER_KIND = 200  # keep the issue table readable; counts in the summary are exact
SEVERITY_WEIGHT = {"HIGH": 15.0, "MEDIUM": 5.0, "LOW": 1.0}
KIND_CAP = 30.0


def freshness(session: Session, sim_date: date, params: EngineParams) -> tuple[dict[int, int | None], set[int]]:
    """(days since last data per facility, stale facility ids).

    The last data day is Facility.last_data_update, or the latest consumption row when it is unset.
    A facility with no data at all counts as stale.
    """
    last_rows = dict(
        session.execute(
            select(ConsumptionDaily.facility_id, func.max(ConsumptionDaily.date))
            .where(ConsumptionDaily.date <= sim_date)
            .group_by(ConsumptionDaily.facility_id)
        ).all()
    )
    days: dict[int, int | None] = {}
    stale: set[int] = set()
    for f in session.scalars(select(Facility)):
        last = f.last_data_update or last_rows.get(f.id)
        if last is None:
            days[f.id] = None
            stale.add(f.id)
            continue
        d = (sim_date - last).days
        days[f.id] = d
        if d > params.stale_after_days:
            stale.add(f.id)
    return days, stale


def quality_flags(session: Session, sim_date: date) -> dict[str, int]:
    """Counters of data that cannot be right as of sim_date (negative or expired stock, future-dated rows)."""

    def count(stmt: Any) -> int:
        return int(session.scalar(stmt) or 0)

    cd = ConsumptionDaily
    return {
        "negative_stock_batches": count(select(func.count()).select_from(Batch).where(Batch.qty_on_hand < 0)),
        "expired_batches_with_stock": count(
            select(func.count()).select_from(Batch).where(Batch.qty_on_hand > 0, Batch.expiry_date <= sim_date)
        ),
        "future_dated_batches": count(select(func.count()).select_from(Batch).where(Batch.received_on > sim_date)),
        "future_dated_consumption_rows": count(select(func.count()).select_from(cd).where(cd.date > sim_date)),
        "negative_consumption_rows": count(
            select(func.count()).select_from(cd).where(or_(cd.qty_issued < 0, cd.unmet_qty < 0))
        ),
        "future_dated_ledger_rows": count(
            select(func.count()).select_from(StockLedger).where(StockLedger.sim_date > sim_date)
        ),
    }


def _issue(
    kind: str, severity: str, facility_id: Any = None, medicine_id: Any = None, day: Any = None, **details: Any
) -> dict[str, Any]:
    return {
        "kind": kind,
        "severity": severity,
        "facility_id": None if facility_id is None else int(facility_id),
        "medicine_id": None if medicine_id is None else int(medicine_id),
        "date": day,
        "details": details,
    }


def robust_z(x: np.ndarray) -> tuple[np.ndarray, float, float]:
    """Modified z-score 0.6745 (x - median) / MAD (Iglewicz & Hoaglin); MAD floored at 1e-9."""
    med = float(np.median(x)) if x.size else 0.0
    mad = float(np.median(np.abs(x - med))) if x.size else 0.0
    return 0.6745 * (x - med) / max(mad, 1e-9), med, mad


def _group_starts(keys: np.ndarray) -> np.ndarray:
    """Start index of each run of equal keys in a sorted key array."""
    return np.flatnonzero(np.concatenate([[True], keys[1:] != keys[:-1]])) if keys.size else np.zeros(0, int)


def _grouped_cumsum(values: np.ndarray, starts: np.ndarray) -> np.ndarray:
    cs = np.cumsum(values)
    offset = np.zeros_like(cs)
    if starts.size:
        base = np.concatenate([[0], cs[starts[1:] - 1]])
        lengths = np.diff(np.concatenate([starts, [values.size]]))
        offset = np.repeat(base, lengths)
    return cs - offset


def ledger_issues(session: Session, sim_date: date) -> list[dict[str, Any]]:
    """Stock-ledger anomalies up to sim_date: negative balances, issues above stock, large adjustments, mismatches."""
    rows = session.execute(
        select(
            StockLedger.id,
            StockLedger.sim_date,
            StockLedger.facility_id,
            StockLedger.medicine_id,
            StockLedger.batch_id,
            StockLedger.txn_type,
            StockLedger.qty,
        ).where(StockLedger.sim_date <= sim_date)
    ).all()
    out: list[dict[str, Any]] = []
    if not rows:
        return out
    ids = np.array([r[0] for r in rows], dtype=np.int64)
    dates = [r[1] for r in rows]
    dord = np.array([d.toordinal() for d in dates], dtype=np.int64)
    fac = np.array([r[2] for r in rows], dtype=np.int64)
    med = np.array([r[3] for r in rows], dtype=np.int64)
    bat = np.array([-1 if r[4] is None else r[4] for r in rows], dtype=np.int64)
    issue = np.array([r[5] == "ISSUE" for r in rows])
    adjm = np.array([r[5] == "ADJUSTMENT" for r in rows])
    qty = np.array([r[6] for r in rows], dtype=np.int64)
    # running balance per facility x medicine, in date order
    fm = fac * 1_000_000 + med
    o = np.lexsort((ids, dord, fm))
    starts = _group_starts(fm[o])
    bal = _grouped_cumsum(qty[o], starts)
    neg = np.flatnonzero(bal < 0)
    if neg.size:
        grp = np.searchsorted(starts, neg, side="right") - 1
        for g in np.unique(grp):
            idx = o[neg[grp == g]]
            out.append(
                _issue(
                    "NEGATIVE_BALANCE",
                    "HIGH",
                    fac[idx[0]],
                    med[idx[0]],
                    dates[idx[0]],
                    min_balance=int(bal[neg[grp == g]].min()),
                    days_negative=int(np.unique(dord[idx]).size),
                )
            )
    # per batch: issues larger than the balance just before them, and the ledger invariant
    sel = np.flatnonzero(bat >= 0)
    if sel.size:
        ob = sel[np.lexsort((ids[sel], dord[sel], bat[sel]))]
        bstarts = _group_starts(bat[ob])
        bbal = _grouped_cumsum(qty[ob], bstarts)
        before = bbal - qty[ob]
        over = np.flatnonzero(issue[ob] & (-qty[ob] > before))
        if over.size:
            grp = np.searchsorted(bstarts, over, side="right") - 1
            for g in np.unique(grp):
                k = over[grp == g]
                r = ob[k[0]]
                out.append(
                    _issue(
                        "ISSUE_EXCEEDS_STOCK",
                        "HIGH",
                        fac[r],
                        med[r],
                        dates[r],
                        batch_id=int(bat[r]),
                        issued=int(-qty[r]),
                        balance_before=int(before[k[0]]),
                        occurrences=int(k.size),
                    )
                )
        ends = np.concatenate([bstarts[1:], [ob.size]]) - 1
        onhand = dict(session.execute(select(Batch.id, Batch.qty_on_hand)).all())
        for e in ends:
            b = int(bat[ob[e]])
            oh = onhand.get(b)
            if oh is not None and int(bbal[e]) != int(oh):
                r = ob[e]
                out.append(
                    _issue(
                        "BALANCE_MISMATCH",
                        "HIGH",
                        fac[r],
                        med[r],
                        dates[r],
                        batch_id=b,
                        ledger_sum=int(bbal[e]),
                        qty_on_hand=int(oh),
                    )
                )
    # unusually large adjustments, relative to the series' mean daily demand
    adj = np.flatnonzero(adjm)
    if adj.size >= 5:
        lo = sim_date - timedelta(days=OUTLIER_DAYS)
        mean_d = {
            (int(f), int(m)): float(v or 0.0)
            for f, m, v in session.execute(
                select(ConsumptionDaily.facility_id, ConsumptionDaily.medicine_id, func.avg(ConsumptionDaily.demand))
                .where(ConsumptionDaily.date > lo, ConsumptionDaily.date <= sim_date)
                .group_by(ConsumptionDaily.facility_id, ConsumptionDaily.medicine_id)
            ).all()
        }
        rel = np.array([abs(int(qty[a])) / max(mean_d.get((int(fac[a]), int(med[a])), 0.0), 1.0) for a in adj])
        z, _med, _mad = robust_z(np.log1p(rel))
        for a, zi, ri in zip(adj, z, rel, strict=True):
            if zi > ADJ_Z_MEDIUM:
                out.append(
                    _issue(
                        "LARGE_ADJUSTMENT",
                        "HIGH" if zi > ADJ_Z_HIGH else "MEDIUM",
                        fac[a],
                        med[a],
                        dates[a],
                        qty=int(qty[a]),
                        days_of_demand=round(float(ri), 1),
                        robust_z=round(float(zi), 2),
                        ledger_id=int(ids[a]),
                    )
                )
    return out


def consumption_issues(session: Session, sim_date: date) -> list[dict[str, Any]]:
    """CONSUMPTION_OUTLIER issues: unusual daily issues in the last OUTLIER_DAYS days."""
    cd = ConsumptionDaily
    lo = sim_date - timedelta(days=OUTLIER_DAYS)
    rows = session.execute(
        select(cd.facility_id, cd.medicine_id, cd.date, cd.qty_issued, cd.unmet_qty).where(
            cd.date > lo, cd.date <= sim_date
        )
    ).all()
    out: list[dict[str, Any]] = []
    if not rows:
        return out
    by: dict[tuple[int, int], list[tuple[date, int, int]]] = {}
    for f, m, d, q, u in rows:
        by.setdefault((int(f), int(m)), []).append((d, int(q), int(u)))
    for (f, m), items in by.items():
        qs = np.array([x[1] for x in items], dtype=float)
        for d, qi, ui in items:
            if qi < 0 or ui < 0:
                out.append(
                    _issue(
                        "CONSUMPTION_OUTLIER", "HIGH", f, m, d, qty_issued=qi, unmet_qty=ui, reason="negative quantity"
                    )
                )
        medn = float(np.median(qs))
        scale = max(1.4826 * float(np.median(np.abs(qs - medn))), float(np.sqrt(max(medn, 1.0))))
        zs = (qs - medn) / scale
        for k in np.flatnonzero(zs > OUTLIER_Z_LOW):
            out.append(
                _issue(
                    "CONSUMPTION_OUTLIER",
                    "MEDIUM" if zs[k] > OUTLIER_Z_MEDIUM else "LOW",
                    f,
                    m,
                    items[k][0],
                    qty_issued=int(qs[k]),
                    series_median=medn,
                    robust_z=round(float(zs[k]), 2),
                )
            )
    return out


def batch_issues(session: Session) -> list[dict[str, Any]]:
    """EXPIRY_BEFORE_RECEIPT issues: batches that expire on or before the day they were received."""
    return [
        _issue(
            "EXPIRY_BEFORE_RECEIPT",
            "HIGH",
            b.facility_id,
            b.medicine_id,
            b.received_on,
            batch_id=b.id,
            lot_no=b.lot_no,
            expiry_date=b.expiry_date.isoformat(),
            received_on=b.received_on.isoformat(),
        )
        for b in session.scalars(select(Batch).where(Batch.expiry_date <= Batch.received_on))
    ]


def freshness_issues(days: dict[int, int | None], stale: set[int], stale_after: int) -> list[dict[str, Any]]:
    """STALE_FACILITY issues: HIGH when never updated or stale for more than twice the limit, else MEDIUM."""
    out = []
    for fid in sorted(stale):
        d = days.get(fid)
        sev = "HIGH" if d is None or d > 2 * stale_after else "MEDIUM"
        out.append(_issue("STALE_FACILITY", sev, fid, None, None, days_since_update=d, stale_after_days=stale_after))
    return out


def trust_scores(issues: list[dict[str, Any]], facility_ids: list[int]) -> dict[int, float]:
    """Per-facility data trust score: 100 - sum over kinds of min(KIND_CAP, sum of severity weights)."""
    pen: dict[int, dict[str, float]] = {f: {} for f in facility_ids}
    for i in issues:
        f = i.get("facility_id")
        if f is None or f not in pen:
            continue
        pen[f][i["kind"]] = pen[f].get(i["kind"], 0.0) + SEVERITY_WEIGHT.get(i["severity"], 1.0)
    return {f: round(max(0.0, 100.0 - sum(min(KIND_CAP, v) for v in kinds.values())), 1) for f, kinds in pen.items()}


def run_step(ctx: PipelineContext) -> dict[str, Any]:
    """Pipeline step "validate": data freshness and data-quality issues, checked before any model runs.

    Reads facilities, the stock ledger, consumption rows and batches up to the sim date. Puts the stale
    facility ids in ctx.cache["stale_facilities"] for the forecast step and writes at most
    MAX_ROWS_PER_KIND data_quality_issues rows per kind for this run. It changes no stock. Returns the
    counts, the issues by kind and severity, and the lowest facility trust score.
    """
    days, stale = freshness(ctx.session, ctx.sim_date, ctx.params)
    flags = quality_flags(ctx.session, ctx.sim_date)
    ctx.cache["stale_facilities"] = stale
    issues = (
        ledger_issues(ctx.session, ctx.sim_date)
        + consumption_issues(ctx.session, ctx.sim_date)
        + batch_issues(ctx.session)
        + freshness_issues(days, stale, int(ctx.params.stale_after_days))
    )
    for key in ("future_dated_batches", "future_dated_consumption_rows", "future_dated_ledger_rows"):
        if flags.get(key):
            issues.append(_issue("FUTURE_DATED", "MEDIUM", None, None, None, source=key, rows=int(flags[key])))
    by_kind: dict[str, int] = {}
    by_sev: dict[str, int] = {}
    for i in issues:
        by_kind[i["kind"]] = by_kind.get(i["kind"], 0) + 1
        by_sev[i["severity"]] = by_sev.get(i["severity"], 0) + 1
    order = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}
    kept: list[dict[str, Any]] = []
    per_kind: dict[str, int] = {}
    for i in sorted(issues, key=lambda x: (order.get(x["severity"], 3), x["kind"])):
        if per_kind.get(i["kind"], 0) < MAX_ROWS_PER_KIND:
            per_kind[i["kind"]] = per_kind.get(i["kind"], 0) + 1
            kept.append(i)
    if kept:
        ctx.session.execute(insert(DataQualityIssue), [{"run_id": ctx.run_id, **i} for i in kept])
    scores = trust_scores(issues, sorted(days))
    return {
        "facilities": len(days),
        "stale_facilities": len(stale),
        "stale_facility_ids": sorted(stale),
        "stale_after_days": ctx.params.stale_after_days,
        **flags,
        "issues": sum(v for k, v in flags.items() if k != "expired_batches_with_stock"),
        "dq_issues": len(issues),
        "dq_by_kind": by_kind,
        "dq_by_severity": by_sev,
        "dq_rows_stored": len(kept),
        "min_trust_score": min(scores.values()) if scores else None,
    }
