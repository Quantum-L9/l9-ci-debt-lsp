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

Pack source. By default the pack is the one this test constructs
(``build_signed_pack``). With ``L9_LSP_WITNESS_PACK_MANIFEST``,
``L9_LSP_WITNESS_PACK_ARCHIVE`` and ``L9_LSP_WITNESS_PACK_PUBLIC_KEY`` all set
it is that external pack instead, trusted through that one key, and it must
carry the rule under witness; a partial setting or a pack without the rule
FAILS, it never skips or falls back (``tests/witness/pack_source.py``).

Paired cases. The same four editor sessions run for either source: pack ON
(installed and activated) and pack OFF (a state root with nothing activated,
so the server serves its ``bootstrap_pack()`` placeholder), each on the bad
source and on its corrected counterpart. What is required of them:

- ON + bad: the rule's diagnostic, attributed to the pack;
- ON + corrected: no diagnostic of the rule;
- OFF + bad and OFF + corrected: no diagnostic attributed to the pack, and
  none of the rule on the corrected source.

Whether OFF + bad shows the rule's diagnostic at all is recorded, not assumed:
the server evaluates the SDK's packaged profile whatever pack is active
(``analysis/sdk_session.py`` ``_pack_limitations``, SDK ADR 0026 decision 2a),
so for a ``semgrep_reference`` to a packaged rule the pack may change only the
attribution. The record's ``pack_effect`` says which was observed, and each
case records whether its analysis was reported complete.

With ``L9_LSP_EDITOR_WITNESS_RECORD`` set, the run writes its evidence record
(``l9.lsp-editor-prevention-witness/v2``) there: the pack source, id, version
and manifest digest, and all four outcomes.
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
from tests.witness.pack_source import (
    KNOWN_CORRECTED,
    WitnessConfigurationError,
    WitnessPack,
    case_outcome,
    external_request,
    load_external_pack,
    pack_effect,
    pack_record,
    self_built_pack,
)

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


def _witness_pack(publication: Path) -> WitnessPack:
    """The external pack the environment names, else the self-built one."""
    try:
        request = external_request(os.environ)
        if request is not None:
            return load_external_pack(request, CANONICAL_RULE_ID)
    except WitnessConfigurationError as error:
        pytest.fail(f"editor prevention witness pack: {error}")
    manifest, archive, pack_id, public_key = build_signed_pack(publication)
    return self_built_pack(
        manifest=manifest,
        archive=archive,
        public_key=public_key,
        pack_id=pack_id,
        pack_version=VERSION,
        canonical_rule_id=CANONICAL_RULE_ID,
        candidate_id=CANDIDATE_ID,
        provider_rule_id=PROVIDER_RULE_ID,
    )


def _session(base: Path, name: str, site: Path, text: str) -> list[dict[str, Any]]:
    """One editor session against the installed server serving ``base/state``."""
    workspace = base / f"workspace-{name}"
    workspace.mkdir(parents=True)
    uri = (workspace / "app.py").as_uri()
    client = LanguageClient(base, pythonpath=[site])
    try:
        client.initialize(workspace)
        client.open(uri, text)
        return client.first_publication(uri)
    finally:
        client.close()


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

    # 2. The installed CLI installs, activates and verifies the signed pack,
    #    trusted through a registry holding its one key.
    publication = tmp_path / "publication"
    publication.mkdir()
    pack = _witness_pack(publication)
    pack_id = pack.pack_id
    on = tmp_path / "pack-on"
    off = tmp_path / "pack-off"
    state = on / "state"
    trust(StatePaths(state), pack.public_key)
    cli = [sys.executable, "-m", "l9_debt_lsp.cli", "--state-root", str(state)]
    _run(
        *cli,
        "install-pack",
        "--manifest",
        str(pack.manifest),
        "--archive",
        str(pack.archive),
        env=env,
        cwd=empty,
    )
    _run(*cli, "activate-pack", "--pack-id", pack_id, env=env, cwd=empty)
    _run(*cli, "verify-installed-pack", "--pack-id", pack_id, env=env, cwd=empty)
    active = json.loads(_run(*cli, "active-pack", env=env, cwd=empty))
    assert active["pack_id"] == pack_id

    # 3. Four editor sessions against the installed server: pack ON / OFF by
    #    bad / corrected source. OFF is a state root nothing was activated in.
    assert KNOWN_CORRECTED != KNOWN_BAD
    assert not (off / "state").exists()
    published = {
        "pack_on_bad": _session(on, "bad", site, KNOWN_BAD),
        "pack_on_corrected": _session(on, "corrected", site, KNOWN_CORRECTED),
        "pack_off_bad": _session(off, "bad", site, KNOWN_BAD),
        "pack_off_corrected": _session(off, "corrected", site, KNOWN_CORRECTED),
    }
    cases = {
        name: case_outcome(
            diagnostics, canonical_rule_id=CANONICAL_RULE_ID, pack_id=pack_id
        )
        for name, diagnostics in published.items()
    }

    # 4. ON + bad: the prevented pattern is flagged and attributed to the pack.
    diagnostics = published["pack_on_bad"]
    findings = [item for item in diagnostics if item.get("code") == CANONICAL_RULE_ID]
    assert findings, f"no {CANONICAL_RULE_ID} diagnostic: {diagnostics}"
    finding = findings[0]
    assert finding["data"]["rule_pack_id"] == pack_id
    assert finding["data"]["rule_pack_version"] == pack.pack_version
    assert finding["data"]["provider_rule_id"] == pack.provider_rule_id
    # Semgrep matches the whole try statement; it must cover the bare except
    # (0-based line 3 of KNOWN_BAD).
    assert finding["range"]["start"]["line"] <= 3 <= finding["range"]["end"]["line"]
    assert pack.candidate_id not in json.dumps(diagnostics), (
        "the pack's reference is reported as not evaluated"
    )

    # 5. The other three cases. "No diagnostic of the rule" is all that is
    #    required of the corrected source: whether its analysis is reported
    #    complete is recorded (``analysis_complete``), because a
    #    semgrep_reference is confirmed executed only by a finding of it
    #    (``analysis/sdk_session.py`` ``_unconfirmed_references``), so a clean
    #    document under an active pack may be published as incomplete.
    assert not cases["pack_on_corrected"]["rule_diagnostic"], published[
        "pack_on_corrected"
    ]
    assert not cases["pack_off_corrected"]["rule_diagnostic"], published[
        "pack_off_corrected"
    ]
    for name in ("pack_off_bad", "pack_off_corrected"):
        assert not cases[name]["attributed_to_pack"], published[name]
        assert pack_id not in json.dumps(published[name]), (
            f"{name}: a session with no activated pack names the pack"
        )
    effect = pack_effect(cases)
    assert effect["effect"] in ("detection", "attribution_only")
    assert effect["corrected_source_has_no_rule_diagnostic"]

    if RECORD:
        record: dict[str, Any] = {
            "schema": "l9.lsp-editor-prevention-witness/v2",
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
            "pack": pack_record(pack),
            "session": ["initialize", "initialized", "textDocument/didOpen"],
            "documents": {"bad": KNOWN_BAD, "corrected": KNOWN_CORRECTED},
            "cases": cases,
            "pack_effect": effect,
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
