from __future__ import annotations

import json
from pathlib import Path

import pytest
from lsprotocol.types import (
    ClientCapabilities,
    CodeActionContext,
    CodeActionOptions,
    CodeActionParams,
    InitializeParams,
    Position,
    Range,
    TextDocumentIdentifier,
    TextDocumentSyncKind,
    TextDocumentSyncOptions,
)

import l9_debt_lsp.server as server_module
from l9_debt_lsp import __version__
from l9_debt_lsp.packs.paths import StatePaths
from l9_debt_lsp.telemetry.paths import TelemetryPaths


@pytest.fixture
def isolated_telemetry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Point the module-level server telemetry at a temp state root.

    Keeps ``l9/telemetry/report`` tests hermetic (no writes to the real user
    state directory) and resets the lazily-constructed singleton.
    """
    monkeypatch.setattr(server_module, "state_paths", StatePaths(tmp_path))
    monkeypatch.setattr(server_module, "_effectiveness", None)


@pytest.fixture
def empty_state_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Give the module-level server a state root that holds no pack.

    ``server.state_paths`` is bound at import to the machine's default state
    root (``L9_DEBT_LSP_STATE_ROOT`` or the per-user directory). On a machine
    with an activated defense pack that root is not empty, so a test asserting
    the no-active-pack behaviour must supply the empty root itself instead of
    assuming the machine has none.
    """
    root = tmp_path / "state"
    monkeypatch.setattr(server_module, "state_paths", StatePaths(root))
    return root


def test_server_version_tracks_package_version() -> None:
    assert server_module.SERVER_VERSION == __version__


def test_dormant_features_are_registered() -> None:
    features = set(server_module.server.lsp.fm.features)
    # These handlers were built but never wired before the preflight pass.
    assert "textDocument/codeAction" in features
    assert "l9/health" in features
    assert "l9/telemetry/report" in features
    # Existing lifecycle handlers remain wired.
    for method in (
        "textDocument/didOpen",
        "textDocument/didChange",
        "textDocument/didClose",
    ):
        assert method in features


def test_no_user_initialize_feature_shadows_the_advertised_capabilities() -> None:
    # pygls answers initialize with its built-in handler; a user feature of
    # the same name runs after it and its result never reaches the client
    # (LSP-SYNC-KIND). Capabilities are declared through the LanguageServer
    # and feature options instead, so no such dead handler may exist.
    assert "initialize" not in server_module.server.lsp.fm.features
    assert not hasattr(server_module, "initialize")


def test_initialize_advertises_a_backed_code_action_provider() -> None:
    # The result pygls actually sends: its built-in initialize handler.
    result = server_module.server.lsp.lsp_initialize(
        InitializeParams(capabilities=ClientCapabilities(), process_id=None)
    )
    provider = result.capabilities.code_action_provider
    assert provider == CodeActionOptions(
        code_action_kinds=["quickfix"],
        resolve_provider=False,
    )
    sync = result.capabilities.text_document_sync
    assert isinstance(sync, TextDocumentSyncOptions)
    assert sync.change == TextDocumentSyncKind.Incremental
    assert sync.change == server_module.TEXT_DOCUMENT_SYNC_KIND
    assert result.server_info is not None
    assert result.server_info.name == server_module.SERVER_NAME
    assert result.server_info.version == server_module.SERVER_VERSION
    # The advertised quickfix provider now has a registered handler behind it.
    assert "textDocument/codeAction" in server_module.server.lsp.fm.features


def test_bootstrap_pack_is_the_unconfigured_placeholder() -> None:
    pack = server_module.bootstrap_pack()
    assert pack.pack_version == "unconfigured"
    assert pack.pack_id.startswith("pack_")


def test_resolve_pack_context_falls_back_to_bootstrap_when_no_active_pack(
    empty_state_root: Path,
) -> None:
    pack = server_module.resolve_pack_context()
    assert pack.pack_version == "unconfigured"


def test_configured_active_pack_id_is_none_without_activation(
    empty_state_root: Path,
) -> None:
    assert server_module.configured_active_pack_id() is None
    # Reading the pointer of an empty root creates nothing under it.
    assert not empty_state_root.exists()


def test_plain_coerces_namespaces_and_nested_containers() -> None:
    class Namespace:
        def __init__(self) -> None:
            self.a = 1
            self.b = [{"c": 2}]

    coerced = server_module._plain(Namespace())
    assert coerced == {"a": 1, "b": [{"c": 2}]}


def test_health_handler_reports_degraded_without_active_pack(
    empty_state_root: Path,
) -> None:
    health = server_module.l9_health(None)
    assert health["schema_version"] == "l9.runtime-health/v1"
    assert health["status"] == "degraded"
    assert health["active_pack_id"] is None
    assert health["limitations"]


def test_code_action_handler_returns_empty_for_unknown_document() -> None:
    params = CodeActionParams(
        text_document=TextDocumentIdentifier(uri="file:///unknown.py"),
        range=Range(start=Position(0, 0), end=Position(0, 0)),
        context=CodeActionContext(diagnostics=[]),
    )
    assert server_module.code_action(params) == []


def test_telemetry_report_ignores_payload_without_event(
    isolated_telemetry: None,
) -> None:
    result = server_module.l9_telemetry_report({"diagnostic": {"data": {}}})
    assert result["status"] == "ignored"


def test_telemetry_report_refuses_diagnostic_shown_and_persists_nothing(
    isolated_telemetry: None,
) -> None:
    # Default (missing) policy grants no consent: the report is refused before
    # any telemetry state is created, so nothing is persisted (#94).
    diagnostic = {
        "data": {
            "rule_pack_id": "pack_" + "a" * 64,
            "rule_pack_version": "1.0.0",
            "corpus_snapshot": "cs_" + "b" * 64,
            "canonical_rule_id": "L9-RULE-1",
            "provider_rule_id": "provider-1",
            "finding_id": "finding_" + "c" * 32,
            "analysis_request_id": "request_" + "d" * 32,
            "limitations": [],
        }
    }
    result = server_module.l9_telemetry_report(
        {"event": "diagnostic_shown", "diagnostic": diagnostic}
    )
    assert result["status"] == "refused"
    assert result["event"] == "diagnostic_shown"
    assert not TelemetryPaths(server_module.state_paths).root.exists()


def test_telemetry_report_reports_error_for_unsupported_event(
    isolated_telemetry: None,
) -> None:
    # Unsupported events must never propagate an exception to the editor.
    result = server_module.l9_telemetry_report({"event": "does_not_exist"})
    assert result["status"] == "error"


def test_a_report_keeps_its_keys_over_the_wire(isolated_telemetry: None) -> None:
    """pygls hands a custom method named tuples, not dicts, as its params."""
    message = json.loads(
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "l9/telemetry/report",
                "params": {
                    "event": "diagnostic_dismissed",
                    "diagnostic": {"data": {"canonical_rule_id": "L9-RULE-1"}},
                },
            }
        ),
        object_hook=server_module.server.lsp._deserialize_message,
    )
    assert isinstance(message.params, tuple)
    assert server_module._plain(message.params) == {
        "event": "diagnostic_dismissed",
        "diagnostic": {"data": {"canonical_rule_id": "L9-RULE-1"}},
    }
    # Understood, and so refused for want of consent; it used to be "ignored".
    assert server_module.l9_telemetry_report(message.params)["status"] == "refused"
