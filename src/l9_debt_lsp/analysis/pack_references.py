"""The active defense pack's ``semgrep_reference`` rules (consumer side).

Intelligence emits a ``semgrep_reference`` rule (INT-EMIT, l9-ci-debt-intelligence
#126) as ``rules/<candidate_id>.json``, an ``l9.semgrep-rule-reference/v1``
document naming a Semgrep rule the SDK already packages and the packaged
profile (``ruleset``) that runs it through ``l9_ci.evaluation.evaluate_source``.
It carries no rule body.

The LSP executes such a rule only through that existing SDK path: the session
evaluates its packaged profile and matches findings by canonical rule id. There
is no scanner and no rule evaluator here; this module only reads and checks the
reference documents of the installed, activated pack.

Fail closed: a reference that cannot be read, does not match its pack row, or
does not name the SDK evaluator is reported as a limitation and never counts as
evaluated.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

SEMGREP_REFERENCE_KIND = "semgrep_reference"
REFERENCE_SCHEMA = "l9.semgrep-rule-reference/v1"
REFERENCE_EVALUATOR = "l9_ci.evaluation.evaluate_source"


@dataclass(frozen=True)
class SemgrepReference:
    """One executable reference: a packaged SDK rule, by canonical id."""

    canonical_rule_id: str
    candidate_id: str
    provider_rule_id: str
    ruleset: str


@dataclass(frozen=True)
class PackReferences:
    references: tuple[SemgrepReference, ...] = ()
    limitations: tuple[str, ...] = ()
    # Kinds of the pack's other rules, which nothing in the LSP executes.
    other_rule_kinds: tuple[str, ...] = ()


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _not_executable(rule: dict[str, Any], pack_id: str, reason: str) -> str:
    canonical = _text(rule.get("canonical_rule_id")) or "<unnamed>"
    candidate = _text(rule.get("candidate_id")) or "<unknown candidate>"
    return (
        f"Defense rule {canonical} ({candidate}) in pack {pack_id} is not "
        f"executable: {reason}; it was not evaluated."
    )


def _reference(
    pack_root: Path, rule: dict[str, Any]
) -> tuple[SemgrepReference | None, str | None]:
    # The row's identity comes first: a row without it can never be matched
    # to a reference document or attributed, so it is a limitation.
    canonical_rule_id = _text(rule.get("canonical_rule_id"))
    candidate_id = _text(rule.get("candidate_id"))
    if not canonical_rule_id or not candidate_id:
        return None, "the pack rule names no canonical_rule_id or candidate_id"
    source_path = _text(rule.get("source_path"))
    relative = PurePosixPath(source_path)
    # "." and "./" normalise to no parts at all; a reference is always a file
    # under rules/, so anything shorter than rules/<name> is refused.
    if (
        not source_path
        or relative.is_absolute()
        or ".." in relative.parts
        or len(relative.parts) < 2
        or relative.parts[0] != "rules"
    ):
        return None, f"unsafe or missing source_path {source_path!r}"
    path = pack_root.joinpath(*relative.parts)
    try:
        content = path.read_bytes()
    except (OSError, ValueError):  # ValueError: an embedded NUL in the path
        return None, f"reference document {source_path} is missing"
    if hashlib.sha256(content).hexdigest() != _text(rule.get("source_sha256")):
        return None, f"reference document {source_path} does not match its sha256"
    try:
        document = json.loads(content)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None, f"reference document {source_path} is not JSON"
    if not isinstance(document, dict):
        return None, f"reference document {source_path} is not an object"
    if document.get("schema") != REFERENCE_SCHEMA:
        return None, f"reference document is not {REFERENCE_SCHEMA}"
    if document.get("evaluator") != REFERENCE_EVALUATOR:
        return None, f"reference evaluator is not {REFERENCE_EVALUATOR}"
    for field, expected in (
        ("canonical_rule_id", canonical_rule_id),
        ("candidate_id", candidate_id),
    ):
        if document.get(field) != expected:
            return None, f"reference {field} does not match the pack rule"
    provider_rule_id = _text(document.get("provider_rule_id"))
    ruleset = _text(document.get("ruleset"))
    if not provider_rule_id or not ruleset:
        return None, "reference names no provider rule or ruleset"
    return (
        SemgrepReference(
            canonical_rule_id=canonical_rule_id,
            candidate_id=candidate_id,
            provider_rule_id=provider_rule_id,
            ruleset=ruleset,
        ),
        None,
    )


def load_semgrep_references(pack_root: Path, pack_id: str) -> PackReferences:
    """Read the installed pack's ``semgrep_reference`` rules and check each."""
    try:
        defense_pack = json.loads(
            (pack_root / "defense-pack.json").read_text(encoding="utf-8")
        )
        if not isinstance(defense_pack, dict):
            raise TypeError("defense-pack.json is not an object")
        rules = defense_pack["rules"]
        if not isinstance(rules, list):
            raise TypeError("rules is not an array")
    except (OSError, ValueError, KeyError, TypeError) as error:
        return PackReferences(
            limitations=(
                f"Defense pack {pack_id} rules could not be read ({error}); "
                "no semgrep_reference rule was evaluated.",
            )
        )
    references: list[SemgrepReference] = []
    limitations: list[str] = []
    other_kinds: set[str] = set()
    for rule in rules:
        if not isinstance(rule, dict) or rule.get("kind") != SEMGREP_REFERENCE_KIND:
            other_kinds.add(
                str(rule.get("kind")) if isinstance(rule, dict) else "<malformed>"
            )
            continue
        reference, reason = _reference(pack_root, rule)
        if reference is None:
            limitations.append(_not_executable(rule, pack_id, str(reason)))
        else:
            references.append(reference)
    return PackReferences(
        references=tuple(sorted(references, key=lambda item: item.candidate_id)),
        limitations=tuple(limitations),
        other_rule_kinds=tuple(sorted(other_kinds)),
    )
