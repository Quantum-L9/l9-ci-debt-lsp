"""LANE C step 6: the defense-pack consumer refuses untrusted, unsigned and
retired packs.

Run from the repository root (CI's ``testpaths`` is ``tests``, so these are
collected only when named):

    pytest docs/qualification/lane-c-sdk-lsp/test_pack_refusal.py

The packs are built by the repository's own ``build_signed_pack`` helper, so a
refusal here is the shipped installer and activation manager refusing a pack
that is otherwise valid: the same pack installs when its key is trusted and it
is not retired (``test_control_a_trusted_unretired_pack_installs``).
"""

from __future__ import annotations

import base64
import json
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from l9_debt_lsp.packs.activation import ActivationManager
from l9_debt_lsp.packs.errors import (
    ManifestValidationError,
    PackRetiredError,
    SignatureError,
    TrustError,
)
from l9_debt_lsp.packs.installer import PackInstaller
from l9_debt_lsp.packs.paths import StatePaths
from l9_debt_lsp.runtime.analysis_service import load_active_pack_context
from tests.analysis.test_semgrep_reference import (
    SCHEMAS,
    VERSION,
    build_signed_pack,
    trust,
)


def _publication(tmp_path: Path) -> tuple[Path, Path, str, str]:
    source = tmp_path / "publication"
    source.mkdir()
    return build_signed_pack(source)


def _installed_pack_ids(paths: StatePaths) -> list[str]:
    if not paths.packs.exists():
        return []
    return sorted(entry.name for entry in paths.packs.iterdir() if entry.is_dir())


def _retire(paths: StatePaths, pack_id: str) -> None:
    paths.initialize()
    paths.retired_packs.parent.mkdir(parents=True, exist_ok=True)
    paths.retired_packs.write_text(
        json.dumps(
            {
                "schema_version": "l9.retired-pack-registry/v1",
                "retired": [
                    {
                        "pack_id": pack_id,
                        "pack_version": VERSION,
                        "reason": "LANE C qualification: retired pack",
                        "retired_at": "2026-12-12T00:00:00Z",
                        "issuer": "lane-c qualification",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )


def _install(paths: StatePaths, manifest: Path, archive: Path) -> None:
    PackInstaller(paths=paths, schema_root=SCHEMAS).install(
        manifest_path=manifest, archive_path=archive
    )


def test_control_a_trusted_unretired_pack_installs(tmp_path: Path) -> None:
    paths = StatePaths(tmp_path / "state")
    manifest, archive, pack_id, public_key = _publication(tmp_path)
    trust(paths, public_key)
    _install(paths, manifest, archive)
    ActivationManager(paths=paths, schema_root=SCHEMAS).activate(pack_id)
    assert load_active_pack_context(paths=paths, schema_root=SCHEMAS).pack_id == (
        pack_id
    )


def test_a_pack_is_refused_when_no_key_is_trusted(tmp_path: Path) -> None:
    paths = StatePaths(tmp_path / "state")
    manifest, archive, _pack_id, _public_key = _publication(tmp_path)
    # No trust registry at all: nothing is trusted.
    with pytest.raises(TrustError, match="trusted key registry does not exist"):
        _install(paths, manifest, archive)
    assert _installed_pack_ids(paths) == []


def test_a_pack_signed_by_an_untrusted_key_is_refused(tmp_path: Path) -> None:
    paths = StatePaths(tmp_path / "state")
    manifest, archive, _pack_id, _public_key = _publication(tmp_path)
    # The registry trusts a different key, not the pack's signer.
    other = Ed25519PrivateKey.generate().public_key()
    trust(
        paths,
        base64.b64encode(other.public_bytes(Encoding.Raw, PublicFormat.Raw)).decode(
            "ascii"
        ),
    )
    with pytest.raises(TrustError, match="unknown signer key"):
        _install(paths, manifest, archive)
    assert _installed_pack_ids(paths) == []


def test_a_pack_whose_signature_does_not_verify_is_refused(tmp_path: Path) -> None:
    paths = StatePaths(tmp_path / "state")
    manifest_path, archive, _pack_id, public_key = _publication(tmp_path)
    trust(paths, public_key)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    # A signature by another key over the same digest: the pack is effectively
    # unsigned by the trusted signer.
    forged = Ed25519PrivateKey.generate().sign(
        bytes.fromhex(manifest["archive_sha256"])
    )
    manifest["signature"] = base64.b64encode(forged).decode("ascii")
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(SignatureError):
        _install(paths, manifest_path, archive)
    assert _installed_pack_ids(paths) == []


def test_a_pack_with_no_signature_is_refused(tmp_path: Path) -> None:
    paths = StatePaths(tmp_path / "state")
    manifest_path, archive, _pack_id, public_key = _publication(tmp_path)
    trust(paths, public_key)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    del manifest["signature"]
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ManifestValidationError):
        _install(paths, manifest_path, archive)
    assert _installed_pack_ids(paths) == []


def test_a_retired_pack_is_refused_at_install(tmp_path: Path) -> None:
    paths = StatePaths(tmp_path / "state")
    manifest, archive, pack_id, public_key = _publication(tmp_path)
    trust(paths, public_key)
    _retire(paths, pack_id)
    with pytest.raises(PackRetiredError, match="defense pack is retired"):
        _install(paths, manifest, archive)
    assert _installed_pack_ids(paths) == []


def test_a_pack_retired_after_install_is_refused_at_activation(
    tmp_path: Path,
) -> None:
    paths = StatePaths(tmp_path / "state")
    manifest, archive, pack_id, public_key = _publication(tmp_path)
    trust(paths, public_key)
    _install(paths, manifest, archive)
    _retire(paths, pack_id)
    manager = ActivationManager(paths=paths, schema_root=SCHEMAS)
    with pytest.raises(PackRetiredError, match="defense pack is retired"):
        manager.activate(pack_id)
    assert manager.load_active() is None
