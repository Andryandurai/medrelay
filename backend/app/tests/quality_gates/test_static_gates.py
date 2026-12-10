"""Static-analysis gates from docs/evaluation/code-quality.md, runnable as tests.

ruff is fast enough to run here; mypy and bandit run as separate CI steps because a cold mypy run takes about a
minute.
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[3]

pytestmark = pytest.mark.skipif(importlib.util.find_spec("ruff") is None, reason="ruff not installed")


def _ruff(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "ruff", *args], cwd=BACKEND, capture_output=True, text=True, timeout=120
    )


def test_ruff_clean_with_the_extended_rule_set() -> None:
    r = _ruff("check", "app")
    assert r.returncode == 0, r.stdout + r.stderr


def test_no_function_exceeds_the_complexity_limit() -> None:
    """C901 (max 15) reports nothing; the one reasoned exception carries an inline noqa."""
    r = _ruff("check", "app", "--select", "C901", "--output-format", "concise")
    assert r.returncode == 0, r.stdout + r.stderr


def test_ruff_format_leaves_the_code_unchanged() -> None:
    r = _ruff("format", "--check", "app")
    assert r.returncode == 0, r.stdout + r.stderr
