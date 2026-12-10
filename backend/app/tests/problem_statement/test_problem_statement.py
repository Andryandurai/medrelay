"""The problem statement, executed: one test per MET row of docs/PROBLEM-STATEMENT-COVERAGE.md.

Each test runs the matching check from `checks.py` on its own copy of a freshly seeded database and
fails with the check's evidence numbers. `scripts/verify_problem_statement.py` runs the same checks
and prints the matrix. All data is simulated; no API key is used (template explanations).
"""

from __future__ import annotations

import re
from collections.abc import Callable

from app.core.config import REPO_DIR
from app.tests.problem_statement import checks
from app.tests.problem_statement.checks import Result, World, run_check

DOC = REPO_DIR / "docs" / "PROBLEM-STATEMENT-COVERAGE.md"


def _run(fn: Callable[[World], Result], world: World) -> Result:
    res = run_check(fn, world)
    assert res.passed, f"[{res.key}] {res.title}\nfailures: {res.failures}\nevidence: {res.evidence}"
    return res


def test_example_table_exact_and_expected_outputs(problem_world: World) -> None:
    res = _run(checks.check_example_table, problem_world)
    assert res.evidence["stock_table"] == {"X": {"A": 5, "B": 100, "C": 20}, "Y": {"A": 80, "B": 10, "C": 15},
                                           "Z": {"A": 20, "B": 15, "C": 120}}


def test_f1_predicts_which_and_when(problem_world: World) -> None:
    _run(checks.check_f1_which_and_when, problem_world)


def test_f2_expiry_actions_and_value(problem_world: World) -> None:
    _run(checks.check_f2_expiry, problem_world)


def test_f3_constraints_respected_in_proposals(problem_world: World) -> None:
    _run(checks.check_f3_constraints, problem_world)


def test_f4_procurement_uses_lead_time_and_runs_after_transfers(problem_world: World) -> None:
    _run(checks.check_f4_procurement, problem_world)


def test_f5_explanations_name_why_who_what(problem_world: World) -> None:
    _run(checks.check_f5_explanations, problem_world)


def test_human_in_the_loop_no_auto_approval(problem_world: World) -> None:
    _run(checks.check_human_in_the_loop, problem_world)


def test_prevents_shortage_before_it_happens(problem_world: World) -> None:
    res = _run(checks.check_prevents_shortage, problem_world)
    assert res.evidence["with_approval"]["AxX_stockout_days"] == 0
    assert res.evidence["without_action"]["AxX_stockout_days"] > 0


def test_impact_proactive_beats_reactive(problem_world: World) -> None:
    _run(checks.check_impact, problem_world)


def test_visibility_availability_and_computed_kpis(problem_world: World) -> None:
    _run(checks.check_visibility, problem_world)


def test_four_data_inputs_reconcile(problem_world: World) -> None:
    _run(checks.check_data_inputs, problem_world)


def test_simulated_data_only(problem_world: World) -> None:
    _run(checks.check_simulated_data_only, problem_world)


def test_depth_features_serve_the_statement(problem_world: World) -> None:
    _run(checks.check_depth, problem_world)


def test_matrix_doc_and_checks_stay_in_sync() -> None:
    """Every check key is a row of the doc, and every test the doc cites exists in this module."""
    text = DOC.read_text(encoding="utf-8")
    for key, _fn in checks.CHECKS:
        assert f"`{key}`" in text, f"check {key} has no row in {DOC.name}"
    cited = set(re.findall(r"problem_statement/test_problem_statement\.py::(test_\w+)", text))
    assert cited, "the doc cites no tests"
    missing = sorted(name for name in cited if name not in globals())
    assert not missing, f"the doc cites tests that do not exist: {missing}"
