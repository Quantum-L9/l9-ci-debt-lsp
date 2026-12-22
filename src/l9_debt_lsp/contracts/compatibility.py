from __future__ import annotations

import importlib.metadata
import platform
import re
from typing import Any

from .descriptor import SUPPORTED_RULE_KINDS
from .models import CompatibilityResult, PackDescriptor

ACCEPTED_PROTOCOLS = frozenset({"l9.debt-defense/v1"})
ACCEPTED_SDK_CONTRACTS = frozenset({"l9.integration-contract/v1"})
# One owner for the consumer's rule kinds: the descriptor's set, which the
# rule-kind enums of the LSP schemas must equal (tests/contracts).
ACCEPTED_RULE_KINDS = SUPPORTED_RULE_KINDS


SDK_DISTRIBUTION = "l9-ci"
_VERSION = re.compile(r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")


def installed_sdk_version() -> str | None:
    """The version of the installed SDK distribution, or None when absent."""
    try:
        return importlib.metadata.version(SDK_DISTRIBUTION)
    except importlib.metadata.PackageNotFoundError:
        return None


def _version_tuple(value: Any) -> tuple[int, int, int] | None:
    match = _VERSION.match(value) if isinstance(value, str) else None
    if match is None:
        return None
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


def _sdk_version_supported(sdk: Any, installed: str | None) -> bool:
    """True only when the installed SDK is inside the pack's declared range.

    An absent SDK, an absent bound or an unreadable version is not in range.
    """
    if not isinstance(sdk, dict):
        return False
    minimum = _version_tuple(sdk.get("minimum_version"))
    maximum = _version_tuple(sdk.get("maximum_version_exclusive"))
    current = _version_tuple(installed)
    if minimum is None or maximum is None or current is None:
        return False
    return minimum <= current < maximum


def current_platform() -> str:
    """Return the normalized platform identity used by defense packs."""
    system = platform.system().lower()
    machine = platform.machine().lower()
    system_names = {
        "linux": "linux",
        "darwin": "darwin",
        "windows": "windows",
    }
    machine_names = {
        "x86_64": "x86_64",
        "amd64": "x86_64",
        "aarch64": "arm64",
        "arm64": "arm64",
    }
    normalized_system = system_names.get(system, system)
    normalized_machine = machine_names.get(machine, machine)
    return f"{normalized_system}-{normalized_machine}"


def evaluate_compatibility(
    *,
    descriptor: PackDescriptor,
    compatibility: dict[str, Any],
    platform_identity: str | None = None,
    sdk_version: str | None = None,
) -> CompatibilityResult:
    """Evaluate a defense pack without modifying local installation state.

    ``sdk_version`` defaults to the installed SDK distribution's version.
    """
    platform_identity = platform_identity or current_platform()
    sdk_version = sdk_version or installed_sdk_version()
    sdk = compatibility.get("sdk")
    lsp = compatibility.get("lsp")
    platforms = compatibility.get("platforms")
    checks = {
        "protocol_supported": descriptor.protocol in ACCEPTED_PROTOCOLS,
        "sdk_contract_supported": (
            descriptor.sdk_contract_version in ACCEPTED_SDK_CONTRACTS
        ),
        "sdk_matrix_present": isinstance(sdk, dict),
        "sdk_version_supported": _sdk_version_supported(sdk, sdk_version),
        "lsp_matrix_present": isinstance(lsp, dict),
        "platform_matrix_present": isinstance(platforms, list),
        "platform_supported": (
            isinstance(platforms, list) and platform_identity in platforms
        ),
        "runtime_rule_kinds_supported": set(descriptor.runtime_rule_kinds).issubset(
            ACCEPTED_RULE_KINDS
        ),
    }
    if isinstance(sdk, dict):
        checks["sdk_matrix_contract_matches"] = (
            sdk.get("contract") == descriptor.sdk_contract_version
        )
    else:
        checks["sdk_matrix_contract_matches"] = False
    if isinstance(lsp, dict):
        checks["lsp_consumer_contract_supported"] = (
            lsp.get("minimum_contract") == "l9.lsp-defense-consumer/v1"
        )
    else:
        checks["lsp_consumer_contract_supported"] = False
    failed = sorted(name for name, passed in checks.items() if not passed)
    return CompatibilityResult(
        status="compatible" if not failed else "incompatible",
        pack_id=descriptor.pack_id,
        pack_version=descriptor.pack_version,
        checks=checks,
        limitations=tuple(f"compatibility check failed: {name}" for name in failed),
    )
