from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from l9_debt_lsp.analysis.models import WorkspaceSessionState
from l9_debt_lsp.analysis.workspace import WorkspaceManager

from .errors import DiagnosticPublicationError
from .models import DiagnosticPublication

LOGGER = logging.getLogger(__name__)

PublishCallback = Callable[
    [str, list[dict[str, object]]],
    Awaitable[None],
]


@dataclass(frozen=True)
class PublicationState:
    publication_id: str
    document_version: int
    rule_pack_id: str
    diagnostic_count: int


class DiagnosticPublisher:
    def __init__(
        self,
        *,
        workspaces: WorkspaceManager,
        callback: PublishCallback,
    ) -> None:
        self._workspaces = workspaces
        self._callback = callback
        self._published: dict[
            tuple[str, str],
            PublicationState,
        ] = {}
        self._locks: dict[
            tuple[str, str],
            asyncio.Lock,
        ] = {}

    async def publish(
        self,
        publication: DiagnosticPublication,
    ) -> bool:
        key = (
            publication.workspace_id,
            publication.document_id,
        )
        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:
            state = self._workspaces.get_workspace_nowait(publication.workspace_id)
            reason = self._stale_reason(state, publication)
            if reason is not None:
                # A stale publication is dropped on purpose, never silently:
                # WARNING reaches stderr even though the server configures no
                # logging (stdout carries the LSP stream).
                LOGGER.warning(
                    "dropped stale diagnostic publication %s for %s "
                    "(document %s version %s, generation %s): %s",
                    publication.publication_id,
                    publication.document_uri,
                    publication.document_id,
                    publication.document_version,
                    publication.workspace_generation,
                    reason,
                )
                return False
            diagnostics = [value.as_dict() for value in publication.diagnostics]
            try:
                await self._callback(
                    publication.document_uri,
                    diagnostics,
                )
            except Exception as error:
                raise DiagnosticPublicationError(
                    f"diagnostic callback failed: {error}"
                ) from error
            self._published[key] = PublicationState(
                publication_id=publication.publication_id,
                document_version=publication.document_version,
                rule_pack_id=publication.rule_pack_id,
                diagnostic_count=len(diagnostics),
            )
            return True

    async def clear(
        self,
        *,
        workspace_id: str,
        document_id: str,
        document_uri: str,
    ) -> None:
        key = (workspace_id, document_id)
        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:
            await self._callback(document_uri, [])
            self._published.pop(key, None)
            self._locks.pop(key, None)

    def state(
        self,
        *,
        workspace_id: str,
        document_id: str,
    ) -> PublicationState | None:
        return self._published.get((workspace_id, document_id))

    @staticmethod
    def _stale_reason(
        state: WorkspaceSessionState,
        publication: DiagnosticPublication,
    ) -> str | None:
        """Why ``publication`` no longer matches the workspace, or ``None``."""
        if state.state != "open":
            return "workspace is no longer open"
        overlay = state.documents.get(publication.document_id)
        if overlay is None or overlay.state != "open":
            return "document is no longer open"
        if overlay.version != publication.document_version:
            return f"document version advanced to {overlay.version}"
        if state.generation != publication.workspace_generation:
            return f"workspace generation advanced to {state.generation}"
        if (
            state.active_pack is None
            or state.active_pack.pack_id != publication.rule_pack_id
        ):
            return "active pack changed"
        return None
