"""Consent is a per-event gate (LSP-CONSENT-REMEDIATION, #94).

Revoking consent stops the next event, including one inside a publication
that is already being spooled, and the client ``l9/telemetry/report`` path
applies the same gate as server-side emission: spool only under ``granted``
or ``organization_required``; a missing policy is never created.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

import l9_debt_lsp.server as server_module
from l9_debt_lsp.packs.paths import StatePaths
from l9_debt_lsp.telemetry.paths import TelemetryPaths
from l9_debt_lsp.telemetry.service import TelemetryService
from tests.telemetry.test_attributed_emission import (
    SCHEMAS,
    diagnostic,
    spooled,
    write_policy,
)

NOT_GRANTED = [
    ("local_only", "not_granted"),
    ("local_only", "not_required"),
    ("user_opt_in", "not_granted"),
    ("organization_controlled", "organization_disabled"),
]
GRANTED = [
    ("user_opt_in", "granted"),
    ("organization_controlled", "organization_required"),
]


@pytest.fixture
def isolated_server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> StatePaths:
    paths = StatePaths(tmp_path)
    monkeypatch.setattr(server_module, "state_paths", paths)
    monkeypatch.setattr(server_module, "_effectiveness", None)
    return paths


def revoke_after_first_spool(
    paths: StatePaths, monkeypatch: pytest.MonkeyPatch
) -> list[str]:
    """Write a not_granted policy right after the first event is spooled."""
    service = server_module.effectiveness_telemetry().service
    original = service.emit
    calls: list[str] = []

    def emit_then_revoke(**kwargs: Any) -> Any:
        result = original(**kwargs)
        calls.append(kwargs["event_type"])
        if len(calls) == 1:
            write_policy(paths, mode="user_opt_in", consent="not_granted")
        return result

    monkeypatch.setattr(service, "emit", emit_then_revoke)
    return calls


def test_revocation_mid_publication_stops_the_next_event(
    isolated_server: StatePaths, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_policy(isolated_server, mode="user_opt_in", consent="granted")
    revoke_after_first_spool(isolated_server, monkeypatch)
    shown = [diagnostic(f"L9-RULE-{index}") for index in range(5)]

    # Through the real worker, as a publication schedules it.
    assert server_module.schedule_diagnostics_shown(shown) is True
    server_module.wait_for_telemetry(timeout=10)

    events = spooled(isolated_server)
    assert [event["canonical_rule_id"] for event in events] == ["L9-RULE-0"]


def test_service_emit_rereads_consent_for_every_event(
    isolated_server: StatePaths,
) -> None:
    write_policy(isolated_server, mode="user_opt_in", consent="granted")
    service = TelemetryService(
        paths=TelemetryPaths(isolated_server),
        schema_root=SCHEMAS,
        client_name="test",
        client_version="1.0.0",
        lsp_version="1.0.0",
    )
    assert service.emit(event_type="diagnostic_shown") is not None
    write_policy(isolated_server, mode="user_opt_in", consent="not_granted")
    assert service.emit(event_type="diagnostic_shown") is None
    assert len(spooled(isolated_server)) == 1


@pytest.mark.parametrize(("mode", "consent"), NOT_GRANTED)
def test_service_emit_spools_nothing_without_consent(
    isolated_server: StatePaths, mode: str, consent: str
) -> None:
    """Persistence enabled by mode is not consent (the #94 mode-only gate)."""
    write_policy(isolated_server, mode=mode, consent=consent)
    service = TelemetryService(
        paths=TelemetryPaths(isolated_server),
        schema_root=SCHEMAS,
        client_name="test",
        client_version="1.0.0",
        lsp_version="1.0.0",
    )
    assert service.emit(event_type="diagnostic_shown") is None
    assert spooled(isolated_server) == []


@pytest.mark.parametrize(("mode", "consent"), NOT_GRANTED)
def test_report_without_consent_is_refused_and_spools_nothing(
    isolated_server: StatePaths, mode: str, consent: str
) -> None:
    write_policy(isolated_server, mode=mode, consent=consent)
    result = server_module.l9_telemetry_report(
        {"event": "diagnostic_shown", "diagnostic": diagnostic("L9-RULE-1")}
    )
    assert result["status"] == "refused"
    assert spooled(isolated_server) == []


def test_report_without_policy_creates_no_telemetry_state(
    isolated_server: StatePaths,
) -> None:
    result = server_module.l9_telemetry_report(
        {"event": "diagnostic_shown", "diagnostic": diagnostic("L9-RULE-1")}
    )
    assert result["status"] == "refused"
    assert not TelemetryPaths(isolated_server).root.exists()


@pytest.mark.parametrize(("mode", "consent"), GRANTED)
def test_report_under_consent_spools_exactly_one_event(
    isolated_server: StatePaths, mode: str, consent: str
) -> None:
    write_policy(isolated_server, mode=mode, consent=consent)
    result = server_module.l9_telemetry_report(
        {"event": "diagnostic_shown", "diagnostic": diagnostic("L9-RULE-1")}
    )
    assert result == {"status": "accepted", "event": "diagnostic_shown"}
    events = spooled(isolated_server)
    assert [(event["event_type"], event["canonical_rule_id"]) for event in events] == [
        ("diagnostic_shown", "L9-RULE-1")
    ]


def test_unsupported_report_is_an_error_before_any_consent_read(
    isolated_server: StatePaths,
) -> None:
    result = server_module.l9_telemetry_report({"event": "does_not_exist"})
    assert result == {"status": "error"}
    assert not TelemetryPaths(isolated_server).root.exists()
