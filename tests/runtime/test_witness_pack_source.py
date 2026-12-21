"""The editor prevention witness's pack-source handling, without Semgrep.

``tests/witness/test_editor_prevention_witness.py`` needs the real SDK host and
is skipped in the phase workflows. Its parameter handling and its record's
honesty about the pack source are plain functions
(``tests/witness/pack_source.py``) and are checked here, where every workflow
runs them.
"""

from __future__ import annotations

import hashlib
import itertools
import json
from pathlib import Path
from typing import Any

import pytest

from l9_debt_lsp.packs.trust import public_key_id
from tests.analysis.test_semgrep_reference import (
    CANDIDATE_ID,
    CANONICAL_RULE_ID,
    PROVIDER_RULE_ID,
    VERSION,
    build_signed_pack,
)
from tests.runtime.test_publish_over_jsonrpc import KNOWN_BAD
from tests.witness.pack_source import (
    ENV_ARCHIVE,
    ENV_MANIFEST,
    ENV_ORIGIN,
    ENV_PUBLIC_KEY,
    EXTERNAL,
    KNOWN_CORRECTED,
    REQUIRED_TOGETHER,
    SELF_BUILT,
    ExternalRequest,
    WitnessConfigurationError,
    case_outcome,
    external_request,
    load_external_pack,
    pack_effect,
    pack_record,
    self_built_pack,
)

FROZEN = Path(__file__).resolve().parents[1] / "fixtures" / "packs" / "test-only-frozen"


def _environment(tmp_path: Path) -> dict[str, str]:
    manifest, archive, _, public_key = build_signed_pack(tmp_path)
    return {
        ENV_MANIFEST: str(manifest),
        ENV_ARCHIVE: str(archive),
        ENV_PUBLIC_KEY: public_key,
    }


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# -- All-or-none ---------------------------------------------------------------


def test_no_variable_set_means_the_self_built_pack() -> None:
    assert external_request({}) is None
    # Empty is unset, so a workflow may pass the variables unconditionally.
    assert external_request(dict.fromkeys(REQUIRED_TOGETHER, "")) is None
    assert (
        external_request({**dict.fromkeys(REQUIRED_TOGETHER, " "), ENV_ORIGIN: ""})
        is None
    )


@pytest.mark.parametrize(
    "present",
    [
        subset
        for size in (1, 2)
        for subset in itertools.combinations(REQUIRED_TOGETHER, size)
    ],
)
def test_a_partial_setting_is_refused_and_names_what_is_missing(
    tmp_path: Path, present: tuple[str, ...]
) -> None:
    full = _environment(tmp_path)
    partial = {name: full[name] for name in present}
    with pytest.raises(WitnessConfigurationError, match="all-or-none") as raised:
        external_request(partial)
    for name in REQUIRED_TOGETHER:
        assert name in str(raised.value)
    missing = str(raised.value).split(" set but ")[1]
    assert sorted(name for name in REQUIRED_TOGETHER if name in missing) == sorted(
        set(REQUIRED_TOGETHER) - set(present)
    )


def test_an_origin_label_without_an_external_pack_is_refused() -> None:
    with pytest.raises(WitnessConfigurationError, match=ENV_ORIGIN):
        external_request({ENV_ORIGIN: "defense-v1.0.0"})


def test_all_three_select_the_external_pack(tmp_path: Path) -> None:
    environment = _environment(tmp_path)
    request = external_request({**environment, ENV_ORIGIN: "defense-v9.9.9"})
    assert request == ExternalRequest(
        manifest=Path(environment[ENV_MANIFEST]),
        archive=Path(environment[ENV_ARCHIVE]),
        public_key=environment[ENV_PUBLIC_KEY],
        origin="defense-v9.9.9",
    )


# -- The external pack must be the one named, and carry the rule ---------------


def test_an_external_pack_is_identified_from_its_own_manifest(tmp_path: Path) -> None:
    environment = _environment(tmp_path)
    request = external_request(environment)
    assert request is not None
    pack = load_external_pack(request, CANONICAL_RULE_ID)
    manifest = json.loads(Path(environment[ENV_MANIFEST]).read_text(encoding="utf-8"))
    assert pack.source == EXTERNAL
    assert (pack.pack_id, pack.pack_version) == (
        manifest["pack_id"],
        manifest["pack_version"],
    )
    assert (pack.candidate_id, pack.provider_rule_id, pack.rule_kind) == (
        CANDIDATE_ID,
        PROVIDER_RULE_ID,
        "semgrep_reference",
    )


def test_an_external_pack_without_the_rule_under_witness_is_refused(
    tmp_path: Path,
) -> None:
    request = external_request(_environment(tmp_path))
    assert request is not None
    with pytest.raises(WitnessConfigurationError, match="does not carry") as raised:
        load_external_pack(request, "L9-PYTHON-SOME-OTHER-RULE")
    assert CANONICAL_RULE_ID in str(raised.value)


def test_only_the_supplied_key_is_trusted(tmp_path: Path) -> None:
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()
    environment = _environment(first)
    other_key = _environment(second)[ENV_PUBLIC_KEY]
    assert other_key != environment[ENV_PUBLIC_KEY]
    request = external_request({**environment, ENV_PUBLIC_KEY: other_key})
    assert request is not None
    with pytest.raises(WitnessConfigurationError, match="not signed by the supplied"):
        load_external_pack(request, CANONICAL_RULE_ID)


def test_a_malformed_key_or_a_missing_file_is_refused(tmp_path: Path) -> None:
    environment = _environment(tmp_path)
    bad_key = external_request({**environment, ENV_PUBLIC_KEY: "not-a-key"})
    assert bad_key is not None
    with pytest.raises(WitnessConfigurationError, match="Ed25519 public key"):
        load_external_pack(bad_key, CANONICAL_RULE_ID)
    absent = external_request({**environment, ENV_ARCHIVE: str(tmp_path / "absent")})
    assert absent is not None
    with pytest.raises(WitnessConfigurationError, match="archive does not exist"):
        load_external_pack(absent, CANONICAL_RULE_ID)


def test_the_frozen_intelligence_built_pack_carries_the_rule_under_witness() -> None:
    provenance = json.loads((FROZEN / "PROVENANCE.json").read_text(encoding="utf-8"))
    pack = load_external_pack(
        ExternalRequest(
            manifest=FROZEN / "publication-manifest.json",
            archive=FROZEN / provenance["pack"]["archive"],
            public_key=provenance["pack"]["public_key"],
            origin=None,
        ),
        CANONICAL_RULE_ID,
    )
    assert (pack.pack_id, pack.pack_version) == (
        provenance["pack"]["pack_id"],
        provenance["pack"]["pack_version"],
    )
    assert pack.candidate_id == provenance["lineage"]["candidate_id"]


# -- The record says which pack ran ---------------------------------------------


def test_the_record_names_an_external_pack_as_external(tmp_path: Path) -> None:
    environment = _environment(tmp_path)
    request = external_request({**environment, ENV_ORIGIN: "defense-v9.9.9"})
    assert request is not None
    record = pack_record(load_external_pack(request, CANONICAL_RULE_ID))
    assert record["source"] == EXTERNAL
    assert record["pack_id"].startswith("pack_")
    assert record["pack_version"] == VERSION
    assert record["manifest_sha256"] == _sha256(Path(environment[ENV_MANIFEST]))
    assert record["archive_sha256"] == _sha256(Path(environment[ENV_ARCHIVE]))
    assert record["signer_key_id"] == public_key_id(environment[ENV_PUBLIC_KEY])
    assert record["declared_origin"] == "defense-v9.9.9"
    # A label is what the caller said, never something the witness checked.
    assert record["declared_origin_verified"] is False
    assert "does not establish how the pack was built" in record["source_statement"]


def test_the_record_never_presents_the_self_built_pack_as_learned(
    tmp_path: Path,
) -> None:
    manifest, archive, pack_id, public_key = build_signed_pack(tmp_path)
    record = pack_record(
        self_built_pack(
            manifest=manifest,
            archive=archive,
            public_key=public_key,
            pack_id=pack_id,
            pack_version=VERSION,
            canonical_rule_id=CANONICAL_RULE_ID,
            candidate_id=CANDIDATE_ID,
            provider_rule_id=PROVIDER_RULE_ID,
        )
    )
    assert record["source"] == SELF_BUILT
    assert "not a learned pack" in record["source_statement"]
    assert (record["pack_id"], record["pack_version"]) == (pack_id, VERSION)
    assert record["manifest_sha256"] == _sha256(manifest)
    assert "declared_origin" not in record
    assert record["rule"]["canonical_rule_id"] == CANONICAL_RULE_ID


# -- The paired cases ------------------------------------------------------------

PACK_ID = "pack_" + "a" * 64
BOOTSTRAP_ID = "pack_" + "0" * 64


def _diagnostic(code: str, pack_id: str) -> dict[str, Any]:
    return {"code": code, "data": {"rule_pack_id": pack_id}}


def _outcome(diagnostics: list[dict[str, Any]]) -> dict[str, Any]:
    return case_outcome(
        diagnostics, canonical_rule_id=CANONICAL_RULE_ID, pack_id=PACK_ID
    )


def test_the_corrected_source_differs_only_in_the_handler() -> None:
    assert KNOWN_CORRECTED == KNOWN_BAD.replace("except:", "except ValueError:")
    assert KNOWN_CORRECTED != KNOWN_BAD
    compile(KNOWN_CORRECTED, "corrected.py", "exec")


def test_a_case_outcome_separates_detection_from_attribution() -> None:
    attributed = _outcome([_diagnostic(CANONICAL_RULE_ID, PACK_ID)])
    assert (attributed["rule_diagnostic"], attributed["attributed_to_pack"]) == (
        True,
        True,
    )
    placeholder = _outcome([_diagnostic(CANONICAL_RULE_ID, BOOTSTRAP_ID)])
    assert (placeholder["rule_diagnostic"], placeholder["attributed_to_pack"]) == (
        True,
        False,
    )
    assert placeholder["rule_pack_ids"] == [BOOTSTRAP_ID]
    incomplete = _outcome([_diagnostic("l9.analysis.incomplete", BOOTSTRAP_ID)])
    assert (incomplete["rule_diagnostic"], incomplete["analysis_complete"]) == (
        False,
        False,
    )
    clean = _outcome([])
    assert (clean["rule_diagnostic"], clean["analysis_complete"]) == (False, True)


def test_the_pack_effect_is_read_from_the_cases_not_assumed() -> None:
    flagged_by_pack = _outcome([_diagnostic(CANONICAL_RULE_ID, PACK_ID)])
    flagged_by_placeholder = _outcome([_diagnostic(CANONICAL_RULE_ID, BOOTSTRAP_ID)])
    clean = _outcome([])
    detection = pack_effect(
        {
            "pack_on_bad": flagged_by_pack,
            "pack_on_corrected": clean,
            "pack_off_bad": clean,
            "pack_off_corrected": clean,
        }
    )
    assert detection == {
        "effect": "detection",
        "rule_diagnostic_requires_pack": True,
        "corrected_source_has_no_rule_diagnostic": True,
    }
    attribution = pack_effect(
        {
            "pack_on_bad": flagged_by_pack,
            "pack_on_corrected": clean,
            "pack_off_bad": flagged_by_placeholder,
            "pack_off_corrected": clean,
        }
    )
    assert attribution["effect"] == "attribution_only"
    assert attribution["rule_diagnostic_requires_pack"] is False
    nothing = pack_effect(
        {
            "pack_on_bad": clean,
            "pack_on_corrected": flagged_by_pack,
            "pack_off_bad": clean,
            "pack_off_corrected": clean,
        }
    )
    assert nothing["effect"] == "none"
    assert nothing["corrected_source_has_no_rule_diagnostic"] is False
