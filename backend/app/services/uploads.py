"""CSV uploads: templates, dry-run validation report, apply. Standard library csv only.

Flow: GET template -> POST file (parsed + validated, NOTHING applied, report stored in upload_batches)
      -> POST apply (re-validated against the current DB; applied only with zero errors).

stock_count  facility_code, medicine_code, lot_no, expiry_date, counted_qty, count_date
    A count dated c is compared with the book quantity of that lot at the close of day c
    (system_c = sum of its ledger rows with sim_date <= c, plus count adjustments posted later for counts
    dated <= c, so the same count applied twice posts nothing the second time). The variance
    v = counted - system_c is posted TODAY as ADJUSTMENT ledger rows (movements after the count stay valid),
    so per batch sum(ledger.qty) == qty_on_hand keeps holding. Unknown lot -> new batch (warning). A count
    older than a count already applied for the same lot is refused (SUPERSEDED).
consumption  facility_code, medicine_code, date, qty_issued, unmet_qty
    Upserts consumption_daily (demand = issued + unmet), the forecasting input. It does not move stock:
    stock is reconciled by counts. Only closed days (date < current sim date) are accepted.
Both update facilities.last_data_update (data through day d => d + 1, never past today, never backwards).
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
import statistics
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, TypeVar, cast

from sqlalchemy import CursorResult, func, select, update
from sqlalchemy.orm import Session

from app.core.errors import DomainError
from app.db.models import (
    Batch,
    ConsumptionDaily,
    Facility,
    ForecastMetric,
    Medicine,
    SimState,
    StockLedger,
    UploadBatch,
    User,
    utcnow,
)
from app.engines.common import get_sim_date, get_sim_state
from app.engines.forecast import FIT_DAYS
from app.services.audit import write_audit

COLUMNS: dict[str, list[str]] = {
    "stock_count": ["facility_code", "medicine_code", "lot_no", "expiry_date", "counted_qty", "count_date"],
    "consumption": ["facility_code", "medicine_code", "date", "qty_issued", "unmet_qty"],
}
OPTIONAL: dict[str, set[str]] = {"stock_count": set(), "consumption": {"unmet_qty"}}
KINDS = tuple(COLUMNS)

MAX_BYTES = 2 * 1024 * 1024  # 2 MB
MAX_ROWS = 5000
MAX_QTY = 10_000_000
STALE_COUNT_DAYS = 30  # older counts: warning (many movements since)
FIT_WINDOW_DAYS = FIT_DAYS  # forecast fitting window: older consumption rows are stored but not used
VARIANCE_REL = 0.25  # LARGE_VARIANCE: |v| > max(25 % of book qty, 7 days of demand, 1 pack)
VARIANCE_DAYS = 7.0
OUTLIER_Z = 3.5  # robust (modified) z cut-off, Iglewicz & Hoaglin; chosen by the sweep in evaluate_validator
OUTLIER_WINDOW_DAYS = 90
LOT_MAX_LEN = 32  # batches.lot_no is String(32)
FORMULA_PREFIXES = ("=", "+", "-", "@")  # spreadsheet formula triggers (CSV injection)
COUNT_NOTE_RE = re.compile(r"^Stock count (\d{4}-\d{2}-\d{2})")  # count date of an UPLOAD adjustment

ERROR_CODES = {
    "MISSING_FIELD": "required value is empty",
    "UNKNOWN_FACILITY": "facility code not found",
    "UNKNOWN_MEDICINE": "medicine code not found",
    "OUT_OF_SCOPE": "facility is outside your scope",
    "NOT_INTEGER": "quantity must be a whole number",
    "NEGATIVE_QTY": "quantity cannot be negative",
    "QTY_TOO_LARGE": f"quantity above {MAX_QTY:,}",
    "BAD_DATE": "date must be YYYY-MM-DD (or DD/MM/YYYY)",
    "FUTURE_DATE": "date is after the current simulated date",
    "OPEN_DAY": "today's consumption is recorded when the day closes",
    "EXPIRED_AT_COUNT": "expiry date is on or before the count date",
    "EXPIRED_SINCE_COUNT": "batch has expired since the count",
    "NEGATIVE_RESULT": "stock issued since the count exceeds the counted quantity",
    "DUPLICATE_KEY": "same key appears earlier in the file with different values",
    "BAD_LOT": f"lot number must be at most {LOT_MAX_LEN} characters and must not start with = + - @",
    "SUPERSEDED": "a later count of this lot has already been applied",
}
WARNING_CODES = {
    "LOT_NOT_FOUND": "lot not in the system: a new batch will be created",
    "AMBIGUOUS_LOT": "several batches share this lot number",
    "EXPIRY_MISMATCH": "expiry differs from the system record (system expiry kept)",
    "LARGE_VARIANCE": "count far from the system quantity",
    "STALE_COUNT": f"count is older than {STALE_COUNT_DAYS} days",
    "DUPLICATE_ROW": "exact duplicate of an earlier row (ignored)",
    "REPLACES_EXISTING": "replaces an existing consumption record",
    "OUTLIER_HIGH": "quantity far above this series' recent history",
    "NOT_STOCKED": "no stock or history for this medicine at this facility",
    "OLD_DATE": f"older than the {FIT_WINDOW_DAYS}-day forecast window (stored, not used by forecasts)",
    "DATE_FORMAT": "day-first date interpreted as DD/MM/YYYY",
    "EXTRA_COLUMNS": "unknown columns ignored",
}


class UploadError(DomainError):
    """Request-level problem (unknown kind, file too large ...): status code + message."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.status_code = status
        self.message = message


_Row = TypeVar("_Row")


def _must(obj: _Row | None, what: str) -> _Row:
    """A row this request validated or wrote earlier; missing only if the DB changed underneath (500)."""
    if obj is None:
        raise UploadError(500, f"{what} disappeared while the upload was being applied")
    return obj


# ------------------------------------------------------------------ parsing helpers

_INT_RE = re.compile(r"[+-]?\d+")
_DMY_RE = re.compile(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})")


def norm_header(h: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", h.strip().lower()).strip("_")


def parse_int(raw: str) -> tuple[int | None, str | None]:
    s = (raw or "").strip()
    if re.fullmatch(r"\d{1,3}(,\d{3})+", s):  # thousands separators ("1,200")
        s = s.replace(",", "")
    if s == "":
        return None, "MISSING_FIELD"
    if not _INT_RE.fullmatch(s):
        return None, "NOT_INTEGER"
    v = int(s)
    if v < 0:
        return v, "NEGATIVE_QTY"
    if v > MAX_QTY:
        return v, "QTY_TOO_LARGE"
    return v, None


def parse_date(raw: str) -> tuple[date | None, str | None, bool]:
    """(date, error_code, day_first_used)."""
    s = (raw or "").strip()
    if s == "":
        return None, "MISSING_FIELD", False
    try:
        return date.fromisoformat(s[:10]) if len(s) >= 10 and s[4] == "-" else date.fromisoformat(s), None, False
    except ValueError:
        pass
    m = _DMY_RE.fullmatch(s)
    if m:
        try:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1))), None, True
        except ValueError:
            return None, "BAD_DATE", False
    return None, "BAD_DATE", False


def decode(content: bytes) -> str:
    if content[:2] in (b"\xff\xfe", b"\xfe\xff"):  # Excel "Unicode Text" export: UTF-16 with a BOM
        try:
            return content.decode("utf-16")
        except UnicodeDecodeError:
            pass
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError:
        return content.decode("cp1252", errors="replace")


def sniff_delimiter(first_line: str) -> str:
    counts = {d: first_line.count(d) for d in (",", ";", "\t")}
    best = max(counts, key=lambda d: counts[d])
    return best if counts[best] > 0 else ","


def parse_csv(
    kind: str, content: bytes
) -> tuple[list[tuple[int, dict[str, str]]], dict[str, Any], list[dict[str, str]]]:
    """-> (rows [(line_no, {column: raw})], file_info, file_errors)."""
    text = decode(content).replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")  # CR-only (old Mac) files
    first = text.splitlines()[0] if text.strip() else ""
    delim = sniff_delimiter(first)
    reader = csv.reader(io.StringIO(text), delimiter=delim)
    info: dict[str, Any] = {"bytes": len(content), "sha256": hashlib.sha256(content).hexdigest(), "delimiter": delim}
    errors: list[dict[str, str]] = []
    try:
        header = next(reader)
    except StopIteration:
        return [], info, [{"code": "EMPTY", "message": "the file is empty"}]
    except csv.Error as exc:
        return [], info, [{"code": "UNREADABLE", "message": f"not a readable CSV file: {exc}"}]
    cols = [norm_header(h) for h in header]
    info["columns"] = cols
    required = [c for c in COLUMNS[kind] if c not in OPTIONAL[kind]]
    missing = [c for c in required if c not in cols]
    info["extra_columns"] = [c for c in cols if c and c not in COLUMNS[kind]]
    if missing:
        errors.append(
            {
                "code": "MISSING_COLUMNS",
                "message": f"missing columns: {', '.join(missing)} (expected {', '.join(COLUMNS[kind])})",
            }
        )
        return [], info, errors
    idx = {c: cols.index(c) for c in COLUMNS[kind] if c in cols}
    rows: list[tuple[int, dict[str, str]]] = []
    try:
        for rec in reader:
            if not any((v or "").strip() for v in rec):
                continue
            if len(rows) >= MAX_ROWS:
                errors.append({"code": "TOO_MANY_ROWS", "message": f"more than {MAX_ROWS} data rows: split the file"})
                return [], info, errors
            rows.append((reader.line_num, {c: (rec[i].strip() if i < len(rec) else "") for c, i in idx.items()}))
    except csv.Error as exc:
        errors.append({"code": "UNREADABLE", "message": f"not a readable CSV file near line {reader.line_num}: {exc}"})
        return [], info, errors
    if not rows:
        errors.append({"code": "EMPTY", "message": "no data rows under the header"})
    return rows, info, errors


# ------------------------------------------------------------------ validation


@dataclass
class _Lookups:
    sim_date: date
    facs: dict[str, Facility]
    meds: dict[str, Medicine]
    mean_daily: dict[tuple[int, int], float]
    scope: int | None
    batches: dict[tuple[int, int], list[Batch]] = field(default_factory=dict)


def _lookups(session: Session, scope: int | None) -> _Lookups:
    sim_date = get_sim_date(session)
    facs = {f.code.strip().upper(): f for f in session.scalars(select(Facility))}
    meds = {m.code.strip().upper(): m for m in session.scalars(select(Medicine))}
    run_id = get_sim_state(session).latest_run_id
    mean_daily: dict[tuple[int, int], float] = {}
    if run_id:
        for fid, mid, md in session.execute(
            select(ForecastMetric.facility_id, ForecastMetric.medicine_id, ForecastMetric.mean_daily).where(
                ForecastMetric.run_id == run_id
            )
        ):
            mean_daily[(fid, mid)] = float(md or 0.0)
    return _Lookups(sim_date=sim_date, facs=facs, meds=meds, mean_daily=mean_daily, scope=scope)


def _issue(code: str, fld: str | None, message: str | None = None, **detail: Any) -> dict[str, Any]:
    msg = message or ERROR_CODES.get(code) or WARNING_CODES.get(code) or code
    out: dict[str, Any] = {"code": code, "field": fld, "message": msg}
    if detail:
        out["detail"] = detail
    return out


def _fac_med(lk: _Lookups, raw: dict[str, str], errs: list[dict[str, Any]]) -> tuple[Facility | None, Medicine | None]:
    fac = med = None
    fc, mc = raw.get("facility_code", ""), raw.get("medicine_code", "")
    if not fc:
        errs.append(_issue("MISSING_FIELD", "facility_code"))
    else:
        fac = lk.facs.get(fc.upper())
        if fac is None:
            errs.append(_issue("UNKNOWN_FACILITY", "facility_code", f"facility code '{fc}' not found"))
        elif lk.scope is not None and fac.id != lk.scope:
            errs.append(_issue("OUT_OF_SCOPE", "facility_code", f"facility '{fc}' is outside your scope"))
    if not mc:
        errs.append(_issue("MISSING_FIELD", "medicine_code"))
    else:
        med = lk.meds.get(mc.upper())
        if med is None:
            errs.append(_issue("UNKNOWN_MEDICINE", "medicine_code", f"medicine code '{mc}' not found"))
    return fac, med


def _qty(raw: dict[str, str], col: str, errs: list[dict[str, Any]], *, optional: bool = False) -> int | None:
    val = raw.get(col, "")
    if optional and val == "":
        return 0
    v, code = parse_int(val)
    if code:
        errs.append(_issue(code, col, f"{col}: {ERROR_CODES[code]} (got '{val}')"))
        return None
    return v


def _date(raw: dict[str, str], col: str, errs: list[dict[str, Any]], warns: list[dict[str, Any]]) -> date | None:
    d, code, dmy = parse_date(raw.get(col, ""))
    if code:
        errs.append(_issue(code, col, f"{col}: {ERROR_CODES[code]} (got '{raw.get(col, '')}')"))
        return None
    if dmy:
        warns.append(_issue("DATE_FORMAT", col, f"{col} '{raw.get(col)}' read as {d.isoformat() if d else ''}"))
    return d


def _book_qty_at(session: Session, batch_ids: list[int], day: date) -> int:
    """Book quantity of the batches at the close of `day`: sum of their ledger rows dated <= day."""
    return int(
        session.scalar(
            select(func.coalesce(func.sum(StockLedger.qty), 0)).where(
                StockLedger.batch_id.in_(batch_ids), StockLedger.sim_date <= day
            )
        )
        or 0
    )


def _count_adjustments_after(session: Session, batch_ids: list[int], day: date) -> tuple[int, date | None]:
    """Count adjustments (UPLOAD) posted AFTER `day` for these batches -> (sum of those whose count date is
    <= day, latest count date > day). A count corrects the book AS OF its count date, so a count dated c
    must see every earlier-or-same-day count already applied, even though its ADJUSTMENT row is dated the
    day it was posted. Without this the same back-dated count applied twice was posted twice."""
    as_of = 0
    later: date | None = None
    for qty, note in session.execute(
        select(StockLedger.qty, StockLedger.note).where(
            StockLedger.batch_id.in_(batch_ids),
            StockLedger.sim_date > day,
            StockLedger.ref_type == "UPLOAD",
            StockLedger.txn_type == "ADJUSTMENT",
        )
    ):
        m = COUNT_NOTE_RE.match(note or "")
        if m is None:
            continue
        cd = date.fromisoformat(m.group(1))
        if cd <= day:
            as_of += int(qty)
        elif later is None or cd > later:
            later = cd
    return as_of, later


def _check_lot(raw: dict[str, str], errs: list[dict[str, Any]]) -> str:
    """The lot number: required, at most LOT_MAX_LEN characters, never a spreadsheet formula."""
    lot = raw.get("lot_no", "")
    if not lot:
        errs.append(_issue("MISSING_FIELD", "lot_no"))
    elif len(lot) > LOT_MAX_LEN or lot.startswith(FORMULA_PREFIXES):
        errs.append(_issue("BAD_LOT", "lot_no", f"lot_no: {ERROR_CODES['BAD_LOT']} (got '{lot[:40]}')"))
    return lot


def _check_count_dates(
    lk: _Lookups, cdate: date | None, expiry: date | None, errs: list[dict[str, Any]], warns: list[dict[str, Any]]
) -> None:
    """A count may not be in the future (old counts warn), and the lot must not have expired since."""
    if cdate is None:
        return
    if cdate > lk.sim_date:
        errs.append(
            _issue("FUTURE_DATE", "count_date", f"count_date {cdate} is after the current simulated date {lk.sim_date}")
        )
    elif (lk.sim_date - cdate).days > STALE_COUNT_DAYS:
        warns.append(_issue("STALE_COUNT", "count_date", days_old=(lk.sim_date - cdate).days))
    if expiry is None:
        return
    if expiry <= cdate:
        errs.append(
            _issue(
                "EXPIRED_AT_COUNT",
                "expiry_date",
                f"expiry {expiry} is on or before the count date {cdate}: record a write-off instead",
            )
        )
    elif expiry <= lk.sim_date:
        errs.append(
            _issue(
                "EXPIRED_SINCE_COUNT",
                "expiry_date",
                f"expiry {expiry} has passed (today {lk.sim_date}): record a write-off instead",
            )
        )


def _is_exact_duplicate(
    raw: dict[str, str],
    lot: str,
    seen: dict[tuple, tuple[int, tuple]],
    line: int,
    errs: list[dict[str, Any]],
    warns: list[dict[str, Any]],
) -> bool:
    """Duplicates by (facility, medicine, lot): an exact repeat is ignored (True), a conflicting one is an error."""
    key = (raw.get("facility_code", "").upper(), raw.get("medicine_code", "").upper(), lot)
    sig = (raw.get("counted_qty"), raw.get("count_date"), raw.get("expiry_date"))
    if key not in seen:
        seen[key] = (line, sig)
        return False
    first_line, first_sig = seen[key]
    if first_sig == sig:
        warns.append(
            _issue("DUPLICATE_ROW", None, f"exact duplicate of row {first_line} (ignored)", first_row=first_line)
        )
        return True
    errs.append(
        _issue(
            "DUPLICATE_KEY",
            "lot_no",
            f"lot {lot} already counted on row {first_line} with different values",
            first_row=first_line,
        )
    )
    return False


def _lot_rows(session: Session, lk: _Lookups, fac: Facility, med: Medicine, lot: str) -> list[Batch]:
    """Batch rows of this lot (a facility x medicine's batches are loaded once per upload, by expiry)."""
    bkey = (fac.id, med.id)
    if bkey not in lk.batches:
        lk.batches[bkey] = list(
            session.scalars(
                select(Batch)
                .where(Batch.facility_id == fac.id, Batch.medicine_id == med.id)
                .order_by(Batch.expiry_date, Batch.id)
            )
        )
    return [b for b in lk.batches[bkey] if b.lot_no == lot]


def _lot_group(cands: list[Batch], lot: str, expiry: date, warns: list[dict[str, Any]]) -> list[Batch]:
    """The rows the count applies to: those with the counted expiry, else those with the earliest system expiry.

    A lot can span several batch rows (a re-receipt of a fully issued lot opens a new row with the same lot and
    expiry), so the lot is counted as a whole: book and current quantities are summed over the group.
    """
    match = [b for b in cands if b.expiry_date == expiry]
    if match:
        return match
    exp_kept = cands[0].expiry_date
    group = [b for b in cands if b.expiry_date == exp_kept]
    warns.append(
        _issue(
            "EXPIRY_MISMATCH",
            "expiry_date",
            f"system expiry {exp_kept} differs from {expiry} (system expiry kept)",
            system_expiry=exp_kept.isoformat(),
        )
    )
    if len({b.expiry_date for b in cands}) > 1:
        warns.append(
            _issue(
                "AMBIGUOUS_LOT",
                "lot_no",
                f"lot {lot} has {len({b.expiry_date for b in cands})} expiry dates; "
                f"using the batches expiring {exp_kept}",
            )
        )
    return group


def _check_variance(
    med: Medicine, counted: int, book: int, cdate: date, variance: int, mean_d: float, warns: list[dict[str, Any]]
) -> None:
    """Warn when the variance exceeds a share of the book, a few days of demand and one pack."""
    threshold = max(VARIANCE_REL * book, VARIANCE_DAYS * mean_d, float(med.pack_size or 1))
    if abs(variance) > threshold:
        warns.append(
            _issue(
                "LARGE_VARIANCE",
                "counted_qty",
                f"counted {counted} vs system {book} at {cdate} (variance {variance:+d}"
                + (f", {abs(variance) / mean_d:.1f} days of demand" if mean_d > 0 else "")
                + ")",
                variance=variance,
                threshold=round(threshold, 2),
                days_of_demand=round(abs(variance) / mean_d, 2) if mean_d > 0 else None,
            )
        )


def _count_effect(
    session: Session,
    lk: _Lookups,
    fac: Facility,
    med: Medicine,
    lot: str,
    counted: int,
    cdate: date,
    expiry: date,
    errs: list[dict[str, Any]],
    warns: list[dict[str, Any]],
) -> dict[str, Any]:
    """What applying a valid count would do: a new batch, or the variance against the book at the count date."""
    cands = _lot_rows(session, lk, fac, med, lot)
    mean_d = lk.mean_daily.get((fac.id, med.id), 0.0)
    if not cands:
        warns.append(
            _issue(
                "LOT_NOT_FOUND",
                "lot_no",
                f"lot {lot} not found at {fac.code} for {med.code}: a new batch will be created",
            )
        )
        return {
            "action": "NEW_BATCH" if counted > 0 else "NO_CHANGE",
            "batch_id": None,
            "system_qty_at_count": 0,
            "current_qty": 0,
            "variance": counted,
            "new_qty": counted,
            "value_inr": round(counted * med.unit_cost_inr, 2),
        }
    group = _lot_group(cands, lot, expiry, warns)
    ids = [b.id for b in group]
    prior, superseded_by = _count_adjustments_after(session, ids, cdate)
    if superseded_by is not None:
        errs.append(
            _issue(
                "SUPERSEDED",
                "count_date",
                f"a count of lot {lot} dated {superseded_by} has already been applied; this count ({cdate}) is older",
                later_count_date=superseded_by.isoformat(),
            )
        )
    book = _book_qty_at(session, ids, cdate) + prior
    current = sum(int(b.qty_on_hand) for b in group)
    variance = counted - book
    new_qty = current + variance
    alloc = allocate(group, variance) if new_qty >= 0 else []
    if new_qty < 0:
        errs.append(
            _issue(
                "NEGATIVE_RESULT",
                "counted_qty",
                f"{-variance} units short at the count but only {current} on hand now: recount",
                book_qty_at_count=book,
                current_qty=current,
            )
        )
    _check_variance(med, counted, book, cdate, variance, mean_d, warns)
    return {
        "action": "ADJUST" if variance != 0 else "NO_CHANGE",
        "batch_ids": ids,
        "allocation": alloc,
        "system_qty_at_count": book,
        "earlier_counts_posted_since": prior,
        "current_qty": current,
        "variance": variance,
        "new_qty": new_qty,
        "value_inr": round(variance * med.unit_cost_inr, 2),
    }


def _validate_stock_row(
    session: Session, lk: _Lookups, raw: dict[str, str], seen: dict[tuple, tuple[int, tuple]], line: int
) -> dict[str, Any]:
    """Validate one stock-count row: every rule adds an error or a warning with its code, field and message.

    The rules run in a fixed order (fields, dates, duplicates, then the lot against the book), so the report
    lists the same issues in the same order for the same file.
    """
    errs: list[dict[str, Any]] = []
    warns: list[dict[str, Any]] = []
    fac, med = _fac_med(lk, raw, errs)
    lot = _check_lot(raw, errs)
    expiry = _date(raw, "expiry_date", errs, warns)
    counted = _qty(raw, "counted_qty", errs)
    cdate = _date(raw, "count_date", errs, warns)
    _check_count_dates(lk, cdate, expiry, errs, warns)
    # duplicates (key = facility, medicine, lot) among rows that are otherwise valid
    if not errs and _is_exact_duplicate(raw, lot, seen, line, errs, warns):
        return {"errors": errs, "warnings": warns, "effect": {"action": "IGNORED_DUPLICATE"}}
    if errs or fac is None or med is None or counted is None or cdate is None or expiry is None:
        return {"errors": errs, "warnings": warns, "effect": None}
    effect = _count_effect(session, lk, fac, med, lot, counted, cdate, expiry, errs, warns)
    return {"errors": errs, "warnings": warns, "effect": effect, "facility_id": fac.id, "medicine_id": med.id}


def allocate(group: list[Batch], variance: int) -> list[dict[str, int]]:
    """Split a lot variance over its batch rows: a gain goes to the newest row (stock on hand first);
    a loss is taken from the largest holdings first. Never drives a row below zero."""
    if variance == 0 or not group:
        return []
    if variance > 0:
        target = max(group, key=lambda b: (b.qty_on_hand > 0, b.received_on, b.id))
        return [{"batch_id": target.id, "delta": variance}]
    out: list[dict[str, int]] = []
    remaining = -variance
    for b in sorted(group, key=lambda b: (-int(b.qty_on_hand), -b.id)):
        take = min(remaining, int(b.qty_on_hand))
        if take > 0:
            out.append({"batch_id": b.id, "delta": -take})
            remaining -= take
        if remaining == 0:
            break
    return out


def _history(session: Session, fid: int, mid: int, end: date) -> list[int]:
    start = end - timedelta(days=OUTLIER_WINDOW_DAYS)
    return [
        int(v)
        for (v,) in session.execute(
            select(ConsumptionDaily.demand).where(
                ConsumptionDaily.facility_id == fid,
                ConsumptionDaily.medicine_id == mid,
                ConsumptionDaily.date >= start,
                ConsumptionDaily.date < end,
            )
        )
    ]


def robust_z(x: float, hist: list[int]) -> tuple[float | None, float, float]:
    """(z, median, scale): z = (x - median) / max(1.4826 * MAD, sqrt(mean + 1)). None without history."""
    if not hist:
        return None, 0.0, 0.0
    med = float(statistics.median(hist))
    mad = float(statistics.median([abs(h - med) for h in hist]))
    scale = max(1.4826 * mad, (statistics.fmean(hist) + 1.0) ** 0.5)
    return (x - med) / scale, med, scale


def _validate_consumption_row(
    session: Session,
    lk: _Lookups,
    raw: dict[str, str],
    seen: dict[tuple, tuple[int, tuple]],
    line: int,
    hist_cache: dict[tuple[int, int], list[int]],
) -> dict[str, Any]:
    errs: list[dict[str, Any]] = []
    warns: list[dict[str, Any]] = []
    fac, med = _fac_med(lk, raw, errs)
    d = _date(raw, "date", errs, warns)
    issued = _qty(raw, "qty_issued", errs)
    unmet = _qty(raw, "unmet_qty", errs, optional=True)
    if d is not None:
        if d > lk.sim_date:
            errs.append(_issue("FUTURE_DATE", "date", f"date {d} is after the current simulated date {lk.sim_date}"))
        elif d == lk.sim_date:
            errs.append(_issue("OPEN_DAY", "date", f"{d} is today (simulated): upload closed days only"))
        elif (lk.sim_date - d).days > FIT_WINDOW_DAYS:
            warns.append(_issue("OLD_DATE", "date"))
    if not errs:  # duplicates among rows that are otherwise valid
        key = (raw.get("facility_code", "").upper(), raw.get("medicine_code", "").upper(), d)
        sig = (issued, unmet)
        if key in seen:
            first_line, first_sig = seen[key]
            if first_sig == sig:
                warns.append(
                    _issue(
                        "DUPLICATE_ROW", None, f"exact duplicate of row {first_line} (ignored)", first_row=first_line
                    )
                )
                return {"errors": errs, "warnings": warns, "effect": {"action": "IGNORED_DUPLICATE"}}
            errs.append(
                _issue(
                    "DUPLICATE_KEY",
                    "date",
                    f"same facility, medicine and date as row {first_line} with different quantities",
                    first_row=first_line,
                )
            )
        else:
            seen[key] = (line, sig)
    if errs or fac is None or med is None or d is None or issued is None or unmet is None:
        return {"errors": errs, "warnings": warns, "effect": None}
    existing = session.get(ConsumptionDaily, (fac.id, med.id, d))
    hkey = (fac.id, med.id)
    if hkey not in hist_cache:
        hist_cache[hkey] = _history(session, fac.id, med.id, lk.sim_date)
    hist = hist_cache[hkey]
    demand = issued + unmet
    z, median, scale = robust_z(float(demand), hist)
    if z is not None and z > OUTLIER_Z:
        warns.append(
            _issue(
                "OUTLIER_HIGH",
                "qty_issued",
                f"demand {demand} vs 90-day median {median:g} (robust z {z:.1f} > {OUTLIER_Z:g})",
                robust_z=round(z, 2),
                median=median,
                scale=round(scale, 3),
            )
        )
    if not hist and existing is None and demand > 0:
        has_stock = bool(
            session.scalar(
                select(func.count()).select_from(Batch).where(Batch.facility_id == fac.id, Batch.medicine_id == med.id)
            )
        )
        if not has_stock:
            warns.append(_issue("NOT_STOCKED", "medicine_code"))
    if existing is not None:
        same = existing.qty_issued == issued and (existing.unmet_qty or 0) == unmet
        if not same:
            warns.append(
                _issue(
                    "REPLACES_EXISTING",
                    "qty_issued",
                    f"replaces issued {existing.qty_issued} / unmet {existing.unmet_qty or 0}",
                    old_issued=existing.qty_issued,
                    old_unmet=existing.unmet_qty or 0,
                )
            )
        action = "NO_CHANGE" if same else "REPLACE"
    else:
        action = "INSERT"
    effect = {"action": action, "date": d.isoformat(), "qty_issued": issued, "unmet_qty": unmet, "demand": demand}
    return {"errors": errs, "warnings": warns, "effect": effect, "facility_id": fac.id, "medicine_id": med.id}


def validate_rows(
    session: Session, kind: str, rows: list[tuple[int, dict[str, str]]], scope: int | None
) -> dict[str, Any]:
    lk = _lookups(session, scope)
    seen: dict[tuple, tuple[int, tuple]] = {}
    hist_cache: dict[tuple[int, int], list[int]] = {}
    out_rows: list[dict[str, Any]] = []
    by_code: Counter[str] = Counter()
    for line, raw in rows:
        if kind == "stock_count":
            res = _validate_stock_row(session, lk, raw, seen, line)
        else:
            res = _validate_consumption_row(session, lk, raw, seen, line, hist_cache)
        for it in res["errors"] + res["warnings"]:
            by_code[it["code"]] += 1
        status = "ERROR" if res["errors"] else ("WARNING" if res["warnings"] else "OK")
        out_rows.append(
            {
                "row": line,
                "status": status,
                "raw": raw,
                "errors": res["errors"],
                "warnings": res["warnings"],
                "effect": res.get("effect"),
                "facility_id": res.get("facility_id"),
                "medicine_id": res.get("medicine_id"),
            }
        )
    return {
        "sim_date": lk.sim_date.isoformat(),
        "rows": out_rows,
        "by_code": dict(sorted(by_code.items())),
        "summary": _summary(kind, out_rows, by_code),
    }


def _summary(kind: str, rows: list[dict[str, Any]], by_code: Counter[str]) -> dict[str, Any]:
    ok_rows = [r for r in rows if r["status"] != "ERROR"]
    eff = [r["effect"] for r in ok_rows if r.get("effect")]
    s: dict[str, Any] = {
        "rows_total": len(rows),
        "rows_ok": len(ok_rows),
        "rows_warning": sum(1 for r in rows if r["status"] == "WARNING"),
        "rows_error": sum(1 for r in rows if r["status"] == "ERROR"),
        "errors": sum(n for c, n in by_code.items() if c in ERROR_CODES),
        "warnings": sum(n for c, n in by_code.items() if c in WARNING_CODES),
        "facilities": len({r["facility_id"] for r in rows if r.get("facility_id")}),
        "medicines": len({r["medicine_id"] for r in rows if r.get("medicine_id")}),
        "actions": dict(Counter(e["action"] for e in eff)),
    }
    if kind == "stock_count":
        changes = [e for e in eff if e["action"] in ("ADJUST", "NEW_BATCH")]
        s.update(
            net_adjustment_units=sum(e["variance"] for e in changes),
            abs_adjustment_units=sum(abs(e["variance"]) for e in changes),
            value_adjustment_inr=round(sum(e["value_inr"] for e in changes), 2),
            new_batches=sum(1 for e in changes if e["action"] == "NEW_BATCH"),
        )
    else:
        changes = [e for e in eff if e["action"] in ("INSERT", "REPLACE")]
        s.update(
            rows_new=sum(1 for e in changes if e["action"] == "INSERT"),
            rows_replaced=sum(1 for e in changes if e["action"] == "REPLACE"),
            units_issued=sum(e["qty_issued"] for e in changes),
            units_unmet=sum(e["unmet_qty"] for e in changes),
        )
    return s


# ------------------------------------------------------------------ public API


def safe_filename(name: str | None) -> str:
    base = re.split(r"[\\/]", name or "upload.csv")[-1].strip() or "upload.csv"
    return re.sub(r"[^\w.\- ()]+", "_", base)[:200]


def create_upload(
    session: Session, kind: str, filename: str | None, content: bytes, user: User, scope: int | None
) -> UploadBatch:
    if kind not in COLUMNS:
        raise UploadError(404, f"Unknown upload kind '{kind}' (expected {', '.join(KINDS)})")
    if len(content) > MAX_BYTES:
        raise UploadError(413, f"File larger than {MAX_BYTES // (1024 * 1024)} MB")
    rows, info, file_errors = parse_csv(kind, content)
    info["filename"] = safe_filename(filename)
    dup = session.scalars(
        select(UploadBatch).where(UploadBatch.kind == kind).order_by(UploadBatch.id.desc()).limit(100)
    ).all()
    same = next((u for u in dup if (u.report or {}).get("file", {}).get("sha256") == info["sha256"]), None)
    report: dict[str, Any] = {
        "kind": kind,
        "file": info,
        "file_errors": file_errors,
        "sim_date": get_sim_date(session).isoformat(),
    }
    if same is not None:
        report["same_file_as"] = {"id": same.id, "status": same.status}
    if file_errors:
        report.update(
            rows=[],
            by_code={e["code"]: 1 for e in file_errors},
            summary={"rows_total": 0, "rows_ok": 0, "rows_warning": 0, "rows_error": 0},
        )
        status = "REJECTED"
    else:
        report.update(validate_rows(session, kind, rows, scope))
        if info.get("extra_columns"):
            report["file_warnings"] = [
                _issue("EXTRA_COLUMNS", None, f"ignored columns: {', '.join(info['extra_columns'])}")
            ]
        status = "VALIDATED"
    summ = report["summary"]
    ub = UploadBatch(
        kind=kind,
        filename=info["filename"],
        uploaded_by=user.id,
        created_at=utcnow(),
        status=status,
        rows_total=summ["rows_total"],
        rows_ok=summ["rows_ok"],
        rows_error=summ["rows_error"],
        report=report,
    )
    session.add(ub)
    session.flush()
    write_audit(
        session,
        user_id=user.id,
        action="upload.validate",
        entity="upload_batch",
        entity_id=ub.id,
        after={
            "kind": kind,
            "filename": ub.filename,
            "status": status,
            "rows_total": ub.rows_total,
            "rows_error": ub.rows_error,
            "sha256": info["sha256"],
        },
    )
    return ub


def upload_out(ub: UploadBatch, user_names: dict[int, str] | None = None, *, full: bool = False) -> dict[str, Any]:
    rep = ub.report or {}
    out: dict[str, Any] = {
        "id": ub.id,
        "kind": ub.kind,
        "filename": ub.filename,
        "status": ub.status,
        "uploaded_by": ub.uploaded_by,
        "uploaded_by_name": (user_names or {}).get(ub.uploaded_by or -1),
        "created_at": ub.created_at.isoformat() if ub.created_at else None,
        "rows_total": ub.rows_total,
        "rows_ok": ub.rows_ok,
        "rows_error": ub.rows_error,
        "rows_warning": rep.get("summary", {}).get("rows_warning", 0),
        "applicable": ub.status == "VALIDATED" and ub.rows_error == 0,
        "sim_date": rep.get("sim_date"),
        "summary": rep.get("summary", {}),
        "by_code": rep.get("by_code", {}),
        "file_errors": rep.get("file_errors", []),
        "applied": rep.get("applied"),
        "same_file_as": rep.get("same_file_as"),
    }
    if full:
        out["file"] = rep.get("file", {})
        out["file_warnings"] = rep.get("file_warnings", [])
        out["rows"] = rep.get("rows", [])
    return out


def _reconcile(session: Session, batch_ids: set[int]) -> dict[str, Any]:
    """Ledger invariant for the touched batches: sum(ledger.qty) == qty_on_hand."""
    if not batch_ids:
        return {"batches_checked": 0, "mismatches": 0}
    sums = dict(
        session.execute(
            select(StockLedger.batch_id, func.sum(StockLedger.qty))
            .where(StockLedger.batch_id.in_(batch_ids))
            .group_by(StockLedger.batch_id)
        ).all()
    )
    bad = [
        bid
        for bid in batch_ids
        if int(sums.get(bid, 0) or 0) != int(_must(session.get(Batch, bid), f"batch {bid}").qty_on_hand)
    ]
    return {"batches_checked": len(batch_ids), "mismatches": len(bad), "mismatch_ids": sorted(bad)[:20]}


@dataclass
class _ApplyTotals:
    """Running totals of one apply, reported in its summary and audit entry."""

    ledger_rows: int = 0
    units_net: int = 0
    new_batches: int = 0
    cons_rows: int = 0
    touched: set[int] = field(default_factory=set)
    last_by_fac: dict[int, date] = field(default_factory=dict)


def _claim_for_apply(session: Session, upload_id: int) -> UploadBatch:
    """Load the upload and claim it (VALIDATED -> APPLYING); refuse unknown, invalid or already claimed uploads."""
    ub = session.get(UploadBatch, upload_id)
    if ub is None:
        raise UploadError(404, f"Unknown upload {upload_id}")
    if ub.status != "VALIDATED":
        raise UploadError(409, f"Upload {upload_id} is {ub.status}: only VALIDATED uploads can be applied")
    if ub.rows_error:
        raise UploadError(
            409, f"Upload {upload_id} has {ub.rows_error} row(s) with errors: fix the file and upload again"
        )
    # Claim the upload atomically: of two concurrent applies (a double click) only one sees VALIDATED here.
    claimed = cast(
        CursorResult[Any],
        session.execute(
            update(UploadBatch)
            .where(UploadBatch.id == upload_id, UploadBatch.status == "VALIDATED", UploadBatch.rows_error == 0)
            .values(status="APPLYING")
            .execution_options(synchronize_session=False)
        ),
    ).rowcount
    if claimed != 1:
        session.rollback()
        raise UploadError(409, f"Upload {upload_id} is already applied or being applied")
    session.refresh(ub)
    return ub


def _revalidate(session: Session, ub: UploadBatch, rep: dict[str, Any], scope: int | None) -> dict[str, Any]:
    """Validate the stored rows again; if the data changed into errors, release the claim and refuse (409)."""
    rows = [(r["row"], r["raw"]) for r in rep.get("rows", [])]
    fresh = validate_rows(session, ub.kind, rows, scope)  # the DB may have changed since validation
    if fresh["summary"]["rows_error"]:
        rep.update(fresh)
        rep["revalidated_at"] = utcnow().isoformat()
        ub.report = rep
        ub.status = "VALIDATED"  # release the claim
        ub.rows_error = fresh["summary"]["rows_error"]
        ub.rows_ok = fresh["summary"]["rows_ok"]
        session.commit()
        raise UploadError(
            409, f"Data changed since validation: {ub.rows_error} row(s) now have errors (report updated)"
        )
    return fresh


def _apply_count_row(
    session: Session, ub: UploadBatch, user: User, today: date, r: dict[str, Any], tot: _ApplyTotals
) -> None:
    """Post one stock-count row: a new batch or the allocated adjustment, each as ADJUSTMENT ledger rows."""
    eff = r.get("effect") or {}
    act = eff.get("action")
    fid, mid, raw = r.get("facility_id"), r.get("medicine_id"), r["raw"]
    if fid is None or act in (None, "IGNORED_DUPLICATE"):
        return
    cdate = parse_date(raw["count_date"])[0]
    if cdate is not None:
        tot.last_by_fac[fid] = max(tot.last_by_fac.get(fid, cdate), cdate)
    if act not in ("ADJUST", "NEW_BATCH"):
        return
    variance = int(eff["variance"])
    if act == "NEW_BATCH":
        b = Batch(
            medicine_id=mid,
            facility_id=fid,
            lot_no=raw["lot_no"][:32],
            expiry_date=parse_date(raw["expiry_date"])[0],
            qty_on_hand=0,
            received_on=cdate or today,
            supplier_id=None,
        )
        session.add(b)
        session.flush()
        tot.new_batches += 1
        moves = [(b, variance)]
        note = f"Stock count {cdate}: new lot, counted {variance} (upload #{ub.id} row {r['row']})"
    else:
        moves = [
            (_must(session.get(Batch, int(a["batch_id"])), f"batch {a['batch_id']}"), int(a["delta"]))
            for a in eff["allocation"]
        ]
        note = (
            f"Stock count {cdate}: counted {raw['counted_qty']}, system {eff['system_qty_at_count']} "
            f"(upload #{ub.id} row {r['row']})"
        )
    for b, delta in moves:
        b.qty_on_hand = int(b.qty_on_hand) + delta
        session.add(
            StockLedger(
                sim_date=today,
                facility_id=fid,
                medicine_id=mid,
                batch_id=b.id,
                txn_type="ADJUSTMENT",
                qty=delta,
                ref_type="UPLOAD",
                ref_id=ub.id,
                user_id=user.id,
                note=note[:200],
            )
        )
        tot.ledger_rows += 1
        tot.touched.add(b.id)
    tot.units_net += variance


def _apply_consumption_row(session: Session, r: dict[str, Any], tot: _ApplyTotals) -> None:
    """Insert or overwrite one day of consumption (issued, unmet, demand and the stockout flag)."""
    eff = r.get("effect") or {}
    act = eff.get("action")
    fid, mid = r.get("facility_id"), r.get("medicine_id")
    if fid is None or act in (None, "IGNORED_DUPLICATE"):
        return
    d = date.fromisoformat(eff["date"])
    tot.last_by_fac[fid] = max(tot.last_by_fac.get(fid, d), d)
    if act == "NO_CHANGE":
        return
    row = session.get(ConsumptionDaily, (fid, mid, d))
    issued, unmet = int(eff["qty_issued"]), int(eff["unmet_qty"])
    if row is None:
        session.add(
            ConsumptionDaily(
                facility_id=fid,
                medicine_id=mid,
                date=d,
                qty_issued=issued,
                demand=issued + unmet,
                stockout_flag=unmet > 0,
                unmet_qty=unmet,
            )
        )
    else:
        row.qty_issued, row.unmet_qty = issued, unmet
        row.demand, row.stockout_flag = issued + unmet, unmet > 0
    tot.cons_rows += 1


def _refresh_freshness(session: Session, last_by_fac: dict[int, date], today: date) -> list[dict[str, Any]]:
    """Move each facility's last data update to the day after its newest uploaded date (never past today)."""
    freshness: list[dict[str, Any]] = []
    for fid, last in sorted(last_by_fac.items()):
        f = _must(session.get(Facility, fid), f"facility {fid}")
        new = min(today, last + timedelta(days=1))
        old = f.last_data_update
        if old is None or new > old:
            f.last_data_update = new
            freshness.append(
                {"facility_id": fid, "code": f.code, "from": old.isoformat() if old else None, "to": new.isoformat()}
            )
    return freshness


def _applied_summary(
    ub: UploadBatch,
    user: User,
    today: date,
    fresh: dict[str, Any],
    tot: _ApplyTotals,
    check: dict[str, Any],
    freshness: list[dict[str, Any]],
    meds: dict[int, Medicine],
) -> dict[str, Any]:
    """The `applied` section of the report (also the API response)."""
    return {
        "at": utcnow().isoformat(),
        "by": user.id,
        "sim_date": today.isoformat(),
        "ledger_rows": tot.ledger_rows,
        "net_units": tot.units_net,
        "new_batches": tot.new_batches,
        "consumption_rows": tot.cons_rows,
        "value_inr": round(
            sum(
                (r.get("effect") or {}).get("value_inr", 0.0)
                for r in fresh["rows"]
                if (r.get("effect") or {}).get("action") in ("ADJUST", "NEW_BATCH")
            ),
            2,
        )
        if ub.kind == "stock_count"
        else None,
        "facilities_refreshed": freshness,
        "ledger_check": check,
        "medicines": sorted({meds[r["medicine_id"]].code for r in fresh["rows"] if r.get("medicine_id") in meds}),
    }


def apply_upload(session: Session, upload_id: int, user: User, scope: int | None) -> dict[str, Any]:
    """Apply a validated upload: write its ledger rows, update the batches and audit it.

    Phases: claim the upload, validate it again, write the rows, check the ledger invariant, refresh data
    freshness, then record the result and the audit entry in one commit.
    Raises UploadError (with its HTTP status) when the upload is unknown, out of scope, invalid or already applied.
    """
    ub = _claim_for_apply(session, upload_id)
    rep = dict(ub.report or {})
    fresh = _revalidate(session, ub, rep, scope)
    state: SimState = get_sim_state(session)
    today = state.current_sim_date
    tot = _ApplyTotals()
    meds = {m.id: m for m in session.scalars(select(Medicine))}
    for r in fresh["rows"]:
        if ub.kind == "stock_count":
            _apply_count_row(session, ub, user, today, r, tot)
        else:
            _apply_consumption_row(session, r, tot)
    session.flush()
    check = _reconcile(session, tot.touched)
    if check["mismatches"]:
        session.rollback()
        raise UploadError(500, f"Ledger invariant failed for {check['mismatches']} batch(es); nothing applied")
    freshness = _refresh_freshness(session, tot.last_by_fac, today)
    applied = _applied_summary(ub, user, today, fresh, tot, check, freshness, meds)
    rep.update(fresh)
    rep["applied"] = applied
    ub.report = rep
    ub.status = "APPLIED"
    write_audit(
        session,
        user_id=user.id,
        action="upload.apply",
        entity="upload_batch",
        entity_id=ub.id,
        before={"status": "VALIDATED"},
        after={
            "status": "APPLIED",
            "kind": ub.kind,
            "ledger_rows": tot.ledger_rows,
            "net_units": tot.units_net,
            "new_batches": tot.new_batches,
            "consumption_rows": tot.cons_rows,
            "facilities_refreshed": [x["code"] for x in freshness],
        },
    )
    session.commit()
    return applied


# ------------------------------------------------------------------ templates


def template_csv(session: Session, kind: str, scope: int | None) -> str:
    if kind not in COLUMNS:
        raise UploadError(404, f"Unknown upload kind '{kind}' (expected {', '.join(KINDS)})")
    today = get_sim_date(session)
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(COLUMNS[kind])
    facs = {f.id: f for f in session.scalars(select(Facility))}
    meds = {m.id: m for m in session.scalars(select(Medicine))}
    examples: list[list[Any]] = []
    if kind == "stock_count":
        q = (
            select(Batch)
            .where(Batch.qty_on_hand > 0, Batch.expiry_date > today + timedelta(days=60))
            .order_by(Batch.facility_id, Batch.medicine_id, Batch.expiry_date, Batch.id)
        )
        if scope is not None:
            q = q.where(Batch.facility_id == scope)
        seen_keys: set[tuple[int, int]] = set()
        for b in session.scalars(q.limit(200)):
            if (b.facility_id, b.medicine_id) in seen_keys or facs[b.facility_id].type == "WAREHOUSE":
                continue
            seen_keys.add((b.facility_id, b.medicine_id))
            lot_ids = list(
                session.scalars(
                    select(Batch.id).where(
                        Batch.facility_id == b.facility_id,
                        Batch.medicine_id == b.medicine_id,
                        Batch.lot_no == b.lot_no,
                        Batch.expiry_date == b.expiry_date,
                    )
                )
            )
            examples.append(
                [
                    facs[b.facility_id].code,
                    meds[b.medicine_id].code,
                    b.lot_no,
                    b.expiry_date.isoformat(),
                    _book_qty_at(session, lot_ids, today),
                    today.isoformat(),
                ]
            )
            if len(examples) == 2:
                break
        if not examples:
            examples = [
                ["FAC-CODE", "MED-CODE", "LOT-001", (today + timedelta(days=365)).isoformat(), 100, today.isoformat()]
            ]
    else:
        y = today - timedelta(days=1)
        cq = (
            select(ConsumptionDaily)
            .where(ConsumptionDaily.date == y, ConsumptionDaily.qty_issued > 0)
            .order_by(ConsumptionDaily.facility_id, ConsumptionDaily.medicine_id)
        )
        if scope is not None:
            cq = cq.where(ConsumptionDaily.facility_id == scope)
        for c in session.scalars(cq.limit(2)):
            examples.append(
                [facs[c.facility_id].code, meds[c.medicine_id].code, c.date.isoformat(), c.qty_issued, c.unmet_qty or 0]
            )
        if not examples:
            examples = [["FAC-CODE", "MED-CODE", y.isoformat(), 10, 0]]
    for ex in examples:
        w.writerow(ex)
    return buf.getvalue()


def uploads_history(session: Session, limit: int = 50, kind: str | None = None) -> list[dict[str, Any]]:
    q = select(UploadBatch).order_by(UploadBatch.id.desc()).limit(limit)
    if kind:
        q = q.where(UploadBatch.kind == kind)
    items = list(session.scalars(q))
    ids = {u.uploaded_by for u in items if u.uploaded_by}
    names = dict(session.execute(select(User.id, User.name).where(User.id.in_(ids))).all()) if ids else {}
    return [upload_out(u, names) for u in items]


# ------------------------------------------------------------------ validator evaluation (error injection)

EVAL_STOCK_RULES = (
    "UNKNOWN_FACILITY",
    "UNKNOWN_MEDICINE",
    "NEGATIVE_QTY",
    "NOT_INTEGER",
    "BAD_DATE",
    "FUTURE_DATE",
    "EXPIRED_AT_COUNT",
    "LOT_NOT_FOUND",
    "LARGE_VARIANCE",
    "DUPLICATE_ROW",
    "DUPLICATE_KEY",
)
EVAL_SPIKE_MULTIPLIERS = (2.0, 3.0, 5.0, 10.0)
EVAL_RECENT_DAYS = 30


def _eval_lots(session: Session, today: date) -> list[dict[str, Any]]:
    """Distinct (facility, medicine, lot, expiry) groups with stock at non-warehouse facilities."""
    rows = session.execute(
        select(Facility.code, Medicine.code, Batch.lot_no, Batch.expiry_date, func.group_concat(Batch.id))
        .join(Facility, Facility.id == Batch.facility_id)
        .join(Medicine, Medicine.id == Batch.medicine_id)
        .where(Batch.qty_on_hand > 0, Batch.expiry_date > today + timedelta(days=30), Facility.type != "WAREHOUSE")
        .group_by(Facility.code, Medicine.code, Batch.lot_no, Batch.expiry_date)
        .order_by(Facility.code, Medicine.code, Batch.lot_no)
    ).all()
    out = []
    for fc, mc, lot, exp, ids in rows:
        id_list = [int(x) for x in str(ids).split(",")]
        out.append(
            {
                "facility_code": fc,
                "medicine_code": mc,
                "lot_no": lot,
                "expiry_date": exp.isoformat(),
                "counted_qty": str(_book_qty_at(session, id_list, today)),
                "count_date": today.isoformat(),
            }
        )
    return out


def _inject(rule: str, raw: dict[str, str], today: date, k: int) -> list[dict[str, str]]:
    """Rows to append for one injected defect (the last row is the one that must be flagged)."""
    r = dict(raw)
    if rule == "UNKNOWN_FACILITY":
        r["facility_code"] = f"ZZ-{k:03d}"
    elif rule == "UNKNOWN_MEDICINE":
        r["medicine_code"] = f"NOMED{k}"
    elif rule == "NEGATIVE_QTY":
        r["counted_qty"] = str(-(k + 1))
    elif rule == "NOT_INTEGER":
        r["counted_qty"] = f"{int(raw['counted_qty'])}.5"
    elif rule == "BAD_DATE":
        r["count_date"] = f"{today.year}-13-{(k % 28) + 1:02d}"
    elif rule == "FUTURE_DATE":
        r["count_date"] = (today + timedelta(days=1 + k % 10)).isoformat()
    elif rule == "EXPIRED_AT_COUNT":
        r["expiry_date"] = (today - timedelta(days=1 + k % 20)).isoformat()
    elif rule == "LOT_NOT_FOUND":
        r["lot_no"] = f"EVAL-NEW-{k:04d}"
    elif rule == "LARGE_VARIANCE":
        r["counted_qty"] = str(int(raw["counted_qty"]) * 3 + 1000)
    elif rule == "DUPLICATE_ROW":
        return [dict(raw), dict(raw)]
    elif rule == "DUPLICATE_KEY":
        r2 = dict(raw)
        r2["counted_qty"] = str(int(raw["counted_qty"]) + 1)
        return [dict(raw), r2]
    return [r]


def evaluate_validator(session: Session, *, per_rule: int = 20, clean_rows: int = 200) -> dict[str, Any]:
    """Measure the validator on the current data (deterministic per sim date).

    Stock counts: a clean file (count = book) gives the false-alarm rates; each rule gets `per_rule` injected
    defects on lots disjoint from the clean sample; recall = flagged with the expected code / injected.
    Consumption outlier rule: on the last 30 closed days of real demand (each day scored against the 90 days
    before it) the flag rate is the false-alarm proxy; spikes of k x the 90-day mean give detection rates.
    """
    import numpy as np

    from app.engines.common import rng_for

    today = get_sim_date(session)
    rng = rng_for(today, "upload-eval")
    lots = _eval_lots(session, today)
    order = list(rng.permutation(len(lots)))
    n_clean = min(clean_rows, max(0, len(order) - per_rule))
    clean = [lots[i] for i in order[:n_clean]]
    pool = [lots[i] for i in order[n_clean:]] or clean
    res_clean = validate_rows(session, "stock_count", [(i + 2, r) for i, r in enumerate(clean)], None)
    clean_err = sum(1 for r in res_clean["rows"] if r["status"] == "ERROR")
    clean_warn = sum(1 for r in res_clean["rows"] if r["status"] == "WARNING")
    rules: list[dict[str, Any]] = []
    for rule in EVAL_STOCK_RULES:
        detected = collateral = 0
        for k in range(per_rule):
            base = pool[int(rng.integers(len(pool)))]
            rows = _inject(rule, base, today, k)
            res = validate_rows(session, "stock_count", [(i + 2, r) for i, r in enumerate(rows)], None)
            target = res["rows"][-1]
            codes = {x["code"] for x in target["errors"] + target["warnings"]}
            detected += int(rule in codes)
            collateral += int(bool(codes - {rule}))
        rules.append(
            {
                "code": rule,
                "severity": "error" if rule in ERROR_CODES else "warning",
                "injected": per_rule,
                "detected": detected,
                "recall": round(detected / per_rule, 4) if per_rule else None,
                "rows_with_other_codes": collateral,
            }
        )
    # consumption outlier rule on real history
    start = today - timedelta(days=EVAL_RECENT_DAYS + OUTLIER_WINDOW_DAYS)
    series: dict[tuple[int, int], dict[date, int]] = {}
    for fid, mid, d, dem in session.execute(
        select(
            ConsumptionDaily.facility_id, ConsumptionDaily.medicine_id, ConsumptionDaily.date, ConsumptionDaily.demand
        ).where(ConsumptionDaily.date >= start, ConsumptionDaily.date < today)
    ):
        series.setdefault((fid, mid), {})[d] = int(dem)
    real_z: list[float] = []
    spike_z: dict[float, list[tuple[float, bool]]] = {kx: [] for kx in EVAL_SPIKE_MULTIPLIERS}
    for vals in series.values():
        for back in range(1, EVAL_RECENT_DAYS + 1):
            d = today - timedelta(days=back)
            if d not in vals:
                continue
            hist = [v for dd, v in vals.items() if d - timedelta(days=OUTLIER_WINDOW_DAYS) <= dd < d]
            if len(hist) < 28:
                continue
            z, _, _ = robust_z(float(vals[d]), hist)
            real_z.append(float(z if z is not None else 0.0))
            if back == 1:  # one injected spike per series and multiplier, on the most recent closed day
                mean90 = float(np.mean(hist))
                if mean90 <= 0:
                    continue
                for kx in EVAL_SPIKE_MULTIPLIERS:
                    zk, _, _ = robust_z(kx * mean90, hist)
                    spike_z[kx].append((float(zk if zk is not None else 0.0), mean90 >= 1.0))
    rz = np.asarray(real_z)

    def _rate(vals: list[tuple[float, bool]], thr: float, busy: bool | None = None) -> float | None:
        sel = [z for z, b in vals if busy is None or b == busy]
        return round(sum(1 for z in sel if z > thr) / len(sel), 4) if sel else None

    sweep = [
        {
            "threshold": thr,
            "flag_rate_on_real_days": round(float((rz > thr).mean()), 4) if rz.size else None,
            "detection": {f"{kx:g}x_mean": _rate(spike_z[kx], thr) for kx in EVAL_SPIKE_MULTIPLIERS},
        }
        for thr in (2.5, 3.0, 3.5, 4.0, 5.0)
    ]
    spike_n = len(spike_z[EVAL_SPIKE_MULTIPLIERS[0]])
    return {
        "sim_date": today.isoformat(),
        "rng_stream": "upload-eval",
        "stock_count": {
            "clean_rows": n_clean,
            "clean_rows_with_error": clean_err,
            "clean_rows_with_warning": clean_warn,
            "false_error_rate": round(clean_err / n_clean, 4) if n_clean else None,
            "false_warning_rate": round(clean_warn / n_clean, 4) if n_clean else None,
            "rules": rules,
            "macro_recall": round(float(np.mean([r["recall"] for r in rules])), 4) if rules else None,
        },
        "consumption_outlier": {
            "rule": f"robust z = (x - median_90d) / max(1.4826 * MAD, sqrt(mean + 1)) > {OUTLIER_Z:g}",
            "threshold": OUTLIER_Z,
            "real_days_scored": int(rz.size),
            "real_days_flagged": int((rz > OUTLIER_Z).sum()),
            "flag_rate_on_real_days": round(float((rz > OUTLIER_Z).mean()), 4) if rz.size else None,
            "note": "real days include the simulator's genuine outbreak spikes, so the flag rate is an upper bound "
            "on false alarms; spikes on series averaging < 1 unit/day stay small in absolute terms",
            "injected_spikes": {
                "series": spike_n,
                "detection_rate": {f"{kx:g}x_mean": _rate(spike_z[kx], OUTLIER_Z) for kx in EVAL_SPIKE_MULTIPLIERS},
                "detection_rate_mean_ge_1": {
                    f"{kx:g}x_mean": _rate(spike_z[kx], OUTLIER_Z, True) for kx in EVAL_SPIKE_MULTIPLIERS
                },
                "detection_rate_mean_lt_1": {
                    f"{kx:g}x_mean": _rate(spike_z[kx], OUTLIER_Z, False) for kx in EVAL_SPIKE_MULTIPLIERS
                },
                "series_mean_ge_1": sum(1 for _, b in spike_z[EVAL_SPIKE_MULTIPLIERS[0]] if b),
            },
            "threshold_sweep": sweep,
        },
    }
