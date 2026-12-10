"""INT-LSP editor prevention witness: an installed wheel flags a prevented pattern.

The end-to-end proof that a defense pack reaches an editor. Nothing here comes
from the checkout or a stand-in:

1. the LSP is built as a wheel and installed into an isolated directory, and a
   probe from an empty directory shows ``l9_debt_lsp`` resolves to that install,
   not to ``src``;
2. a signed ``l9.debt-defense/v1`` pack whose rule is a ``semgrep_reference`` to
   ``L9-PYTHON-BROAD-EXCEPT`` is installed, activated and integrity-verified by
   the installed ``l9_debt_lsp.cli`` (the operator path), its key admitted by
   the trust registry;
3. the installed server is started over stdio with the real ``l9_ci`` SDK
   (``l9_ci.evaluation.evaluate_source``) and the real ``semgrep`` executable,
   and an editor session (``initialize``, ``initialized``, ``didOpen``) opens
   a document with a bare ``except:``;
4. the editor must receive ``textDocument/publishDiagnostics`` carrying
   ``L9-PYTHON-BROAD-EXCEPT`` attributed to the installed pack's id and
   version, with no limitation saying that reference was not evaluated.

Precondition, stated rather than hidden: the SDK requires Python >= 3.12
(``pyproject.toml``: ``l9-ci ... ; python_version >= '3.12'``) and runs Semgrep
from PATH; neither this package nor the SDK installs Semgrep
(LSP-SEMGREP-DEP). On an interpreter or host without them the witness cannot
run, and a stand-in would defeat its purpose, so it is skipped there with the
exact missing piece named. The ``editor-witness`` workflow sets
``L9_LSP_EDITOR_WITNESS=required`` on Python 3.12 with Semgrep installed, where
a missing precondition FAILS instead, so the witness never silently skips in
the job that is its evidence. Removal trigger for the skip: the phase
workflows move to Python >= 3.12 with Semgrep installed.

With ``L9_LSP_EDITOR_WITNESS_RECORD`` set, the run writes its evidence record
(``l9.lsp-editor-prevention-witness/v1``) there.
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from l9_debt_lsp.packs.paths import StatePaths
from tests.analysis.test_semgrep_reference import (
    CANDIDATE_ID,
    CANONICAL_RULE_ID,
    PROVIDER_RULE_ID,
    VERSION,
    build_signed_pack,
    trust,
)
from tests.runtime.test_publish_over_jsonrpc import KNOWN_BAD, LanguageClient

ROOT = Path(__file__).resolve().parents[2]
REQUIRED = os.environ.get("L9_LSP_EDITOR_WITNESS") == "required"
RECORD = os.environ.get("L9_LSP_EDITOR_WITNESS_RECORD")

PROBE = """
import json, sys
from pathlib import Path
import l9_debt_lsp, l9_ci.evaluation
print(json.dumps({
    "package": str(Path(l9_debt_lsp.__file__).resolve().parent),
    "sdk": str(Path(l9_ci.evaluation.__file__).resolve()),
    "python": sys.version.split()[0],
}))
"""


def _missing_precondition() -> str | None:
    if sys.version_info < (3, 12):
        return (
            f"Python {sys.version.split()[0]} < 3.12: the l9-ci SDK is not installable"
        )
    if importlib.util.find_spec("l9_ci") is None:
        return "the l9-ci SDK (l9_ci.evaluation) is not installed"
    if shutil.which("semgrep") is None:
        return "no `semgrep` executable on PATH"
    return None


@pytest.fixture
def witness_host() -> None:
    missing = _missing_precondition()
    if missing is None:
        return
    if REQUIRED:
        pytest.fail(f"editor prevention witness required but {missing}")
    pytest.skip(f"editor prevention witness needs the real SDK host: {missing}")


def _run(*args: str, env: dict[str, str], cwd: Path) -> str:
    completed = subprocess.run(
        list(args), env=env, cwd=cwd, check=True, capture_output=True, text=True
    )
    return completed.stdout


def _install_wheel(tmp_path: Path) -> tuple[Path, Path]:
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
            str(ROOT),
        ],
        check=True,
    )
    (wheel,) = dist.glob("l9_ci_debt_lsp-*.whl")
    site = tmp_path / "site"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "--no-deps",
            "--quiet",
            "--target",
            str(site),
            str(wheel),
        ],
        check=True,
    )
    return wheel, site


def test_installed_wheel_flags_a_prevented_pattern_in_an_editor_session(
    tmp_path: Path, witness_host: None
) -> None:
    wheel, site = _install_wheel(tmp_path)
    empty = tmp_path / "cwd"
    empty.mkdir()
    env = {**os.environ, "PYTHONPATH": str(site)}

    # 1. The installed wheel, not the checkout, is what runs; the SDK is real.
    probe = json.loads(_run(sys.executable, "-c", PROBE, env=env, cwd=empty))
    assert probe["package"] == str((site / "l9_debt_lsp").resolve())
    assert not probe["package"].startswith(str(ROOT))
    assert "fake_sdk" not in probe["sdk"]

    # 2. The installed CLI installs, activates and verifies the signed pack.
    state = tmp_path / "state"
    publication = tmp_path / "publication"
    publication.mkdir()
    manifest, archive, pack_id, public_key = build_signed_pack(publication)
    trust(StatePaths(state), public_key)
    cli = [sys.executable, "-m", "l9_debt_lsp.cli", "--state-root", str(state)]
    _run(
        *cli,
        "install-pack",
        "--manifest",
        str(manifest),
        "--archive",
        str(archive),
        env=env,
        cwd=empty,
    )
    _run(*cli, "activate-pack", "--pack-id", pack_id, env=env, cwd=empty)
    _run(*cli, "verify-installed-pack", "--pack-id", pack_id, env=env, cwd=empty)
    active = json.loads(_run(*cli, "active-pack", env=env, cwd=empty))
    assert active["pack_id"] == pack_id

    # 3. An editor session against the installed server.
    client = LanguageClient(tmp_path, pythonpath=[site])
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    uri = (workspace / "app.py").as_uri()
    try:
        client.initialize(workspace)
        client.open(uri, KNOWN_BAD)
        diagnostics = client.first_publication(uri)
    finally:
        client.close()

    # 4. The prevented pattern is flagged and attributed to the pack.
    findings = [item for item in diagnostics if item.get("code") == CANONICAL_RULE_ID]
    assert findings, f"no {CANONICAL_RULE_ID} diagnostic: {diagnostics}"
    finding = findings[0]
    assert finding["data"]["rule_pack_id"] == pack_id
    assert finding["data"]["rule_pack_version"] == VERSION
    assert finding["data"]["provider_rule_id"] == PROVIDER_RULE_ID
    # Semgrep matches the whole try statement; it must cover the bare except
    # (0-based line 3 of KNOWN_BAD).
    assert finding["range"]["start"]["line"] <= 3 <= finding["range"]["end"]["line"]
    assert CANDIDATE_ID not in json.dumps(diagnostics), (
        "the pack's reference is reported as not evaluated"
    )

    if RECORD:
        record: dict[str, Any] = {
            "schema": "l9.lsp-editor-prevention-witness/v1",
            "recorded_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "python": probe["python"],
            "wheel": {
                "name": wheel.name,
                "sha256": hashlib.sha256(wheel.read_bytes()).hexdigest(),
            },
            "installed_package": "<site>/l9_debt_lsp",
            "sdk": {
                "distribution": "l9-ci",
                "version": importlib.metadata.version("l9-ci"),
            },
            "semgrep": _run("semgrep", "--version", env=env, cwd=empty)
            .strip()
            .splitlines()[0],
            "pack": {
                "pack_id": pack_id,
                "pack_version": VERSION,
                "rule": {
                    "kind": "semgrep_reference",
                    "canonical_rule_id": CANONICAL_RULE_ID,
                    "candidate_id": CANDIDATE_ID,
                },
                "signed": "Ed25519, admitted by the trust registry",
            },
            "session": ["initialize", "initialized", "textDocument/didOpen"],
            "document": KNOWN_BAD,
            "diagnostic": {
                key: finding.get(key)
                for key in ("code", "range", "severity", "source", "message")
            }
            | {
                "rule_pack_id": finding["data"]["rule_pack_id"],
                "rule_pack_version": finding["data"]["rule_pack_version"],
                "provider_rule_id": finding["data"]["provider_rule_id"],
            },
        }
        Path(RECORD).write_text(
            json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
