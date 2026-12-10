"""Engine parameters: GET the current values + defaults, PUT a partial update (settings:manage).

PUT validates every value before anything is stored: unknown keys, non-numbers (incl. booleans and
strings), NaN / infinity, fractions for whole-number parameters and values outside RANGES are all
rejected with 422 and nothing is saved.
"""

from __future__ import annotations

import math
from dataclasses import fields
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.rbac import get_current_user, require_permission
from app.db.models import AppSetting, User
from app.db.session import get_db
from app.engines.params import EngineParams, load_params, params_dict
from app.services.audit import write_audit

router = APIRouter(prefix="/settings", tags=["settings"])

# Inclusive (min, max) per parameter; max None = no upper bound. Every EngineParams field is listed.
RANGES: dict[str, tuple[float, float | None]] = {
    # inventory policy
    "service_level": (0.5, 0.999),
    "z": (0.5, 3.5),
    "review_period_days": (1, 30),
    "facility_lead_time_days": (1, 60),
    "facility_lead_time_sd_days": (0, 30),
    # forecasting / risk
    "forecast_horizon_days": (14, 120),
    "backtest_folds": (1, 8),
    "backtest_horizon_days": (7, 28),
    "mc_paths": (100, 5000),
    # redistribution
    "redistribution_horizon_days": (1, 90),
    "max_transfer_km": (5, 300),
    "min_remaining_shelf_days": (0, 180),
    "max_cold_chain_hours": (0.5, 24),
    "min_transfer_packs": (1, 100),
    "opt_alpha": (0, None),
    "opt_beta": (0, None),
    "opt_gamma": (0, None),
    "opt_delta": (0, None),
    "opt_time_limit_s": (0.5, 30),
    # workflow
    "officer_approval_threshold_inr": (0, None),
    "proposal_expiry_hours": (1, 720),
    # procurement
    "default_budget_inr": (0, None),
    # network
    "road_factor": (1, 3),
    "avg_speed_kmh": (5, 120),
    # data freshness
    "stale_after_days": (1, 30),
}


def _fmt(x: float) -> str:
    return f"{x:g}"


def validate_value(key: str, value: Any) -> int | float:
    """The value to store for `key` (an EngineParams field), or ValueError with a readable message."""
    default = getattr(EngineParams(), key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{key} must be a number")
    if not math.isfinite(float(value)):
        raise ValueError(f"{key} must be a finite number")
    if isinstance(default, int):
        if float(value) != math.floor(float(value)):
            raise ValueError(f"{key} must be a whole number")
        value = int(value)
    else:
        value = float(value)
    lo, hi = RANGES.get(key, (0, None))
    if value < lo or (hi is not None and value > hi):
        allowed = f"between {_fmt(lo)} and {_fmt(hi)}" if hi is not None else f"at least {_fmt(lo)}"
        raise ValueError(f"{key} must be {allowed} (got {_fmt(value)})")
    return value


@router.get("")
def get_params(_user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Current engine parameters with their defaults and allowed ranges."""
    return {"params": params_dict(load_params(db)), "defaults": params_dict(EngineParams())}


@router.put("")
def put_params(body: dict[str, Any], user: User = Depends(require_permission("settings:manage")),
               db: Session = Depends(get_db)) -> dict[str, Any]:
    """Update engine parameters (perm settings:manage; audited); 422 and nothing saved if any value is invalid."""
    valid = {f.name for f in fields(EngineParams)}
    unknown = [k for k in body if k not in valid]
    if unknown:
        raise HTTPException(422, f"Unknown settings: {', '.join(unknown)}")
    clean: dict[str, int | float] = {}
    errors: list[str] = []
    for k, v in body.items():
        try:
            clean[k] = validate_value(k, v)
        except ValueError as e:
            errors.append(str(e))
    if errors:
        raise HTTPException(422, "Invalid settings: " + "; ".join(errors))
    before = params_dict(load_params(db))
    for k, v in clean.items():
        row = db.get(AppSetting, k)
        if row is None:
            db.add(AppSetting(key=k, value=v))
        else:
            row.value = v
    db.flush()
    after = params_dict(load_params(db))
    write_audit(db, user_id=user.id, action="SETTINGS_UPDATE", entity="settings", before=before, after=after)
    db.commit()
    return {"params": after, "defaults": params_dict(EngineParams())}
