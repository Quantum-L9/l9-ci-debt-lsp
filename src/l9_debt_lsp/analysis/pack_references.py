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
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from types import ModuleType
from typing import Any

import yaml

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


#: The SDK module that ships its packaged Semgrep rule files as data. Only its
#: rule metadata is read (rule id and ``metadata.l9.canonical_rule_id``), to
#: confirm a reference can match a finding; nothing here runs a scanner.
RULESETS_MODULE = "l9_ci.rulesets.semgrep"


@dataclass(frozen=True)
class PackagedRules:
    """Packaged rule id -> canonical rule id for one profile, or why unknown."""

    identities: dict[str, str] | None
    reason: str = ""


def packaged_rule_identities(
    ruleset: str, import_module: Callable[[str], ModuleType]
) -> PackagedRules:
    """The L9 rules the SDK packages for ``ruleset``, by provider rule id.

    A profile that does not include the packaged L9 ruleset packages none.
    Any failure to read the metadata is reported, never treated as empty
    coverage that happens to match nothing.
    """
    try:
        module = import_module(RULESETS_MODULE)
        profile = module.resolve_profile(ruleset)
        if not profile.include_l9_ruleset:
            return PackagedRules(identities={})
        identities: dict[str, str] = {}
        for language in module.SUPPORTED_LANGUAGES:
            for path in sorted(Path(module.ruleset_dir(language)).glob("*.yml")):
                document = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
                for rule in document.get("rules", []) or []:
                    if not isinstance(rule, dict):
                        continue
                    metadata = rule.get("metadata") or {}
                    l9 = metadata.get("l9") if isinstance(metadata, dict) else None
                    canonical = (
                        l9.get("canonical_rule_id") if isinstance(l9, dict) else None
                    )
                    rule_id = rule.get("id")
                    if isinstance(rule_id, str) and isinstance(canonical, str):
                        identities[rule_id] = canonical
    except Exception as error:  # any failure is a limitation, never coverage
        return PackagedRules(identities=None, reason=f"{type(error).__name__}: {error}")
    return PackagedRules(identities=identities)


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
    source_path = _text(rule.get("source_path"))
    relative = PurePosixPath(source_path)
    if (
        not source_path
        or relative.is_absolute()
        or ".." in relative.parts
        or relative.parts[0] != "rules"
    ):
        return None, f"unsafe or missing source_path {source_path!r}"
    path = pack_root.joinpath(*relative.parts)
    try:
        content = path.read_bytes()
    except OSError:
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
    for field in ("canonical_rule_id", "candidate_id"):
        if document.get(field) != rule.get(field):
            return None, f"reference {field} does not match the pack rule"
    provider_rule_id = _text(document.get("provider_rule_id"))
    ruleset = _text(document.get("ruleset"))
    if not provider_rule_id or not ruleset:
        return None, "reference names no provider rule or ruleset"
    return (
        SemgrepReference(
            canonical_rule_id=_text(rule["canonical_rule_id"]),
            candidate_id=_text(rule["candidate_id"]),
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
    for rule in rules:
        if not isinstance(rule, dict) or rule.get("kind") != SEMGREP_REFERENCE_KIND:
            continue
        reference, reason = _reference(pack_root, rule)
        if reference is None:
            limitations.append(_not_executable(rule, pack_id, str(reason)))
        else:
            references.append(reference)
    return PackReferences(
        references=tuple(sorted(references, key=lambda item: item.candidate_id)),
        limitations=tuple(limitations),
    )
