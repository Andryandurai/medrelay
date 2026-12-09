"""Static-analysis gates of docs/params/code-quality.md, runnable as tests (ruff is fast; mypy is run in CI-style
scripts because a cold run takes about a minute)."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[3]

pytestmark = pytest.mark.skipif(importlib.util.find_spec("ruff") is None, reason="ruff not installed")


def _ruff(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-m", "ruff", "check", *args], cwd=BACKEND, capture_output=True,
                          text=True, timeout=120)


# Code owned by other packages of the same wave (core/, main.py, auth.py, the shared tests) is linted by
# `ruff check app` at merge time; this gate pins the application code this package cleaned.
OTHER_OWNERS = "app/core,app/main.py,app/api/v1/auth.py,app/tests"


def test_ruff_clean_with_the_extended_rule_set() -> None:
    r = _ruff("app", "--extend-exclude", OTHER_OWNERS)
    assert r.returncode == 0, r.stdout + r.stderr


def test_refactored_functions_stay_under_the_complexity_limit() -> None:
    """simulate_day (26), redistribute.run_step (24) and solve_ortools (15 -> 17 -> split) stay <= 15."""
    r = _ruff("app/sim/clock.py", "app/engines/routing.py", "app/engines/redistribute.py", "--select", "C901",
              "--output-format", "concise")
    names = ("`simulate_day`", "`solve_ortools`", "`run_step`")
    flagged = [line for line in r.stdout.splitlines() if any(n in line for n in names)]
    assert not flagged, r.stdout
