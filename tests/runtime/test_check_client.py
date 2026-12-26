"""``l9-debt-lsp-check``: the headless client relays the real server's diagnosis.

The client must not evaluate anything itself. These tests run it against the
checkout's server with the deterministic SDK stand-in (the same one
``test_publish_over_jsonrpc`` uses), so every diagnostic asserted here can only
have come from a ``textDocument/publishDiagnostics`` the server sent. The
installed-wheel, real-SDK case lives in ``tests/witness``.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from l9_debt_lsp import __version__, check
from l9_debt_lsp.packs.paths import StatePaths
from tests.runtime.test_publish_over_jsonrpc import (
    FAKE_EVALUATION,
    KNOWN_BAD,
    KNOWN_GOOD,
)
from tests.telemetry.test_attributed_emission import spooled, write_policy

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def server_env(tmp_path: Path) -> dict[str, str]:
    package = tmp_path / "fake_sdk" / "l9_ci"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "evaluation.py").write_text(FAKE_EVALUATION, encoding="utf-8")
    return {
        **os.environ,
        "PYTHONPATH": os.pathsep.join([str(package.parent), str(ROOT / "src")]),
        "L9_DEBT_LSP_STATE_ROOT": str(tmp_path / "state"),
    }


def _write(directory: Path, name: str, text: str) -> Path:
    path = directory / name
    path.write_text(text, encoding="utf-8")
    return path


def _codes(entry: dict) -> list[str]:
    return [item.get("code") for item in entry["diagnostics"]]


def test_known_bad_relays_the_servers_canonical_finding(
    tmp_path: Path, server_env: dict[str, str]
) -> None:
    bad = _write(tmp_path, "bad.py", KNOWN_BAD)
    status, result = check.check_files([bad], root=tmp_path, env=server_env)
    assert status == 0
    assert result["schema"] == check.SCHEMA
    assert result["server"]["name"] == "l9-ci-debt-lsp"
    (entry,) = result["files"]
    assert entry["status"] == "published"
    assert entry["document_version"] == 1
    assert "L9-PYTHON-BROAD-EXCEPT" in _codes(entry)
    finding = next(
        item
        for item in entry["diagnostics"]
        if item["code"] == "L9-PYTHON-BROAD-EXCEPT"
    )
    # Lineage is the server's own projection, untouched by the client.
    assert finding["data"]["schema_version"] == "l9.diagnostic-data/v1"
    assert finding["data"]["canonical_rule_id"] == "L9-PYTHON-BROAD-EXCEPT"
    assert finding["data"]["document_version"] == 1
    assert "rule_pack_id" in finding["data"]


def test_corrected_content_clears_the_finding(
    tmp_path: Path, server_env: dict[str, str]
) -> None:
    good = _write(tmp_path, "good.py", KNOWN_GOOD)
    status, result = check.check_files([good], root=tmp_path, env=server_env)
    assert status == 0
    (entry,) = result["files"]
    assert entry["status"] == "published"
    assert "L9-PYTHON-BROAD-EXCEPT" not in _codes(entry)


def test_one_session_reports_each_file_against_its_own_content(
    tmp_path: Path, server_env: dict[str, str]
) -> None:
    bad = _write(tmp_path, "bad.py", KNOWN_BAD)
    good = _write(tmp_path, "good.py", KNOWN_GOOD)
    status, result = check.check_files([bad, good], root=tmp_path, env=server_env)
    assert status == 0
    by_name = {Path(entry["path"]).name: entry for entry in result["files"]}
    assert "L9-PYTHON-BROAD-EXCEPT" in _codes(by_name["bad.py"])
    assert "L9-PYTHON-BROAD-EXCEPT" not in _codes(by_name["good.py"])
    assert by_name["bad.py"]["content_sha256"] != by_name["good.py"]["content_sha256"]


def _consent(server_env: dict[str, str]) -> None:
    write_policy(
        StatePaths(Path(server_env["L9_DEBT_LSP_STATE_ROOT"])),
        mode="user_opt_in",
        consent="granted",
    )


def _events(server_env: dict[str, str]) -> list[tuple[str, str | None]]:
    events = spooled(StatePaths(Path(server_env["L9_DEBT_LSP_STATE_ROOT"])))
    return [
        (event["event_type"], event["outcome"])
        for event in sorted(events, key=lambda event: event["occurred_at"])
    ]


def test_separate_checks_count_a_finding_once(
    tmp_path: Path, server_env: dict[str, str]
) -> None:
    _consent(server_env)
    for text in (KNOWN_BAD, "# moved\n" + KNOWN_BAD, KNOWN_GOOD):
        edited = _write(tmp_path, "edited.py", text)
        check.check_files([edited], root=tmp_path, env=server_env)
    # No pack is active here, so each analysis is limited and proves no
    # correction (tests/telemetry/test_rule_outcome.py has the complete case).
    assert _events(server_env) == [("diagnostic_shown", None)]


def test_a_finding_the_reader_is_not_shown_is_published_but_not_counted(
    tmp_path: Path, server_env: dict[str, str]
) -> None:
    _consent(server_env)
    bad = _write(tmp_path, "bad.py", KNOWN_BAD)
    lines = json.dumps({str(bad.resolve()): [[90, 99]]})
    _, result = check.check_files(
        [bad], root=tmp_path, env={**server_env, check.VISIBLE_LINES_ENV: lines}
    )
    assert "L9-PYTHON-BROAD-EXCEPT" in _codes(result["files"][0])
    assert _events(server_env) == []


@pytest.mark.parametrize("value", [None, "", "{", "[]"])
def test_visible_lines_that_cannot_be_read_hide_nothing(value: str | None) -> None:
    assert check._visible_lines(value) == {}


def test_unsupported_language_is_not_sent_and_not_clean(
    tmp_path: Path, server_env: dict[str, str]
) -> None:
    notes = _write(tmp_path, "notes.md", "except: everything\n")
    status, result = check.check_files([notes], root=tmp_path, env=server_env)
    assert status == 0
    (entry,) = result["files"]
    assert entry["status"] == "unsupported"
    assert "diagnostics" not in entry
    # Nothing to evaluate means no server was started for it.
    assert result["server"] is None


def test_a_publication_that_does_not_arrive_is_a_timeout_not_clean(
    tmp_path: Path, server_env: dict[str, str]
) -> None:
    # The stand-in sleeps 3 s on SLOW_SUPERSEDED before answering.
    slow = _write(tmp_path, "slow.py", "# SLOW_SUPERSEDED\n" + KNOWN_BAD)
    status, result = check.check_files(
        [slow], root=tmp_path, env=server_env, timeout=0.5
    )
    assert status == 0
    (entry,) = result["files"]
    assert entry["status"] == "timeout"
    assert "not clean" in entry["reason"]
    assert "diagnostics" not in entry


def test_a_server_that_cannot_start_is_reported_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bad = _write(tmp_path, "bad.py", KNOWN_BAD)
    # A server module that exits at import: no initialize response arrives.
    monkeypatch.setattr(check, "SERVER_MODULE", "l9_debt_lsp_no_such_server")
    status, result = check.check_files([bad], root=tmp_path, env=dict(os.environ))
    assert status == 1
    (entry,) = result["files"]
    assert entry["status"] == "server_unavailable"
    assert "diagnostics" not in entry


def test_cli_prints_one_json_document(
    tmp_path: Path,
    server_env: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    bad = _write(tmp_path, "bad.py", KNOWN_BAD)
    for key, value in server_env.items():
        monkeypatch.setenv(key, value)
    assert check.main(["--root", str(tmp_path), str(bad)]) == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed["files"][0]["status"] == "published"


def test_cli_reports_the_package_version(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as exit_info:
        check.main(["--version"])
    assert exit_info.value.code == 0
    assert capsys.readouterr().out.strip() == f"l9-debt-lsp-check {__version__}"


def test_cli_refuses_a_nonpositive_timeout(tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        check.main(["--timeout", "0", str(tmp_path / "bad.py")])
