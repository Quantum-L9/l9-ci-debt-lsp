"""Project SDK source-evaluation findings into ``l9.sdk-finding/v1``.

The LSP owns this projection because it owns the target contract
(``schemas/lsp/sdk-finding-consumer.schema.json``), its severity vocabulary and
its document identity (SDK ADR 0026, decision 6). The input is the public
``l9.finding-bundle/v1`` shape carried by ``l9_ci.evaluation.SourceEvaluation``;
it is read by attribute only, so this module imports nothing from the SDK.

The projection differs from the bundle in more than names:

- SDK lines and columns are 1-based; the consumer contract is 0-based;
- every location is bound to the evaluated document's identity and URI;
- severities map onto the consumer vocabulary;
- evidence is embedded from ``evaluation.evidence`` through ``evidence_ids``
  rather than referenced.

A finding that cannot be projected without inventing a value (no canonical
rule id, no location, an evidence id that does not resolve) is dropped and the
reason is returned as a limitation, never silently.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

SDK_FINDING_SCHEMA_VERSION = "l9.sdk-finding/v1"
MAX_EVIDENCE = 100
MAX_MESSAGE = 2000
MAX_SUMMARY = 1000

# l9_ci.contracts.Severity -> consumer severity. The SDK maps Semgrep ERROR to
# high, WARNING to medium and INFO/INVENTORY to informational.
SEVERITY_MAP: Mapping[str, str] = {
    "critical": "critical",
    "high": "error",
    "medium": "warning",
    "low": "information",
    "informational": "info",
    "unknown": "unknown",
}


@dataclass(frozen=True)
class ProjectionResult:
    findings: tuple[dict[str, Any], ...]
    limitations: tuple[str, ...]


def _text(value: Any) -> str:
    """The string form of a plain value or a ``StrEnum`` member."""
    raw = getattr(value, "value", value)
    return "" if raw is None else str(raw)


def project_severity(value: Any) -> str:
    return SEVERITY_MAP.get(_text(value).lower(), "unknown")


def _zero_based(value: Any) -> int | None:
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        return None
    return value - 1


def project_location(
    location: Any,
    *,
    document_id: str,
    uri: str,
) -> dict[str, Any] | None:
    """A 0-based consumer location on the evaluated document, or ``None``."""
    start_line = _zero_based(getattr(location, "start_line", None))
    if start_line is None:
        return None
    start_character = _zero_based(getattr(location, "start_column", None)) or 0
    end_line = _zero_based(getattr(location, "end_line", None))
    end_character = _zero_based(getattr(location, "end_column", None))
    if end_line is None or end_line < start_line:
        end_line = start_line
        end_character = start_character
    if end_character is None:
        end_character = start_character
    if end_line == start_line and end_character < start_character:
        end_character = start_character
    return {
        "document_identity": document_id,
        "uri": uri,
        "start_line": start_line,
        "start_character": start_character,
        "end_line": end_line,
        "end_character": end_character,
    }


def _first_location(record: Any) -> Any | None:
    locations = getattr(record, "locations", ()) or ()
    return locations[0] if locations else None


def _embedded_evidence(
    record: Any,
    *,
    document_id: str,
    uri: str,
) -> dict[str, Any]:
    location = _first_location(record)
    return {
        "kind": _text(getattr(record, "evidence_type", None)) or "provider_evidence",
        "summary": (_text(getattr(record, "message", None)) or "provider evidence")[
            :MAX_SUMMARY
        ],
        "source_location": (
            project_location(location, document_id=document_id, uri=uri)
            if location is not None
            else None
        ),
        "evidence_id": _text(getattr(record, "evidence_id", None)),
    }


def project_findings(
    *,
    findings: Iterable[Any],
    evidence: Iterable[Any],
    document_id: str,
    uri: str,
) -> ProjectionResult:
    """Project SDK findings; drop and explain what cannot be projected."""
    evidence_by_id = {
        _text(getattr(record, "evidence_id", None)): record for record in evidence
    }
    projected: list[dict[str, Any]] = []
    limitations: list[str] = []
    for finding in findings:
        finding_id = _text(getattr(finding, "finding_id", None))
        canonical_rule_id = _text(getattr(finding, "canonical_rule_id", None))
        if not canonical_rule_id:
            limitations.append(
                f"SDK finding {finding_id} has no canonical rule id; not shown."
            )
            continue
        location = _first_location(finding)
        source_location = (
            project_location(location, document_id=document_id, uri=uri)
            if location is not None
            else None
        )
        if source_location is None:
            limitations.append(
                f"SDK finding {finding_id} has no line location; not shown."
            )
            continue
        evidence_ids = tuple(getattr(finding, "evidence_ids", ()) or ())
        missing = [eid for eid in evidence_ids if eid not in evidence_by_id]
        if missing:
            limitations.append(
                f"SDK finding {finding_id} references unknown evidence "
                f"{', '.join(sorted(missing))}; not shown."
            )
            continue
        embedded = [
            _embedded_evidence(evidence_by_id[eid], document_id=document_id, uri=uri)
            for eid in evidence_ids[:MAX_EVIDENCE]
        ]
        finding_limitations = sorted(
            {_text(value) for value in getattr(finding, "limitations", ()) or ()} - {""}
        )
        if len(evidence_ids) > MAX_EVIDENCE:
            finding_limitations.append(
                f"evidence truncated to {MAX_EVIDENCE} of {len(evidence_ids)} records"
            )
        projected.append(
            {
                "schema_version": SDK_FINDING_SCHEMA_VERSION,
                "finding_id": finding_id,
                "canonical_rule_id": canonical_rule_id,
                "provider_rule_id": _text(getattr(finding, "provider_rule_id", None)),
                "provider_id": _text(getattr(finding, "provider_id", None)),
                "message": (_text(getattr(finding, "message", None)) or finding_id)[
                    :MAX_MESSAGE
                ],
                "severity": project_severity(getattr(finding, "severity", None)),
                "source_location": source_location,
                "evidence": embedded,
                "limitations": finding_limitations,
            }
        )
    return ProjectionResult(
        findings=tuple(projected),
        limitations=tuple(limitations),
    )
