"""An evaluation that exceeds its budget is published, never dropped.

LSP-TIMEOUT-PUBLISH: the scheduler raised ``AnalysisTimeoutError`` from its
timeout handler, so the error escaped ``DiagnosticService.evaluate_and_publish``
and the document received no ``publishDiagnostics`` at all. On a slow runner
that is exactly how the editor witness saw "no publishDiagnostics" for a
document the server had opened (l9-ci-debt-lsp main c7af4aa5, run 48950529460).
A timeout must instead fail closed and visibly, as an incomplete publication.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from l9_debt_lsp.analysis.models import PackContext
from l9_debt_lsp.analysis.runtime import IncrementalAnalysisRuntime
from l9_debt_lsp.diagnostics.publisher import DiagnosticPublisher
from l9_debt_lsp.runtime.diagnostic_service import DiagnosticService
from tests.fixtures.analysis.fake_sdk import FakeAnalysisSession

ROOT = Path(__file__).resolve().parents[2]
SCHEMAS = ROOT / "schemas" / "lsp"
PACK = PackContext(
    pack_id="pack_" + "a" * 64,
    pack_version="1.0.0",
    corpus_snapshot="cs_" + "b" * 64,
    compiler_version="1.0.0",
    taxonomy_version="1.0.0",
    sdk_contract_version="l9.integration-contract/v1",
)
# The fake SDK takes far longer than the evaluation budget.
SDK_DELAY_SECONDS = 1.0
BUDGET_MS = 50.0


async def _open(runtime: IncrementalAnalysisRuntime) -> tuple[str, str, str]:
    workspace = await runtime.open_workspace(
        workspace_uri="file:///workspace", pack=PACK
    )
    uri = "file:///workspace/slow.py"
    document = await runtime.open_document(
        workspace_id=workspace["workspace_id"],
        uri=uri,
        language_id="python",
        version=1,
        text="value = 1\n",
    )
    return workspace["workspace_id"], document["document_id"], uri


@pytest.mark.asyncio
async def test_a_timed_out_evaluation_is_a_failed_result_not_an_exception() -> None:
    runtime = IncrementalAnalysisRuntime(
        FakeAnalysisSession(delay=SDK_DELAY_SECONDS), timeout_ms=BUDGET_MS
    )
    workspace_id, document_id, _uri = await _open(runtime)

    result = await runtime.evaluate_document(
        workspace_id=workspace_id, document_id=document_id
    )

    assert result["status"] == "failed"
    assert result["latency_class"] == "timed_out"
    assert result["document_version"] == 1
    assert result["findings"] == []
    assert any("analysis exceeded" in value for value in result["limitations"])


@pytest.mark.asyncio
async def test_a_timed_out_evaluation_is_still_published_as_incomplete() -> None:
    runtime = IncrementalAnalysisRuntime(
        FakeAnalysisSession(delay=SDK_DELAY_SECONDS), timeout_ms=BUDGET_MS
    )
    published: list[tuple[str, list[dict[str, object]]]] = []

    async def record(uri: str, diagnostics: list[dict[str, object]]) -> None:
        published.append((uri, diagnostics))

    service = DiagnosticService(
        runtime=runtime,
        publisher=DiagnosticPublisher(workspaces=runtime.workspaces, callback=record),
        schema_root=SCHEMAS,
        which=lambda _name: "/usr/bin/semgrep",
    )
    workspace_id, document_id, uri = await _open(runtime)

    publication = await service.evaluate_and_publish(
        workspace_id=workspace_id, document_id=document_id
    )

    assert publication is not None
    assert [value[0] for value in published] == [uri]
    codes = [diagnostic["code"] for diagnostic in published[0][1]]
    assert codes == ["l9.analysis.incomplete"]
    message = str(published[0][1][0]["message"])
    assert "analysis exceeded" in message
