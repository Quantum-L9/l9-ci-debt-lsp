"""LSP-CI-DEDUP: every main push runs the full suite exactly once.

Phases 3 to 6 ran the identical full suite, install and 75% coverage floor on
every main push. LSP-P3 Incremental Analysis is now the sole full-suite owner.
Every other phase keeps its own phase tests, Ruff and Mypy gates.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"
OWNER = "phase-3-incremental-analysis.yml"
PUSH_AND_PR = {"pull_request": None, "push": {"branches": ["main"]}}


def _workflow(path: Path) -> dict[Any, Any]:
    value: dict[Any, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    return value


def _steps(workflow: dict[Any, Any]) -> list[dict[str, Any]]:
    steps: list[dict[str, Any]] = [
        step for job in workflow["jobs"].values() for step in job.get("steps", [])
    ]
    return steps


def _runs_full_suite(step: dict[str, Any]) -> bool:
    # LSP-P2 Pack Protocol runs its own suite with no floor; it stays separate.
    run = str(step.get("run", ""))
    return "--cov=l9_debt_lsp" in run and "--cov-fail-under" in run


def test_the_owner_is_the_only_full_suite_runner() -> None:
    runners = sorted(
        path.name
        for path in WORKFLOWS.glob("phase-*.yml")
        if any(_runs_full_suite(step) for step in _steps(_workflow(path)))
    )
    assert runners == [OWNER]


def test_the_owner_keeps_its_trigger_condition_and_floor() -> None:
    workflow = _workflow(WORKFLOWS / OWNER)
    assert workflow[True] == PUSH_AND_PR
    (full,) = [step for step in _steps(workflow) if _runs_full_suite(step)]
    assert full["if"] == "github.event_name != 'pull_request'"
    assert "--cov-fail-under=75" in str(full["run"])
    assert "continue-on-error" not in str(workflow)


def test_every_phase_runs_on_each_main_push_and_keeps_its_gates() -> None:
    for path in sorted(WORKFLOWS.glob("phase-*.yml")):
        workflow = _workflow(path)
        assert workflow[True] == PUSH_AND_PR, path.name
        runs = [str(step.get("run", "")).strip() for step in _steps(workflow)]
        assert "ruff check ." in runs, path.name
