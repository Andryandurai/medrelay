"""Demand generator, shared by the 365-day history and the time machine.

Daily demand ~ negative binomial with mean = base rate (facility type x facility size)
x weekday factor (low on Sundays at PHCs) x seasonal factor x outbreak multiplier.
All factors below are SIMULATED assumptions (documented in docs/DECISIONS.md).
Scenario 0 series (Facilities A/B/C x Medicines X/Y/Z) use a low-noise generator at the Scenario 0 rates
so forecasts land near them.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from functools import lru_cache
from typing import Any

import numpy as np

from app.sim import catalogue, network

TYPE_INDEX = {"DISTRICT_HOSPITAL": 0, "CHC": 1, "PHC": 2}

_WEEKDAY_RAW = {  # Monday .. Sunday
    "DISTRICT_HOSPITAL": (1.10, 1.05, 1.00, 1.00, 1.00, 0.95, 0.90),
    "CHC": (1.15, 1.05, 1.00, 1.00, 1.00, 0.95, 0.75),
    "PHC": (1.20, 1.10, 1.05, 1.05, 1.05, 0.95, 0.40),  # PHC OPD mostly closed on Sundays
}
WEEKDAY: dict[str, tuple[float, ...]] = {
    k: tuple(v / (sum(vals) / 7.0) for v in vals) for k, vals in _WEEKDAY_RAW.items()
}

# Monthly seasonal anchors (Jan..Dec), interpolated daily. Tamil Nadu north-east monsoon brings a
# fever/respiratory rise Oct-Dec; diarrhoea rises Apr-Jun; chronic and maternal demand is flat.
SEASONAL: dict[str, tuple[float, ...]] = {
    "fever": (1.10, 0.95, 0.90, 0.85, 0.85, 0.90, 0.95, 0.95, 1.00, 1.25, 1.45, 1.35),
    "diarrhoea": (0.95, 0.90, 1.00, 1.30, 1.50, 1.35, 1.00, 0.95, 0.90, 0.95, 1.00, 1.00),
    "ors": (1.05, 0.95, 1.00, 1.25, 1.45, 1.30, 1.00, 0.95, 0.95, 1.15, 1.30, 1.20),
    "flat": (1.0,) * 12,
}
_ANCHOR_DOY = (15, 46, 74, 105, 135, 166, 196, 227, 258, 288, 319, 349)

OUTBREAK_MULTIPLIER = 2.5  # +150 %
# NB size k (var = mu + mu^2/k): overdispersed but not so noisy that a +150 % outbreak is invisible
DISPERSION = {"DISTRICT_HOSPITAL": 12.0, "CHC": 8.0, "PHC": 5.0}


def season_key(med_code: str, group: str) -> str:
    """Seasonal profile of a medicine: ORS and the fever / diarrhoea groups have their own, others are flat."""
    if med_code == "ORS":
        return "ors"
    if group in ("fever", "diarrhoea"):
        return group
    return "flat"


@lru_cache(maxsize=8)
def _season_table(key: str) -> np.ndarray:
    anchors = SEASONAL[key]
    days = np.arange(1, 367, dtype=float)
    xs = np.array([a - 365 for a in _ANCHOR_DOY] + list(_ANCHOR_DOY) + [a + 365 for a in _ANCHOR_DOY], dtype=float)
    ys = np.array(list(anchors) * 3, dtype=float)
    return np.interp(days, xs, ys)


def seasonal_factor(key: str, d: date) -> float:
    """Seasonal demand multiplier of a profile on a calendar day."""
    return float(_season_table(key)[min(d.timetuple().tm_yday, 366) - 1])


def outbreak_applies(event_group: str, med_code: str, med_group: str) -> bool:
    """Fever outbreaks raise the fever group and ORS; diarrhoea outbreaks raise the diarrhoea group."""
    if event_group == "fever":
        return med_group == "fever" or med_code == "ORS"
    return med_group == event_group


@dataclass(frozen=True)
class Outbreak:
    """A simulated outbreak: dates (inclusive), affected facilities, therapeutic group and demand multiplier."""

    start: date
    end: date  # inclusive
    facility_ids: frozenset[int]
    group: str
    multiplier: float


@dataclass(frozen=True)
class SeriesProfile:
    """Demand profile of one simulated facility x medicine series: base rate (units/day), season, Scenario 0 rate."""

    facility_id: int
    medicine_id: int
    fac_code: str
    med_code: str
    fac_type: str
    group: str
    season: str
    base: float  # mean units/day before weekday / season / outbreak factors
    s0_rate: float | None  # Scenario 0 low-noise series rate (A/B/C x X/Y/Z)
    dispersion: float

    @property
    def key(self) -> tuple[int, int]:
        return (self.facility_id, self.medicine_id)


def is_stocked(fac_spec: network.FacilitySpec, med_spec: catalogue.MedicineSpec) -> bool:
    """Cold-chain medicines are stocked only where the facility has (designed) cold chain."""
    if fac_spec.type == "WAREHOUSE":
        return False
    return not med_spec.cold_chain or fac_spec.cold_chain


def build_profiles(facilities: list[Any], medicines: list[Any]) -> list[SeriesProfile]:
    """One profile per stocked (non-warehouse facility x medicine) pair, ordered by (facility id, medicine id)."""
    out: list[SeriesProfile] = []
    for f in sorted(facilities, key=lambda x: x.id):
        fs = network.SPEC_BY_CODE.get(f.code)
        if fs is None or fs.type == "WAREHOUSE":
            continue
        for m in sorted(medicines, key=lambda x: x.id):
            ms = catalogue.SPEC_BY_CODE.get(m.code)
            if ms is None or not is_stocked(fs, ms):
                continue
            s0 = None
            if ms.label and fs.label:
                s0 = catalogue.S0_RATES[ms.label][fs.label]
            out.append(
                SeriesProfile(
                    facility_id=f.id,
                    medicine_id=m.id,
                    fac_code=fs.code,
                    med_code=ms.code,
                    fac_type=fs.type,
                    group=ms.group,
                    season=season_key(ms.code, ms.group),
                    base=ms.rates[TYPE_INDEX[fs.type]] * fs.size,
                    s0_rate=s0,
                    dispersion=DISPERSION[fs.type],
                )
            )
    return out


def expected_mean(p: SeriesProfile, d: date, outbreaks: list[Outbreak] | tuple[Outbreak, ...] = ()) -> float:
    """Expected demand for one series on one day (before sampling noise)."""
    if p.s0_rate is not None:
        return p.s0_rate
    mu = p.base * WEEKDAY[p.fac_type][d.weekday()] * seasonal_factor(p.season, d)
    for ob in outbreaks:
        if (
            ob.start <= d <= ob.end
            and p.facility_id in ob.facility_ids
            and outbreak_applies(ob.group, p.med_code, p.group)
        ):
            mu *= ob.multiplier
    return mu


def expected_means(
    p: SeriesProfile, days: list[date], outbreaks: list[Outbreak] | tuple[Outbreak, ...] = ()
) -> np.ndarray:
    """Expected daily demand of a series on each day (see expected_mean)."""
    return np.array([expected_mean(p, d, outbreaks) for d in days], dtype=float)


def sample_nb(rng: np.random.Generator, mu: np.ndarray, k: np.ndarray | float) -> np.ndarray:
    """Negative-binomial draws with mean mu and dispersion k (0 where mu is 0)."""
    mu = np.maximum(np.asarray(mu, dtype=float), 0.0)
    k_arr = np.broadcast_to(np.asarray(k, dtype=float), mu.shape)
    p = k_arr / (k_arr + mu)
    out = rng.negative_binomial(k_arr, np.clip(p, 1e-9, 1.0))
    return np.where(mu > 0, out, 0).astype(np.int64)


def sample_low_noise(rng: np.random.Generator, rate: float, n: int) -> np.ndarray:
    """Low-variance counts with mean `rate`: floor(rate) + Bernoulli(frac), plus a symmetric +/-1 jitter."""
    base = int(np.floor(rate))
    frac = rate - base
    u = rng.random(n)
    v = rng.random(n)
    vals = base + (u < frac).astype(np.int64)
    plus = v < 0.12
    minus = (v >= 0.12) & (v < 0.24) & (vals > 0)
    return (vals + plus.astype(np.int64) - minus.astype(np.int64)).astype(np.int64)


def sample_day(
    rng: np.random.Generator,
    profiles: list[SeriesProfile],
    d: date,
    outbreaks: list[Outbreak] | tuple[Outbreak, ...] = (),
) -> np.ndarray:
    """Demand for every profile on one day (time machine). Deterministic given the rng."""
    mus = np.array([expected_mean(p, d, outbreaks) for p in profiles], dtype=float)
    ks = np.array([p.dispersion for p in profiles], dtype=float)
    nb = sample_nb(rng, mus, ks) if len(profiles) else np.zeros(0, dtype=np.int64)
    out = nb.copy()
    for i, p in enumerate(profiles):
        if p.s0_rate is not None:
            out[i] = int(sample_low_noise(rng, p.s0_rate, 1)[0])
    return out


def date_range(start: date, n: int) -> list[date]:
    """n consecutive days starting at start."""
    return [start + timedelta(days=i) for i in range(n)]
