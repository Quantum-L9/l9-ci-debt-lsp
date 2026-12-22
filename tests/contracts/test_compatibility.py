from __future__ import annotations

import json
from pathlib import Path

import pytest

from l9_debt_lsp.contracts import compatibility as compatibility_module
from l9_debt_lsp.contracts.compatibility import (
    evaluate_compatibility,
)
from l9_debt_lsp.contracts.descriptor import (
    descriptor_from_defense_pack,
)

ROOT = Path(__file__).resolve().parents[2]


def load_pack() -> dict[str, object]:
    return json.loads(
        (ROOT / "tests/fixtures/packs/compatible-defense-pack.json").read_text(
            encoding="utf-8"
        )
    )


def test_compatible_pack_is_accepted() -> None:
    pack = load_pack()
    descriptor = descriptor_from_defense_pack(pack)
    result = evaluate_compatibility(
        descriptor=descriptor,
        compatibility=pack["compatibility"],
        platform_identity="linux-x86_64",
    )
    assert result.status == "compatible"
    assert all(result.checks.values())
    assert result.limitations == ()


def test_unsupported_platform_is_incompatible() -> None:
    pack = load_pack()
    descriptor = descriptor_from_defense_pack(pack)
    result = evaluate_compatibility(
        descriptor=descriptor,
        compatibility=pack["compatibility"],
        platform_identity="unsupported-platform",
    )
    assert result.status == "incompatible"
    assert result.checks["platform_supported"] is False


def test_incompatible_sdk_contract_is_rejected() -> None:
    pack = load_pack()
    pack["SDK_contract_version"] = "l9.integration-contract/v999"
    descriptor = descriptor_from_defense_pack(pack)
    result = evaluate_compatibility(
        descriptor=descriptor,
        compatibility=pack["compatibility"],
        platform_identity="linux-x86_64",
    )
    assert result.status == "incompatible"
    assert result.checks["sdk_contract_supported"] is False
    assert result.checks["sdk_matrix_contract_matches"] is False


# --- The pack's declared SDK range is enforced against the installed SDK.
# The fixture declares [2.1.0, 3.0.0).


def _evaluate(sdk_version: str | None, **sdk_overrides: object):
    pack = load_pack()
    matrix = pack["compatibility"]
    assert isinstance(matrix, dict)
    for key, value in sdk_overrides.items():
        if value is None:
            matrix["sdk"].pop(key)
        else:
            matrix["sdk"][key] = value
    return evaluate_compatibility(
        descriptor=descriptor_from_defense_pack(pack),
        compatibility=matrix,
        platform_identity="linux-x86_64",
        sdk_version=sdk_version,
    )


@pytest.mark.parametrize("version", ["2.1.0", "2.4.0", "2.99.7", "2.5.0rc1"])
def test_an_sdk_inside_the_declared_range_is_compatible(version: str) -> None:
    result = _evaluate(version)

    assert result.checks["sdk_version_supported"] is True
    assert result.status == "compatible"


@pytest.mark.parametrize(
    "version", ["2.0.9", "1.9.0", "3.0.0", "3.1.0", "not-a-version"]
)
def test_an_sdk_outside_the_declared_range_is_incompatible(version: str) -> None:
    result = _evaluate(version)

    assert result.checks["sdk_version_supported"] is False
    assert result.status == "incompatible"
    assert "compatibility check failed: sdk_version_supported" in result.limitations


@pytest.mark.parametrize("bound", ["minimum_version", "maximum_version_exclusive"])
def test_a_pack_without_a_declared_bound_is_incompatible(bound: str) -> None:
    result = _evaluate("2.4.0", **{bound: None})

    assert result.checks["sdk_version_supported"] is False
    assert result.status == "incompatible"


def test_an_absent_sdk_is_not_in_any_range(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(compatibility_module, "installed_sdk_version", lambda: None)

    result = _evaluate(None)

    assert result.checks["sdk_version_supported"] is False
    assert result.status == "incompatible"


def test_the_installed_sdk_version_is_the_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(compatibility_module, "installed_sdk_version", lambda: "9.0.0")
    assert _evaluate(None).checks["sdk_version_supported"] is False

    monkeypatch.setattr(compatibility_module, "installed_sdk_version", lambda: "2.4.0")
    assert _evaluate(None).checks["sdk_version_supported"] is True
