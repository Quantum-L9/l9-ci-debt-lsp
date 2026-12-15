"""CI-CONVERGENCE lane 2: an Intelligence-built pack, consumed by the LSP, traced.

TEST-ONLY. ``tests/fixtures/packs/test-only-frozen`` holds one recorded pack:
built by l9-ci-debt-intelligence's own reference pipeline from the genuine SDK
finding bundle, assembled at ``0.1.0-testonly.1``, and signed once with an
Ed25519 key generated for this fixture alone and then destroyed
(``PROVENANCE.json``). It was never published, dispatched or uploaded. These
tests prove the consumption mechanics against that fixed identity; they are not
evidence of a real signed release, which stays blocked on CICV-Q4.

The chain asserted end to end:

    diagnostic (code, data.rule_pack_id / rule_pack_version / corpus_snapshot)
      -> installed pack identity (pack_id, version, signer key, archive digest)
      -> pack rule (canonical_rule_id, candidate_id, lineage)
      -> corpus record (record id in the snapshot's record index, its learning
         observation's canonical rule and recurrence fingerprint, the snapshot
         manifest's snapshot id)

Trust is admitted only by a registry the test writes into its own temporary
state root. A state with no registry, or with any other key, refuses the pack,
and no tracked file outside this fixture and this test names the test key.
"""

from __future__ import annotations

import base64
import hashlib
import json
import subprocess
import tarfile
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from l9_debt_lsp.packs.activation import ActivationManager
from l9_debt_lsp.packs.errors import TrustError
from l9_debt_lsp.packs.installer import PackInstaller
from l9_debt_lsp.packs.paths import StatePaths
from l9_debt_lsp.packs.store import PackStore
from l9_debt_lsp.packs.trust import KEY_USAGE, public_key_id
from l9_debt_lsp.runtime.analysis_service import load_active_pack_context
from tests.runtime.test_publish_over_jsonrpc import KNOWN_BAD, LanguageClient

ROOT = Path(__file__).resolve().parents[2]
SCHEMAS = ROOT / "schemas" / "lsp"
FIXTURE = ROOT / "tests" / "fixtures" / "packs" / "test-only-frozen"
THIS_TEST = Path(__file__).resolve().relative_to(ROOT).as_posix()
RULE_NAMESPACE = "l9.recurrence/v1:canonical-rule"


def _other_public_key() -> str:
    """A fresh Ed25519 public key that did not sign the frozen pack."""
    raw = (
        Ed25519PrivateKey.generate()
        .public_key()
        .public_bytes(Encoding.Raw, PublicFormat.Raw)
    )
    return base64.b64encode(raw).decode("ascii")


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _provenance() -> dict[str, Any]:
    data: dict[str, Any] = _json(FIXTURE / "PROVENANCE.json")
    return data


def _manifest() -> dict[str, Any]:
    """The manifest as signed: the committed copy plus its derived signer key id.

    ``signer_key_id`` is ``public_key_id(public_key)``; it is not committed
    because secret scanners read its ``key_`` + 64-hex shape as an API key
    (PROVENANCE.json). The signature covers ``archive_sha256`` only.
    """
    data: dict[str, Any] = _json(FIXTURE / "publication-manifest.json")
    assert "signer_key_id" not in data
    data["signer_key_id"] = public_key_id(data["public_key"])
    return data


def _canonical(document: dict[str, Any]) -> bytes:
    """Intelligence's canonical_json, the form sign_publication writes."""
    return (
        json.dumps(
            document, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
        + b"\n"
    )


def _archive() -> Path:
    return FIXTURE / _provenance()["pack"]["archive"]


def _member(name: str) -> dict[str, Any]:
    with tarfile.open(_archive(), mode="r:gz") as archive:
        handle = archive.extractfile(name)
        assert handle is not None
        data: dict[str, Any] = json.loads(handle.read())
    return data


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_registry(paths: StatePaths, public_key: str, issuer: str) -> None:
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
                        "issuer": issuer,
                        "limitations": [],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )


def _trust_test_key(paths: StatePaths) -> None:
    _write_registry(
        paths,
        _provenance()["pack"]["public_key"],
        "TEST-ONLY frozen pack fixture (tests/fixtures/packs/test-only-frozen)",
    )


def _install(paths: StatePaths) -> None:
    publication = paths.root.parent / "publication"
    publication.mkdir(parents=True, exist_ok=True)
    manifest_path = publication / "publication-manifest.json"
    manifest_path.write_bytes(_canonical(_manifest()))
    PackInstaller(paths=paths, schema_root=SCHEMAS).install(
        manifest_path=manifest_path,
        archive_path=_archive(),
    )


def _install_and_activate(state_root: Path) -> StatePaths:
    paths = StatePaths(state_root)
    _trust_test_key(paths)
    _install(paths)
    ActivationManager(paths=paths, schema_root=SCHEMAS).activate(
        _provenance()["pack"]["pack_id"]
    )
    return paths


# -- The recorded identity ---------------------------------------------------


def test_the_fixture_is_the_recorded_pack() -> None:
    provenance = _provenance()
    pack = provenance["pack"]
    assert provenance["test_only"] is True
    assert _sha256(_archive()) == pack["archive_sha256"]
    assert (
        _sha256(FIXTURE / "publication-manifest.json")
        == pack["publication_manifest_sha256"]
    )
    for name, digest in provenance["files"].items():
        assert _sha256(FIXTURE / name) == digest, name
    manifest = _manifest()
    # Restoring the derived key id reproduces the manifest exactly as signed.
    assert (
        hashlib.sha256(_canonical(manifest)).hexdigest()
        == pack["publication_manifest_as_signed_sha256"]
    )
    assert manifest["pack_id"] == pack["pack_id"]
    assert manifest["pack_version"] == pack["pack_version"]
    assert manifest["archive_sha256"] == pack["archive_sha256"]
    assert manifest["public_key"] == pack["public_key"]


def test_the_pack_identity_is_marked_test_only() -> None:
    pack = _provenance()["pack"]
    assert "testonly" in pack["pack_version"]
    assert "testonly" in pack["archive"]
    assert _member("defense-pack.json")["version"] == pack["pack_version"]


def test_no_private_key_is_in_the_fixture() -> None:
    for path in FIXTURE.rglob("*"):
        if path.is_file() and path.suffix != ".gz":
            assert "PRIVATE KEY" not in path.read_text(encoding="utf-8"), path


# -- Trust: only the test's own registry admits it ---------------------------


def test_a_state_with_no_trust_registry_refuses_the_pack(tmp_path: Path) -> None:
    paths = StatePaths(tmp_path / "state")
    paths.initialize()
    assert not paths.trusted_keys.exists()
    with pytest.raises(TrustError, match="trusted key registry does not exist"):
        _install(paths)
    assert not any(paths.packs.iterdir())


def test_a_registry_without_the_test_key_refuses_the_pack(tmp_path: Path) -> None:
    paths = StatePaths(tmp_path / "state")
    _write_registry(paths, _other_public_key(), "some other signer")
    with pytest.raises(TrustError, match="unknown signer key"):
        _install(paths)
    assert not any(paths.packs.iterdir())


def test_no_shipped_file_trusts_the_test_key() -> None:
    """The key is named only by this fixture and this test, never by a trust root."""
    pack = _provenance()["pack"]
    key_id = public_key_id(pack["public_key"])
    tracked = (
        subprocess.run(
            ["git", "ls-files", "-z"], cwd=ROOT, check=True, capture_output=True
        )
        .stdout.decode("utf-8")
        .split("\0")
    )
    fixture = FIXTURE.relative_to(ROOT).as_posix() + "/"
    holders = []
    for name in filter(None, tracked):
        if name.startswith(fixture) or name == THIS_TEST:
            continue
        path = ROOT / name
        if not path.is_file():
            continue
        content = path.read_bytes()
        if pack["public_key"].encode() in content or key_id.encode() in content:
            holders.append(name)
    assert holders == []


# -- Install, verify, activate -------------------------------------------------


def test_the_test_registry_admits_install_verify_and_activation(tmp_path: Path) -> None:
    pack = _provenance()["pack"]
    paths = _install_and_activate(tmp_path / "state")
    verified = PackStore(
        packs_root=paths.packs, staging_root=paths.staging
    ).verify_integrity(pack["pack_id"])
    assert (verified.pack_id, verified.pack_version) == (
        pack["pack_id"],
        pack["pack_version"],
    )
    context = load_active_pack_context(paths=paths, schema_root=SCHEMAS)
    assert (context.pack_id, context.pack_version) == (
        pack["pack_id"],
        pack["pack_version"],
    )
    assert context.corpus_snapshot == _provenance()["lineage"]["corpus_snapshot"]
    assert [ref.canonical_rule_id for ref in context.semgrep_references] == [
        _provenance()["lineage"]["canonical_rule_id"]
    ]
    assert context.reference_limitations == ()


# -- Provenance: pack -> rule -> corpus record --------------------------------


def test_the_pack_rule_traces_to_the_corpus_record() -> None:
    lineage = _provenance()["lineage"]
    defense_pack = _member("defense-pack.json")
    assert defense_pack["pack_id"] == _provenance()["pack"]["pack_id"]
    for key in ("corpus_snapshot", "analysis_run", "compilation_id"):
        assert defense_pack[key] == lineage[key]
    (rule,) = defense_pack["rules"]
    assert rule["canonical_rule_id"] == lineage["canonical_rule_id"]
    assert rule["candidate_id"] == lineage["candidate_id"]
    assert rule["lineage"] == {
        "corpus_snapshot": lineage["corpus_snapshot"],
        "analysis_run": lineage["analysis_run"],
        "compilation_id": lineage["compilation_id"],
        "recurrence_fingerprint": lineage["recurrence_fingerprint"],
    }
    reference = _member(rule["source_path"])
    assert reference["canonical_rule_id"] == rule["canonical_rule_id"]
    assert reference["candidate_id"] == rule["candidate_id"]

    # The recurrence fingerprint is the canonical rule's, by Intelligence's key.
    expected = hashlib.sha256(
        f"{RULE_NAMESPACE}\0{rule['canonical_rule_id']}".encode()
    ).hexdigest()
    assert rule["lineage"]["recurrence_fingerprint"] == expected

    # The snapshot the pack names is the one holding the record.
    snapshot = _json(FIXTURE / "corpus" / "snapshot-manifest.json")
    assert snapshot["snapshot_id"] == rule["lineage"]["corpus_snapshot"]
    record_id = lineage["corpus_record"]
    index = (FIXTURE / "corpus" / "record-ids.txt").read_text(encoding="utf-8").split()
    assert record_id in index
    assert snapshot["record_count"] == len(index)

    # The record is the genuine SDK finding, and it observed this rule.
    record = _json(FIXTURE / "corpus" / f"{record_id}.record.json")
    assert record["record_id"] == record_id
    assert (record["producer_id"], record["event_class"]) == (
        "Quantum-L9/l9-ci-sdk",
        "static_finding",
    )
    observations = _json(FIXTURE / "corpus" / f"{record_id}.observations.json")
    matching = [
        item
        for item in observations
        if item["canonical_rule_id"] == rule["canonical_rule_id"]
        and item["recurrence_fingerprint"] == rule["lineage"]["recurrence_fingerprint"]
    ]
    assert matching
    assert all(item["record_id"] == record_id for item in matching)


def test_the_diagnostic_traces_to_pack_rule_and_corpus_record(tmp_path: Path) -> None:
    """The shipped server, over stdio, attributes its finding to the frozen pack."""
    provenance = _provenance()
    pack, lineage = provenance["pack"], provenance["lineage"]
    _install_and_activate(tmp_path / "state")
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
    findings = [
        item for item in diagnostics if item["code"] == lineage["canonical_rule_id"]
    ]
    assert len(findings) == 1
    data = findings[0]["data"]
    # diagnostic -> pack identity
    assert data["rule_pack_id"] == pack["pack_id"] == _manifest()["pack_id"]
    assert data["rule_pack_version"] == pack["pack_version"]
    # pack identity -> rule
    (rule,) = _member("defense-pack.json")["rules"]
    assert findings[0]["code"] == rule["canonical_rule_id"]
    assert data["provider_rule_id"] == _member(rule["source_path"])["provider_rule_id"]
    # rule -> corpus record
    assert data["corpus_snapshot"] == rule["lineage"]["corpus_snapshot"]
    assert (
        data["corpus_snapshot"]
        == _json(FIXTURE / "corpus" / "snapshot-manifest.json")["snapshot_id"]
    )
    observations = _json(
        FIXTURE / "corpus" / f"{lineage['corpus_record']}.observations.json"
    )
    assert any(
        item["canonical_rule_id"] == findings[0]["code"]
        and item["recurrence_fingerprint"] == rule["lineage"]["recurrence_fingerprint"]
        for item in observations
    )
