"""Which published findings a later edit resolved.

A finding counts as resolved only when two consecutive publications for the
same open document can be compared: both complete, with no limitation, under
the same pack id and version, the second for a later document version. A rule
that reported more findings in the first than in the second has resolved the
difference. Anything else (an incomplete analysis, a pack change, a closed
document) states nothing, and the next comparable publication starts over.

Findings are counted per canonical rule, not matched by finding id: the SDK
derives a finding id from the finding's location, so an edit above a finding
gives the same defect a new id. A resolved finding carries its earlier
attribution only when exactly the resolved number of earlier ids are gone;
otherwise the count is known but not which finding, and no id is named.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Any

from l9_debt_lsp.diagnostics.limitations import ANALYSIS_INCOMPLETE
from l9_debt_lsp.diagnostics.models import DiagnosticPublication

_UNATTRIBUTED_KEYS = (
    "rule_pack_id",
    "rule_pack_version",
    "corpus_snapshot",
    "canonical_rule_id",
    "provider_rule_id",
)


@dataclass(frozen=True)
class _Baseline:
    document_version: int
    rule_pack_id: str
    rule_pack_version: str
    findings: tuple[dict[str, Any], ...]


def _comparable(publication: DiagnosticPublication) -> bool:
    return publication.analysis_status == "complete" and not publication.limitations


def _rule_findings(publication: DiagnosticPublication) -> tuple[dict[str, Any], ...]:
    return tuple(
        dict(diagnostic.data)
        for diagnostic in publication.diagnostics
        if diagnostic.data.get("canonical_rule_id") != ANALYSIS_INCOMPLETE
    )


class ResolvedFindingTracker:
    """Remembers the last comparable publication of each open document."""

    def __init__(self) -> None:
        self._baselines: dict[tuple[str, str], _Baseline] = {}

    def observe(self, publication: DiagnosticPublication) -> list[dict[str, Any]]:
        """Record ``publication``; return attribution for each resolved finding."""
        key = (publication.workspace_id, publication.document_id)
        if not _comparable(publication):
            # An unfinished analysis proves neither presence nor absence, and
            # what the editor now shows is no baseline for the next comparison.
            self._baselines.pop(key, None)
            return []
        current = _Baseline(
            document_version=publication.document_version,
            rule_pack_id=publication.rule_pack_id,
            rule_pack_version=publication.rule_pack_version,
            findings=_rule_findings(publication),
        )
        previous = self._baselines.get(key)
        self._baselines[key] = current
        if (
            previous is None
            or previous.rule_pack_id != current.rule_pack_id
            or previous.rule_pack_version != current.rule_pack_version
            or current.document_version <= previous.document_version
        ):
            return []
        return _resolved(previous, current)

    def forget(self, *, workspace_id: str, document_id: str) -> None:
        """Drop a document's baseline; closing a document resolves nothing."""
        self._baselines.pop((workspace_id, document_id), None)


def _resolved(previous: _Baseline, current: _Baseline) -> list[dict[str, Any]]:
    remaining = Counter(str(data.get("canonical_rule_id")) for data in current.findings)
    current_ids = {data.get("finding_id") for data in current.findings}
    resolved: list[dict[str, Any]] = []
    by_rule: dict[str, list[dict[str, Any]]] = {}
    for data in previous.findings:
        by_rule.setdefault(str(data.get("canonical_rule_id")), []).append(data)
    for rule in sorted(by_rule):
        earlier = by_rule[rule]
        count = len(earlier) - remaining.get(rule, 0)
        if count <= 0:
            continue
        gone = [data for data in earlier if data.get("finding_id") not in current_ids]
        if len(gone) == count:
            resolved.extend(gone)
            continue
        unattributed = {key: earlier[0].get(key) for key in _UNATTRIBUTED_KEYS}
        resolved.extend(dict(unattributed) for _ in range(count))
    return resolved
