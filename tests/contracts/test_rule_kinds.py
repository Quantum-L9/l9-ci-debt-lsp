"""INT-LSP: every schema change that admitted ``semgrep_reference`` is pinned.

Audit follow-up of l9-ci-debt-lsp #101: that lane added ``semgrep_reference``
to the rule-kind enums of ``pack-descriptor.schema.json``,
``runtime-rule.schema.json`` and ``defense-pack-consumer.schema.json`` and to
``SUPPORTED_RULE_KINDS``, but no test failed if any one of those edits was
reverted, and ``SUPPORTED_RULE_KINDS`` was referenced nowhere. It is now the one
owner of the consumer's rule kinds (``compatibility.ACCEPTED_RULE_KINDS`` is
it), and each test below fails when its schema or constant loses the kind.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from l9_debt_lsp.contracts import compatibility
from l9_debt_lsp.contracts.descriptor import (
    SUPPORTED_RULE_KINDS,
    descriptor_from_defense_pack,
)
from l9_debt_lsp.contracts.errors import SchemaValidationError
from l9_debt_lsp.contracts.schema import SchemaValidator

ROOT = Path(__file__).resolve().parents[2]
SCHEMAS = ROOT / "schemas" / "lsp"
FIXTURE = ROOT / "tests" / "fixtures" / "packs" / "compatible-defense-pack.json"
# Intelligence's emitted kinds, in its enum order (INT-EMIT, #126).
INTELLIGENCE_KINDS = (
    "ast_grep",
    "sdk_architecture_contract",
    "semgrep_reference",
    "generated_invariant",
)


def _schema(name: str) -> dict[str, Any]:
    document: dict[str, Any] = json.loads(
        (SCHEMAS / name).read_text(encoding="utf-8")
    )
    return document


def _pack(kind: str) -> dict[str, Any]:
    pack: dict[str, Any] = json.loads(FIXTURE.read_text(encoding="utf-8"))
    pack["rules"][0]["kind"] = kind
    return pack


def _runtime_rule(kind: str) -> dict[str, Any]:
    return {
        "schema_version": "l9.lsp-runtime-rule/v1",
        "canonical_rule_id": "L9-PYTHON-BROAD-EXCEPT",
        "candidate_id": "candidate_" + "7" * 64,
        "kind": kind,
        "pack_id": "pack_" + "a" * 64,
        "pack_version": "2026.12.5",
        "corpus_snapshot": "cs_" + "1" * 64,
        "match_contract": {},
        "action_contract": {},
        "limitations": [],
    }


def test_supported_rule_kinds_are_intelligences_kinds() -> None:
    assert SUPPORTED_RULE_KINDS == frozenset(INTELLIGENCE_KINDS)


def test_compatibility_accepts_exactly_the_supported_kinds() -> None:
    assert compatibility.ACCEPTED_RULE_KINDS is SUPPORTED_RULE_KINDS


@pytest.mark.parametrize(
    ("schema", "pointer"),
    [
        ("pack-descriptor.schema.json", ("runtime_rule_kinds", "items", "enum")),
        ("runtime-rule.schema.json", ("kind", "enum")),
        ("defense-pack-consumer.schema.json", ("rules", "items", "properties")),
    ],
)
def test_each_schema_enum_lists_exactly_the_supported_kinds(
    schema: str, pointer: tuple[str, ...]
) -> None:
    node: Any = _schema(schema)["properties"]
    for key in pointer:
        node = node[key]
    if schema == "defense-pack-consumer.schema.json":
        node = node["kind"]["enum"]
    assert list(node) == list(INTELLIGENCE_KINDS)


def test_pack_descriptor_schema_admits_a_semgrep_reference_pack() -> None:
    descriptor = descriptor_from_defense_pack(_pack("semgrep_reference")).as_dict()
    assert descriptor["runtime_rule_kinds"] == ["semgrep_reference"]
    SchemaValidator(SCHEMAS / "pack-descriptor.schema.json").validate(descriptor)


def test_pack_descriptor_schema_refuses_an_unknown_kind() -> None:
    descriptor = descriptor_from_defense_pack(_pack("regex_rule")).as_dict()
    with pytest.raises(SchemaValidationError, match="regex_rule"):
        SchemaValidator(SCHEMAS / "pack-descriptor.schema.json").validate(descriptor)


def test_runtime_rule_schema_admits_a_semgrep_reference_rule() -> None:
    SchemaValidator(SCHEMAS / "runtime-rule.schema.json").validate(
        _runtime_rule("semgrep_reference")
    )


def test_runtime_rule_schema_refuses_an_unknown_kind() -> None:
    with pytest.raises(SchemaValidationError, match="regex_rule"):
        SchemaValidator(SCHEMAS / "runtime-rule.schema.json").validate(
            _runtime_rule("regex_rule")
        )


def test_a_semgrep_reference_pack_is_compatible() -> None:
    pack = _pack("semgrep_reference")
    result = compatibility.evaluate_compatibility(
        descriptor=descriptor_from_defense_pack(pack),
        compatibility=pack["compatibility"],
        platform_identity="linux-x86_64",
    )
    assert result.checks["runtime_rule_kinds_supported"] is True
