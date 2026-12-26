"""What each publication newly showed, and which shown findings were resolved.

**Shown.** A finding is shown once: when a publication first puts it in front
of the reader. Publishing the same finding again after an unrelated edit shows
nothing new. A reader that displays only some lines (a hosted agent sees the
findings on the lines it changed) names them, and a finding outside them was
published but not shown.

**Resolved.** A shown finding counts as resolved only when two consecutive
publications for the same document can be compared: both complete, with no
limitation, under the same pack id and version, the second for a later document
version. A rule that reported more findings in the first than in the second has
resolved the difference, up to the number that was shown. Anything else (an
incomplete analysis, a pack change, a closed document) states nothing, and the
next comparable publication starts over.

Findings are counted per canonical rule, not matched by finding id: the SDK
derives a finding id from the finding's location, so an edit above a finding
gives the same defect a new id. An event names a finding only when exactly the
counted number of ids changed; otherwise the count is known but not which
finding, and no id is named. One finding exchanged for another of the same rule
in a single edit therefore reports neither.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field, replace
from typing import Any

from l9_debt_lsp.diagnostics.limitations import ANALYSIS_INCOMPLETE
from l9_debt_lsp.diagnostics.models import CanonicalDiagnostic, DiagnosticPublication

_UNATTRIBUTED_KEYS = (
    "rule_pack_id",
    "rule_pack_version",
    "corpus_snapshot",
    "canonical_rule_id",
    "provider_rule_id",
)


Findings = tuple[dict[str, Any], ...]
#: Inclusive 1-based line ranges the reader is shown; ``None`` is every line.
VisibleLines = tuple[tuple[int, int], ...] | None


@dataclass(frozen=True)
class FindingChanges:
    """Attribution of each finding newly shown, and of each one resolved."""

    shown: list[dict[str, Any]]
    resolved: list[dict[str, Any]]


@dataclass(frozen=True)
class Baseline:
    document_version: int
    rule_pack_id: str
    rule_pack_version: str
    #: The findings of a comparable publication; ``None`` when it was not one.
    findings: Findings | None
    #: Per rule, how many shown findings are not resolved yet.
    shown: dict[str, int] = field(default_factory=dict)


def _comparable(publication: DiagnosticPublication) -> bool:
    return publication.analysis_status == "complete" and not publication.limitations


def _rule_findings(
    publication: DiagnosticPublication, visible: VisibleLines = None
) -> Findings:
    return tuple(
        dict(diagnostic.data)
        for diagnostic in publication.diagnostics
        if diagnostic.data.get("canonical_rule_id") != ANALYSIS_INCOMPLETE
        and _in_view(diagnostic, visible)
    )


def _in_view(diagnostic: CanonicalDiagnostic, visible: VisibleLines) -> bool:
    if visible is None:
        return True
    first = diagnostic.range.start.line + 1
    last = max(first, diagnostic.range.end.line + 1)
    return any(first <= high and low <= last for low, high in visible)


class FindingOutcomeTracker:
    """Remembers, per document, the last publication and what it showed."""

    def __init__(self) -> None:
        self._baselines: dict[tuple[str, str], Baseline] = {}

    def observe(
        self, publication: DiagnosticPublication, visible: VisibleLines = None
    ) -> FindingChanges:
        """Record ``publication``; return what it newly showed and resolved."""
        key = (publication.workspace_id, publication.document_id)
        previous = self._baselines.get(key)
        if previous is not None and (
            previous.rule_pack_id != publication.rule_pack_id
            or previous.rule_pack_version != publication.rule_pack_version
        ):
            # Another pack's findings are other findings.
            previous = None
        in_view = _rule_findings(publication, visible)
        everything = _rule_findings(publication)
        before = previous.findings if previous is not None else None
        outstanding = previous.shown if previous is not None else {}
        complete = _comparable(publication)
        comparable = (
            complete
            and previous is not None
            and before is not None
            and publication.document_version > previous.document_version
        )

        total = _per_rule(everything)
        earlier = _per_rule(before or ())
        shown: list[dict[str, Any]] = []
        resolved: list[dict[str, Any]] = []
        still_shown: dict[str, int] = {}
        for rule in sorted({*total, *outstanding}):
            seen = outstanding.get(rule, 0)
            here = [data for data in in_view if _rule(data) == rule]
            added = total[rule] - earlier[rule] if comparable else 0
            # New to the reader: more in view than were ever shown, or the
            # document gained findings while an earlier shown one left view.
            new = max(len(here) - seen, min(len(here), added), 0)
            gone = min(seen, max(-added, 0))
            shown.extend(_attributed(here, new, other=before or ()))
            if gone:
                was = [data for data in before or () if _rule(data) == rule]
                resolved.extend(_attributed(was, gone, other=everything))
            left = seen + new - gone
            # An unfinished analysis proves no absence, so it lowers nothing.
            still_shown[rule] = min(left, total[rule]) if complete else left

        self._baselines[key] = Baseline(
            document_version=publication.document_version,
            rule_pack_id=publication.rule_pack_id,
            rule_pack_version=publication.rule_pack_version,
            findings=everything if complete else None,
            shown={rule: count for rule, count in still_shown.items() if count},
        )
        return FindingChanges(shown=shown, resolved=resolved)

    def forget(self, *, workspace_id: str, document_id: str) -> None:
        """Drop a document's baseline; closing a document resolves nothing."""
        self._baselines.pop((workspace_id, document_id), None)

    def baseline(self, *, workspace_id: str, document_id: str) -> Baseline | None:
        return self._baselines.get((workspace_id, document_id))

    def resume(
        self, *, workspace_id: str, document_id: str, baseline: Baseline
    ) -> None:
        """Continue from a baseline an earlier server process recorded.

        Its document version belongs to that process; any version opened now is
        a later one.
        """
        self._baselines[(workspace_id, document_id)] = replace(
            baseline, document_version=-1
        )


def _rule(data: dict[str, Any]) -> str:
    return str(data.get("canonical_rule_id"))


def _per_rule(findings: Findings) -> Counter[str]:
    return Counter(_rule(data) for data in findings)


def _attributed(
    findings: list[dict[str, Any]], count: int, *, other: Findings
) -> list[dict[str, Any]]:
    """``count`` of one rule's ``findings``, named only when they can be told."""
    if count <= 0:
        return []
    ids = {data.get("finding_id") for data in other}
    changed = [data for data in findings if data.get("finding_id") not in ids]
    if len(changed) == count:
        return changed
    if len(findings) == count:
        return findings
    unattributed = {key: findings[0].get(key) for key in _UNATTRIBUTED_KEYS}
    return [dict(unattributed) for _ in range(count)]
