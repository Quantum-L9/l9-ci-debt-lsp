from __future__ import annotations

from typing import Any

from l9_debt_lsp.analysis.sdk_session import EvaluatorProbe, probe_source_evaluator
from l9_debt_lsp.runtime.scanner import Which, semgrep_missing_limitation

SDK_FINDING_INACTIVE = {
    "contract": "l9.sdk-finding/v1",
    "producer": None,
    "status": "planned",
    "note": (
        "Direct SDK finding consumption is inactive: the public SDK source "
        "evaluator (l9_ci.evaluation, l9.source-evaluation v1) is not installed "
        "or not compatible. The SDK's tokens are l9.finding-bundle/v1, "
        "l9.observation, l9.gate-result/v1 and l9.agent-review-projection/v1; "
        "the LSP projects l9.finding-bundle/v1 findings into l9.sdk-finding/v1 "
        "only through that evaluator."
    ),
}
SDK_FINDING_ACTIVE = {
    "contract": "l9.sdk-finding/v1",
    "producer": "Quantum-L9/l9-ci-sdk",
    "note": (
        "l9_ci.evaluation.evaluate_source (l9.source-evaluation v1) evaluates "
        "the exact document version; the LSP projects its l9.finding-bundle/v1 "
        "findings into l9.sdk-finding/v1."
    ),
}
SDK_INACTIVE_LIMITATIONS = (
    "A concrete public SDK AnalysisSession binding must be configured.",
    (
        "Direct SDK finding consumption (l9.sdk-finding/v1) is inactive: the "
        "public SDK source evaluator is not available. The active editor input "
        "is intelligence defense packs (l9.debt-defense/v1)."
    ),
)
SDK_ACTIVE_LIMITATIONS = (
    (
        "SDK source evaluation runs the packaged Semgrep profile only; defense "
        "pack rule kinds are not Semgrep rules and are not evaluated by the SDK."
    ),
    "One file is evaluated alone; cross-file dependencies are not analysed.",
)


def phase_capabilities(
    probe: EvaluatorProbe | None = None,
    *,
    which: Which | None = None,
) -> dict[str, Any]:
    probe = probe if probe is not None else probe_source_evaluator()
    sdk_active = probe.available
    semgrep_missing = semgrep_missing_limitation(which)
    return {
        "schema_version": "l9.lsp-server-capabilities/v1",
        "phase": "LSP-P5",
        "repository_status": "architecturally_complete",
        "capabilities": {
            "pack_descriptor_validation": True,
            "pack_compatibility_evaluation": True,
            "manifest_validation": True,
            "archive_checksum_verification": True,
            "signature_verification": True,
            "safe_archive_extraction": True,
            "pack_installation": True,
            "pack_activation": True,
            "previous_known_good": True,
            "rollback": True,
            "retirement_rejection": True,
            "startup_recovery": True,
            "analysis_session_protocol": True,
            "workspace_sessions": True,
            "document_overlays": True,
            "document_version_enforcement": True,
            "cancellation": True,
            "bounded_invalidation": True,
            "stale_result_suppression": True,
            "latency_measurement": True,
            "offline_normal_analysis": True,
            "sdk_finding_validation": True,
            "canonical_identity_preservation": True,
            "diagnostic_projection": True,
            "related_information": True,
            "evidence_links": True,
            "deterministic_ordering": True,
            "diagnostic_deduplication": True,
            "bounded_diagnostics": True,
            "incomplete_analysis_diagnostics": True,
            "stale_safe_publication": True,
            "remediation_template_validation": True,
            "bounded_code_actions": True,
            "single_document_workspace_edits": True,
            "document_version_binding": True,
            "edit_conflict_detection": True,
            "protected_path_enforcement": True,
            "code_action_preview": True,
            "remediation_provenance": True,
            "telemetry_policy": True,
            "telemetry_opt_in": True,
            "organization_controlled_telemetry": True,
            "local_only_telemetry": True,
            "privacy_validation": True,
            "durable_telemetry_spool": True,
            "bounded_telemetry_retention": True,
            "telemetry_batch_delivery": True,
            "telemetry_retry": True,
            "telemetry_dead_letter": True,
            "diagnostic_dispositions": True,
            # The server emits `rule_outcome` (`finding_resolved`) when a
            # finding it published is gone after a later edit
            # (runtime/rule_outcomes.py); a capability claims only what is
            # emitted.
            "rule_outcomes": True,
            "quick_fix_outcomes": True,
            "latency_bucket_events": True,
            "telemetry_health": True,
            "telemetry_data_deletion": True,
            "arbitrary_command_execution": False,
            "autonomous_multi_file_repair": False,
            "source_content_telemetry": False,
            "absolute_path_telemetry": False,
            "developer_identity_telemetry": False,
        },
        # Which upstream inputs are real, and which are architecture intent.
        # `sdk_finding_validation` above is genuine code -- the consumer schema
        # exists and is enforced -- but validating a contract is not the same as
        # receiving one, and the capability list alone cannot express that.
        "input_status": {
            "active": [
                {
                    "contract": "l9.debt-defense/v1",
                    "producer": "Quantum-L9/l9-ci-debt-intelligence",
                    "note": "Defense-pack consumption is the editor path in v0.1.",
                },
                *([dict(SDK_FINDING_ACTIVE)] if sdk_active else []),
            ],
            "inactive": [] if sdk_active else [dict(SDK_FINDING_INACTIVE)],
        },
        "limitations": [
            *(SDK_ACTIVE_LIMITATIONS if sdk_active else SDK_INACTIVE_LIMITATIONS),
            *([semgrep_missing] if semgrep_missing is not None else []),
            (
                "Telemetry delivery requires explicit policy and an allowlisted "
                "HTTPS endpoint."
            ),
            (
                "Effectiveness aggregation and rule governance remain owned by "
                "Debt Intelligence."
            ),
        ],
    }
