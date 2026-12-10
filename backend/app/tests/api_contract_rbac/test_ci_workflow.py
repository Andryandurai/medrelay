"""The CI workflow (.github/workflows/ci.yml) can actually run: every path, script, Python/Node version and
deselected test it names exists in the repo, and it runs the gates docs/evaluation/testing.md promises. CI itself only
runs on GitHub; this keeps the YAML from rotting silently between pushes."""

from __future__ import annotations

import json
import re
import tomllib
from typing import Any

import yaml

from app.core.config import BACKEND_DIR, REPO_DIR

CI = REPO_DIR / ".github" / "workflows" / "ci.yml"


def _workflow() -> dict[Any, Any]:  # keys are str, except `on`, which YAML 1.1 reads as the boolean True
    wf = yaml.safe_load(CI.read_text(encoding="utf-8"))
    assert isinstance(wf, dict)
    return wf


def _runs(job: dict[str, Any]) -> str:
    return "\n".join(str(step.get("run", "")) for step in job["steps"])


def _with(job: dict[str, Any], action: str) -> dict[str, Any]:
    steps = [s for s in job["steps"] if str(s.get("uses", "")).startswith(action)]
    assert len(steps) == 1, action
    return dict(steps[0].get("with") or {})


def test_ci_triggers_jobs_and_working_directories() -> None:
    wf = _workflow()
    triggers = wf.get("on", wf.get(True))  # YAML 1.1 reads the bare key `on` as the boolean True
    assert isinstance(triggers, dict) and {"push", "pull_request"} <= set(triggers)
    assert wf["permissions"] == {"contents": "read"}
    jobs = wf["jobs"]
    assert set(jobs) == {"backend", "coverage", "frontend"}
    for job in jobs.values():
        assert (REPO_DIR / job["defaults"]["run"]["working-directory"]).is_dir()
        assert any(str(s.get("uses", "")).startswith("actions/checkout@") for s in job["steps"])


def test_ci_python_jobs_match_the_project() -> None:
    jobs = _workflow()["jobs"]
    requires = tomllib.loads((BACKEND_DIR / "pyproject.toml").read_text(encoding="utf-8"))["project"]["requires-python"]
    assert requires == ">=3.11,<3.12"
    for name in ("backend", "coverage"):
        job = jobs[name]
        setup = _with(job, "actions/setup-python@")
        assert setup["python-version"] == "3.11"
        for dep in str(setup["cache-dependency-path"]).split():
            assert (REPO_DIR / dep).is_file(), dep
        runs = _runs(job)
        assert "pip install -r requirements.txt -r requirements-dev.txt" in runs
    backend = _runs(jobs["backend"])
    for gate in (
        "ruff check app",
        "mypy app",
        "bandit -ll -q -r app -x app/tests",
        "pytest app/tests",
        "pip_audit -r requirements.txt",
    ):
        assert gate in backend, gate
    assert "--cov" not in backend  # the real-speed run: wall-clock budgets are measured without tracing


def test_ci_coverage_job_deselects_only_existing_tests() -> None:
    job = _workflow()["jobs"]["coverage"]
    runs = _runs(job)
    assert "--cov-config=.coveragerc" in runs and (BACKEND_DIR / ".coveragerc").is_file()
    assert "--cov-fail-under=" in runs
    deselected = re.findall(r"--deselect (\S+)", runs)
    assert len(deselected) >= 5
    for node in deselected:
        path, func = node.split("::")
        source = (BACKEND_DIR / path).read_text(encoding="utf-8")
        assert re.search(rf"^def {re.escape(func)}\(", source, re.MULTILINE), node
        assert "elapsed" in source or "perf_counter" in source, node  # it really is a wall-clock budget test


def test_ci_frontend_job_uses_existing_scripts_and_lockfile() -> None:
    job = _workflow()["jobs"]["frontend"]
    setup = _with(job, "actions/setup-node@")
    pkg = json.loads((REPO_DIR / "frontend" / "package.json").read_text(encoding="utf-8"))
    assert (REPO_DIR / str(setup["cache-dependency-path"])).is_file()
    minimum = re.match(r">=(\d+)", pkg["engines"]["node"])
    assert minimum and int(setup["node-version"]) >= int(minimum.group(1))
    runs = _runs(job)
    for script in re.findall(r"npm run (\S+)", runs):
        assert script in pkg["scripts"], script
    assert "npm ci" in runs and "vitest run" in runs
    assert "npm audit --omit=dev --audit-level=high" in runs  # production dependencies, high and critical
