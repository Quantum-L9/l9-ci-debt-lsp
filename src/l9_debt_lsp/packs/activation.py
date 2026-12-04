from __future__ import annotations

from pathlib import Path
from typing import Any

from l9_debt_lsp import __version__
from l9_debt_lsp.contracts.errors import SchemaValidationError
from l9_debt_lsp.contracts.schema import SchemaValidator
from l9_debt_lsp.telemetry.errors import TelemetryError
from l9_debt_lsp.telemetry.paths import TelemetryPaths
from l9_debt_lsp.telemetry.policy import TelemetryPolicyStore
from l9_debt_lsp.telemetry.service import TelemetryService

from .errors import ActivationError, RollbackError
from .hashing import namespaced_hash
from .jsonio import (
    append_canonical_jsonl,
    load_json,
    write_canonical_json,
)
from .models import ActivationPointer, InstalledPack
from .paths import StatePaths
from .retirement import RetirementRegistry
from .store import PackStore
from .time import format_utc, utc_now

TELEMETRY_CLIENT_NAME = "l9-ci-debt-lsp"
# Consent values under which attributed events may be spooled: an individual
# opt-in, or an organization policy that requires telemetry. Every other value
# (not_granted, not_required, organization_disabled) spools nothing.
GRANTED_CONSENT = frozenset({"granted", "organization_required"})
# Failures that must never turn a successful pack transition or diagnostic
# publication into an error: telemetry fails closed (ADR-LSP-021..023).
TELEMETRY_FAILURES = (TelemetryError, SchemaValidationError, OSError, ValueError)


def telemetry_consent_granted(*, paths: StatePaths, schema_root: Path) -> bool:
    """Return whether the stored telemetry policy grants consent.

    A missing policy is the default (consent ``not_granted``). It is read, never
    created, so a server or CLI run under the default leaves no telemetry
    footprint on disk.
    """
    policy_path = TelemetryPaths(paths).policy
    if not policy_path.is_file():
        return False
    policy = TelemetryPolicyStore(
        path=policy_path,
        schema_path=schema_root / "telemetry-policy.schema.json",
    ).load()
    return policy.consent in GRANTED_CONSENT


class ActivationManager:
    def __init__(
        self,
        *,
        paths: StatePaths,
        schema_root: Path,
    ) -> None:
        self.paths = paths
        self.schema_root = schema_root
        self.store = PackStore(
            packs_root=paths.packs,
            staging_root=paths.staging,
        )
        self.retirement = RetirementRegistry(
            paths.retired_packs,
            schema_root / "retired-pack-registry.schema.json",
        )
        self.pointer_validator = SchemaValidator(
            schema_root / "activation-pointer.schema.json"
        )

    def load_active(self) -> ActivationPointer | None:
        return self._load_pointer(self.paths.active)

    def load_previous(self) -> ActivationPointer | None:
        return self._load_pointer(self.paths.previous)

    def activate(
        self,
        pack_id: str,
        *,
        operation: str = "activate",
    ) -> ActivationPointer:
        self.paths.initialize()
        target = self.store.verify_integrity(pack_id)
        self.retirement.require_not_retired(
            pack_id=target.pack_id,
            pack_version=target.pack_version,
        )
        current = self.load_active()
        occurred_at = format_utc(utc_now())
        activation_id = namespaced_hash(
            "activation_",
            {
                "operation": operation,
                "target_pack_id": target.pack_id,
                "previous_pack_id": (current.pack_id if current is not None else None),
                "target_archive_sha256": (target.archive_sha256),
                "occurred_at": occurred_at,
            },
        )
        pointer = self._pointer_from_pack(
            target,
            activated_at=occurred_at,
            activation_id=activation_id,
        )
        try:
            if current is not None and current.pack_id != target.pack_id:
                write_canonical_json(
                    self.paths.previous,
                    current.as_dict(),
                )
            write_canonical_json(
                self.paths.active,
                pointer.as_dict(),
            )
            self._append_history(
                operation=operation,
                activation_id=activation_id,
                target_pack_id=target.pack_id,
                previous_pack_id=(current.pack_id if current is not None else None),
                occurred_at=occurred_at,
                status="succeeded",
                limitations=[],
            )
        except Exception as error:
            self._append_history(
                operation=operation,
                activation_id=activation_id,
                target_pack_id=target.pack_id,
                previous_pack_id=(current.pack_id if current is not None else None),
                occurred_at=occurred_at,
                status="failed",
                limitations=[str(error)],
            )
            raise ActivationError(f"atomic pack activation failed: {error}") from error
        # Emitted only after the transition is durable, and outside the block
        # above, so a telemetry fault can never be recorded as a failed
        # activation.
        self._emit_transition(operation=operation, pointer=pointer)
        return pointer

    def _emit_transition(
        self,
        *,
        operation: str,
        pointer: ActivationPointer,
    ) -> None:
        """Spool ``pack_activated`` / ``pack_rollback`` under granted consent.

        A pack transition is not a single rule, so ``canonical_rule_id`` stays
        null rather than being invented; the pack id, version and corpus
        snapshot carry the attribution.
        """
        event_type = "pack_rollback" if operation == "rollback" else "pack_activated"
        try:
            if not telemetry_consent_granted(
                paths=self.paths,
                schema_root=self.schema_root,
            ):
                return
            TelemetryService(
                paths=TelemetryPaths(self.paths),
                schema_root=self.schema_root,
                client_name=TELEMETRY_CLIENT_NAME,
                client_version=__version__,
                lsp_version=__version__,
            ).emit(
                event_type=event_type,
                rule_pack_id=pointer.pack_id,
                rule_pack_version=pointer.pack_version,
                corpus_snapshot=pointer.corpus_snapshot,
            )
        except TELEMETRY_FAILURES:
            return

    def rollback(self) -> ActivationPointer:
        previous = self.load_previous()
        if previous is None:
            raise RollbackError("no previous-known-good pack is available")
        try:
            return self.activate(
                previous.pack_id,
                operation="rollback",
            )
        except Exception as error:
            raise RollbackError(f"rollback failed: {error}") from error

    def recover(self) -> dict[str, Any]:
        self.paths.initialize()
        active = self.load_active()
        previous = self.load_previous()
        result: dict[str, Any] = {
            "schema_version": "l9.activation-recovery/v1",
            "status": "valid",
            "active_pack_id": None,
            "previous_pack_id": None,
            "limitations": [],
        }
        if active is not None:
            try:
                installed = self.store.verify_integrity(active.pack_id)
                self.retirement.require_not_retired(
                    pack_id=installed.pack_id,
                    pack_version=installed.pack_version,
                )
                result["active_pack_id"] = active.pack_id
            except Exception as error:
                result["status"] = "degraded"
                result["limitations"].append(f"active pack invalid: {error}")
        if previous is not None:
            try:
                installed = self.store.verify_integrity(previous.pack_id)
                self.retirement.require_not_retired(
                    pack_id=installed.pack_id,
                    pack_version=installed.pack_version,
                )
                result["previous_pack_id"] = previous.pack_id
            except Exception as error:
                result["status"] = "degraded"
                result["limitations"].append(f"previous-known-good invalid: {error}")
        return result

    def _load_pointer(
        self,
        path: Path,
    ) -> ActivationPointer | None:
        if not path.is_file():
            return None
        document = load_json(path)
        self.pointer_validator.validate(document)
        return ActivationPointer(
            pack_id=document["pack_id"],
            pack_version=document["pack_version"],
            archive_sha256=document["archive_sha256"],
            corpus_snapshot=document["corpus_snapshot"],
            compiler_version=document["compiler_version"],
            taxonomy_version=document["taxonomy_version"],
            sdk_contract_version=document["sdk_contract_version"],
            activated_at=document["activated_at"],
            activation_id=document["activation_id"],
        )

    @staticmethod
    def _pointer_from_pack(
        pack: InstalledPack,
        *,
        activated_at: str,
        activation_id: str,
    ) -> ActivationPointer:
        return ActivationPointer(
            pack_id=pack.pack_id,
            pack_version=pack.pack_version,
            archive_sha256=pack.archive_sha256,
            corpus_snapshot=pack.corpus_snapshot,
            compiler_version=pack.compiler_version,
            taxonomy_version=pack.taxonomy_version,
            sdk_contract_version=pack.sdk_contract_version,
            activated_at=activated_at,
            activation_id=activation_id,
        )

    def _append_history(
        self,
        *,
        operation: str,
        activation_id: str,
        target_pack_id: str,
        previous_pack_id: str | None,
        occurred_at: str,
        status: str,
        limitations: list[str],
    ) -> None:
        sequence = 1
        if self.paths.activation_history.is_file():
            with self.paths.activation_history.open(
                "r",
                encoding="utf-8",
            ) as stream:
                sequence += sum(1 for line in stream if line.strip())
        append_canonical_jsonl(
            self.paths.activation_history,
            {
                "schema_version": ("l9.pack-activation-history-entry/v1"),
                "sequence": sequence,
                "operation": operation,
                "activation_id": activation_id,
                "target_pack_id": target_pack_id,
                "previous_pack_id": previous_pack_id,
                "occurred_at": occurred_at,
                "status": status,
                "limitations": sorted(set(limitations)),
            },
        )
