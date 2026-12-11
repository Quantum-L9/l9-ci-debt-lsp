"""The SDK -> consumer -> LSP severity projection, and the table that publishes it.

``docs/inputs-v0.1.md`` once declared this mapping unresolved and "to be
published by the SDK's projection layer", while ``sdk_projection.SEVERITY_MAP``
already mapped every SDK severity locally (the LSP owns the projection because
it owns the target contract, SDK ADR 0026 decision 6). These tests pin the
mapping directly — no test imported ``project_severity`` before — and hold the
published table in the doc to the code, so the two cannot drift apart again.
"""

from __future__ import annotations

import json
import re
from enum import StrEnum
from pathlib import Path

import pytest

from l9_debt_lsp.analysis.sdk_projection import SEVERITY_MAP, project_severity
from l9_debt_lsp.diagnostics.severity import diagnostic_severity

ROOT = Path(__file__).resolve().parents[2]
CONSUMER_SCHEMA = ROOT / "schemas" / "lsp" / "sdk-finding-consumer.schema.json"
INPUTS_DOC = ROOT / "docs" / "inputs-v0.1.md"

# l9_ci.contracts.Severity, most to least severe (l9-ci-sdk
# l9_ci/contracts/evidence.py). Spelled out so the test runs where the SDK is
# not installed (Python 3.11).
SDK_SEVERITIES = ("critical", "high", "medium", "low", "informational")

EXPECTED = {
    "critical": ("critical", 1),
    "high": ("error", 1),
    "medium": ("warning", 2),
    "low": ("information", 3),
    "informational": ("info", 3),
    "unknown": ("unknown", 2),
}


class _Severity(StrEnum):
    """Stand-in for ``l9_ci.contracts.Severity``: a StrEnum member is read by value."""

    HIGH = "high"


def _consumer_severities() -> set[str]:
    schema = json.loads(CONSUMER_SCHEMA.read_text(encoding="utf-8"))
    return set(schema["properties"]["severity"]["enum"])


def test_mapping_covers_exactly_the_sdk_vocabulary() -> None:
    assert set(SEVERITY_MAP) == {*SDK_SEVERITIES, "unknown"}


@pytest.mark.parametrize("sdk", sorted(EXPECTED))
def test_each_sdk_severity_projects_as_published(sdk: str) -> None:
    consumer, lsp = EXPECTED[sdk]
    assert project_severity(sdk) == consumer
    assert project_severity(sdk.upper()) == consumer
    assert diagnostic_severity(project_severity(sdk)) == lsp


def test_every_projected_severity_is_valid_for_the_consumer_contract() -> None:
    allowed = _consumer_severities()
    assert {project_severity(s) for s in SEVERITY_MAP} <= allowed


def test_enum_members_are_read_by_value() -> None:
    assert project_severity(_Severity.HIGH) == "error"


@pytest.mark.parametrize("value", ["", "severe", "ERROR", "warning", None, 3])
def test_values_outside_the_sdk_vocabulary_project_to_unknown(value: object) -> None:
    assert project_severity(value) == "unknown"


def test_projection_never_inverts_sdk_rank() -> None:
    ranks = [diagnostic_severity(project_severity(s)) for s in SDK_SEVERITIES]
    assert ranks == sorted(ranks)


def _published_table() -> dict[str, tuple[str, int]]:
    text = INPUTS_DOC.read_text(encoding="utf-8")
    row = re.compile(r"^\|\s*`([a-z]+)`\s*\|\s*`([a-z]+)`\s*\|\s*(\d)\b", re.MULTILINE)
    return {sdk: (consumer, int(lsp)) for sdk, consumer, lsp in row.findall(text)}


def test_inputs_doc_publishes_the_mapping_the_code_applies() -> None:
    published = _published_table()
    assert published == {
        sdk: (project_severity(sdk), diagnostic_severity(project_severity(sdk)))
        for sdk in SEVERITY_MAP
    }
