"""F05: a finding the developer corrected is reported, not only one shown.

The server emits ``rule_outcome`` with outcome ``finding_resolved`` when a
finding it published is gone from the next comparable publication of the same
document. Clean code, an incomplete analysis, a pack change, a moved finding
and a closed document all report nothing.
"""

from __future__ import annotations

from typing import Any

import pytest

import l9_debt_lsp.server as server_module
from l9_debt_lsp.contracts.schema import SchemaValidator
from l9_debt_lsp.diagnostics.limitations import limitation_diagnostic
from l9_debt_lsp.diagnostics.models import (
    CanonicalDiagnostic,
    DiagnosticPublication,
    Position,
    Range,
)
from l9_debt_lsp.packs.paths import StatePaths
from l9_debt_lsp.runtime.rule_outcomes import ResolvedFindingTracker
from tests.telemetry.test_attributed_emission import (
    CORPUS,
    PACK_A,
    PACK_B,
    SCHEMAS,
    spooled,
    write_policy,
)

WORKSPACE = "workspace_" + "c" * 64
DOCUMENT = "doc_" + "a" * 64
RULE = "L9-PYTHON-BROAD-EXCEPT"
OTHER_RULE = "L9-PYTHON-OTHER"


def finding(
    rule: str,
    *,
    digest: str,
    line: int = 3,
    pack: str = PACK_A,
    pack_version: str = "1.0.0",
) -> CanonicalDiagnostic:
    return CanonicalDiagnostic(
        range=Range(start=Position(line, 0), end=Position(line, 6)),
        severity=2,
        code=rule,
        source="l9-ci-debt",
        message="finding",
        tags=(),
        related_information=(),
        data={
            "schema_version": "l9.diagnostic-data/v1",
            "finding_id": "fn_semgrep_" + digest * 64,
            "canonical_rule_id": rule,
            "provider_rule_id": "provider." + rule.lower(),
            "rule_pack_id": pack,
            "rule_pack_version": pack_version,
            "corpus_snapshot": CORPUS,
            "analysis_request_id": "request_" + digest * 64,
            "limitations": [],
        },
    )


def publication(
    version: int,
    *diagnostics: CanonicalDiagnostic,
    status: str = "complete",
    limitations: tuple[str, ...] = (),
    pack: str = PACK_A,
    pack_version: str = "1.0.0",
) -> DiagnosticPublication:
    values = list(diagnostics)
    if status != "complete" or limitations:
        values.append(
            limitation_diagnostic(
                document_id=DOCUMENT,
                document_version=version,
                rule_pack_id=pack,
                rule_pack_version=pack_version,
                corpus_snapshot=CORPUS,
                analysis_request_id="request_" + "9" * 64,
                limitations=limitations or ("Analysis did not complete.",),
            )
        )
    return DiagnosticPublication(
        publication_id="publication_" + f"{version:064x}",
        workspace_id=WORKSPACE,
        workspace_generation=1,
        document_id=DOCUMENT,
        document_uri="file:///workspace/example.py",
        document_version=version,
        rule_pack_id=pack,
        rule_pack_version=pack_version,
        analysis_request_id="request_" + "9" * 64,
        analysis_status=status,
        diagnostics=tuple(values),
        limitations=limitations,
    )


def test_corrected_code_resolves_the_finding_with_its_attribution() -> None:
    tracker = ResolvedFindingTracker()
    assert tracker.observe(publication(1, finding(RULE, digest="1"))) == []
    resolved = tracker.observe(publication(2))
    assert [
        (data["canonical_rule_id"], data["finding_id"], data["rule_pack_id"])
        for data in resolved
    ] == [(RULE, "fn_semgrep_" + "1" * 64, PACK_A)]
    # Reported once: the next clean publication resolves nothing more.
    assert tracker.observe(publication(3)) == []


def test_clean_code_resolves_nothing() -> None:
    tracker = ResolvedFindingTracker()
    assert tracker.observe(publication(1)) == []
    assert tracker.observe(publication(2)) == []
    assert tracker.observe(publication(3)) == []


def test_a_finding_that_only_moved_is_not_resolved() -> None:
    # An edit above the finding gives the same defect a new location and so a
    # new SDK finding id; the rule still reports one finding.
    tracker = ResolvedFindingTracker()
    tracker.observe(publication(1, finding(RULE, digest="1", line=3)))
    assert tracker.observe(publication(2, finding(RULE, digest="2", line=4))) == []


def test_only_the_corrected_rule_is_resolved() -> None:
    tracker = ResolvedFindingTracker()
    tracker.observe(
        publication(1, finding(RULE, digest="1"), finding(OTHER_RULE, digest="2"))
    )
    resolved = tracker.observe(publication(2, finding(OTHER_RULE, digest="2")))
    assert [data["canonical_rule_id"] for data in resolved] == [RULE]


def test_a_count_drop_among_moved_findings_names_no_finding() -> None:
    tracker = ResolvedFindingTracker()
    tracker.observe(
        publication(
            1, finding(RULE, digest="1", line=3), finding(RULE, digest="2", line=9)
        )
    )
    resolved = tracker.observe(publication(2, finding(RULE, digest="3", line=7)))
    assert len(resolved) == 1
    assert resolved[0]["canonical_rule_id"] == RULE
    assert resolved[0]["rule_pack_id"] == PACK_A
    assert resolved[0].get("finding_id") is None
    assert resolved[0].get("analysis_request_id") is None


def test_an_incomplete_analysis_resolves_nothing_and_resets_the_comparison() -> None:
    tracker = ResolvedFindingTracker()
    tracker.observe(publication(1, finding(RULE, digest="1")))
    assert tracker.observe(publication(2, status="incomplete")) == []
    assert tracker.observe(publication(3)) == []


def test_a_limited_analysis_resolves_nothing() -> None:
    tracker = ResolvedFindingTracker()
    tracker.observe(publication(1, finding(RULE, digest="1")))
    assert tracker.observe(publication(2, limitations=("3 omitted.",))) == []


@pytest.mark.parametrize(
    ("pack", "pack_version"), [(PACK_B, "1.0.0"), (PACK_A, "1.0.1")]
)
def test_a_pack_change_resolves_nothing(pack: str, pack_version: str) -> None:
    tracker = ResolvedFindingTracker()
    tracker.observe(publication(1, finding(RULE, digest="1")))
    assert tracker.observe(publication(2, pack=pack, pack_version=pack_version)) == []


def test_a_republication_of_the_same_version_resolves_nothing() -> None:
    tracker = ResolvedFindingTracker()
    tracker.observe(publication(4, finding(RULE, digest="1")))
    assert tracker.observe(publication(4)) == []


def test_closing_a_document_resolves_nothing() -> None:
    tracker = ResolvedFindingTracker()
    tracker.observe(publication(1, finding(RULE, digest="1")))
    tracker.forget(workspace_id=WORKSPACE, document_id=DOCUMENT)
    assert tracker.observe(publication(2)) == []


@pytest.fixture
def tracked_server(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> StatePaths:
    paths = StatePaths(tmp_path)
    monkeypatch.setattr(server_module, "state_paths", paths)
    monkeypatch.setattr(server_module, "_effectiveness", None)
    monkeypatch.setattr(server_module, "resolved_findings", ResolvedFindingTracker())
    monkeypatch.setattr(server_module, "workspace_by_document", {DOCUMENT: WORKSPACE})
    return paths


async def drive(
    monkeypatch: pytest.MonkeyPatch, *publications: DiagnosticPublication | None
) -> None:
    """Run the server's publish path over ``publications``, one edit each."""
    for value in publications:

        async def evaluate_and_publish(
            *,
            workspace_id: str,
            document_id: str,
            _value: DiagnosticPublication | None = value,
        ) -> DiagnosticPublication | None:
            return _value

        monkeypatch.setattr(
            server_module.diagnostic_service,
            "evaluate_and_publish",
            evaluate_and_publish,
        )
        await server_module.evaluate_publish_and_track(
            workspace_id=WORKSPACE, document_id=DOCUMENT
        )
    server_module.wait_for_telemetry(timeout=10)


def outcomes(paths: StatePaths) -> list[dict[str, Any]]:
    return [event for event in spooled(paths) if event["event_type"] == "rule_outcome"]


async def test_server_emits_a_schema_valid_rule_outcome_for_corrected_code(
    tracked_server: StatePaths, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_policy(tracked_server, mode="user_opt_in", consent="granted")
    await drive(monkeypatch, publication(1, finding(RULE, digest="1")), publication(2))

    events = outcomes(tracked_server)
    validator = SchemaValidator(SCHEMAS / "telemetry-event.schema.json")
    for event in events:
        validator.validate(event)
    assert [
        (
            event["outcome"],
            event["canonical_rule_id"],
            event["finding_id"],
            event["rule_pack_id"],
            event["rule_pack_version"],
            event["corpus_snapshot"],
        )
        for event in events
    ] == [
        (
            "finding_resolved",
            RULE,
            "fn_semgrep_" + "1" * 64,
            PACK_A,
            "1.0.0",
            CORPUS,
        )
    ]


async def test_server_emits_no_rule_outcome_for_clean_code(
    tracked_server: StatePaths, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_policy(tracked_server, mode="user_opt_in", consent="granted")
    await drive(monkeypatch, publication(1), publication(2), publication(3))
    assert outcomes(tracked_server) == []


async def test_server_emits_no_rule_outcome_when_a_finding_persists(
    tracked_server: StatePaths, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_policy(tracked_server, mode="user_opt_in", consent="granted")
    await drive(
        monkeypatch,
        publication(1, finding(RULE, digest="1")),
        publication(2, finding(RULE, digest="1")),
    )
    assert outcomes(tracked_server) == []


async def test_a_dropped_publication_changes_nothing(
    tracked_server: StatePaths, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A stale or cancelled analysis publishes nothing (None); the finding the
    # editor still shows is resolved only by a later real publication.
    write_policy(tracked_server, mode="user_opt_in", consent="granted")
    await drive(monkeypatch, publication(1, finding(RULE, digest="1")), None)
    assert outcomes(tracked_server) == []
    await drive(monkeypatch, publication(3))
    assert len(outcomes(tracked_server)) == 1


async def test_a_document_closed_during_evaluation_resolves_nothing(
    tracked_server: StatePaths, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_policy(tracked_server, mode="user_opt_in", consent="granted")
    await drive(monkeypatch, publication(1, finding(RULE, digest="1")))
    monkeypatch.setattr(server_module, "workspace_by_document", {})
    await drive(monkeypatch, publication(2))
    assert outcomes(tracked_server) == []


async def test_no_rule_outcome_without_granted_consent(
    tracked_server: StatePaths, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_policy(tracked_server, mode="local_only", consent="not_granted")
    await drive(monkeypatch, publication(1, finding(RULE, digest="1")), publication(2))
    assert spooled(tracked_server) == []
