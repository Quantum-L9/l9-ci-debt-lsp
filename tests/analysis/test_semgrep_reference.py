"""LSP-SEMGREP-REF: the consumer side of Intelligence's ``semgrep_reference`` rules.

INT-EMIT (l9-ci-debt-intelligence #126) emits defense packs whose rules have
kind ``semgrep_reference``: ``rules/<candidate_id>.json`` is an
``l9.semgrep-rule-reference/v1`` document naming a rule the SDK already
packages and the packaged profile that runs it through
``l9_ci.evaluation.evaluate_source``. Before this lane the LSP refused such a
pack at install ("'semgrep_reference' is not one of [...]").

The pack here is built the way Intelligence's assembler builds it (one rule
row per candidate, the reference document as the rule member, a
``l9.defense-checksums/v1`` document covering every member) and signed with a
real Ed25519 key that the trust registry admits, so install, activation and
integrity verification all run unmodified. The SDK evaluator used by the
JSON-RPC test is the deterministic stand-in of ``test_publish_over_jsonrpc``.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import tarfile
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from l9_debt_lsp.analysis.cancellation import CancellationToken
from l9_debt_lsp.analysis.models import PackContext
from l9_debt_lsp.analysis.pack_references import SemgrepReference
from l9_debt_lsp.contracts.compatibility import (
    current_platform,
    evaluate_compatibility,
)
from l9_debt_lsp.contracts.descriptor import descriptor_from_defense_pack
from l9_debt_lsp.packs.activation import ActivationManager
from l9_debt_lsp.packs.errors import PackError
from l9_debt_lsp.packs.installer import PackInstaller
from l9_debt_lsp.packs.paths import StatePaths
from l9_debt_lsp.packs.store import PackStore
from l9_debt_lsp.packs.trust import KEY_USAGE, public_key_id
from l9_debt_lsp.runtime.analysis_service import load_active_pack_context
from tests.analysis.test_sdk_session import (
    DOCUMENT,
    PACK,
    WORKSPACE,
    EvaluatedRule,
    Evaluation,
    FakeSDK,
    opened,
    sha,
)
from tests.runtime.test_publish_over_jsonrpc import (
    KNOWN_BAD,
    LanguageClient,
    codes,
)

ROOT = Path(__file__).resolve().parents[2]
SCHEMAS = ROOT / "schemas" / "lsp"
CANONICAL_RULE_ID = "L9-PYTHON-BROAD-EXCEPT"
PROVIDER_RULE_ID = "l9.baseline.python.broad-except"
CANDIDATE_ID = "candidate_" + "7" * 64
VERSION = "2026.12.5"
SNAPSHOT = "cs_" + "1" * 64
RUN = "ar_" + "2" * 64
COMPILATION = "compile_" + "3" * 64
FINGERPRINT = "4" * 64


def _json(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode() + b"\n"


def _sha(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def reference_document(**overrides: Any) -> dict[str, Any]:
    """The rule member Intelligence's ``semgrep_reference`` emitter writes."""
    document: dict[str, Any] = {
        "schema": "l9.semgrep-rule-reference/v1",
        "candidate_id": CANDIDATE_ID,
        "canonical_rule_id": CANONICAL_RULE_ID,
        "provider_rule_id": PROVIDER_RULE_ID,
        "evaluator": "l9_ci.evaluation.evaluate_source",
        "ruleset": "l9-baseline",
        "pack": None,
        "sdk": {
            "pinned": {
                "version": "2.1.0",
                "revision": "e6db9e7281e370b50ad0b26fb329b2b4a1b18031",
            },
            "executed": {"package": None, "version": None, "revision": None},
        },
        "provider_versions": [],
        "ruleset_digest": None,
        "state": "candidate",
        "blocking": False,
        "automatic_fix": False,
        "held_out_results": [],
        "lineage": {
            "source_snapshot_id": SNAPSHOT,
            "analysis_run_id": RUN,
            "recurrence_fingerprint": FINGERPRINT,
        },
        "limitations": [],
    }
    document.update(overrides)
    return document


def build_signed_pack(
    directory: Path,
    *,
    kind: str = "semgrep_reference",
    reference: dict[str, Any] | None = None,
) -> tuple[Path, Path, str, str]:
    """A signed archive and publication manifest; returns (manifest, archive,
    pack_id, public_key_base64)."""
    rule_path = f"rules/{CANDIDATE_ID}.json"
    rule_bytes = _json(reference or reference_document())
    compatibility = {
        "schema_version": "l9.defense-compatibility/v1",
        "sdk": {
            "contract": "l9.integration-contract/v1",
            "minimum_version": "2.1.0",
            "maximum_version_exclusive": "3.0.0",
        },
        "core": {"minimum_contract": "l9.core-defense-consumer/v1"},
        "lsp": {"minimum_contract": "l9.lsp-defense-consumer/v1"},
        "platforms": sorted({current_platform(), "linux-x86_64", "darwin-arm64"}),
        "limitations": [],
    }
    compatibility_bytes = _json(compatibility)
    pack_id = "pack_" + _sha(rule_bytes + compatibility_bytes + kind.encode())
    defense_pack = {
        "schema_version": "l9.debt-defense/v1",
        "pack_id": pack_id,
        "version": VERSION,
        "corpus_snapshot": SNAPSHOT,
        "analysis_run": RUN,
        "compilation_id": COMPILATION,
        "compiler_version": "1.0.0",
        "taxonomy_version": "1.0.0",
        "SDK_contract_version": "l9.integration-contract/v1",
        "compatibility": compatibility,
        "rules": [
            {
                "canonical_rule_id": CANONICAL_RULE_ID,
                "candidate_id": CANDIDATE_ID,
                "kind": kind,
                "score": 4.5,
                "source_path": rule_path,
                "source_sha256": _sha(rule_bytes),
                "lineage": {
                    "corpus_snapshot": SNAPSHOT,
                    "analysis_run": RUN,
                    "compilation_id": COMPILATION,
                    "recurrence_fingerprint": FINGERPRINT,
                },
            }
        ],
        "checksums": {
            rule_path: _sha(rule_bytes),
            "compatibility.json": _sha(compatibility_bytes),
        },
        "signature_metadata": {
            "required": True,
            "algorithm": "Ed25519",
            "signed_value": "archive_sha256",
        },
        "limitations": [],
    }
    members = {
        rule_path: rule_bytes,
        "compatibility.json": compatibility_bytes,
        "defense-pack.json": _json(defense_pack),
    }
    members["checksums.json"] = _json(
        {
            "schema_version": "l9.defense-checksums/v1",
            "files": {name: _sha(content) for name, content in members.items()},
        }
    )
    archive_path = directory / "defense-pack.tar.gz"
    with tarfile.open(archive_path, mode="w:gz") as archive:
        for name, content in sorted(members.items()):
            info = tarfile.TarInfo(name)
            info.size = len(content)
            archive.addfile(info, io.BytesIO(content))
    archive_bytes = archive_path.read_bytes()
    archive_sha256 = _sha(archive_bytes)
    key = Ed25519PrivateKey.generate()
    public_key = base64.b64encode(
        key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    ).decode("ascii")
    manifest = {
        "schema_version": "l9.defense-publication/v1",
        "pack_id": pack_id,
        "pack_version": VERSION,
        "archive_name": archive_path.name,
        "archive_sha256": archive_sha256,
        "archive_size": len(archive_bytes),
        "signature": base64.b64encode(key.sign(bytes.fromhex(archive_sha256))).decode(
            "ascii"
        ),
        "public_key": public_key,
        "signer_key_id": public_key_id(public_key),
        "signature_algorithm": "Ed25519",
        "channel": "experimental",
        "rollback": {
            "available": False,
            "previous_pack_version": None,
            "previous_pack_sha256": None,
        },
        "publication_gates": {"regressions_passed": True},
    }
    manifest_path = directory / "publication-manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    return manifest_path, archive_path, pack_id, public_key


def trust(paths: StatePaths, public_key: str) -> None:
    paths.initialize()
    paths.trusted_keys.parent.mkdir(parents=True, exist_ok=True)
    paths.trusted_keys.write_text(
        json.dumps(
            {
                "schema_version": "l9.trusted-key-registry/v1",
                "keys": [
                    {
                        "key_id": public_key_id(public_key),
                        "algorithm": "Ed25519",
                        "public_key": public_key,
                        "enabled": True,
                        "usages": [KEY_USAGE],
                        "issuer": "lsp-semgrep-ref test",
                        "limitations": [],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )


def install_and_activate(
    state_root: Path, tmp_path: Path, **pack: Any
) -> tuple[StatePaths, str]:
    paths = StatePaths(state_root)
    source = tmp_path / "publication"
    source.mkdir()
    manifest, archive, pack_id, public_key = build_signed_pack(source, **pack)
    trust(paths, public_key)
    PackInstaller(paths=paths, schema_root=SCHEMAS).install(
        manifest_path=manifest, archive_path=archive
    )
    ActivationManager(paths=paths, schema_root=SCHEMAS).activate(pack_id)
    return paths, pack_id


def test_install_activate_and_verify_a_pack_with_a_semgrep_reference_rule(
    tmp_path: Path,
) -> None:
    paths, pack_id = install_and_activate(tmp_path / "state", tmp_path)
    store = PackStore(packs_root=paths.packs, staging_root=paths.staging)
    verified = store.verify_integrity(pack_id)
    assert (verified.pack_id, verified.pack_version) == (pack_id, VERSION)

    context = load_active_pack_context(paths=paths, schema_root=SCHEMAS)
    assert (context.pack_id, context.pack_version) == (pack_id, VERSION)
    assert context.semgrep_references == (
        SemgrepReference(
            canonical_rule_id=CANONICAL_RULE_ID,
            candidate_id=CANDIDATE_ID,
            provider_rule_id=PROVIDER_RULE_ID,
            ruleset="l9-baseline",
        ),
    )
    assert context.reference_limitations == ()


def test_known_bad_edit_publishes_a_diagnostic_attributed_to_the_pack(
    tmp_path: Path,
) -> None:
    # LanguageClient runs the shipped server with this state root.
    _, pack_id = install_and_activate(tmp_path / "state", tmp_path)
    client = LanguageClient(tmp_path)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    client.initialize(workspace)
    try:
        uri = (workspace / "app.py").as_uri()
        client.open(uri, KNOWN_BAD)
        diagnostics = client.first_publication(uri)
    finally:
        client.close()
    assert CANONICAL_RULE_ID in codes(diagnostics)
    finding = next(item for item in diagnostics if item["code"] == CANONICAL_RULE_ID)
    assert finding["data"]["rule_pack_id"] == pack_id
    assert finding["data"]["rule_pack_version"] == VERSION
    assert finding["data"]["provider_rule_id"] == PROVIDER_RULE_ID


def _context_with(references: tuple[SemgrepReference, ...]) -> PackContext:
    return PackContext(**{**PACK.__dict__, "semgrep_references": references})


async def _limitations(pack: PackContext) -> tuple[str, ...]:
    session = await opened(FakeSDK())
    result = await session.evaluate_document(
        workspace_id=WORKSPACE,
        document_id=DOCUMENT,
        version=1,
        pack=pack,
        cancellation=CancellationToken(),
    )
    assert result.complete is True
    return result.limitations


async def test_a_reference_to_the_evaluated_profile_adds_no_limitation() -> None:
    reference = SemgrepReference(
        CANONICAL_RULE_ID, CANDIDATE_ID, PROVIDER_RULE_ID, "l9-baseline"
    )
    limitations = await _limitations(_context_with((reference,)))
    assert not any(CANDIDATE_ID in item for item in limitations)


async def test_a_reference_the_session_does_not_evaluate_is_a_limitation() -> None:
    reference = SemgrepReference(
        CANONICAL_RULE_ID, CANDIDATE_ID, PROVIDER_RULE_ID, "l9-standard"
    )
    limitations = await _limitations(_context_with((reference,)))
    assert any(
        CANDIDATE_ID in item
        and "references SDK profile l9-standard" in item
        and "it was not evaluated" in item
        for item in limitations
    )


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"evaluator": "some.other.scanner"}, "reference evaluator is not"),
        ({"schema": "l9.semgrep-rule-reference/v2"}, "reference document is not"),
        ({"canonical_rule_id": "L9-OTHER"}, "canonical_rule_id does not match"),
        ({"ruleset": ""}, "names no provider rule or ruleset"),
    ],
)
async def test_a_reference_the_sdk_cannot_execute_fails_closed(
    tmp_path: Path, overrides: dict[str, Any], reason: str
) -> None:
    paths, pack_id = install_and_activate(
        tmp_path / "state", tmp_path, reference=reference_document(**overrides)
    )
    context = load_active_pack_context(paths=paths, schema_root=SCHEMAS)
    assert context.semgrep_references == ()
    assert any(
        pack_id in item and reason in item and "it was not evaluated" in item
        for item in context.reference_limitations
    )
    # The session reports it with the result: never a clean, silent pass.
    limitations = await _limitations(
        PackContext(
            **{
                **PACK.__dict__,
                **{
                    "pack_id": context.pack_id,
                    "reference_limitations": context.reference_limitations,
                },
            }
        )
    )
    assert any(reason in item for item in limitations)


def test_a_tampered_installed_reference_is_not_executed(tmp_path: Path) -> None:
    paths, pack_id = install_and_activate(tmp_path / "state", tmp_path)
    member = paths.packs / pack_id / "rules" / f"{CANDIDATE_ID}.json"
    member.write_bytes(_json(reference_document(ruleset="l9-standard")))
    context = load_active_pack_context(paths=paths, schema_root=SCHEMAS)
    assert context.semgrep_references == ()
    assert any(
        "does not match its sha256" in item for item in context.reference_limitations
    )


def test_unknown_rule_kinds_are_still_refused(tmp_path: Path) -> None:
    paths = StatePaths(tmp_path / "state")
    source = tmp_path / "publication"
    source.mkdir()
    manifest, archive, _, public_key = build_signed_pack(source, kind="regex_rule")
    trust(paths, public_key)
    with pytest.raises(PackError, match="regex_rule"):
        PackInstaller(paths=paths, schema_root=SCHEMAS).install(
            manifest_path=manifest, archive_path=archive
        )
    assert not any(paths.packs.iterdir())

    defense_pack = json.loads(
        (ROOT / "tests/fixtures/packs/compatible-defense-pack.json").read_text()
    )
    defense_pack["rules"][0]["kind"] = "regex_rule"
    result = evaluate_compatibility(
        descriptor=descriptor_from_defense_pack(defense_pack),
        compatibility=defense_pack["compatibility"],
        platform_identity="linux-x86_64",
    )
    assert result.status == "incompatible"
    assert result.checks["runtime_rule_kinds_supported"] is False


async def test_an_unconfirmed_reference_on_a_clean_document_is_a_limitation() -> None:
    """Nothing confirms the reference ran, so a clean result is not claimed.

    An SDK that does not list the rules it ran (before ``l9_ci.evaluation``
    schema 1.1.0) cannot prove the reference executed on a document with no
    finding for it.
    """
    reference = SemgrepReference(
        CANONICAL_RULE_ID, CANDIDATE_ID, PROVIDER_RULE_ID, "l9-baseline"
    )
    pack = _context_with((reference,))
    clean = FakeSDK(respond=lambda text: Evaluation(content_sha256=sha(text)))
    session = await opened(clean, text="x = 1\n")
    result = await session.evaluate_document(
        workspace_id=WORKSPACE,
        document_id=DOCUMENT,
        version=1,
        pack=pack,
        cancellation=CancellationToken(),
    )
    assert result.findings == ()
    assert any(
        CANDIDATE_ID in item and "it was not evaluated as clean" in item
        for item in result.limitations
    )


async def _clean_result(evaluated_rules: tuple[EvaluatedRule, ...]) -> Any:
    reference = SemgrepReference(
        CANONICAL_RULE_ID, CANDIDATE_ID, PROVIDER_RULE_ID, "l9-baseline"
    )
    clean = FakeSDK(
        respond=lambda text: Evaluation(
            content_sha256=sha(text), evaluated_rules=evaluated_rules
        )
    )
    session = await opened(clean, text="x = 1\n")
    return await session.evaluate_document(
        workspace_id=WORKSPACE,
        document_id=DOCUMENT,
        version=1,
        pack=_context_with((reference,)),
        cancellation=CancellationToken(),
    )


async def test_a_reference_the_sdk_reports_as_run_is_clean_on_a_clean_document() -> (
    None
):
    """The SDK lists the referenced rule as evaluated, so clean code is clean."""
    result = await _clean_result((EvaluatedRule(CANONICAL_RULE_ID, PROVIDER_RULE_ID),))

    assert result.findings == ()
    assert result.complete is True
    assert not any(CANDIDATE_ID in item for item in result.limitations)


async def test_a_reference_the_sdk_did_not_run_is_still_a_limitation() -> None:
    """Another rule ran, or the same rule under another canonical id."""
    for listed in (
        (EvaluatedRule("L9-PYTHON-OTHER-RULE", "l9.baseline.python.other"),),
        (EvaluatedRule("L9-PYTHON-RENAMED", PROVIDER_RULE_ID),),
        (EvaluatedRule(CANONICAL_RULE_ID, "l9.baseline.python.other"),),
    ):
        result = await _clean_result(listed)

        assert any(
            CANDIDATE_ID in item and "it was not evaluated as clean" in item
            for item in result.limitations
        )


def test_an_executed_reference_carries_no_d14_text(tmp_path: Path) -> None:
    """D14 (pack identity) does not stop a semgrep_reference-only pack.

    The finding the reference produced, and every other diagnostic of that
    publication, must not say the pack was not executable.
    """
    install_and_activate(tmp_path / "state", tmp_path)
    client = LanguageClient(tmp_path)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    client.initialize(workspace)
    try:
        uri = (workspace / "app.py").as_uri()
        client.open(uri, KNOWN_BAD)
        diagnostics = client.first_publication(uri)
    finally:
        client.close()
    assert CANONICAL_RULE_ID in codes(diagnostics)
    text = json.dumps(diagnostics)
    assert "D14" not in text
    assert "not executable" not in text


async def test_a_mixed_pack_names_its_unexecuted_rule_kinds_under_d14() -> None:
    reference = SemgrepReference(
        CANONICAL_RULE_ID, CANDIDATE_ID, PROVIDER_RULE_ID, "l9-baseline"
    )
    pack = PackContext(
        **{
            **PACK.__dict__,
            "semgrep_references": (reference,),
            "other_rule_kinds": ("ast_grep",),
        }
    )
    limitations = await _limitations(pack)
    assert any("ast_grep rules were not evaluated (D14" in item for item in limitations)


async def test_a_references_only_pack_names_no_d14() -> None:
    reference = SemgrepReference(
        CANONICAL_RULE_ID, CANDIDATE_ID, PROVIDER_RULE_ID, "l9-baseline"
    )
    limitations = await _limitations(_context_with((reference,)))
    assert not any("D14" in item for item in limitations)


# --- Auditor findings (CI-CONSTELLATION v4, lane LSP-SEMGREP-REF, PR #101; auditor-2)
# The builder never edits this block.


@pytest.mark.parametrize(
    ("canonical_rule_id", "provider_rule_id"),
    [
        # A rule the referenced SDK profile does not package at all.
        ("L9-PYTHON-NOT-PACKAGED", "l9.baseline.python.not-packaged"),
        # A packaged rule whose SDK canonical id is not the one referenced, so
        # no finding can ever be matched to this reference by canonical id.
        ("L9-SOMETHING-ELSE", PROVIDER_RULE_ID),
    ],
)
async def test_auditor_a_reference_the_profile_cannot_match_is_a_limitation(
    canonical_rule_id: str, provider_rule_id: str
) -> None:
    """Contract 3: a reference that cannot be executed gives a limitation.

    The session treats every reference to the evaluated profile as executed,
    without checking that the profile packages ``provider_rule_id`` under
    ``canonical_rule_id``. Such a reference can never produce a finding, so a
    document without one is reported complete with no limitation, which is
    indistinguishable from clean. The SDK's packaged rule metadata
    (``l9_ci.rulesets``) is enough to tell; no scanner is needed.
    """
    reference = SemgrepReference(
        canonical_rule_id, CANDIDATE_ID, provider_rule_id, "l9-baseline"
    )
    limitations = await _limitations(_context_with((reference,)))
    assert any(
        CANDIDATE_ID in item and "it was not evaluated" in item for item in limitations
    ), f"reference {canonical_rule_id}/{provider_rule_id} reads as clean: {limitations}"


@pytest.mark.parametrize("other_rule_kinds", [(), ("ast_grep",)])
async def test_auditor_an_executed_reference_carries_no_d14_not_executable_text(
    other_rule_kinds: tuple[str, ...],
) -> None:
    """A false limitation is a reporting defect (CTO contract item, builder-adv E2E).

    When the active pack's ``semgrep_reference`` rule executed through the
    profile, confirmed by its own finding (canonical and provider rule id),
    no limitation may say the active pack is "not executable: pack identity
    incompatible, D14". That text belongs only to references or packs that
    were not evaluated. A mixed pack (a reference beside rules of another
    kind) is covered too: its reference did execute, so the pack-wide "not
    executable" claim is false; the unexecuted rules are what to name.
    """
    reference = SemgrepReference(
        CANONICAL_RULE_ID, CANDIDATE_ID, PROVIDER_RULE_ID, "l9-baseline"
    )
    session = await opened(FakeSDK())
    result = await session.evaluate_document(
        workspace_id=WORKSPACE,
        document_id=DOCUMENT,
        version=1,
        pack=PackContext(
            **{
                **_context_with((reference,)).__dict__,
                "other_rule_kinds": other_rule_kinds,
            }
        ),
        cancellation=CancellationToken(),
    )
    assert (CANONICAL_RULE_ID, PROVIDER_RULE_ID) in {
        (item.get("canonical_rule_id"), item.get("provider_rule_id"))
        for item in result.findings
    }, "precondition: the reference executed and produced its finding"
    false_limitations = [
        item
        for item in result.limitations
        if "not executable: pack identity incompatible, D14" in item
    ]
    assert false_limitations == [], (
        f"the executed reference is reported as not executable: {false_limitations}"
    )
