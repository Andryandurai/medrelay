"""Pipeline step "notify": alerts from the latest engine outputs.

Alert kinds: STOCKOUT_RISK (CRITICAL/HIGH risks), EXPIRY (value at risk within 30 days),
SPIKE / OUTBREAK (signals), DATA_GAP (stale facility data).
De-duplication by a stable key (type, facility, medicine, extra): an alert identical to the open
one for the same subject is refreshed in place (no new alert); a changed one replaces the older
UNREAD alert; read alerts stay as history. Unread auto-alerts whose condition has cleared are removed;
read ones are marked params.cleared so a later recurrence raises a new unread alert.
English message + message_key + params (formatted numbers) so the UI can localise later.
"""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from app.db.models import Alert, ExpiryRisk, Facility, Medicine, Signal, StockoutRisk
from app.engines.common import facility_label, medicine_label
from app.engines.explain.facts import (
    EXPIRY_WINDOW_DAYS,
    LEVEL_ORDER_WITH_INFO,
    SIGNAL_RECENT_DAYS,
    _signal_facility_ids,
)
from app.engines.explain.render import fmt_dec, fmt_inr, fmt_int, fmt_pct, group_word, plural_en

if TYPE_CHECKING:
    from app.engines.pipeline import PipelineContext

AUTO_TYPES = ("STOCKOUT_RISK", "EXPIRY", "SPIKE", "OUTBREAK", "DATA_GAP")
MAX_RISK_ALERTS = 60
MAX_EXPIRY_ALERTS = 30
EXPIRY_HIGH_DAYS = 7


def _key(a: Alert | dict[str, Any]) -> tuple[Any, ...]:
    if isinstance(a, dict):
        return (a["type"], a.get("facility_id"), a.get("medicine_id"), (a.get("params") or {}).get("key_extra"))
    return (a.type, a.facility_id, a.medicine_id, (a.params or {}).get("key_extra"))


def _candidates(ctx: PipelineContext) -> list[dict[str, Any]]:
    s = ctx.session
    facs = {f.id: f for f in s.scalars(select(Facility))}
    meds = {m.id: m for m in s.scalars(select(Medicine))}
    out: list[dict[str, Any]] = []

    def names(fid: int | None, mid: int | None) -> tuple[str, str, str]:
        f, m = facs.get(fid) if fid else None, meds.get(mid) if mid else None
        return (facility_label(f) if f else "", medicine_label(m) if m else "", (m.unit if m else "unit"))

    risks = sorted(
        s.scalars(
            select(StockoutRisk).where(StockoutRisk.run_id == ctx.run_id, StockoutRisk.level.in_(("CRITICAL", "HIGH")))
        ),
        key=lambda r: (LEVEL_ORDER_WITH_INFO.get(r.level, 9), -float(r.sort_score or 0), r.id),
    )
    for r in risks[:MAX_RISK_ALERTS]:
        fac, med, unit = names(r.facility_id, r.medicine_id)
        p: dict[str, Any] = {
            "facility": fac,
            "medicine": med,
            "level": r.level,
            "on_hand": fmt_int(r.on_hand),
            "unit": plural_en(unit),
            "p_stockout_7d": fmt_pct(r.p_stockout_7d),
            "days_p50": fmt_dec(r.days_p50) if r.days_p50 is not None else None,
        }
        when = f", likely to run out in {p['days_p50']} days" if p["days_p50"] else ""
        msg = (
            f"{r.level.capitalize()} stock-out risk: {med} at {fac} ({p['on_hand']} {p['unit']} on hand, "
            f"{p['p_stockout_7d']} chance of running out within 7 days{when})."
        )
        out.append(
            {
                "type": "STOCKOUT_RISK",
                "severity": r.level,
                "facility_id": r.facility_id,
                "medicine_id": r.medicine_id,
                "subject_type": "risk",
                "subject_id": str(r.id),
                "message_key": "alert.stockout_risk",
                "message": msg,
                "params": p,
            }
        )

    exp = list(
        s.scalars(
            select(ExpiryRisk)
            .where(
                ExpiryRisk.run_id == ctx.run_id,
                ExpiryRisk.days_to_expiry <= EXPIRY_WINDOW_DAYS,
                ExpiryRisk.units_at_risk > 0,
                ExpiryRisk.value_at_risk_inr > 0,
            )
            .order_by(ExpiryRisk.value_at_risk_inr.desc(), ExpiryRisk.id)
            .limit(MAX_EXPIRY_ALERTS)
        )
    )
    for e in exp:
        fac, med, unit = names(e.facility_id, e.medicine_id)
        sev = "HIGH" if e.days_to_expiry <= EXPIRY_HIGH_DAYS else "MEDIUM"
        p = {
            "facility": fac,
            "medicine": med,
            "units_at_risk": fmt_int(e.units_at_risk),
            "unit": plural_en(unit),
            "value_at_risk": fmt_inr(e.value_at_risk_inr),
            "days_to_expiry": fmt_int(e.days_to_expiry),
            "key_extra": f"batch:{e.batch_id}",
        }
        msg = (
            f"Expiry risk: {p['units_at_risk']} {p['unit']} of {med} at {fac} worth {p['value_at_risk']} "
            f"may expire unused in {p['days_to_expiry']} days."
        )
        out.append(
            {
                "type": "EXPIRY",
                "severity": sev,
                "facility_id": e.facility_id,
                "medicine_id": e.medicine_id,
                "subject_type": "expiry",
                "subject_id": str(e.id),
                "message_key": "alert.expiry",
                "message": msg,
                "params": p,
            }
        )

    lo = ctx.sim_date - timedelta(days=SIGNAL_RECENT_DAYS)
    seen_groups: set[str] = set()
    for sig in s.scalars(
        select(Signal).where(Signal.run_id == ctx.run_id, Signal.date >= lo).order_by(Signal.score.desc(), Signal.id)
    ):
        if sig.kind == "OUTBREAK":
            g = sig.therapeutic_group or "general"
            if g in seen_groups:
                continue
            seen_groups.add(g)
            fids = sorted(_signal_facility_ids(sig))
            p = {"group": g, "n_facilities": fmt_int(len(fids) or 1), "facility_ids": fids, "key_extra": f"group:{g}"}
            msg = (
                f"Outbreak signal: demand for {group_word(g, 'en')} medicines is rising together at "
                f"{p['n_facilities']} facilities. Check stock across the network."
            )
            out.append(
                {
                    "type": "OUTBREAK",
                    "severity": "HIGH",
                    "facility_id": None,
                    "medicine_id": None,
                    "subject_type": None,
                    "subject_id": None,
                    "message_key": "alert.outbreak",
                    "message": msg,
                    "params": p,
                }
            )
        elif sig.kind == "SPIKE" and sig.facility_id is not None:
            fac, med, _ = names(sig.facility_id, sig.medicine_id)
            p = {"facility": fac, "medicine": med, "date": sig.date.isoformat()}
            msg = f"Demand spike: {med or 'a medicine'} at {fac} is above the forecast range."
            out.append(
                {
                    "type": "SPIKE",
                    "severity": "MEDIUM",
                    "facility_id": sig.facility_id,
                    "medicine_id": sig.medicine_id,
                    "subject_type": None,
                    "subject_id": None,
                    "message_key": "alert.spike",
                    "message": msg,
                    "params": p,
                }
            )

    stale_after = int(ctx.params.stale_after_days)
    for f in facs.values():
        if f.last_data_update is None:
            continue
        age = (ctx.sim_date - f.last_data_update).days
        if age > stale_after:
            p = {"facility": facility_label(f), "days": fmt_int(age), "last_update": f.last_data_update.isoformat()}
            msg = f"Data gap: {p['facility']} has not reported stock for {p['days']} days; forecasts there are less reliable."
            out.append(
                {
                    "type": "DATA_GAP",
                    "severity": "MEDIUM",
                    "facility_id": f.id,
                    "medicine_id": None,
                    "subject_type": None,
                    "subject_id": None,
                    "message_key": "alert.data_gap",
                    "message": msg,
                    "params": p,
                }
            )
    return out


def run_step(ctx: PipelineContext) -> dict[str, Any]:
    """Pipeline step "notify": raise, refresh or clear alerts from this run's outputs.

    Candidates come from CRITICAL / HIGH stockout risks, expiry value at risk, spike and outbreak signals
    and stale facility data. An unchanged open alert is refreshed in place, a changed one replaces the older
    UNREAD alert, unread alerts whose condition has cleared are removed and read ones are marked cleared.
    Writes only the alerts table. Returns the counts per action.
    """
    s = ctx.session
    cands = _candidates(ctx)
    existing = list(s.scalars(select(Alert).where(Alert.type.in_(AUTO_TYPES)).order_by(Alert.id)))
    by_key: dict[tuple[Any, ...], list[Alert]] = {}
    for a in existing:
        by_key.setdefault(_key(a), []).append(a)
    created = refreshed = replaced = cleared = 0
    cand_keys = set()
    for c in cands:
        k = _key(c)
        if k in cand_keys:
            continue
        cand_keys.add(k)
        olds = by_key.get(k, [])
        latest = olds[-1] if olds else None
        if latest is not None and latest.severity == c["severity"] and not (latest.params or {}).get("cleared"):
            # identical alert for the same subject: refresh links/numbers in place, no new alert
            latest.run_id = ctx.run_id
            latest.subject_type, latest.subject_id = c["subject_type"], c["subject_id"]
            latest.message, latest.params = c["message"], dict(c["params"])
            refreshed += 1
            continue
        for old in olds:
            if not old.read_by:
                s.delete(old)
                replaced += 1
        s.add(
            Alert(
                run_id=ctx.run_id,
                type=c["type"],
                severity=c["severity"],
                facility_id=c["facility_id"],
                medicine_id=c["medicine_id"],
                subject_type=c["subject_type"],
                subject_id=c["subject_id"],
                message_key=c["message_key"],
                message=c["message"],
                params=dict(c["params"]),
                created_sim_date=ctx.sim_date,
                read_by=[],
            )
        )
        created += 1
    for k, olds in by_key.items():
        if k in cand_keys:
            continue
        for old in olds:
            if not old.read_by:
                s.delete(old)
                cleared += 1
            elif not (old.params or {}).get("cleared"):
                # read alerts stay as history, but a recurrence later must raise a NEW unread alert
                old.params = {**(old.params or {}), "cleared": True}
    s.flush()
    return {
        "candidates": len(cand_keys),
        "created": created,
        "refreshed": refreshed,
        "replaced": replaced,
        "cleared": cleared,
    }
