"""Installed-artifact smoke tests: the LSP schemas resolve outside the checkout.

``schema_root()`` and ``server.SCHEMA_ROOT`` once resolved ``schemas/lsp``
against the current working directory, so any process started outside the
repository root (an installed wheel, an editor launching the server) pointed at
a directory that does not exist. Both install modes are exercised here from an
empty temporary directory: the built wheel (schemas shipped as package data)
and the source/editable layout (repository ``schemas/lsp`` located from the
package's own path).
"""

from __future__ import annotations

import json
import subprocess
import sys
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
REPO_SCHEMAS = REPO_ROOT / "schemas" / "lsp"

PROBE = """
import json
from pathlib import Path

import l9_debt_lsp
from l9_debt_lsp.cli import schema_root

root = schema_root()
print(json.dumps({
    "package": str(Path(l9_debt_lsp.__file__).resolve().parent),
    "root": str(root),
    "is_dir": root.is_dir(),
    "schemas": sorted(p.name for p in root.glob("*.schema.json")),
}))
"""


def _repo_schema_names() -> list[str]:
    return sorted(p.name for p in REPO_SCHEMAS.glob("*.schema.json"))


def _probe(cwd: Path, extra_path: Path | None = None) -> dict[str, object]:
    env = {"PATH": "/usr/bin:/bin"}
    if extra_path is not None:
        env["PYTHONPATH"] = str(extra_path)
    completed = subprocess.run(
        [sys.executable, "-c", PROBE],
        cwd=cwd,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )
    result: dict[str, object] = json.loads(completed.stdout)
    return result


def test_repository_schemas_are_present() -> None:
    assert len(_repo_schema_names()) == 28


def test_source_layout_resolves_schemas_outside_checkout(tmp_path: Path) -> None:
    empty = tmp_path / "cwd"
    empty.mkdir()
    result = _probe(empty)
    assert result["is_dir"] is True
    assert result["schemas"] == _repo_schema_names()
    assert not str(result["root"]).startswith(str(empty))


def test_installed_wheel_resolves_packaged_schemas(tmp_path: Path) -> None:
    dist = tmp_path / "dist"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "wheel",
            "--no-deps",
            "--quiet",
            "--wheel-dir",
            str(dist),
            str(REPO_ROOT),
        ],
        check=True,
    )
    (wheel,) = dist.glob("l9_ci_debt_lsp-*.whl")
    with zipfile.ZipFile(wheel) as archive:
        packaged = sorted(
            Path(name).name
            for name in archive.namelist()
            if name.startswith("l9_debt_lsp/schemas/lsp/")
            and name.endswith(".schema.json")
        )
    assert packaged == _repo_schema_names()

    target = tmp_path / "site"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "--no-deps",
            "--quiet",
            "--target",
            str(target),
            str(wheel),
        ],
        check=True,
    )
    empty = tmp_path / "cwd"
    empty.mkdir()
    result = _probe(empty, extra_path=target)
    installed = (target / "l9_debt_lsp").resolve()
    assert result["package"] == str(installed)
    assert result["root"] == str(installed / "schemas" / "lsp")
    assert result["is_dir"] is True
    assert result["schemas"] == _repo_schema_names()
