"""One freshly built Scenario-0 seed per test session; every check copies it (checks never share state)."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from app.tests.problem_statement.checks import World


@pytest.fixture(scope="session")
def problem_world(tmp_path_factory) -> Iterator[World]:  # type: ignore[no-untyped-def]
    from app.db.seed_demo import build_seed

    root = tmp_path_factory.mktemp("problem")
    seed = root / "seed.db"
    build_seed(seed, run_engines=True, log=lambda *a: None)
    world = World(seed, root / "copies")
    yield world
    world.close()
