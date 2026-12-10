"""Engine tunables and their defaults, overridable via the app_settings table."""

from __future__ import annotations

from dataclasses import asdict, dataclass, fields
from typing import Any

from sqlalchemy.orm import Session

ENGINE_VERSION = "1.0.0"


@dataclass
class EngineParams:
    """Engine tunables (days, km, INR, probabilities) with defaults; admins override them in app_settings."""

    # inventory policy
    service_level: float = 0.95
    z: float = 1.65
    review_period_days: int = 7
    facility_lead_time_days: float = 7.0  # warehouse -> facility replenishment lead time
    facility_lead_time_sd_days: float = 2.0
    # forecasting / risk
    forecast_horizon_days: int = 60
    backtest_folds: int = 4
    backtest_horizon_days: int = 14
    mc_paths: int = 1000
    # redistribution
    redistribution_horizon_days: int = 14
    max_transfer_km: float = 60.0
    min_remaining_shelf_days: int = 15
    max_cold_chain_hours: float = 4.0
    min_transfer_packs: int = 1
    opt_alpha: float = 100.0  # shortfall x VED weight
    opt_beta: float = 10.0  # expected waste
    opt_gamma: float = 1.0  # trip cost
    opt_delta: float = 5.0  # number of trips
    opt_time_limit_s: float = 5.0
    # workflow
    officer_approval_threshold_inr: float = 50000.0
    proposal_expiry_hours: int = 48
    # procurement
    default_budget_inr: float = 300000.0
    # network
    road_factor: float = 1.3
    avg_speed_kmh: float = 30.0
    # data freshness
    stale_after_days: int = 2


VED_WEIGHT = {"V": 3.0, "E": 2.0, "D": 1.0}
# Stockout-risk levels, most severe first. Two scales, never interchangeable:
LEVEL_SEVERITY = {"CRITICAL": 3, "HIGH": 2, "MEDIUM": 1, "LOW": 0}  # weight: higher = worse
LEVEL_ORDER = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}  # sort key: 0 = most severe first


def load_params(session: Session | None = None) -> EngineParams:
    """The defaults overridden by the app_settings rows (the defaults alone without a session)."""
    p = EngineParams()
    if session is None:
        return p
    from app.db.models import AppSetting  # local import to avoid cycles

    names = {f.name: f.type for f in fields(EngineParams)}
    for row in session.query(AppSetting).all():
        if row.key in names:
            cur = getattr(p, row.key)
            try:
                setattr(p, row.key, type(cur)(row.value))
            except (TypeError, ValueError):
                continue
    return p


def params_dict(p: EngineParams) -> dict[str, Any]:
    """The params as a plain JSON-able dict."""
    return asdict(p)
