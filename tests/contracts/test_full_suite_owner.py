"""LSP-CI-DEDUP, amended by L6 / TEST-NIGHTLY: one owner per obligation.

LSP-CI-DEDUP (earlier) made LSP-P3 the sole push runner of the full suite with
its 75% floor. L6 (l9-ci-core CI-SELECTIVE-REUSE-01, founder decisions
2026-12-21) moves each obligation to one owner:

* the full suite and its 75% floor: ``Repo.mk`` ``repo-test``, run by Core's
  nightly full suite (TEST-NIGHTLY: no tests on a pull request into main or a
  push);
* ruff, mypy, the LSP schema check, capabilities, the compatibility smoke test
  and telemetry health: ``repo-check`` / ``repo-validate``, run by Core's
  required check on a pull request into main and by LSP-P0's Contract job
  everywhere else (push, dispatch, a pull request into another base);
* each phase's own tests: its phase workflow, on dispatch and a pull request
  into another base.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"
REPO_MK = ROOT / "Repo.mk"
CONTRACT_OWNER = "phase-1-boundary.yml"
STACKED = (
    "(github.event_name == 'pull_request' && github.base_ref != "
    "github.event.repository.default_branch)"
)
TEST_EVENTS = f"github.event_name == 'workflow_dispatch' || {STACKED}"
CORE_ABSENT = (
    "github.event_name == 'push' || "
    f"github.event_name == 'workflow_dispatch' || {STACKED}"
)


def _workflow(path: Path) -> dict[Any, Any]:
    value: dict[Any, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    return value


def _recipe(target: str) -> list[str]:
    lines = REPO_MK.read_text(encoding="utf-8").splitlines()
    head = next(i for i, line in enumerate(lines) if line.startswith(f"{target}:"))
    body: list[str] = []
    for line in lines[head + 1 :]:
        if not line.startswith("\t"):
            break
        body.append(line.strip().lstrip("@"))
    return body


def test_the_full_suite_and_its_floor_have_one_owner() -> None:
    assert _recipe("repo-test") == [
        "pytest -q --cov=l9_debt_lsp --cov-report=term-missing --cov-fail-under=75"
    ]
    for path in sorted(WORKFLOWS.glob("phase-*.yml")):
        assert "--cov" not in path.read_text(encoding="utf-8"), path.name


def test_every_retired_phase_gate_has_one_owner_in_the_contract() -> None:
    validate = " ".join(_recipe("repo-validate"))
    assert "python scripts/validate_lsp_schemas.py" in validate
    assert "l9-debt-lsp-contracts capabilities" in validate
    assert "l9-debt-lsp-contracts evaluate-compatibility" in validate
    assert "l9-debt-lsp-contracts telemetry-health" in validate
    check = _recipe("repo-check")
    assert "ruff check ." in check
    assert any(line.startswith("mypy src") for line in check)


def test_the_contract_job_runs_where_core_does_not() -> None:
    workflow = _workflow(WORKFLOWS / CONTRACT_OWNER)
    assert workflow[True] == {
        "pull_request": None,
        "push": {"branches": ["main"]},
        "workflow_dispatch": None,
    }
    contract = workflow["jobs"]["contract"]
    assert contract["if"] == CORE_ABSENT
    runs = [str(step.get("run", "")).strip() for step in contract["steps"]]
    assert runs[-3:] == ["make setup", "make validate", "make check"]
    assert "continue-on-error" not in str(workflow)


def test_every_phase_keeps_its_tests_on_the_events_tests_run() -> None:
    for path in sorted(WORKFLOWS.glob("phase-*.yml")):
        workflow = _workflow(path)
        for name, job in workflow["jobs"].items():
            steps = job.get("steps", [])
            runs = " ".join(str(step.get("run", "")) for step in steps)
            if "pytest" not in runs:
                continue
            assert job["if"] == TEST_EVENTS, (path.name, name)
            for retired in ("ruff check", "mypy src", "capabilities"):
                assert retired not in runs, (path.name, name, retired)
        if path.name != CONTRACT_OWNER:
            # TEST_EVENTS never holds on a pull request into main, so these
            # workflows do not start there: before, they started only to skip.
            assert workflow[True] == {
                "pull_request": {"branches-ignore": ["main"]},
                "workflow_dispatch": None,
            }
