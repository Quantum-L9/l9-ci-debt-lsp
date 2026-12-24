"""Headless check witness: the installed ``l9-debt-lsp-check`` relays the real engine.

Hosted agents (no plugin language server) receive the editor's diagnosis
through ``l9_debt_lsp.check``. This witness proves, on the installed wheel with
the real ``l9_ci`` SDK and the real ``semgrep``, that:

1. baseline only (no pack): a bare ``except:`` is flagged
   ``L9-PYTHON-BROAD-EXCEPT`` by the packaged SDK profile, attributed to no
   pack (``rule_pack_version`` ``unconfigured``), with the missing pack stated
   as a limitation, so it never claims pack-backed prevention;
2. the corrected content clears that finding;
3. with a trusted, activated, signed TEST-ONLY pack (the same fixture the
   editor witness uses), the same file is attributed to that pack's id and
   version.

Same preconditions and skip/fail rule as the editor witness
(``L9_LSP_EDITOR_WITNESS=required`` fails instead of skipping).
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

import pytest

from l9_debt_lsp.packs.paths import StatePaths
from tests.analysis.test_semgrep_reference import (
    CANONICAL_RULE_ID,
    VERSION,
    build_signed_pack,
    trust,
)
from tests.fixtures.wheel import build_and_install_wheel
from tests.runtime.test_publish_over_jsonrpc import KNOWN_BAD
from tests.witness.test_editor_prevention_witness import (  # noqa: F401
    ROOT,
    _run,
    witness_host,
)

CORRECTED = "def f():\n    try:\n        g()\n    except ValueError:\n        pass\n"


def _check(env: dict[str, str], cwd: Path, *files: Path) -> dict[str, Any]:
    out = _run(
        sys.executable,
        "-m",
        "l9_debt_lsp.check",
        "--root",
        str(cwd),
        "--timeout",
        "60",
        *map(str, files),
        env=env,
        cwd=cwd,
    )
    return json.loads(out)


def _findings(entry: dict[str, Any]) -> list[dict[str, Any]]:
    assert entry["status"] == "published", entry
    return [d for d in entry["diagnostics"] if d.get("code") == CANONICAL_RULE_ID]


@pytest.mark.usefixtures("witness_host")
def test_installed_check_relays_baseline_and_pack_backed_diagnosis(
    tmp_path: Path,
) -> None:
    _wheel, site = build_and_install_wheel(ROOT, tmp_path)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    bad = workspace / "app.py"
    bad.write_text(KNOWN_BAD, encoding="utf-8")
    fixed = workspace / "fixed.py"
    fixed.write_text(CORRECTED, encoding="utf-8")
    state = tmp_path / "state"
    env = {
        **os.environ,
        "PYTHONPATH": str(site),
        "L9_DEBT_LSP_STATE_ROOT": str(state),
    }

    # 1-2. Baseline only: flagged, attributed to no pack, corrected clears it.
    result = _check(env, workspace, bad, fixed)
    by_name = {Path(entry["path"]).name: entry for entry in result["files"]}
    (baseline,) = _findings(by_name["app.py"])
    assert baseline["data"]["rule_pack_version"] == "unconfigured"
    assert baseline["data"]["limitations"], "baseline must state the missing pack"
    assert _findings(by_name["fixed.py"]) == []

    # 3. Pack-backed (TEST-ONLY signed fixture): attributed to that pack.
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
        cwd=workspace,
    )
    _run(*cli, "activate-pack", "--pack-id", pack_id, env=env, cwd=workspace)
    result = _check(env, workspace, bad)
    findings = _findings(result["files"][0])
    assert any(
        item["data"]["rule_pack_id"] == pack_id
        and item["data"]["rule_pack_version"] == VERSION
        for item in findings
    ), findings
