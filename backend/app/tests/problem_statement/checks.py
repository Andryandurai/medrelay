"""Executable problem-statement traceability matrix (docs/PROBLEM-STATEMENT-COVERAGE.md).

Each ``check_*`` function verifies one MET row of the matrix against a freshly seeded database and
returns a ``Result`` with the measured evidence numbers and the list of failed expectations. Every
check works on its own copy of the seed file, so checks never influence each other. The same
functions back the pytest tests in this folder and ``scripts/verify_problem_statement.py``.

All data is SIMULATED (the seeded district network; Scenario 0 = the problem statement's own
A/B/C x X/Y/Z example). No API key is used, so explanations are template text. Importing this module
imports the FastAPI app: set DATABASE_URL / SEED_DB_PATH / DEMO_MODE in the environment first
(``app/tests/conftest.py`` and the verify script do that).
"""

from __future__ import annotations

import shutil
import traceback
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any, TypeVar

from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select, update
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import REPO_DIR, get_settings
from app.core.security import create_token
from app.db.models import (
    Base,
    Batch,
    ConsumptionDaily,
    Facility,
    LeadTime,
    Medicine,
    PurchaseSuggestion,
    Route,
    SimState,
    StockLedger,
    Supplier,
    Surplus,
    TransferProposal,
    User,
    Vehicle,
)
from app.db.session import get_db, make_engine
from app.engines import procurement
from app.engines.explain import numeric_guard
from app.engines.params import load_params
from app.engines.pipeline import PipelineContext
from app.sim import catalogue
from app.sim.network import DISTRICT_NAME

API = "/api/v1"
ROLE_EMAILS = {
    "admin": "admin@medrelay.demo",
    "officer": "officer@medrelay.demo",
    "pharmacist_a": "pharmacist.a@medrelay.demo",
    "pharmacist_b": "pharmacist.b@medrelay.demo",
    "warehouse": "warehouse@medrelay.demo",
    "auditor": "auditor@medrelay.demo",
}
# The constraint checklist every transfer proposal carries.
CHECK_KEYS = {
    "donor_safety_stock",
    "shelf_life_on_arrival",
    "usable_before_expiry",
    "cold_chain",
    "distance",
    "min_quantity",
    "receiver_not_flooded",
}
# Scenario 0: "about 40 units" of B x X and "about 75 units" of C x Z expire unused.
EXPIRY_PLAN = {("B", "X"): {"days": 30, "qty": 100, "about": 40}, ("C", "Z"): {"days": 45, "qty": 120, "about": 75}}
FABRICATED = "9137"  # a number that appears nowhere in the seed facts (numeric-guard probe)
T = TypeVar("T")


# ---------------------------------------------------------------- result + world


@dataclass
class Result:
    key: str
    title: str
    evidence: dict[str, Any] = field(default_factory=dict)
    failures: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not self.failures

    def expect(self, cond: object, message: str) -> bool:
        ok = bool(cond)
        if not ok:
            self.failures.append(message)
        return ok


class Api:
    """Thin client: every request carries a real JWT for the role's demo user (RBAC is enforced)."""

    def __init__(self, client: TestClient, factory: sessionmaker[Session]) -> None:
        self.c = client
        self.factory = factory
        self._headers: dict[str, dict[str, str]] = {}

    def headers(self, role: str) -> dict[str, str]:
        if role not in self._headers:
            with self.factory() as s:
                u = s.scalars(select(User).where(User.email == ROLE_EMAILS[role])).one()
                self._headers[role] = {"Authorization": f"Bearer {create_token(u.id, u.role)}"}
        return self._headers[role]

    def call(self, method: str, path: str, role: str = "admin", **kw: Any) -> Any:
        return self.c.request(method, API + path, headers=self.headers(role), **kw)

    def get(self, path: str, role: str = "admin", **params: Any) -> Any:
        r = self.call("GET", path, role, params=params)
        if r.status_code != 200:
            raise AssertionError(f"GET {path} as {role}: HTTP {r.status_code} {r.text[:200]}")
        return r.json()


class World:
    """A seeded SQLite file; ``fresh()`` hands out an independent copy for each check."""

    def __init__(self, seed_path: Path, work_dir: Path) -> None:
        self.seed_path = Path(seed_path)
        self.work_dir = Path(work_dir)
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self._n = 0
        self._engines: list[Engine] = []

    def fresh(self) -> sessionmaker[Session]:
        self._n += 1
        dst = self.work_dir / f"copy-{self._n}.db"
        shutil.copyfile(self.seed_path, dst)
        eng = make_engine("sqlite:///" + dst.as_posix())
        self._engines.append(eng)
        return sessionmaker(bind=eng, expire_on_commit=False, future=True)

    @contextmanager
    def api(self, factory: sessionmaker[Session]) -> Iterator[Api]:
        from app.main import app

        def _get_db() -> Iterator[Session]:
            s = factory()
            try:
                yield s
            finally:
                s.close()

        app.dependency_overrides[get_db] = _get_db
        try:
            with TestClient(app) as c:
                yield Api(c, factory)
        finally:
            app.dependency_overrides.pop(get_db, None)

    def close(self) -> None:
        for eng in self._engines:
            eng.dispose()
        self._engines.clear()


# ---------------------------------------------------------------- helpers


class CheckError(Exception):
    """A precondition of a check is missing; `run_check` reports it as a FAIL."""


def _need(value: T | None, what: str) -> T:
    if value is None:
        raise CheckError(f"missing: {what}")
    return value


def _row(rows: list[dict[str, Any]], fl: str, ml: str) -> dict[str, Any] | None:
    """The row for Facility `fl` x Medicine `ml` (Scenario 0 labels) in a risk/expiry/inventory list."""
    return next((r for r in rows if r["facility"]["label"] == fl and r["medicine"]["label"] == ml), None)


def _props(rows: list[dict[str, Any]], ml: str, src: str, dst: str) -> list[dict[str, Any]]:
    return [
        p
        for p in rows
        if p["medicine"]["label"] == ml and p["from_facility"]["label"] == src and p["to_facility"]["label"] == dst
    ]


def _labels(s: Session) -> tuple[dict[str, Facility], dict[str, Medicine]]:
    facs = {str(f.scenario_label): f for f in s.scalars(select(Facility).where(Facility.scenario_label.is_not(None)))}
    meds = {str(m.scenario_label): m for m in s.scalars(select(Medicine).where(Medicine.scenario_label.is_not(None)))}
    return facs, meds


def _ledger_mismatches(s: Session) -> int:
    led = dict(s.execute(select(StockLedger.batch_id, func.sum(StockLedger.qty)).group_by(StockLedger.batch_id)).all())
    return sum(1 for b in s.scalars(select(Batch)) if int(led.get(b.id, 0)) != b.qty_on_hand)


def _vals(p: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {c["key"]: c.get("values") or {} for c in p["constraint_checks"]}


def _cumulative_donor_margins(props: list[dict[str, Any]]) -> dict[str, float]:
    """Per donor x medicine: stock left after ALL its proposals together, minus its safety stock.

    Each proposal's own check sees only that one transfer; several proposals can draw on the same donor
    (B sends Medicine X to four receivers), so the guarantee "a donor never drops below its safety
    stock" is checked here on the sum.
    """
    groups: dict[tuple[int, int], list[dict[str, Any]]] = {}
    for p in props:
        groups.setdefault((p["from_facility"]["id"], p["medicine"]["id"]), []).append(p)
    out: dict[str, float] = {}
    for ps in groups.values():
        v = _vals(ps[0]).get("donor_safety_stock") or {}
        left = float(v.get("on_hand_before", 0)) - float(v.get("committed_out", 0)) - sum(float(p["qty"]) for p in ps)
        out[f"{ps[0]['from_facility']['code']} x {ps[0]['medicine']['code']}"] = round(
            left - float(v.get("safety_stock", 0)), 2
        )
    return out


def _ax_stockouts(s: Session, d0: date, days: int) -> list[ConsumptionDaily]:
    facs, meds = _labels(s)
    return list(
        s.scalars(
            select(ConsumptionDaily)
            .where(
                ConsumptionDaily.facility_id == facs["A"].id,
                ConsumptionDaily.medicine_id == meds["X"].id,
                ConsumptionDaily.date >= d0,
                ConsumptionDaily.date < d0 + timedelta(days=days),
            )
            .order_by(ConsumptionDaily.date)
        )
    )


# ---------------------------------------------------------------- matrix rows


def check_example_table(world: World) -> Result:
    res = Result("EX", "Example table A/B/C x X/Y/Z reproduced exactly; expected engine output (Scenario 0)")
    f = world.fresh()
    with f() as s:
        facs, meds = _labels(s)
        table: dict[str, dict[str, int]] = {}
        for ml, row in catalogue.S0_STOCK.items():
            for fl, qty in row.items():
                got = int(
                    s.scalar(
                        select(func.coalesce(func.sum(Batch.qty_on_hand), 0)).where(
                            Batch.facility_id == facs[fl].id, Batch.medicine_id == meds[ml].id
                        )
                    )
                    or 0
                )
                table.setdefault(ml, {})[fl] = got
                res.expect(got == qty, f"{fl} x {ml}: {got} units on hand, the problem statement says {qty}")
        res.evidence["stock_table"] = table
        res.evidence["mapping"] = {
            **{fl: f"{x.name} ({x.type})" for fl, x in sorted(facs.items())},
            **{ml: f"{m.generic_name} {m.strength}" for ml, m in sorted(meds.items())},
        }
    with world.api(f) as api:
        risks = api.get("/risks", limit=1000)
        levels = {f"{fl}x{ml}": (r["level"] if (r := _row(risks, fl, ml)) else None) for ml in "XYZ" for fl in "ABC"}
        res.evidence["risk_levels"] = levels
        res.expect(levels["AxX"] == "CRITICAL", f"A x X is {levels['AxX']}, expected CRITICAL")
        res.expect(levels["BxY"] == "CRITICAL", f"B x Y is {levels['BxY']}, expected CRITICAL")
        props = api.get("/proposals", status="PROPOSED")
        found: dict[str, int] = {}
        for ml, src, dst in (("X", "B", "A"), ("Y", "A", "B"), ("Z", "C", "B")):
            ps = _props(props, ml, src, dst)
            found[f"{ml}: {src}->{dst}"] = sum(int(p["qty"]) for p in ps)
            res.expect(ps, f"no proposal {src} -> {dst} for Medicine {ml}")
        res.evidence["expected_proposals_units"] = found
        # "C's near-expiry Z proposed to B, and to A if A has need"
        if levels["AxZ"] in ("CRITICAL", "HIGH"):
            res.expect(_props(props, "Z", "C", "A"), "A needs Medicine Z but C -> A is not proposed")
        res.evidence["A_x_Z_level_(C->A_only_if_needed)"] = levels["AxZ"]
        items = api.get("/expiry", horizon=90)["items"]
        at_risk = {}
        for fl, ml in (("B", "X"), ("C", "Z")):
            r = _row(items, fl, ml)
            ok = res.expect(
                r and r["units_at_risk"] > 0 and r["value_at_risk_inr"] > 0, f"no INR at risk for {fl} x {ml}"
            )
            if ok and r:
                at_risk[f"{fl}x{ml}"] = {"units": r["units_at_risk"], "inr": r["value_at_risk_inr"]}
        res.evidence["expiry_at_risk"] = at_risk
        below = [
            p["id"]
            for p in props
            if (v := _vals(p).get("donor_safety_stock")) is not None
            and float(v.get("on_hand_after", -1)) < float(v.get("safety_stock", 0))
        ]
        res.expect(not below, f"proposals that would drop a donor below its safety stock: {below}")
        margins = _cumulative_donor_margins(props)
        res.expect(
            margins and min(margins.values()) >= 0,
            f"donors below safety stock once ALL their proposals are approved: "
            f"{ {k: v for k, v in margins.items() if v < 0} }",
        )
        res.evidence["proposals_checked_donor_safety"] = len(props)
        res.evidence["donor_margin_after_all_proposals"] = {
            k: margins[k] for k in ("CHC-01 x AMX500", "DH-01 x MET500", "PHC-01 x AML5") if k in margins
        }
    return res


def check_f1_which_and_when(world: World) -> Result:
    res = Result("F1", "Predict which medicines run out, where and when (P10-P50-P90 days, probability)")
    f = world.fresh()
    with world.api(f) as api:
        today = date.fromisoformat(api.get("/sim/state")["current_sim_date"])
        risks = api.get("/risks", limit=1000)
        metrics = api.get("/models/metrics")
        res.expect(len(risks) == metrics["n_series"], f"{len(risks)} risk rows for {metrics['n_series']} series")
        res.expect(risks and risks[0]["level"] == "CRITICAL", "the top-ranked risk is not CRITICAL")
        for fl, ml in (("A", "X"), ("B", "Y")):
            r = _row(risks, fl, ml)
            if not res.expect(r, f"no risk row for {fl} x {ml}") or r is None:
                continue
            res.evidence[f"{fl}x{ml}"] = {
                k: r[k]
                for k in (
                    "level",
                    "on_hand",
                    "daily_p50",
                    "days_of_cover",
                    "days_p10",
                    "days_p50",
                    "days_p90",
                    "p_stockout_7d",
                    "p_stockout_14d",
                    "stockout_date_p50",
                    "lead_time_days",
                )
            }
            res.expect(r["level"] == "CRITICAL", f"{fl} x {ml} is {r['level']}")
            p10, p50, p90 = r["days_p10"], r["days_p50"], r["days_p90"]
            if res.expect(None not in (p10, p50, p90), f"{fl} x {ml}: no stockout range"):
                res.expect(3 <= p50 <= 5, f"{fl} x {ml}: P50 stockout in {p50} days; the statement implies about 4")
                res.expect(p10 <= p50 <= p90, f"{fl} x {ml}: P10 <= P50 <= P90 violated ({p10}, {p50}, {p90})")
                res.expect(
                    r["stockout_date_p50"] == (today + timedelta(days=round(p50))).isoformat(),
                    f"{fl} x {ml}: stockout date is not today + P50",
                )
            res.expect(r["p_stockout_7d"] >= 0.5, f"{fl} x {ml}: P(stockout within 7 days) = {r['p_stockout_7d']}")
        lv = Counter(r["level"] for r in risks)
        res.evidence["network"] = {
            "series_scored": len(risks),
            **dict(sorted(lv.items())),
            "top_ranked": f"{risks[0]['facility']['code']} x {risks[0]['medicine']['code']}",
        }
        ax = _row(risks, "A", "X")
        alerts = api.get("/alerts", limit=200)
        ax_alert = next(
            (
                a
                for a in alerts
                if ax
                and a["type"] == "STOCKOUT_RISK"
                and a["severity"] == "CRITICAL"
                and a["facility"]
                and a["facility"]["id"] == ax["facility"]["id"]
                and a["medicine"]
                and a["medicine"]["id"] == ax["medicine"]["id"]
            ),
            None,
        )
        res.expect(ax_alert, "no CRITICAL stock-out alert for A x X")
        res.evidence["AxX_alert"] = ax_alert["message"] if ax_alert else None
        res.evidence["alerts_by_type"] = dict(Counter(a["type"] for a in alerts))
        if ax:
            fc = api.get(f"/forecasts/{ax['facility']['id']}/{ax['medicine']['id']}")
            band_ok = all(p["p10"] <= p["p50"] <= p["p90"] for p in fc["forecast"])
            res.expect(len(fc["forecast"]) == 60 and band_ok, "A x X: no ordered 60-day P10/P50/P90 forecast")
            res.expect(len(fc["history"]) >= 90, "A x X: forecast page has under 90 days of history")
            model = fc["model"] or {}
            res.expect(
                model.get("mase") is not None and model.get("p90_coverage") is not None, "A x X: no backtest metrics"
            )
            res.evidence["AxX_model"] = {
                k: model.get(k)
                for k in ("name", "demand_class", "mase", "wape", "p90_coverage", "beats_naive", "trend_pct")
            }
        res.evidence["network_backtest"] = {
            k: metrics.get(k)
            for k in ("n_series", "share_beating_naive", "median_mase", "mean_wape", "mean_p90_coverage")
        }
    return res


def check_f2_expiry(world: World) -> Result:
    res = Result("F2", "Near-expiry stock found (FEFO), valued in INR, with an action and a receiver")
    f = world.fresh()
    with world.api(f) as api:
        ex = api.get("/expiry", horizon=90)
        items = ex["items"]
        meds = {m["id"]: m for m in api.get("/medicines")}
        props = api.get("/proposals", status="PROPOSED")
        for (fl, ml), plan in EXPIRY_PLAN.items():
            r = _row(items, fl, ml)
            if not res.expect(r, f"{fl} x {ml}: no expiry row") or r is None:
                continue
            cost = float(meds[r["medicine"]["id"]]["unit_cost_inr"])
            res.evidence[f"{fl}x{ml}"] = {
                **{
                    k: r[k]
                    for k in (
                        "lot_no",
                        "days_to_expiry",
                        "qty_on_hand",
                        "expected_consumed_before_expiry",
                        "units_at_risk",
                        "value_at_risk_inr",
                        "action",
                    )
                },
                "unit_cost_inr": cost,
                "plan_says_about": plan["about"],
            }
            res.expect(
                r["days_to_expiry"] == plan["days"] and r["qty_on_hand"] == plan["qty"],
                f"{fl} x {ml}: batch is not {plan['qty']} units expiring in {plan['days']} days",
            )
            res.expect(
                abs(r["units_at_risk"] - plan["about"]) <= 0.25 * plan["about"],
                f"{fl} x {ml}: {r['units_at_risk']} units at risk; the plan says about {plan['about']}",
            )
            res.expect(
                abs(r["value_at_risk_inr"] - round(r["units_at_risk"] * cost, 2)) < 0.011,
                f"{fl} x {ml}: INR at risk is not units x unit cost",
            )
            res.expect(
                abs(r["expected_consumed_before_expiry"] + r["units_at_risk"] - r["qty_on_hand"]) <= 1,
                f"{fl} x {ml}: consumed before expiry + at risk != on hand",
            )
            res.expect(r["action"] == "TRANSFER", f"{fl} x {ml}: action {r['action']}, expected TRANSFER")
            ps = [p for p in props if p["batch"] and p["batch"]["lot_no"] == r["lot_no"]]
            res.expect(ps, f"{fl} x {ml}: the near-expiry batch has no receiver proposed")
            res.evidence[f"{fl}x{ml}_receivers"] = {
                "proposals": len(ps),
                "units": sum(int(p["qty"]) for p in ps),
                "waste_avoided_inr": round(sum(float(p["waste_avoided_inr"]) for p in ps), 2),
                "receivers": sorted(p["to_facility"]["code"] for p in ps),
            }
            e = api.get(f"/explanations/expiry/{r['id']}")
            res.expect(
                any(a["type"] == "OPEN_PROPOSAL" for a in e["recommended_actions"]),
                f"{fl} x {ml}: the expiry explanation does not point to a transfer",
            )
        bad = [r["id"] for r in items if not 0 <= r["units_at_risk"] <= r["qty_on_hand"]]
        res.expect(not bad, f"expiry rows with units at risk outside [0, on hand]: {bad}")
        # "recommend inventory actions": every batch that will waste units gets an action
        at_risk = [r for r in items if r["units_at_risk"] > 0]
        silent = [r["id"] for r in at_risk if r["action"] == "NONE"]
        res.expect(not silent, f"batches with units at risk but no recommended action: {silent}")
        res.expect(
            abs(sum(r["value_at_risk_inr"] for r in items) - ex["total_value_at_risk_inr"]) < 0.05,
            "total INR at risk != sum of the rows",
        )
        res.evidence["network"] = {
            "batches_at_risk": len(items),
            "batches_with_units_at_risk": len(at_risk),
            "units_at_risk": ex["total_units_at_risk"],
            "value_at_risk_inr": ex["total_value_at_risk_inr"],
            "value_at_risk_30d_inr": ex["value_at_risk_30d_inr"],
            "actions": dict(Counter(r["action"] for r in items)),
        }
    return res


def check_f3_constraints(world: World) -> Result:
    res = Result("F3", "Surplus matched to predicted shortages; expiry and transport constraints on every proposal")
    f = world.fresh()
    with world.api(f) as api:
        props = api.get("/proposals", status="PROPOSED")
        res.expect(props, "no proposals")
        numeric_bad: list[int] = []
        margins: list[float] = []
        shelf: list[float] = []
        dist: list[float] = []
        for p in props:
            v = _vals(p)
            missing = CHECK_KEYS - set(v)
            res.expect(not missing, f"proposal {p['id']} misses checks {sorted(missing)}")
            res.expect(
                p["all_passed"] and all(c["passed"] for c in p["constraint_checks"]),
                f"proposal {p['id']} has a failed check",
            )
            if missing:
                continue
            try:
                ds, sl, ub = v["donor_safety_stock"], v["shelf_life_on_arrival"], v["usable_before_expiry"]
                dd, mq, rf = v["distance"], v["min_quantity"], v["receiver_not_flooded"]
                q = int(p["qty"])
                ok = (
                    ds["on_hand_after"] >= ds["safety_stock"]
                    and sl["remaining_on_arrival"] >= sl["min_remaining_shelf_days"]
                    and q <= ub["max_usable_units"]
                    and dd["distance_km"] <= dd["max_transfer_km"]
                    and dd["route_available"] is True
                    and q >= mq["min_qty"]
                    and q <= rf["need"] + rf["buffer"]
                )
                margins.append(float(ds["on_hand_after"]) - float(ds["safety_stock"]))
                shelf.append(float(sl["remaining_on_arrival"]))
                dist.append(float(dd["distance_km"]))
            except (KeyError, TypeError):
                ok = False
            if not ok:
                numeric_bad.append(p["id"])
        res.expect(not numeric_bad, f"proposals whose check VALUES break a constraint: {numeric_bad}")
        cum = _cumulative_donor_margins(props)
        res.expect(
            cum and min(cum.values()) >= 0,
            f"donors below safety stock after all their proposals: { {k: v for k, v in cum.items() if v < 0} }",
        )
        res.evidence["proposals"] = len(props)
        res.evidence["donor_medicine_pairs"] = len(cum)
        res.evidence["min_donor_margin_after_all_its_proposals_units"] = min(cum.values()) if cum else None
        res.evidence["checks_verified_from_values"] = 7 * (len(props) - len(numeric_bad))
        res.evidence["solver"] = dict(Counter(p["solver"] for p in props))
        res.evidence["max_proposal_value_inr"] = max((float(p["value_inr"]) for p in props), default=0.0)
        with f() as s:
            run_id = s.get(SimState, 1).latest_run_id  # type: ignore[union-attr]
            res.evidence["surplus_rows"] = int(
                s.scalar(select(func.count()).select_from(Surplus).where(Surplus.run_id == run_id)) or 0
            )
            res.evidence["surplus_units"] = int(
                s.scalar(select(func.coalesce(func.sum(Surplus.shareable_units), 0)).where(Surplus.run_id == run_id))
                or 0
            )
        if margins:
            res.evidence["min_donor_margin_over_safety_stock_units"] = round(min(margins), 1)
            res.evidence["min_shelf_life_on_arrival_days"] = min(shelf)
            res.evidence["max_distance_km"] = max(dist)
        ba = _props(props, "X", "B", "A")
        if res.expect(ba, "no B -> A proposal for Medicine X"):
            p = ba[0]
            with f() as s:
                facs, meds = _labels(s)
                soonest = s.scalar(
                    select(func.min(Batch.expiry_date)).where(
                        Batch.facility_id == facs["B"].id, Batch.medicine_id == meds["X"].id, Batch.qty_on_hand > 0
                    )
                )
            res.expect(
                soonest is not None and p["batch"] and p["batch"]["expiry_date"] == soonest.isoformat(),
                "B -> A does not use B's soonest-expiring batch",
            )
            res.evidence["BtoA_X"] = {
                "qty": p["qty"],
                "batch": p["batch"]["lot_no"] if p["batch"] else None,
                "batch_days_to_expiry": p["batch"]["days_to_expiry"] if p["batch"] else None,
                "distance_km": p["distance_km"],
                "travel_minutes": p["travel_minutes"],
            }
            too_much = int(_vals(p)["donor_safety_stock"]["on_hand_before"])
            chk = api.get(f"/proposals/{p['id']}/check", qty=too_much)
            failed = sorted(c["key"] for c in chk["checks"] if not c["passed"])
            res.expect(
                not chk["all_passed"] and "donor_safety_stock" in failed,
                f"live re-check of {too_much} units did not fail on donor safety stock",
            )
            r = api.call("PATCH", f"/proposals/{p['id']}", role="officer", json={"qty": too_much})
            res.expect(r.status_code == 409, f"editing to {too_much} units returned HTTP {r.status_code}, expected 409")
            res.expect(api.get(f"/proposals/{p['id']}")["qty"] == p["qty"], "a refused edit changed the quantity")
            res.evidence["live_recheck_all_of_B_stock"] = {
                "qty": too_much,
                "failed_checks": failed,
                "edit_http": r.status_code,
            }
    return res


def check_f4_procurement(world: World) -> Result:
    res = Result("F4", "Procurement from demand, stock and lead time (max-min); runs after redistribution")
    f = world.fresh()
    with world.api(f) as api:
        run = api.get("/engine/runs", limit=1)[0]
        steps = [st["name"] for st in run["steps"]]
        res.expect(
            "optimise" in steps and "procure" in steps and steps.index("optimise") < steps.index("procure"),
            f"pipeline order {steps}: procurement must run after the optimiser",
        )
        not_ok = [st["name"] for st in run["steps"] if st["status"] != "ok"]
        res.expect(run["status"] == "OK" and not not_ok, f"engine run {run['status']}; steps not ok: {not_ok}")
        res.evidence["engine_run"] = {
            "status": run["status"],
            "steps_ok": f"{len(steps) - len(not_ok)}/{len(steps)}",
            "duration_ms": run["duration_ms"],
        }
        summary: dict[str, Any] = next((st["summary"] for st in run["steps"] if st["name"] == "procure"), {})
        res.expect(summary.get("transfer_covered_units", 0) > 0, "no units of need covered by transfers")
        params = api.get("/settings")["params"]
        sug = api.get("/procurement/suggestions")
        meds = {m["id"]: m for m in api.get("/medicines")}
        bad = []
        for it in sug["items"]:
            lead, mean, ss = it["lead_time_days"], it["mean_daily"], it["safety_stock"]
            ok = (
                abs(it["reorder_point"] - (mean * lead + ss)) <= 0.05
                and abs(it["max_level"] - (mean * (lead + params["review_period_days"]) + ss)) <= 0.05
                and it["qty"] > 0
                and it["qty"] % int(meds[it["medicine"]["id"]]["pack_size"]) == 0
                and it["projected_position"] < it["reorder_point"]
                and it["projected_position"] + it["qty"] >= it["max_level"] - 1e-6
            )
            if not ok:
                bad.append(it["id"])
        res.expect(not bad, f"suggestions that break min = mean x L + SS / max = mean x (L + R) + SS: {bad}")
        ved = [meds[it["medicine"]["id"]]["ved_class"] for it in sorted(sug["items"], key=lambda i: i["priority"])]
        res.expect(ved == sorted(ved, key="VED".index), "budget priority is not V -> E -> D")
        res.evidence["pipeline_order"] = " > ".join(steps)
        res.evidence["procure_step"] = summary
        res.evidence["suggestions"] = {
            "items": len(sug["items"]),
            "total_required_inr": sug["total_required_inr"],
            "budget_inr": sug["budget_inr"],
            "lead_time_days": sorted({it["lead_time_days"] for it in sug["items"]}),
            "z": params["z"],
            "review_period_days": params["review_period_days"],
        }
    # Counterfactual on another copy: the same run's procurement step WITHOUT the proposed transfers.
    g = world.fresh()
    with g() as s:
        state = _need(s.get(SimState, 1), "sim_state row")
        run_id = _need(state.latest_run_id, "latest engine run")
        facs, meds_ = _labels(s)
        keys = (("A", "X"), ("B", "Y"), ("B", "Z"))

        def snapshot() -> tuple[dict[str, int], int]:
            rows = list(s.scalars(select(PurchaseSuggestion).where(PurchaseSuggestion.run_id == run_id)))
            per = {
                f"{fl}x{ml}": sum(
                    int(x.qty) for x in rows if x.facility_id == facs[fl].id and x.medicine_id == meds_[ml].id
                )
                for fl, ml in keys
            }
            return per, sum(int(x.qty) for x in rows)

        with_t, total_with = snapshot()
        s.execute(
            update(TransferProposal)
            .where(TransferProposal.run_id == run_id, TransferProposal.status == "PROPOSED")
            .values(status="SUPERSEDED")
        )
        ctx = PipelineContext(
            session=s, run_id=run_id, sim_date=state.current_sim_date, params=load_params(s), trigger="what-if"
        )
        procurement.run_step(ctx)
        s.flush()
        without_t, total_without = snapshot()
        s.rollback()
    for k in ("AxX", "BxY"):
        res.expect(
            without_t[k] > with_t[k],
            f"{k}: purchase without transfers {without_t[k]} is not above with transfers {with_t[k]}",
        )
    res.expect(total_without > total_with, "transfers did not reduce the purchased units")
    res.evidence["purchase_units_with_vs_without_transfers"] = {
        k: {"with": with_t[k], "without": without_t[k]} for k in with_t
    } | {"network_total": {"with": total_with, "without": total_without}}
    return res


def check_f5_explanations(world: World) -> Result:
    res = Result("F5", "Explain why, which facilities are affected, which action reduces the risk")
    f = world.fresh()
    with world.api(f) as api:
        risks = api.get("/risks", limit=1000)
        props = api.get("/proposals", status="PROPOSED")
        items = api.get("/expiry", horizon=90)["items"]
        ax = _row(risks, "A", "X")
        ba = _props(props, "X", "B", "A")
        if not (res.expect(ax, "no A x X risk") and res.expect(ba, "no B -> A proposal")) or ax is None:
            return res
        e = api.get(f"/explanations/risk/{ax['id']}", lang="en")
        res.expect(e["method"] == "TEMPLATE", f"method {e['method']} without an API key")
        drivers = {d["key"]: d["value"] for d in e["drivers"]}
        res.expect(
            {"days_of_cover", "p_stockout_7d", "days_p50", "lead_time"} <= set(drivers),
            f"why: drivers {sorted(drivers)}",
        )
        affected = sorted(x["label"] or x["code"] for x in e["affected_facilities"])
        res.expect({"A", "B"} <= set(affected), f"who: affected facilities {affected} do not name A and donor B")
        acts = e["recommended_actions"]
        res.expect(
            any(a["type"] == "OPEN_PROPOSAL" and str(a["target_id"]) == str(ba[0]["id"]) for a in acts),
            "what: the recommended action is not the B -> A transfer",
        )
        g = numeric_guard.check(e["text"], e["facts"])
        res.expect(g.ok, f"template text has numbers that are not in the facts: {g.unknown}")
        fake = numeric_guard.check(e["text"] + f" About {FABRICATED} capsules are missing.", e["facts"])
        res.expect(not fake.ok and FABRICATED in fake.unknown, "the numeric guard accepted a fabricated number")
        res.evidence["AxX_why"] = {
            "headline": e["headline"],
            "drivers": drivers,
            "affected": affected,
            "actions": [f"{a['type']}:{a['target_id']}" for a in acts],
            "numbers_in_text": len(g.numbers),
            "guard_ok": g.ok,
            "fabricated_number_rejected": not fake.ok,
        }
        langs = {}
        for lang in ("ta", "hi"):
            t = api.get(f"/explanations/risk/{ax['id']}", lang=lang)
            langs[lang] = t["lang"] == lang and any(ord(ch) > 0x900 for ch in t["text"])
            res.expect(langs[lang], f"no {lang} explanation text")
        res.evidence["languages"] = {"en": True, **langs}
        subjects = (
            [("risk", r["id"]) for r in risks if r["level"] in ("CRITICAL", "HIGH")]
            + [("proposal", p["id"]) for p in props]
            + [("expiry", r["id"]) for r in items]
        )
        failed = []
        for st, sid in subjects:
            r = api.call("GET", f"/explanations/{st}/{sid}", params={"lang": "en"})
            if r.status_code != 200 or not numeric_guard.check(r.json()["text"], r.json()["facts"]).ok:
                failed.append(f"{st}/{sid}")
        res.expect(not failed, f"subjects without a guarded explanation: {failed[:10]}")
        res.evidence["explained_subjects_guard_ok"] = f"{len(subjects) - len(failed)}/{len(subjects)}"
        b = api.get("/briefing", lang="en")
        res.expect(b["items"] and b["items"][0]["severity"] == "CRITICAL", "briefing does not start with a CRITICAL")
        res.evidence["briefing"] = {
            "method": b["method"],
            "headline": b["headline"],
            "first_item": b["items"][0]["title"] if b["items"] else None,
        }
    return res


def check_human_in_the_loop(world: World) -> Result:
    res = Result("HITL", "Proposals go to authorised personnel: role-checked approve/dispatch/receive, audited")
    f = world.fresh()
    with f() as s:
        statuses = Counter(st for (st,) in s.execute(select(TransferProposal.status)))
        approved_by = s.scalar(
            select(func.count()).select_from(TransferProposal).where(TransferProposal.approved_by.is_not(None))
        )
    res.expect(set(statuses) == {"PROPOSED"} and approved_by == 0, f"engine output is not proposals only: {statuses}")
    res.evidence["engine_output_statuses"] = dict(statuses)
    with world.api(f) as api:
        props = api.get("/proposals", status="PROPOSED")
        ba = _props(props, "X", "B", "A")
        if not res.expect(ba, "no B -> A proposal"):
            return res
        pid = ba[0]["id"]
        matrix: dict[str, int] = {}
        for role in ("pharmacist_a", "pharmacist_b", "warehouse", "auditor"):
            matrix[f"approve:{role}"] = api.call("POST", f"/proposals/{pid}/approve", role).status_code
            res.expect(matrix[f"approve:{role}"] == 403, f"{role} could approve (HTTP {matrix[f'approve:{role}']})")
        other = next(p for p in props if p["id"] != pid)
        matrix["reject_without_reason:officer"] = api.call(
            "POST", f"/proposals/{other['id']}/reject", "officer", json={"reason": " "}
        ).status_code
        res.expect(matrix["reject_without_reason:officer"] == 422, "a reject without a reason was accepted")
        matrix["approve:officer"] = api.call("POST", f"/proposals/{pid}/approve", "officer").status_code
        res.expect(matrix["approve:officer"] == 200, "the officer could not approve")
        matrix["dispatch:pharmacist_a"] = api.call("POST", f"/transfers/{pid}/dispatch", "pharmacist_a").status_code
        res.expect(matrix["dispatch:pharmacist_a"] == 403, "the receiver could dispatch the donor's stock")
        matrix["dispatch:pharmacist_b"] = api.call("POST", f"/transfers/{pid}/dispatch", "pharmacist_b").status_code
        res.expect(matrix["dispatch:pharmacist_b"] == 200, "the donor pharmacist could not dispatch")
        matrix["receive:pharmacist_b"] = api.call(
            "POST", f"/transfers/{pid}/receive", "pharmacist_b", json={}
        ).status_code
        res.expect(matrix["receive:pharmacist_b"] == 403, "the donor could confirm the receiver's receipt")
        matrix["receive:pharmacist_a"] = api.call(
            "POST", f"/transfers/{pid}/receive", "pharmacist_a", json={}
        ).status_code
        res.expect(matrix["receive:pharmacist_a"] == 200, "the receiving pharmacist could not confirm receipt")
        res.evidence["http_by_action_and_role"] = matrix
        final = api.get(f"/proposals/{pid}")
        res.expect(
            final["status"] == "CLOSED" and final["received_qty"] == final["qty"],
            f"transfer ended {final['status']} with {final['received_qty']} received",
        )
        trail = api.get("/audit", role="auditor", entity="transfer_proposal", entity_id=str(pid))
        actions = [a["action"] for a in sorted(trail, key=lambda a: a["id"])]
        expected = [
            "proposal.approve",
            "transfer.dispatch",
            "transfer.in_transit",
            "transfer.receive",
            "transfer.close",
        ]
        res.expect(actions == expected, f"audit trail {actions}, expected {expected}")
        who = {a["action"]: a["user_name"] for a in trail}
        res.evidence["audit_trail"] = [f"{a} by {who.get(a)}" for a in actions]
        pdf = api.call("GET", f"/transfers/{pid}/note.pdf", "officer")
        res.expect(pdf.status_code == 200 and pdf.content[:4] == b"%PDF", "no transfer note PDF")
        res.evidence["transfer_note_pdf_bytes"] = len(pdf.content)
        verify = api.get("/audit/verify", role="auditor")
        res.expect(verify["ok"] is True, "the audit hash chain does not verify")
        res.evidence["audit_chain"] = {"ok": verify["ok"], "checked": verify["checked"]}
    with f() as s:
        res.expect(_ledger_mismatches(s) == 0, "ledger does not reconcile after the transfer")
    return res


def check_prevents_shortage(world: World) -> Result:
    res = Result("PREVENT", "Prevents the shortage before it happens: time machine +7 days, with vs without approval")
    out: dict[str, dict[str, Any]] = {}
    predicted: dict[str, Any] = {}
    for approve in (False, True):
        f = world.fresh()
        with world.api(f) as api:
            d0 = date.fromisoformat(api.get("/sim/state")["current_sim_date"])
            risks = api.get("/risks", limit=1000)
            ax = _need(_row(risks, "A", "X"), "risk row A x X")
            predicted = {
                "days_p10": ax["days_p10"],
                "days_p50": ax["days_p50"],
                "days_p90": ax["days_p90"],
                "stockout_date_p50": ax["stockout_date_p50"],
            }
            pid = None
            if approve:
                pid = _props(api.get("/proposals", status="PROPOSED"), "X", "B", "A")[0]["id"]
                res.expect(
                    api.call("POST", f"/proposals/{pid}/approve", "officer").status_code == 200, "approve failed"
                )
                res.expect(
                    api.call("POST", f"/transfers/{pid}/dispatch", "pharmacist_b").status_code == 200, "dispatch failed"
                )
            r = api.call("POST", "/sim/advance", "admin", params={"days": 7})
            res.expect(r.status_code == 200, f"advance returned HTTP {r.status_code}")
            after = _row(api.get("/risks", limit=1000), "A", "X") or {}
            with f() as s:
                rows = _ax_stockouts(s, d0, 7)
                approvals = s.scalar(
                    select(func.count()).select_from(TransferProposal).where(TransferProposal.approved_by.is_not(None))
                )
                expired = s.scalar(
                    select(func.count())
                    .select_from(TransferProposal)
                    .where(TransferProposal.status == "EXPIRED_PROPOSAL")
                )
            out_days = [x for x in rows if x.stockout_flag]
            n_crit = sum(1 for x in api.get("/risks", limit=1000) if x["level"] == "CRITICAL")
            out["with_approval" if approve else "without_action"] = {
                "days_simulated": len(rows),
                "AxX_stockout_days": len(out_days),
                "AxX_unmet_units": sum(int(x.unmet_qty) for x in rows),
                "first_stockout": out_days[0].date.isoformat() if out_days else None,
                "AxX_level_after": after.get("level"),
                "AxX_on_hand_after": after.get("on_hand"),
                "network_critical_after": n_crit,
                "approved_by_a_human": approvals,
                "proposals_expired_unapproved": expired,
                **({"transfer": f"#{pid} {api.get(f'/proposals/{pid}')['status']}"} if pid else {}),
            }
            res.expect(len(rows) == 7, f"{len(rows)} simulated days for A x X, expected 7")
    wo, wi = out["without_action"], out["with_approval"]
    res.expect(wo["AxX_stockout_days"] >= 1, "without action A x X did not stock out: nothing was prevented")
    res.expect(
        wi["AxX_stockout_days"] == 0,
        f"with the approved transfer A x X still stocked out {wi['AxX_stockout_days']} days",
    )
    res.expect(wo["approved_by_a_human"] == 0, "something was approved without a human")
    res.expect(wi["AxX_level_after"] != "CRITICAL", "A x X is still CRITICAL after the transfer arrived")
    if wo["first_stockout"] and predicted.get("days_p10") is not None and predicted.get("days_p90") is not None:
        d0 = date.fromisoformat(predicted["stockout_date_p50"]) - timedelta(days=round(predicted["days_p50"]))
        lag = (date.fromisoformat(wo["first_stockout"]) - d0).days
        res.expect(
            predicted["days_p10"] <= lag <= predicted["days_p90"],
            f"first real stockout after {lag} days is outside the predicted P10-P90 range",
        )
        res.evidence["prediction_came_true"] = {
            **predicted,
            "actual_first_stockout": wo["first_stockout"],
            "actual_days": lag,
        }
    res.evidence.update(out)
    return res


def check_impact(world: World) -> Result:
    res = Result("IMPACT", "Proactive beats reactive: 90-day impact replay, three policies, same seed (simulation)")
    f = world.fresh()
    with world.api(f) as api:
        r = api.call("POST", "/sim/impact", "admin", params={"days": 90, "replications": 1})
        if not res.expect(r.status_code == 200, f"impact returned HTTP {r.status_code}"):
            return res
        j = r.json()
        res.expect("simulat" in j["label"].lower(), f"impact label {j['label']!r} does not say simulation")
        k = {p["key"]: p["kpis"] for p in j["policies"]}
        res.expect(set(k) == {"REACTIVE", "STATIC_MAXMIN", "MEDRELAY"}, f"policies {sorted(k)}")
        if set(k) == {"REACTIVE", "STATIC_MAXMIN", "MEDRELAY"}:
            m, rx, st = k["MEDRELAY"], k["REACTIVE"], k["STATIC_MAXMIN"]
            res.expect(
                m["stockout_days"] < rx["stockout_days"] and m["stockout_days"] <= st["stockout_days"],
                "MedRelay does not have the fewest stock-out days",
            )
            res.expect(m["unmet_units"] < rx["unmet_units"], "MedRelay does not leave fewer units unmet")
            res.expect(m["units_expired"] <= rx["units_expired"], "MedRelay expires more units than reactive")
        res.evidence["label"] = j["label"]
        res.evidence["window"] = f"{j.get('start_date')} .. {j.get('end_date')} ({j['days']} days, seed {j['seed']})"
        res.evidence["kpis"] = k
    return res


def check_visibility(world: World) -> Result:
    res = Result("VIS", "Network-wide visibility: availability finder, inventory, freshness, computed KPIs, uploads")
    f = world.fresh()
    with world.api(f) as api:
        facs = api.get("/facilities")
        res.expect(
            len(facs) == 13 and all(x["freshness"] in ("OK", "STALE") for x in facs), "facility list lacks freshness"
        )
        res.evidence["facilities"] = {"count": len(facs), "freshness": dict(Counter(x["freshness"] for x in facs))}
        quality = api.get("/quality/summary")
        res.evidence["data_quality_summary"] = {k: v for k, v in quality.items() if not isinstance(v, list | dict)}
        risks = api.get("/risks", limit=1000)
        ax = _need(_row(risks, "A", "X"), "risk row A x X")
        av = api.get("/availability", medicine_id=ax["medicine"]["id"], near_facility_id=ax["facility"]["id"])
        mins = [a["travel_minutes"] for a in av]
        res.expect(mins == sorted(mins), "availability is not sorted by travel time")
        shareable = [a for a in av if a["shareable_units"] > 0]
        res.expect(
            shareable and shareable[0]["facility"]["label"] == "B",
            "the nearest facility with shareable Medicine X is not B",
        )
        res.evidence["availability_X_near_A"] = [
            f"{a['facility']['code']}{'(' + a['facility']['label'] + ')' if a['facility']['label'] else ''}: "
            f"{a['shareable_units']} shareable, {a['distance_km']} km, {a['travel_minutes']} min"
            for a in av[:4]
        ]
        inv = api.get("/inventory", medicine_id=ax["medicine"]["id"])
        res.expect(len({r["facility"]["id"] for r in inv}) >= 12, "inventory does not cover the network")
        b_inv = _row(inv, "B", "X")
        res.expect(b_inv and b_inv["on_hand"] == 100, "officer cannot see B's 100 units of X")
        # Scoped view: pharmacist A sees other facilities only as shareable stock.
        b_id = b_inv["facility"]["id"] if b_inv else 0
        scoped = api.call("GET", "/inventory", "pharmacist_a", params={"facility_id": b_id}).status_code
        finder = api.call(
            "GET",
            "/availability",
            "pharmacist_a",
            params={"medicine_id": ax["medicine"]["id"], "near_facility_id": ax["facility"]["id"]},
        )
        res.expect(scoped == 403 and finder.status_code == 200, "pharmacist scope is not enforced as designed")
        res.evidence["pharmacist_A_scope"] = {"inventory_of_B": scoped, "availability_finder": finder.status_code}
        kp = api.get("/dashboard/summary")["kpis"]
        props = api.get("/proposals", status="PROPOSED")
        ex = api.get("/expiry", horizon=90)
        recompute = {
            "critical_medicines": sum(1 for r in risks if r["level"] == "CRITICAL"),
            "facilities_at_risk": len({r["facility"]["id"] for r in risks if r["level"] in ("CRITICAL", "HIGH")}),
            "pending_approvals": len(props),
            "expiry_value_30d_inr": ex["value_at_risk_30d_inr"],
        }
        for key, val in recompute.items():
            res.expect(abs(float(kp[key]) - float(val)) < 0.01, f"KPI {key} {kp[key]} != recomputed {val}")
        res.evidence["command_centre_kpis"] = {k: kp[k] for k in recompute}
        tpl = api.call("GET", "/uploads/templates/stock_count", "admin")
        res.expect(tpl.status_code == 200 and tpl.text.startswith("facility_code,"), "no CSV template")
        broken = (
            "facility_code,medicine_code,lot_no,expiry_date,counted_qty,count_date\n"
            "NOPE-99,AMX500,L1,2027-01-01,5,2026-12-08\n"
        )
        up = api.call("POST", "/uploads/stock_count", "admin", files={"file": ("bad.csv", broken.encode(), "text/csv")})
        uj = up.json() if up.status_code == 200 else {}
        res.expect(
            up.status_code == 200 and uj.get("rows_error", 0) >= 1 and uj.get("applicable") is False,
            "a broken CSV was not rejected with a report",
        )
        res.evidence["csv_upload_broken_file"] = {
            k: uj.get(k) for k in ("status", "rows_total", "rows_error", "applicable")
        }
    return res


def check_data_inputs(world: World) -> Result:
    res = Result("DATA", "Four inputs: inventory records, consumption history, expiry, simulated supply chain")
    f = world.fresh()
    with f() as s:
        counts = {
            m.__tablename__: int(s.scalar(select(func.count()).select_from(m)) or 0)
            for m in (Facility, Medicine, Batch, StockLedger, ConsumptionDaily, Route, LeadTime, Supplier, Vehicle)
        }
        days = int(s.scalar(select(func.count(func.distinct(ConsumptionDaily.date)))) or 0)
        no_expiry = int(s.scalar(select(func.count()).select_from(Batch).where(Batch.expiry_date.is_(None))) or 0)
        mism = _ledger_mismatches(s)
        identity = int(
            s.scalar(
                select(func.count())
                .select_from(ConsumptionDaily)
                .where(ConsumptionDaily.qty_issued + ConsumptionDaily.unmet_qty != ConsumptionDaily.demand)
            )
            or 0
        )
    res.expect(counts["facilities"] == 13 and counts["medicines"] == 20, "network is not 13 facilities x 20 medicines")
    res.expect(days == 365, f"{days} days of consumption history, expected 365")
    res.expect(no_expiry == 0, "batches without an expiry date")
    res.expect(mism == 0, f"{mism} batches where the ledger does not sum to the on-hand quantity")
    res.expect(identity == 0, "consumption rows where issued + unmet != demand")
    res.expect(
        counts["routes"] == 13 * 12 and counts["lead_times"] > 0 and counts["vehicles"] > 0,
        "no simulated supply chain (routes, lead times, vehicles)",
    )
    res.evidence.update(counts)
    res.evidence["history_days"] = days
    res.evidence["ledger_mismatches"] = mism
    return res


def check_simulated_data_only(world: World) -> Result:
    res = Result("SIM", "Simulated data only: fictional network, no patient data, labelled everywhere, seeded")
    st = get_settings()
    tables = Base.metadata.tables
    patient = [
        f"{t}.{c.name}"
        for t, tbl in tables.items()
        for c in tbl.columns
        if "patient" in t.lower() or "patient" in c.name.lower()
    ]
    res.expect(not patient, f"patient-like columns in the schema: {patient}")
    res.expect("simulated" in DISTRICT_NAME.lower(), f"district name {DISTRICT_NAME!r} is not marked simulated")
    ribbon = REPO_DIR / "frontend" / "src" / "components" / "SimulatedRibbon.tsx"
    shell = REPO_DIR / "frontend" / "src" / "components" / "layout" / "AppShell.tsx"
    shell_uses = shell.exists() and "SimulatedRibbon" in shell.read_text(encoding="utf-8")
    res.expect(ribbon.exists() and shell_uses, "the SIMULATED DATA ribbon is not rendered by the app shell")
    f = world.fresh()
    with f() as s:
        state = s.get(SimState, 1)
        demo_users = int(
            s.scalar(select(func.count()).select_from(User).where(User.email.like("%@medrelay.demo"))) or 0
        )
        users = int(s.scalar(select(func.count()).select_from(User)) or 0)
    res.expect(state is not None and state.seed == st.sim_seed, "the seed is not the configured SIM_SEED")
    res.expect(users == demo_users, "non-demo users in the seed")
    with world.api(f) as api:
        h = api.c.get(API + "/health").json()
        res.expect(h["llm_enabled"] is False, "an LLM key is active in this check (expected template mode)")
    res.evidence = {
        "district": DISTRICT_NAME,
        "tables_scanned": len(tables),
        "patient_columns": len(patient),
        "ribbon_component": ribbon.relative_to(REPO_DIR).as_posix() if ribbon.exists() else None,
        "ribbon_in_app_shell": shell_uses,
        "sim_seed": state.seed if state else None,
        "users": f"{users} (all @medrelay.demo, DEMO_MODE only)",
        "llm_enabled": h["llm_enabled"],
    }
    return res


def check_depth(world: World) -> Result:
    res = Result(
        "DEPTH", "Depth that serves the statement: forecast backtest, outbreak signal, routing, copilot, trace"
    )
    f = world.fresh()
    with world.api(f) as api:
        m = api.get("/models/metrics")
        se = m.get("spike_eval") or {}
        res.expect(
            m["share_beating_naive"] is not None and m["share_beating_naive"] > 0.5,
            "the forecaster does not beat seasonal-naive on most series",
        )
        res.expect(se.get("n_events", 0) > 0 and se.get("recall") is not None, "no outbreak evaluation")
        res.evidence["forecast_backtest"] = {
            k: m.get(k) for k in ("n_series", "share_beating_naive", "median_mase", "mean_p90_coverage")
        }
        res.evidence["outbreak_signal_vs_ground_truth"] = {
            k: se.get(k)
            for k in ("method", "precision", "recall", "n_events", "detection_lag_days", "false_alarms_per_30d")
        }
        plan = api.get("/routing/plan", role="officer", include_proposed="true")
        res.expect(plan["transfers_considered"] > 0 and plan["totals"]["vehicles_used"] > 0, "no vehicle plan")
        base = plan.get("baseline") or {}
        res.evidence["route_bundling"] = {
            "transfers": plan["transfers_considered"],
            **plan["totals"],
            "baseline_one_round_trip_each": {k: v for k, v in base.items() if not isinstance(v, list | dict)},
            "savings": plan.get("savings"),
        }
        cp = api.call(
            "POST", "/copilot/ask", "officer", json={"question": "Where can Facility A get Medicine X?", "lang": "en"}
        )
        cj = cp.json() if cp.status_code == 200 else {}
        res.expect(
            cp.status_code == 200 and "Kingfisher Bend" in (cj.get("text") or ""),
            "the copilot does not name Facility B's stock",
        )
        res.evidence["copilot"] = {
            "intent": cj.get("intent"),
            "method": cj.get("method"),
            "tools": [t["name"] for t in cj.get("tools_used") or []],
            "text": (cj.get("text") or "")[:160],
        }
        ax = _need(_row(api.get("/risks", limit=1000), "A", "X"), "risk row A x X")
        tr = api.call("GET", f"/trace/risk/{ax['id']}", "admin")
        res.expect(tr.status_code == 200, f"no provenance trace (HTTP {tr.status_code})")
        res.evidence["trace_risk_AxX_keys"] = sorted(tr.json()) if tr.status_code == 200 else None
    return res


# ---------------------------------------------------------------- registry + runner

CHECKS: list[tuple[str, Callable[[World], Result]]] = [
    ("EX", check_example_table),
    ("F1", check_f1_which_and_when),
    ("F2", check_f2_expiry),
    ("F3", check_f3_constraints),
    ("F4", check_f4_procurement),
    ("F5", check_f5_explanations),
    ("HITL", check_human_in_the_loop),
    ("PREVENT", check_prevents_shortage),
    ("IMPACT", check_impact),
    ("VIS", check_visibility),
    ("DATA", check_data_inputs),
    ("SIM", check_simulated_data_only),
    ("DEPTH", check_depth),
]


def run_check(fn: Callable[[World], Result], world: World) -> Result:
    """Run one check; an unexpected exception becomes a failure (the runner never stops early)."""
    try:
        return fn(world)
    except Exception as exc:  # noqa: BLE001 - reported as a FAIL with the traceback tail
        tb = traceback.format_exc().strip().splitlines()[-3:]
        return Result(fn.__name__, fn.__doc__ or fn.__name__, failures=[f"error: {exc!r}", *tb])
