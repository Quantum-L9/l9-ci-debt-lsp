"""LSP-SEMGREP-DEP: a host without Semgrep fails closed, visibly.

Neither this package nor the SDK installs Semgrep, yet the SDK source evaluator
runs the packaged Semgrep profile through a ``semgrep`` executable on PATH.
Lane decision (b): the LSP does not declare Semgrep; when it is absent every
publication for an analysed document carries an ``l9.analysis.incomplete``
limitation naming Semgrep, ``l9/health`` names it too, and no publication is
ever empty or clean.

These tests drive the real server process over stdio (``LanguageClient`` from
``test_publish_over_jsonrpc``) with PATH stripped of every directory holding a
``semgrep``. The SDK evaluator is the boundary and uses the same stand-in
``l9_ci.evaluation`` convention as the other runtime tests: for a document
without markers it returns a complete, finding-free evaluation, i.e. an
evaluator that does not itself report the missing scanner. The guarantee under
test is therefore the LSP's own, not the SDK's message. Everything else --
JSON-RPC, adapter, scheduler, projection, builder, publisher and health -- is
the shipped code.
"""

from __future__ import annotations

import os
import stat
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from l9_debt_lsp.analysis.null_sdk import UnavailableAnalysisSession
from l9_debt_lsp.analysis.runtime import IncrementalAnalysisRuntime
from l9_debt_lsp.runtime.capabilities import phase_capabilities
from l9_debt_lsp.runtime.health import runtime_health
from l9_debt_lsp.runtime.scanner import (
    SEMGREP_MISSING_LIMITATION,
    semgrep_missing_limitation,
)
from tests.runtime.test_publish_over_jsonrpc import (
    KNOWN_GOOD,
    LanguageClient,
    codes,
    messages,
)

INCOMPLETE = "l9.analysis.incomplete"
SEMGREP_MISSING = "Semgrep is missing"


def _path_without_semgrep() -> list[str]:
    return [
        entry
        for entry in os.environ.get("PATH", "").split(os.pathsep)
        if entry and not (Path(entry) / "semgrep").exists()
    ]


def _serve(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, path: list[str]
) -> Iterator[tuple[LanguageClient, Path]]:
    monkeypatch.setenv("PATH", os.pathsep.join(path))
    language_client = LanguageClient(tmp_path)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    language_client.initialize(workspace)
    try:
        yield language_client, workspace
    finally:
        language_client.close()


@pytest.fixture
def without_semgrep(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[LanguageClient, Path]]:
    yield from _serve(tmp_path, monkeypatch, _path_without_semgrep())


@pytest.fixture
def with_semgrep(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[LanguageClient, Path]]:
    # Presence is a PATH lookup; the stand-in SDK never launches it.
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    executable = bin_dir / "semgrep"
    executable.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    executable.chmod(executable.stat().st_mode | stat.S_IXUSR)
    yield from _serve(tmp_path, monkeypatch, [str(bin_dir), *_path_without_semgrep()])


def _health(language_client: LanguageClient) -> dict[str, Any]:
    response = language_client.request("l9/health", {})
    result: dict[str, Any] = response["result"]
    return result


def test_publication_names_missing_semgrep_and_is_never_clean(
    without_semgrep: tuple[LanguageClient, Path],
) -> None:
    language_client, workspace = without_semgrep
    uri = (workspace / "app.py").as_uri()
    # A clean document: the stand-in evaluator reports it complete with no
    # finding, so only the LSP's own probe can make the publication incomplete.
    language_client.open(uri, KNOWN_GOOD)
    diagnostics = language_client.first_publication(uri)
    assert diagnostics, "a publication without Semgrep must never be empty"
    assert INCOMPLETE in codes(diagnostics)
    incomplete = [item for item in diagnostics if item.get("code") == INCOMPLETE]
    assert any(SEMGREP_MISSING in str(item["message"]) for item in incomplete)


def test_every_publication_names_missing_semgrep(
    without_semgrep: tuple[LanguageClient, Path],
) -> None:
    language_client, workspace = without_semgrep
    uri = (workspace / "app.py").as_uri()
    language_client.open(uri, KNOWN_GOOD, version=1)
    first = language_client.first_publication(uri)
    language_client.change(uri, KNOWN_GOOD + "x = 1\n", version=2)
    second = language_client.first_publication(uri)
    for diagnostics in (first, second):
        assert INCOMPLETE in codes(diagnostics)
        assert SEMGREP_MISSING in messages(diagnostics)


def test_health_names_missing_semgrep(
    without_semgrep: tuple[LanguageClient, Path],
) -> None:
    language_client, _workspace = without_semgrep
    health = _health(language_client)
    assert health["status"] != "healthy"
    assert any(SEMGREP_MISSING in item for item in health["limitations"])


def test_with_semgrep_present_nothing_names_it_missing(
    with_semgrep: tuple[LanguageClient, Path],
) -> None:
    language_client, workspace = with_semgrep
    uri = (workspace / "app.py").as_uri()
    language_client.open(uri, KNOWN_GOOD)
    diagnostics = language_client.first_publication(uri)
    assert SEMGREP_MISSING not in messages(diagnostics)
    health = _health(language_client)
    assert not any(SEMGREP_MISSING in item for item in health["limitations"])


# The probe itself, with the PATH lookup pinned.


def _absent(_name: str) -> str | None:
    return None


def _present(name: str) -> str | None:
    return f"/usr/bin/{name}"


def test_probe_reports_only_an_absent_executable() -> None:
    assert semgrep_missing_limitation(_absent) == SEMGREP_MISSING_LIMITATION
    assert semgrep_missing_limitation(_present) is None


def test_health_with_active_pack_degrades_without_semgrep() -> None:
    runtime = IncrementalAnalysisRuntime(UnavailableAnalysisSession())
    health = runtime_health(runtime, active_pack_id="pack_" + "a" * 64, which=_absent)
    assert health["status"] == "degraded"
    assert health["limitations"] == [SEMGREP_MISSING_LIMITATION]


def test_capabilities_name_missing_semgrep_only_when_absent() -> None:
    absent = phase_capabilities(which=_absent)["limitations"]
    present = phase_capabilities(which=_present)["limitations"]
    assert SEMGREP_MISSING_LIMITATION in absent
    assert SEMGREP_MISSING_LIMITATION not in present
