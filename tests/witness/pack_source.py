"""Which pack the editor prevention witness runs against, and what it showed.

The witness has two pack sources and its record must say which one ran, so a
record can never present a constructed pack as a learned one:

``self_built`` (default)
    ``build_signed_pack`` of ``tests/analysis/test_semgrep_reference.py``: a
    pack this repository's test constructs and signs with an ephemeral key.

``external``
    A pack somebody else built and signed, named by three environment
    variables that are all-or-none:

    ``L9_LSP_WITNESS_PACK_MANIFEST``
        path of the ``l9.defense-publication/v1`` publication manifest;
    ``L9_LSP_WITNESS_PACK_ARCHIVE``
        path of the pack archive that manifest signs;
    ``L9_LSP_WITNESS_PACK_PUBLIC_KEY``
        the one Ed25519 public key to trust: base64 of the 32 raw bytes, the
        form the manifest's ``public_key`` field and the trust registry's
        ``public_key`` field carry (``l9_debt_lsp.packs.trust``).

    Setting only some of them is a configuration error, never a fallback to
    the self-built pack. The witness writes a trust registry holding that key
    alone; a manifest signed by any other key is refused here and again by the
    installed CLI. ``L9_LSP_WITNESS_PACK_ORIGIN`` is an optional free-text
    label (for example a release tag) recorded as declared, not verified; it
    is refused without the three variables above.

    An empty value is the same as unset, so a workflow may pass the variables
    through unconditionally.

Nothing here reads more of an external pack than its published members
(``defense-pack.json`` and the rule member its row names).
"""

from __future__ import annotations

import hashlib
import json
import tarfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from l9_debt_lsp.packs.trust import public_key_id

ENV_MANIFEST = "L9_LSP_WITNESS_PACK_MANIFEST"
ENV_ARCHIVE = "L9_LSP_WITNESS_PACK_ARCHIVE"
ENV_PUBLIC_KEY = "L9_LSP_WITNESS_PACK_PUBLIC_KEY"
ENV_ORIGIN = "L9_LSP_WITNESS_PACK_ORIGIN"
REQUIRED_TOGETHER = (ENV_MANIFEST, ENV_ARCHIVE, ENV_PUBLIC_KEY)

SELF_BUILT = "self_built"
EXTERNAL = "external"
SELF_BUILT_STATEMENT = (
    "Constructed by this repository's own test (build_signed_pack) and signed "
    "with an ephemeral key generated for the run. It is not a learned pack and "
    "was never published."
)
EXTERNAL_STATEMENT = (
    "Supplied from outside this test through L9_LSP_WITNESS_PACK_*; trusted "
    "only through the one supplied public key. This record identifies the pack "
    "by id, version and digests; it does not establish how the pack was built."
)

# The corrected counterpart of KNOWN_BAD (tests/runtime/
# test_publish_over_jsonrpc.py): the same function with the bare ``except:``
# narrowed to one specific exception.
KNOWN_CORRECTED = (
    "def f():\n    try:\n        g()\n    except ValueError:\n        pass\n"
)

INCOMPLETE_CODE = "l9.analysis.incomplete"


class WitnessConfigurationError(ValueError):
    """The witness was pointed at a pack it cannot honestly run against."""


@dataclass(frozen=True)
class ExternalRequest:
    manifest: Path
    archive: Path
    public_key: str
    origin: str | None


@dataclass(frozen=True)
class WitnessPack:
    source: str
    manifest: Path
    archive: Path
    public_key: str
    pack_id: str
    pack_version: str
    canonical_rule_id: str
    candidate_id: str
    provider_rule_id: str
    rule_kind: str
    declared_origin: str | None = None


def external_request(environ: Mapping[str, str]) -> ExternalRequest | None:
    """The external pack the environment names, or None for the self-built one.

    All-or-none: a partial setting raises instead of silently running the
    self-built pack under a name that suggests otherwise.
    """
    values = {name: environ.get(name, "").strip() for name in REQUIRED_TOGETHER}
    present = [name for name, value in values.items() if value]
    origin = environ.get(ENV_ORIGIN, "").strip() or None
    if not present:
        if origin is not None:
            raise WitnessConfigurationError(
                f"{ENV_ORIGIN} is set but no external pack is: it labels an "
                f"external pack and needs {', '.join(REQUIRED_TOGETHER)}"
            )
        return None
    missing = [name for name in REQUIRED_TOGETHER if name not in present]
    if missing:
        raise WitnessConfigurationError(
            "external witness pack is all-or-none: "
            f"{', '.join(present)} set but {', '.join(missing)} not set"
        )
    return ExternalRequest(
        manifest=Path(values[ENV_MANIFEST]),
        archive=Path(values[ENV_ARCHIVE]),
        public_key=values[ENV_PUBLIC_KEY],
        origin=origin,
    )


def _member(archive: Path, name: str) -> dict[str, Any]:
    with tarfile.open(archive, mode="r:gz") as handle:
        try:
            extracted = handle.extractfile(name)
        except KeyError:
            extracted = None
        if extracted is None:
            raise WitnessConfigurationError(f"{archive.name} has no member {name}")
        document: dict[str, Any] = json.loads(extracted.read())
    return document


def _rule(archive: Path, canonical_rule_id: str) -> tuple[dict[str, Any], str]:
    """The pack's row for the rule under witness and its provider rule id."""
    rules = _member(archive, "defense-pack.json").get("rules", [])
    for row in rules:
        if row.get("canonical_rule_id") == canonical_rule_id:
            reference = _member(archive, row["source_path"])
            return row, str(reference["provider_rule_id"])
    carried = sorted(str(row.get("canonical_rule_id")) for row in rules)
    raise WitnessConfigurationError(
        f"the pack does not carry {canonical_rule_id}, the rule under witness; "
        f"it carries {carried}"
    )


def load_external_pack(request: ExternalRequest, canonical_rule_id: str) -> WitnessPack:
    for label, path in (("manifest", request.manifest), ("archive", request.archive)):
        if not path.is_file():
            raise WitnessConfigurationError(
                f"external pack {label} does not exist: {path}"
            )
    try:
        public_key_id(request.public_key)
    except Exception as error:
        raise WitnessConfigurationError(
            f"{ENV_PUBLIC_KEY} is not a base64 Ed25519 public key: {error}"
        ) from error
    manifest = json.loads(request.manifest.read_text(encoding="utf-8"))
    if manifest.get("public_key") != request.public_key:
        raise WitnessConfigurationError(
            "the manifest was not signed by the supplied public key: only "
            f"{ENV_PUBLIC_KEY} is trusted"
        )
    row, provider_rule_id = _rule(request.archive, canonical_rule_id)
    return WitnessPack(
        source=EXTERNAL,
        manifest=request.manifest,
        archive=request.archive,
        public_key=request.public_key,
        pack_id=str(manifest["pack_id"]),
        pack_version=str(manifest["pack_version"]),
        canonical_rule_id=canonical_rule_id,
        candidate_id=str(row["candidate_id"]),
        provider_rule_id=provider_rule_id,
        rule_kind=str(row["kind"]),
        declared_origin=request.origin,
    )


def self_built_pack(
    *,
    manifest: Path,
    archive: Path,
    public_key: str,
    pack_id: str,
    pack_version: str,
    canonical_rule_id: str,
    candidate_id: str,
    provider_rule_id: str,
) -> WitnessPack:
    return WitnessPack(
        source=SELF_BUILT,
        manifest=manifest,
        archive=archive,
        public_key=public_key,
        pack_id=pack_id,
        pack_version=pack_version,
        canonical_rule_id=canonical_rule_id,
        candidate_id=candidate_id,
        provider_rule_id=provider_rule_id,
        rule_kind="semgrep_reference",
    )


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def pack_record(pack: WitnessPack) -> dict[str, Any]:
    """The record's ``pack`` section: source first, then identity and digests."""
    record: dict[str, Any] = {
        "source": pack.source,
        "source_statement": (
            SELF_BUILT_STATEMENT if pack.source == SELF_BUILT else EXTERNAL_STATEMENT
        ),
        "pack_id": pack.pack_id,
        "pack_version": pack.pack_version,
        "manifest_sha256": _sha256(pack.manifest),
        "archive_sha256": _sha256(pack.archive),
        "signer_key_id": public_key_id(pack.public_key),
        "rule": {
            "kind": pack.rule_kind,
            "canonical_rule_id": pack.canonical_rule_id,
            "candidate_id": pack.candidate_id,
            "provider_rule_id": pack.provider_rule_id,
        },
        "signed": "Ed25519, admitted by a trust registry holding that key alone",
    }
    if pack.source == EXTERNAL:
        record["declared_origin"] = pack.declared_origin
        record["declared_origin_verified"] = False
    return record


def case_outcome(
    diagnostics: list[dict[str, Any]], *, canonical_rule_id: str, pack_id: str
) -> dict[str, Any]:
    """What one editor session showed for the rule under witness."""
    findings = [item for item in diagnostics if item.get("code") == canonical_rule_id]
    attributed = [
        item for item in findings if item.get("data", {}).get("rule_pack_id") == pack_id
    ]
    codes = sorted({str(item.get("code")) for item in diagnostics})
    incomplete = [
        str(item.get("message", ""))
        for item in diagnostics
        if item.get("code") == INCOMPLETE_CODE
    ]
    return {
        "rule_diagnostic": bool(findings),
        "attributed_to_pack": bool(attributed),
        "rule_pack_ids": sorted(
            {str(item.get("data", {}).get("rule_pack_id")) for item in findings}
        ),
        "analysis_complete": INCOMPLETE_CODE not in codes,
        "incomplete_messages": incomplete,
        "codes": codes,
    }


def pack_effect(cases: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """What the pack changed, read off the four paired cases.

    ``detection``: the rule's diagnostic appears with the pack and not without
    it. ``attribution_only``: it appears either way and the pack changes only
    whose finding it is. The witness reports which; it does not assume one.
    """
    on_bad = cases["pack_on_bad"]
    off_bad = cases["pack_off_bad"]
    if not on_bad["rule_diagnostic"]:
        effect = "none"
    elif off_bad["rule_diagnostic"]:
        effect = "attribution_only"
    else:
        effect = "detection"
    return {
        "effect": effect,
        "rule_diagnostic_requires_pack": effect == "detection",
        "corrected_source_has_no_rule_diagnostic": not (
            cases["pack_on_corrected"]["rule_diagnostic"]
            or cases["pack_off_corrected"]["rule_diagnostic"]
        ),
    }
