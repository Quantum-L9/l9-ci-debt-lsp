"""LSP-EMIT: attributed events reach the spool only under granted consent.

``pack_activated`` / ``pack_rollback`` come from activation itself and
``diagnostic_shown`` from the server's publish path, each carrying the pack
id/version and corpus snapshot (and, for diagnostics, the canonical rule id).
Nothing is spooled unless the stored policy grants consent, and a missing
policy leaves no telemetry footprint at all.
"""

from __future__ import annotations

import re
import threading
from pathlib import Path
from typing import Any, cast

import pytest

import l9_debt_lsp.server as server_module
from l9_debt_lsp.analysis.identity import document_identity
from l9_debt_lsp.contracts.schema import SchemaValidator
from l9_debt_lsp.diagnostics.limitations import (
    ANALYSIS_INCOMPLETE,
    limitation_diagnostic,
)
from l9_debt_lsp.diagnostics.models import (
    CanonicalDiagnostic,
    DiagnosticPublication,
    Position,
    Range,
)
from l9_debt_lsp.packs.activation import ActivationManager
from l9_debt_lsp.packs.paths import StatePaths
from l9_debt_lsp.runtime.capabilities import phase_capabilities
from l9_debt_lsp.runtime.rule_outcomes import FindingOutcomeTracker
from l9_debt_lsp.telemetry.models import TelemetryPolicy
from l9_debt_lsp.telemetry.paths import TelemetryPaths
from l9_debt_lsp.telemetry.policy import TelemetryPolicyStore
from l9_debt_lsp.telemetry.spool import TelemetrySpool
from tests.runtime.test_activation import create_installed_pack

ROOT = Path(__file__).resolve().parents[2]
SCHEMAS = ROOT / "schemas" / "lsp"
PACK_A = "pack_" + "a" * 64
PACK_B = "pack_" + "e" * 64
CORPUS = "cs_" + "b" * 64
ENDPOINT = "https://telemetry.example.invalid/v1/events"
ALLOWLIST = ("https://telemetry.example.invalid/",)


def write_policy(paths: StatePaths, *, mode: str, consent: str) -> None:
    telemetry = TelemetryPaths(paths)
    telemetry.initialize()
    delivers = (mode == "user_opt_in" and consent == "granted") or (
        mode == "organization_controlled" and consent == "organization_required"
    )
    TelemetryPolicyStore(
        path=telemetry.policy,
        schema_path=SCHEMAS / "telemetry-policy.schema.json",
    ).save(
        TelemetryPolicy(
            mode=mode,
            consent=consent,
            endpoint=ENDPOINT if delivers else None,
            endpoint_allowlist=ALLOWLIST if delivers else (),
            retention_days=30,
            organization_policy_id=None,
            limitations=(),
        )
    )


def spooled(paths: StatePaths) -> list[dict[str, Any]]:
    telemetry = TelemetryPaths(paths)
    if not telemetry.events.is_dir():
        return []
    spool = TelemetrySpool(
        event_root=telemetry.events,
        dead_letter_root=telemetry.dead_letter,
        retention_days=30,
    )
    return [dict(event) for _, event in spool.batch(maximum_events=1000)]


def activate_then_rollback(paths: StatePaths) -> None:
    create_installed_pack(paths, pack_id=PACK_A, version="1.0.0", archive_hash="1" * 64)
    create_installed_pack(paths, pack_id=PACK_B, version="2.0.0", archive_hash="2" * 64)
    manager = ActivationManager(paths=paths, schema_root=SCHEMAS)
    manager.activate(PACK_A)
    manager.activate(PACK_B)
    manager.rollback()


def diagnostic(rule: str) -> dict[str, object]:
    return {
        "data": {
            "rule_pack_id": PACK_A,
            "rule_pack_version": "1.0.0",
            "corpus_snapshot": CORPUS,
            "canonical_rule_id": rule,
            "provider_rule_id": "provider." + rule.lower(),
            "finding_id": "finding_" + "f" * 64,
            "analysis_request_id": "request_" + "c" * 64,
            "limitations": [],
        }
    }


async def publish(uri: str, diagnostics: list[dict[str, object]]) -> None:
    """Run the server's publish path once: publish, then report what it showed."""
    document_id = document_identity(uri)
    workspace_id = "workspace_" + "e" * 64

    async def evaluate_and_publish(**_ids: str) -> DiagnosticPublication:
        await server_module.publish_callback(uri, diagnostics)
        at = Range(start=Position(2, 0), end=Position(2, 6))
        return DiagnosticPublication(
            publication_id="publication_" + "0" * 64,
            workspace_id=workspace_id,
            workspace_generation=1,
            document_id=document_id,
            document_uri=uri,
            document_version=1,
            rule_pack_id=PACK_A,
            rule_pack_version="1.0.0",
            analysis_request_id="request_" + "c" * 64,
            analysis_status="complete",
            diagnostics=tuple(
                CanonicalDiagnostic(
                    range=at,
                    severity=2,
                    code="rule",
                    source="l9-ci-debt",
                    message="finding",
                    tags=(),
                    related_information=(),
                    data=cast(dict[str, Any], value["data"]),
                )
                for value in diagnostics
            ),
            limitations=(),
        )

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(
            server_module.diagnostic_service,
            "evaluate_and_publish",
            evaluate_and_publish,
        )
        patch.setattr(
            server_module, "workspace_by_document", {document_id: workspace_id}
        )
        patch.setattr(server_module, "finding_outcomes", FindingOutcomeTracker())
        await server_module.evaluate_publish_and_track(
            workspace_id=workspace_id, document_id=document_id
        )


@pytest.fixture
def isolated_server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> StatePaths:
    paths = StatePaths(tmp_path)
    monkeypatch.setattr(server_module, "state_paths", paths)
    monkeypatch.setattr(server_module, "_effectiveness", None)
    return paths


@pytest.mark.parametrize(
    ("mode", "consent"),
    [
        ("local_only", "not_granted"),
        ("local_only", "not_required"),
        ("user_opt_in", "not_granted"),
        ("organization_controlled", "organization_disabled"),
    ],
)
def test_no_events_without_granted_consent(
    isolated_server: StatePaths, mode: str, consent: str
) -> None:
    write_policy(isolated_server, mode=mode, consent=consent)
    activate_then_rollback(isolated_server)
    server_module.emit_diagnostics_shown([diagnostic("L9-PYTHON-BROAD-EXCEPT")])
    assert spooled(isolated_server) == []


def test_missing_policy_spools_nothing_and_creates_no_telemetry_state(
    isolated_server: StatePaths,
) -> None:
    activate_then_rollback(isolated_server)
    server_module.emit_diagnostics_shown([diagnostic("L9-PYTHON-BROAD-EXCEPT")])
    assert not TelemetryPaths(isolated_server).root.exists()


@pytest.mark.parametrize(
    ("mode", "consent"),
    [("user_opt_in", "granted"), ("organization_controlled", "organization_required")],
)
def test_granted_consent_spools_schema_valid_pack_events(
    isolated_server: StatePaths, mode: str, consent: str
) -> None:
    write_policy(isolated_server, mode=mode, consent=consent)
    activate_then_rollback(isolated_server)
    events = sorted(spooled(isolated_server), key=lambda event: event["sequence"])
    validator = SchemaValidator(SCHEMAS / "telemetry-event.schema.json")
    for event in events:
        validator.validate(event)
    assert [
        (event["event_type"], event["rule_pack_id"], event["rule_pack_version"])
        for event in events
    ] == [
        ("pack_activated", PACK_A, "1.0.0"),
        ("pack_activated", PACK_B, "2.0.0"),
        ("pack_rollback", PACK_A, "1.0.0"),
    ]
    for event in events:
        assert event["corpus_snapshot"] == CORPUS
        # A pack transition is not one rule; attribution is never invented.
        assert event["canonical_rule_id"] is None


async def test_publish_emits_attributed_diagnostic_shown_under_consent(
    isolated_server: StatePaths, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_policy(isolated_server, mode="user_opt_in", consent="granted")
    published: list[tuple[str, list[object]]] = []
    monkeypatch.setattr(
        server_module.server,
        "publish_diagnostics",
        lambda uri, values: published.append((uri, values)),
    )
    monkeypatch.setattr(server_module, "to_lsp_diagnostic", lambda value: value)
    shown = [diagnostic("L9-PYTHON-BROAD-EXCEPT"), diagnostic("L9-PYTHON-OTHER")]

    await publish("untitled:fixture", shown)
    server_module.wait_for_telemetry(timeout=10)

    assert len(published) == 1
    events = spooled(isolated_server)
    validator = SchemaValidator(SCHEMAS / "telemetry-event.schema.json")
    for event in events:
        validator.validate(event)
    assert sorted(
        (
            event["event_type"],
            event["canonical_rule_id"],
            event["rule_pack_id"],
            event["rule_pack_version"],
            event["corpus_snapshot"],
        )
        for event in events
    ) == [
        ("diagnostic_shown", "L9-PYTHON-BROAD-EXCEPT", PACK_A, "1.0.0", CORPUS),
        ("diagnostic_shown", "L9-PYTHON-OTHER", PACK_A, "1.0.0", CORPUS),
    ]


async def test_an_incomplete_analysis_note_is_shown_but_never_counted(
    isolated_server: StatePaths, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_policy(
        isolated_server, mode="organization_controlled", consent="organization_required"
    )
    published: list[tuple[str, list[object]]] = []
    monkeypatch.setattr(
        server_module.server,
        "publish_diagnostics",
        lambda uri, values: published.append((uri, values)),
    )
    monkeypatch.setattr(server_module, "to_lsp_diagnostic", lambda value: value)
    note = limitation_diagnostic(
        document_id="document_" + "d" * 64,
        document_version=1,
        rule_pack_id=PACK_A,
        rule_pack_version="1.0.0",
        corpus_snapshot=CORPUS,
        analysis_request_id="request_" + "c" * 64,
        limitations=("Analysis timed out.",),
    ).as_dict()

    await publish("untitled:fixture", [note, diagnostic("L9-PYTHON-BROAD-EXCEPT")])
    server_module.wait_for_telemetry(timeout=10)

    assert len(published[0][1]) == 2, "the editor still shows the note"
    assert [event["canonical_rule_id"] for event in spooled(isolated_server)] == [
        "L9-PYTHON-BROAD-EXCEPT"
    ]


@pytest.mark.parametrize(
    "event",
    ["diagnostic_shown", "diagnostic_dismissed", "false_positive_disposition"],
)
def test_an_editor_report_about_the_note_is_never_counted(
    isolated_server: StatePaths, event: str
) -> None:
    write_policy(isolated_server, mode="user_opt_in", consent="granted")
    note = diagnostic("L9-PYTHON-BROAD-EXCEPT")
    data = note["data"]
    assert isinstance(data, dict)
    data["canonical_rule_id"] = ANALYSIS_INCOMPLETE
    server_module.l9_telemetry_report(
        {"event": event, "diagnostic": note, "disposition": "false_positive"}
    )
    assert spooled(isolated_server) == []


async def test_publish_without_consent_publishes_but_spools_nothing(
    isolated_server: StatePaths, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_policy(isolated_server, mode="local_only", consent="not_granted")
    published: list[tuple[str, list[object]]] = []
    monkeypatch.setattr(
        server_module.server,
        "publish_diagnostics",
        lambda uri, values: published.append((uri, values)),
    )
    monkeypatch.setattr(server_module, "to_lsp_diagnostic", lambda value: value)

    await publish("untitled:fixture", [diagnostic("L9-PYTHON-BROAD-EXCEPT")])
    server_module.wait_for_telemetry(timeout=10)

    assert len(published) == 1
    assert spooled(isolated_server) == []


async def test_publish_does_not_wait_for_telemetry(
    isolated_server: StatePaths, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Spooling runs on the telemetry worker, never on the LSP event loop."""
    release = threading.Event()
    started = threading.Event()

    def blocked_emit(_diagnostics: list[dict[str, object]]) -> None:
        started.set()
        release.wait(timeout=10)

    monkeypatch.setattr(server_module, "emit_diagnostics_shown", blocked_emit)
    published: list[tuple[str, list[object]]] = []
    monkeypatch.setattr(
        server_module.server,
        "publish_diagnostics",
        lambda uri, values: published.append((uri, values)),
    )
    monkeypatch.setattr(server_module, "to_lsp_diagnostic", lambda value: value)
    try:
        await publish("untitled:fixture", [diagnostic("L9-PYTHON-BROAD-EXCEPT")])
        # Publication returned while telemetry is still blocked on the worker.
        assert len(published) == 1
        assert started.wait(timeout=10)
        assert not release.is_set()
    finally:
        release.set()
        server_module.wait_for_telemetry(timeout=10)


def test_full_backlog_drops_telemetry_instead_of_queueing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        server_module, "_telemetry_backlog", threading.BoundedSemaphore(1)
    )
    release = threading.Event()
    monkeypatch.setattr(
        server_module,
        "emit_diagnostics_shown",
        lambda _diagnostics: release.wait(timeout=10),
    )
    try:
        shown = [diagnostic("L9-PYTHON-BROAD-EXCEPT")]
        assert server_module.schedule_diagnostics_shown(shown) is True
        assert server_module.schedule_diagnostics_shown(shown) is False
        assert server_module.schedule_diagnostics_shown([]) is False
    finally:
        release.set()
        server_module.wait_for_telemetry(timeout=10)


def test_rule_outcomes_capability_matches_emission() -> None:
    """A capability claims only what some code path actually emits.

    The ``"rule_outcome"`` literal appears in source where the event type is
    declared as supported and where the server emits it for a resolved finding
    (``runtime/telemetry_service.py``), so the ``rule_outcomes`` capability is
    advertised. Emission itself is proven in ``test_rule_outcome.py``.
    """
    source = ROOT / "src" / "l9_debt_lsp"
    occurrences = sorted(
        str(path.relative_to(source))
        for path in source.rglob("*.py")
        for _ in re.finditer(r'"rule_outcome"', path.read_text(encoding="utf-8"))
    )
    assert occurrences == ["runtime/telemetry_service.py", "telemetry/events.py"]
    assert phase_capabilities()["capabilities"]["rule_outcomes"] is True


def test_telemetry_fault_never_fails_activation(
    isolated_server: StatePaths,
) -> None:
    telemetry = TelemetryPaths(isolated_server)
    telemetry.initialize()
    telemetry.policy.write_text("{not json", encoding="utf-8")
    create_installed_pack(
        isolated_server, pack_id=PACK_A, version="1.0.0", archive_hash="1" * 64
    )
    manager = ActivationManager(paths=isolated_server, schema_root=SCHEMAS)
    pointer = manager.activate(PACK_A)
    assert pointer.pack_id == PACK_A
    assert manager.load_active() is not None
    assert spooled(isolated_server) == []


# --- Auditor findings (CI-CONSTELLATION v4, lane LSP-EMIT, PR #93) ----------
# Added by the independent auditor. The builder must not edit, move or delete
# the functions below; fix the emission path instead.


async def test_audit_revocation_stops_emission_within_a_publication(
    isolated_server: StatePaths, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Consent revoked mid-publication stops every later diagnostic_shown.

    Consent is read once per publication, and TelemetryService.emit gates only
    on the policy mode, so after a revocation the rest of the publication's
    diagnostics are still spooled. Revocation must stop further emission
    immediately: only the event spooled before it may remain.
    """
    write_policy(isolated_server, mode="user_opt_in", consent="granted")
    monkeypatch.setattr(server_module.server, "publish_diagnostics", lambda u, v: None)
    monkeypatch.setattr(server_module, "to_lsp_diagnostic", lambda value: value)
    telemetry = server_module.effectiveness_telemetry()
    original = telemetry.diagnostic_shown

    def shown_then_revoked(value: dict[str, object]) -> object:
        result = original(value)
        write_policy(isolated_server, mode="user_opt_in", consent="not_granted")
        return result

    monkeypatch.setattr(telemetry, "diagnostic_shown", shown_then_revoked)
    shown = [diagnostic(f"L9-PYTHON-RULE-{index}") for index in range(5)]

    await publish("untitled:fixture", shown)
    server_module.wait_for_telemetry(timeout=10)

    assert [event["canonical_rule_id"] for event in spooled(isolated_server)] == [
        "L9-PYTHON-RULE-0"
    ]
