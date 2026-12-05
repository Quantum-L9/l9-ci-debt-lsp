"""LSP-PUBLISH-FIX: recording dependencies must not make a result stale itself.

``update_dependencies`` bumped the workspace generation on every call, after
the scheduler's freshness check, so every completed evaluation carried an
older generation than the workspace and the publisher dropped it. The
generation now moves only when the dependency set changes, the freshness
check and the update are one atomic step, and a dropped publication is
logged with its reason.
"""

from __future__ import annotations

import logging

import pytest

from l9_debt_lsp.analysis.errors import StaleAnalysisResultError
from l9_debt_lsp.analysis.null_sdk import UnavailableAnalysisSession
from l9_debt_lsp.analysis.workspace import WorkspaceManager
from l9_debt_lsp.diagnostics.models import DiagnosticPublication
from l9_debt_lsp.diagnostics.publisher import DiagnosticPublisher
from tests.analysis.test_sdk_session import PACK


async def opened() -> tuple[WorkspaceManager, str, str, str]:
    manager = WorkspaceManager(UnavailableAnalysisSession())
    state = await manager.open_workspace(workspace_uri="file:///repo", pack=PACK)
    source = await manager.open_document(
        workspace_id=state.workspace_id,
        uri="file:///repo/source.py",
        language_id="python",
        version=1,
        text="source",
    )
    dependent = await manager.open_document(
        workspace_id=state.workspace_id,
        uri="file:///repo/dependent.py",
        language_id="python",
        version=1,
        text="dependent",
    )
    return manager, state.workspace_id, source.document_id, dependent.document_id


async def test_unchanged_dependencies_do_not_bump_the_generation() -> None:
    manager, workspace_id, _, dependent = await opened()
    before = manager.get_workspace_nowait(workspace_id).generation
    await manager.update_dependencies(
        workspace_id=workspace_id,
        document_id=dependent,
        dependencies=(),
        expected_generation=before,
    )
    assert manager.get_workspace_nowait(workspace_id).generation == before


async def test_changed_dependencies_still_bump_the_generation() -> None:
    manager, workspace_id, source, dependent = await opened()
    before = manager.get_workspace_nowait(workspace_id).generation
    await manager.update_dependencies(
        workspace_id=workspace_id,
        document_id=dependent,
        dependencies=(source,),
        expected_generation=before,
    )
    assert manager.get_workspace_nowait(workspace_id).generation == before + 1
    # Recording the same set again is not a change.
    await manager.update_dependencies(
        workspace_id=workspace_id,
        document_id=dependent,
        dependencies=(source,),
    )
    assert manager.get_workspace_nowait(workspace_id).generation == before + 1


async def test_a_moved_workspace_refuses_the_update_atomically() -> None:
    manager, workspace_id, source, dependent = await opened()
    requested_at = manager.get_workspace_nowait(workspace_id).generation
    await manager.update_document(
        workspace_id=workspace_id, document_id=source, version=2, text="newer"
    )
    with pytest.raises(StaleAnalysisResultError):
        await manager.update_dependencies(
            workspace_id=workspace_id,
            document_id=dependent,
            dependencies=(source,),
            expected_generation=requested_at,
        )
    state = manager.get_workspace_nowait(workspace_id)
    assert not any(
        dependent in values for values in state.reverse_dependencies.values()
    )


async def test_a_dropped_stale_publication_is_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    manager, workspace_id, source, _ = await opened()
    sent: list[str] = []

    async def callback(uri: str, _diagnostics: list[dict[str, object]]) -> None:
        sent.append(uri)

    publisher = DiagnosticPublisher(workspaces=manager, callback=callback)
    stale = DiagnosticPublication(
        publication_id="publication_1",
        workspace_id=workspace_id,
        workspace_generation=manager.get_workspace_nowait(workspace_id).generation,
        document_id=source,
        document_uri="file:///repo/source.py",
        document_version=1,
        rule_pack_id=PACK.pack_id,
        rule_pack_version=PACK.pack_version,
        analysis_request_id="request_1",
        analysis_status="complete",
        diagnostics=(),
        limitations=(),
    )
    await manager.update_document(
        workspace_id=workspace_id, document_id=source, version=2, text="newer"
    )
    with caplog.at_level(logging.INFO, logger="l9_debt_lsp.diagnostics.publisher"):
        assert await publisher.publish(stale) is False
    assert sent == []
    assert any(
        "dropped stale diagnostic publication publication_1" in record.getMessage()
        and "document version advanced to 2" in record.getMessage()
        for record in caplog.records
    )
