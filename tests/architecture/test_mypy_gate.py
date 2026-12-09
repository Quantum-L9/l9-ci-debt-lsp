"""Permanent regression witness for the strict mypy gate (lane LSP-MYPY-BLOCK).

``repo-check`` once ran mypy as ``-@mypy``: make ignored its exit status, so the
gate passed with type errors. It also ran ``--install-types``, so the gate
fetched stubs from the network at check time. This module holds three facts:

* the gate is unmasked and offline (``@mypy``, no ``--install-types``);
* a deliberate type error makes ``make repo-check`` fail, and the clean tree
  passes it, run through the real ``Repo.mk`` recipe;
* the dev extra pins mypy to exactly the version l9-ci-core locks.

The Core lock value is vendored below (not fetched) so this runs offline and
deterministically. Re-vendor it, with its commit, when Core moves the pin.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tomllib
from importlib import metadata
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
REPO_MK = ROOT / "Repo.mk"
PYPROJECT = ROOT / "pyproject.toml"

# Vendored from Quantum-L9/l9-ci-core
# .github/actions/install-consumer-ci/toolchain-lock.json at commit
# 39b03bac9ef68d618989fc142424f0d860e30d38 ("mypy": "2.3.0").
CORE_LOCK_SOURCE = (
    "Quantum-L9/l9-ci-core@39b03bac9ef68d618989fc142424f0d860e30d38:"
    ".github/actions/install-consumer-ci/toolchain-lock.json"
)
CORE_LOCK_MYPY = "2.3.0"

# Stub packages mypy needs for `mypy src`; each must be an exact dev pin so the
# gate never has to fetch one.
REQUIRED_STUBS = ("types-jsonschema", "types-Pygments")

INJECTED_ERROR = 'def witness() -> int:\n    return "not an int"\n'


def _repo_check_recipe() -> list[str]:
    lines = REPO_MK.read_text(encoding="utf-8").splitlines()
    start = lines.index(next(line for line in lines if line.startswith("repo-check:")))
    recipe: list[str] = []
    for line in lines[start + 1 :]:
        if not line.startswith("\t"):
            break
        recipe.append(line[1:])
    return recipe


def _dev_requirements() -> list[str]:
    data = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
    dev: list[str] = data["project"]["optional-dependencies"]["dev"]
    return dev


def _run_repo_check(tree: Path, cache: Path) -> subprocess.CompletedProcess[str]:
    make = shutil.which("make")
    assert make is not None, "make is required to run the repo-check gate"
    env = dict(os.environ)
    # The tree copy has no .venv, so Repo.mk resolves ruff and mypy from the
    # interpreter running this test (the repo-setup venv).
    env["PATH"] = os.pathsep.join([str(Path(sys.executable).parent), env["PATH"]])
    env["MYPY_CACHE_DIR"] = str(cache)
    return subprocess.run(
        [make, "--no-print-directory", "-f", "Repo.mk", "repo-check"],
        cwd=tree,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=600,
    )


@pytest.fixture(scope="module")
def gate_tree(tmp_path_factory: pytest.TempPathFactory) -> Path:
    tree = tmp_path_factory.mktemp("repo-check-tree")
    for name in ("Repo.mk", "pyproject.toml", "ruff.toml"):
        shutil.copy2(ROOT / name, tree / name)
    shutil.copytree(
        ROOT / "src",
        tree / "src",
        ignore=shutil.ignore_patterns("__pycache__", "*.egg-info"),
    )
    return tree


@pytest.fixture(scope="module")
def mypy_cache(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("mypy-cache")


def test_mypy_step_is_unmasked_and_offline() -> None:
    mypy_lines = [line for line in _repo_check_recipe() if "mypy" in line]
    assert len(mypy_lines) == 1, mypy_lines
    line = mypy_lines[0]
    assert line.startswith("@mypy "), f"mypy must fail repo-check: {line!r}"
    assert "--install-types" not in line, f"gate must not fetch stubs: {line!r}"
    assert "--non-interactive" not in line, line


def test_mypy_pin_equals_core_lock() -> None:
    pins = [req.replace(" ", "") for req in _dev_requirements()]
    assert f"mypy=={CORE_LOCK_MYPY}" in pins, (pins, CORE_LOCK_SOURCE)
    assert metadata.version("mypy") == CORE_LOCK_MYPY, CORE_LOCK_SOURCE


def test_required_stubs_are_exact_dev_pins() -> None:
    pins = {
        req.split("==", 1)[0].lower(): req
        for req in (r.replace(" ", "") for r in _dev_requirements())
        if "==" in req
    }
    for stub in REQUIRED_STUBS:
        assert stub.lower() in pins, f"{stub} must be an exact dev pin"
        pinned = pins[stub.lower()].split("==", 1)[1]
        assert metadata.version(stub) == pinned, (stub, pinned)


def test_clean_tree_passes_gate(gate_tree: Path, mypy_cache: Path) -> None:
    result = _run_repo_check(gate_tree, mypy_cache)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Success: no issues found" in result.stdout, result.stdout
    # mypy records any stub package it wanted but could not find; with every
    # stub pinned there is nothing an online run would have to fetch.
    missing = mypy_cache / "missing_stubs"
    assert not missing.exists() or not missing.read_text().strip(), missing.read_text()


def test_type_error_fails_gate(gate_tree: Path, mypy_cache: Path) -> None:
    injected = gate_tree / "src" / "l9_debt_lsp" / "_mypy_gate_witness.py"
    injected.write_text(INJECTED_ERROR, encoding="utf-8")
    try:
        result = _run_repo_check(gate_tree, mypy_cache)
    finally:
        injected.unlink()
    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "_mypy_gate_witness.py" in output, output
    assert "[return-value]" in output, output
