from __future__ import annotations

from pathlib import Path

from l9_debt_lsp.analysis.latency import SDK_EVALUATION_TIMEOUT_MS
from l9_debt_lsp.analysis.models import PackContext
from l9_debt_lsp.analysis.null_sdk import (
    UnavailableAnalysisSession,
)
from l9_debt_lsp.analysis.pack_references import load_semgrep_references
from l9_debt_lsp.analysis.runtime import (
    IncrementalAnalysisRuntime,
)
from l9_debt_lsp.analysis.sdk_session import (
    EvaluatorProbe,
    SourceEvaluatorSession,
    probe_source_evaluator,
)
from l9_debt_lsp.packs.activation import ActivationManager
from l9_debt_lsp.packs.paths import StatePaths


def load_active_pack_context(
    *,
    paths: StatePaths,
    schema_root: Path,
) -> PackContext:
    manager = ActivationManager(
        paths=paths,
        schema_root=schema_root,
    )
    pointer = manager.load_active()
    if pointer is None:
        raise RuntimeError("no active defense pack is configured")
    # Activation refuses a retired pack; one retired since then must stop being
    # served too.
    manager.retirement.require_not_retired(
        pack_id=pointer.pack_id,
        pack_version=pointer.pack_version,
    )
    references = load_semgrep_references(paths.packs / pointer.pack_id, pointer.pack_id)
    return PackContext(
        pack_id=pointer.pack_id,
        pack_version=pointer.pack_version,
        corpus_snapshot=pointer.corpus_snapshot,
        compiler_version=pointer.compiler_version,
        taxonomy_version=pointer.taxonomy_version,
        sdk_contract_version=pointer.sdk_contract_version,
        semgrep_references=references.references,
        reference_limitations=references.limitations,
        other_rule_kinds=references.other_rule_kinds,
    )


def build_default_runtime(
    probe: EvaluatorProbe | None = None,
) -> IncrementalAnalysisRuntime:
    """Bind the SDK source evaluator when the probe passes, else fail closed."""
    probe = probe if probe is not None else probe_source_evaluator()
    if probe.available:
        return IncrementalAnalysisRuntime(
            SourceEvaluatorSession(probe),
            timeout_ms=SDK_EVALUATION_TIMEOUT_MS,
        )
    return IncrementalAnalysisRuntime(UnavailableAnalysisSession())
