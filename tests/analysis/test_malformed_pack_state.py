"""INT-LSP: malformed post-activation pack state is a limitation, never a crash.

Audit follow-up of l9-ci-debt-lsp #101. A pack is installed and activated
unmodified (signed, verified), then its installed ``defense-pack.json`` or the
activation pointer is altered on disk. Before this lane a ``source_path`` of
``"."`` or ``"./"`` raised ``IndexError`` and a rule row without
``canonical_rule_id`` raised ``KeyError`` out of ``pack_references``, and
``server.resolve_pack_context`` caught only ``RuntimeError``, so the editor's
``didOpen`` handler crashed instead of reporting why nothing was evaluated.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

import l9_debt_lsp.server as server_module
from l9_debt_lsp.analysis.pack_references import load_semgrep_references
from l9_debt_lsp.packs.paths import StatePaths
from l9_debt_lsp.runtime.analysis_service import load_active_pack_context
from tests.analysis.test_semgrep_reference import (
    CANDIDATE_ID,
    CANONICAL_RULE_ID,
    SCHEMAS,
    VERSION,
    install_and_activate,
)


def _rewrite_rule(paths: StatePaths, pack_id: str, **changes: Any) -> None:
    """Alter the installed pack's single rule row after activation."""
    document = paths.packs / pack_id / "defense-pack.json"
    defense_pack = json.loads(document.read_text(encoding="utf-8"))
    rule = defense_pack["rules"][0]
    for key, value in changes.items():
        if value is None:
            rule.pop(key, None)
        else:
            rule[key] = value
    document.write_text(json.dumps(defense_pack), encoding="utf-8")


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"source_path": "."}, "unsafe or missing source_path '.'"),
        ({"source_path": "./"}, "unsafe or missing source_path './'"),
        ({"source_path": "rules"}, "unsafe or missing source_path 'rules'"),
        ({"source_path": "rules/\x00.json"}, "is missing"),
        ({"canonical_rule_id": None}, "names no canonical_rule_id or candidate_id"),
        ({"candidate_id": None}, "names no canonical_rule_id or candidate_id"),
        ({"canonical_rule_id": 7}, "names no canonical_rule_id or candidate_id"),
    ],
)
def test_a_malformed_reference_row_is_a_limitation(
    tmp_path: Path, changes: dict[str, Any], reason: str
) -> None:
    paths, pack_id = install_and_activate(tmp_path / "state", tmp_path)
    _rewrite_rule(paths, pack_id, **changes)

    references = load_semgrep_references(paths.packs / pack_id, pack_id)
    assert references.references == ()
    assert len(references.limitations) == 1
    (limitation,) = references.limitations
    assert pack_id in limitation
    assert reason in limitation
    assert "it was not evaluated" in limitation

    # The active context keeps the real pack identity and carries the reason.
    context = load_active_pack_context(paths=paths, schema_root=SCHEMAS)
    assert (context.pack_id, context.pack_version) == (pack_id, VERSION)
    assert context.semgrep_references == ()
    assert context.reference_limitations == references.limitations


def test_a_row_without_identity_is_named_by_placeholder(tmp_path: Path) -> None:
    paths, pack_id = install_and_activate(tmp_path / "state", tmp_path)
    _rewrite_rule(paths, pack_id, canonical_rule_id=None)
    (limitation,) = load_semgrep_references(
        paths.packs / pack_id, pack_id
    ).limitations
    assert f"Defense rule <unnamed> ({CANDIDATE_ID})" in limitation


@pytest.mark.parametrize("document", ["[]", '"rules"', "{}", '{"rules": {}}'])
def test_a_malformed_defense_pack_document_is_a_limitation(
    tmp_path: Path, document: str
) -> None:
    paths, pack_id = install_and_activate(tmp_path / "state", tmp_path)
    (paths.packs / pack_id / "defense-pack.json").write_text(
        document, encoding="utf-8"
    )
    references = load_semgrep_references(paths.packs / pack_id, pack_id)
    assert references.references == ()
    (limitation,) = references.limitations
    assert "rules could not be read" in limitation
    assert "no semgrep_reference rule was evaluated" in limitation


@pytest.fixture
def server_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point the server module at a private state root."""
    root = tmp_path / "state"
    monkeypatch.setattr(server_module, "state_paths", StatePaths(root))
    return root


def test_resolve_pack_context_keeps_the_pack_and_names_a_malformed_row(
    tmp_path: Path, server_state: Path
) -> None:
    paths, pack_id = install_and_activate(server_state, tmp_path)
    _rewrite_rule(paths, pack_id, source_path="./")

    pack = server_module.resolve_pack_context()
    assert (pack.pack_id, pack.pack_version) == (pack_id, VERSION)
    assert pack.semgrep_references == ()
    assert any(
        "unsafe or missing source_path" in item for item in pack.reference_limitations
    )
    assert server_module.configured_active_pack_id() == pack_id


@pytest.mark.parametrize("pointer", ["not json", "[]", '{"pack_id": 1}'])
def test_resolve_pack_context_names_an_unreadable_active_pointer(
    tmp_path: Path, server_state: Path, pointer: str
) -> None:
    paths, pack_id = install_and_activate(server_state, tmp_path)
    paths.active.write_text(pointer, encoding="utf-8")

    pack = server_module.resolve_pack_context()
    # The placeholder serves, but never as a silent, clean configuration.
    assert pack.pack_version == "unconfigured"
    assert pack.pack_id != pack_id
    (limitation,) = pack.reference_limitations
    assert "The active defense pack could not be loaded" in limitation
    assert "no defense rule was evaluated" in limitation
    assert server_module.configured_active_pack_id() is None


def test_resolve_pack_context_without_an_active_pack_has_no_limitation(
    server_state: Path,
) -> None:
    pack = server_module.resolve_pack_context()
    assert pack.pack_version == "unconfigured"
    assert pack.reference_limitations == ()


def test_the_reference_still_executes_when_the_row_is_well_formed(
    tmp_path: Path,
) -> None:
    """Control: the guard does not refuse the valid row it protects."""
    paths, pack_id = install_and_activate(tmp_path / "state", tmp_path)
    references = load_semgrep_references(paths.packs / pack_id, pack_id)
    assert [item.canonical_rule_id for item in references.references] == [
        CANONICAL_RULE_ID
    ]
    assert references.limitations == ()
