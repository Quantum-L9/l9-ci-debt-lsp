from __future__ import annotations

import asyncio
import json
import logging
import threading
from collections.abc import Callable, Coroutine
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import replace
from typing import Any

from lsprotocol.types import (
    TEXT_DOCUMENT_CODE_ACTION,
    CodeAction,
    CodeActionKind,
    CodeActionOptions,
    CodeActionParams,
    DidChangeTextDocumentParams,
    DidCloseTextDocumentParams,
    DidOpenTextDocumentParams,
    TextDocumentSyncKind,
)
from pygls.server import LanguageServer

from l9_debt_lsp import __version__
from l9_debt_lsp.actions.lsp_types import to_lsp_code_action
from l9_debt_lsp.analysis.errors import WorkspaceNotFoundError
from l9_debt_lsp.analysis.identity import (
    document_identity,
    workspace_identity,
)
from l9_debt_lsp.analysis.models import (
    UNCONFIGURED_PACK_ID,
    UNCONFIGURED_PACK_VERSION,
    PackContext,
)
from l9_debt_lsp.cli import schema_root
from l9_debt_lsp.diagnostics.lsp_types import (
    to_lsp_diagnostic,
)
from l9_debt_lsp.diagnostics.models import DiagnosticPublication
from l9_debt_lsp.diagnostics.publisher import (
    DiagnosticPublisher,
)
from l9_debt_lsp.packs.activation import (
    TELEMETRY_FAILURES,
    telemetry_consent_granted,
)
from l9_debt_lsp.packs.errors import PackError
from l9_debt_lsp.packs.paths import (
    StatePaths,
    default_state_root,
)
from l9_debt_lsp.runtime import outcome_baselines
from l9_debt_lsp.runtime.analysis_service import (
    build_default_runtime,
    load_active_pack_context,
)
from l9_debt_lsp.runtime.capabilities import (
    phase_capabilities,
)
from l9_debt_lsp.runtime.code_action_service import (
    CodeActionService,
)
from l9_debt_lsp.runtime.diagnostic_service import (
    DiagnosticService,
)
from l9_debt_lsp.runtime.health import runtime_health
from l9_debt_lsp.runtime.rule_outcomes import (
    FindingChanges,
    FindingOutcomeTracker,
    VisibleLines,
)
from l9_debt_lsp.runtime.telemetry_service import (
    EffectivenessTelemetry,
)

SERVER_NAME = "l9-ci-debt-lsp"
SERVER_VERSION = __version__
SCHEMA_ROOT = schema_root()

# The text-document sync kind is advertised by pygls's own ``initialize``
# (built in; a user-registered ``initialize`` feature runs after it and its
# return value never reaches the client). Declaring the kind here makes the
# advertised capability and the ``didChange`` handling below one decision:
# Incremental, with every change applied by pygls's workspace document.
TEXT_DOCUMENT_SYNC_KIND = TextDocumentSyncKind.Incremental

server = LanguageServer(
    SERVER_NAME,
    SERVER_VERSION,
    text_document_sync_kind=TEXT_DOCUMENT_SYNC_KIND,
)
logger = logging.getLogger(__name__)
runtime = build_default_runtime()
state_paths = StatePaths(default_state_root())


async def publish_callback(
    uri: str,
    diagnostics: list[dict[str, object]],
) -> None:
    server.publish_diagnostics(
        uri,
        [to_lsp_diagnostic(value) for value in diagnostics],
    )


# Server-side telemetry never runs on the LSP event loop: spooling an event
# rescans the whole queue on disk (TelemetrySpool.enforce_limits), which would
# hold up later document changes and cancellations. One worker thread keeps
# spool writes serialized; at most TELEMETRY_BACKLOG publications may wait, and
# beyond that a publication's telemetry is dropped rather than delaying the
# editor (telemetry fails closed, ADR-LSP-021..023).
TELEMETRY_BACKLOG = 64
_telemetry_executor = ThreadPoolExecutor(
    max_workers=1,
    thread_name_prefix="l9-telemetry",
)
_telemetry_backlog = threading.BoundedSemaphore(TELEMETRY_BACKLOG)
# Serializes access to the shared EffectivenessTelemetry between the worker
# and the client-report handler, one event at a time.
_telemetry_lock = threading.Lock()


def schedule_diagnostics_shown(diagnostics: list[dict[str, object]]) -> bool:
    """Queue server-side ``diagnostic_shown`` emission off the event loop.

    Returns whether the publication was queued; ``False`` when there is
    nothing to emit or the bounded backlog is full.
    """
    if not diagnostics:
        return False
    if not _telemetry_backlog.acquire(blocking=False):
        return False
    future = _telemetry_executor.submit(emit_diagnostics_shown, list(diagnostics))
    future.add_done_callback(lambda _done: _telemetry_backlog.release())
    return True


def wait_for_telemetry(timeout: float | None = None) -> None:
    """Block until every previously queued telemetry task has finished.

    The single worker runs tasks in order, so a no-op submitted now completes
    only after everything queued before it.
    """
    marker: Future[None] = _telemetry_executor.submit(lambda: None)
    marker.result(timeout=timeout)


def emit_diagnostics_shown(diagnostics: list[dict[str, object]]) -> None:
    """Spool a server-side ``diagnostic_shown`` per newly shown finding.

    Only under granted telemetry consent; the consent check reads the stored
    policy without creating one, so the default leaves no footprint. Each event
    carries the diagnostic's pack id/version, corpus snapshot and canonical rule
    id. Runs on the telemetry worker (see ``schedule_diagnostics_shown``);
    telemetry fails closed (ADR-LSP-021..023).
    """
    if not diagnostics:
        return
    try:
        for diagnostic in diagnostics:
            with _telemetry_lock:
                # Consent is read again for every event: a revocation during a
                # publication stops the very next event, not the next
                # publication. The read never creates a policy.
                if not telemetry_consent_granted(
                    paths=state_paths, schema_root=SCHEMA_ROOT
                ):
                    return
                effectiveness_telemetry().diagnostic_shown(diagnostic)
    except TELEMETRY_FAILURES:
        return


def schedule_findings_resolved(resolved: list[dict[str, Any]]) -> bool:
    """Queue ``rule_outcome`` emission for resolved findings off the event loop.

    Same worker, backlog bound and return value as
    ``schedule_diagnostics_shown``.
    """
    if not resolved:
        return False
    if not _telemetry_backlog.acquire(blocking=False):
        return False
    future = _telemetry_executor.submit(emit_findings_resolved, list(resolved))
    future.add_done_callback(lambda _done: _telemetry_backlog.release())
    return True


def emit_findings_resolved(resolved: list[dict[str, Any]]) -> None:
    """Spool a ``rule_outcome`` (``finding_resolved``) per resolved finding.

    Only under granted telemetry consent, read again for every event exactly as
    ``emit_diagnostics_shown`` does; telemetry fails closed (ADR-LSP-021..023).
    """
    try:
        for data in resolved:
            with _telemetry_lock:
                if not telemetry_consent_granted(
                    paths=state_paths, schema_root=SCHEMA_ROOT
                ):
                    return
                effectiveness_telemetry().finding_resolved(data)
    except TELEMETRY_FAILURES:
        return


# The last publication of each open document: what the next one newly shows
# (``diagnostic_shown``) and what an edit resolved (``rule_outcome``) are read
# off the difference. In memory only, except for one-shot documents.
finding_outcomes = FindingOutcomeTracker()

# Documents a one-shot client opened, with the lines its reader is shown. Their
# baseline is kept on disk, because the next check is another server process.
one_shot_documents: dict[str, VisibleLines] = {}


def _consented() -> bool:
    try:
        return telemetry_consent_granted(paths=state_paths, schema_root=SCHEMA_ROOT)
    except TELEMETRY_FAILURES:
        return False


def observe_outcomes(publication: DiagnosticPublication) -> FindingChanges:
    """What ``publication`` newly showed and resolved; keeps the baseline."""
    document_id = publication.document_id
    if document_id not in one_shot_documents:
        return finding_outcomes.observe(publication)
    key = {"workspace_id": publication.workspace_id, "document_id": document_id}
    keep = _consented()
    if keep and finding_outcomes.baseline(**key) is None:
        kept = outcome_baselines.load(state_paths, document_id)
        if kept is not None:
            finding_outcomes.resume(**key, baseline=kept)
    changes = finding_outcomes.observe(publication, one_shot_documents[document_id])
    baseline = finding_outcomes.baseline(**key)
    if keep and baseline is not None:
        try:
            outcome_baselines.save(state_paths, document_id, baseline)
        except OSError:
            # Without the kept baseline the next check would report these
            # findings as new again, so nothing is reported now.
            return FindingChanges(shown=[], resolved=[])
    return changes


async def evaluate_publish_and_track(*, workspace_id: str, document_id: str) -> None:
    """Evaluate and publish a document, then report what it showed and resolved.

    Only a publication the editor actually received is observed; a stale or
    cancelled analysis publishes nothing and changes no baseline.
    """
    publication = await diagnostic_service.evaluate_and_publish(
        workspace_id=workspace_id,
        document_id=document_id,
    )
    if publication is None:
        return
    if workspace_by_document.get(document_id) != workspace_id:
        # The document was closed while this evaluation ran: its diagnostics
        # are being cleared, which resolves nothing and leaves no baseline.
        return
    changes = observe_outcomes(publication)
    schedule_diagnostics_shown([{"data": data} for data in changes.shown])
    schedule_findings_resolved(changes.resolved)


publisher = DiagnosticPublisher(
    workspaces=runtime.workspaces,
    callback=publish_callback,
)
diagnostic_service = DiagnosticService(
    runtime=runtime,
    publisher=publisher,
    schema_root=SCHEMA_ROOT,
)
code_action_service = CodeActionService(
    runtime=runtime,
    schema_root=SCHEMA_ROOT,
    packs_root=state_paths.packs,
)
workspace_by_document: dict[str, str] = {}
workspace_uri_by_id: dict[str, str] = {}

# Effectiveness telemetry is constructed lazily so that a server run with the
# default (disabled) policy leaves no telemetry footprint on disk. It is only
# instantiated when a telemetry-aware editor client reports a lifecycle event
# via ``l9/telemetry/report`` (ADR-LSP-021: telemetry is disabled by default).
_effectiveness: EffectivenessTelemetry | None = None


def effectiveness_telemetry() -> EffectivenessTelemetry:
    global _effectiveness
    if _effectiveness is None:
        _effectiveness = EffectivenessTelemetry(
            state_paths=state_paths,
            schema_root=SCHEMA_ROOT,
            client_name=SERVER_NAME,
            client_version=SERVER_VERSION,
            lsp_version=__version__,
        )
    return _effectiveness


# Errors an installed or activated pack can raise while it is read: malformed
# state on disk, or a named pack error such as retirement.
UNREADABLE_PACK_STATE: tuple[type[Exception], ...] = (
    PackError,
    OSError,
    ValueError,
    KeyError,
    IndexError,
    TypeError,
)


def bootstrap_pack() -> PackContext:
    return PackContext(
        pack_id=UNCONFIGURED_PACK_ID,
        pack_version=UNCONFIGURED_PACK_VERSION,
        corpus_snapshot="cs_" + "0" * 64,
        compiler_version="unconfigured",
        taxonomy_version="unconfigured",
        sdk_contract_version="l9.integration-contract/v1",
    )


def resolve_pack_context() -> PackContext:
    """Load the activated defense pack, or fall back to the placeholder.

    When an operator has installed and activated a pack (via the contracts
    CLI), the running server picks it up from state instead of serving the
    unconfigured bootstrap placeholder.
    """
    try:
        return load_active_pack_context(
            paths=state_paths,
            schema_root=SCHEMA_ROOT,
        )
    except UNREADABLE_PACK_STATE as error:
        # An active pack that cannot be used: malformed post-activation state
        # (a corrupt pointer or pack member), or a pack error such as
        # retirement. It must neither crash the document handler nor read as a
        # configured, clean pack: the placeholder serves, and every evaluation
        # says why. PackError is a RuntimeError, so this comes first.
        return replace(
            bootstrap_pack(),
            reference_limitations=(
                "The active defense pack could not be loaded "
                f"({type(error).__name__}: {error}); no defense rule was "
                "evaluated.",
            ),
        )
    except RuntimeError:
        # Nothing is activated.
        return bootstrap_pack()


def configured_active_pack_id() -> str | None:
    try:
        return load_active_pack_context(
            paths=state_paths,
            schema_root=SCHEMA_ROOT,
        ).pack_id
    except RuntimeError:
        return None
    except UNREADABLE_PACK_STATE:
        return None


def _plain(value: Any) -> Any:
    """Coerce pygls-decoded params into plain JSON structures.

    pygls decodes the params of a custom method as named tuples, which are
    tuples too: read as one, an object would lose its keys.
    """
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, tuple) and hasattr(value, "_asdict"):
        return {key: _plain(item) for key, item in value._asdict().items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    if hasattr(value, "__dict__"):
        return {key: _plain(item) for key, item in vars(value).items()}
    return value


@server.feature("textDocument/didOpen")
async def did_open(
    params: DidOpenTextDocumentParams,
) -> None:
    document = params.text_document
    workspace_uri = server.workspace.root_uri or document.uri.rsplit("/", 1)[0]
    workspace_id = workspace_identity(workspace_uri)
    try:
        runtime.workspaces.get_workspace_nowait(workspace_id)
    except WorkspaceNotFoundError:
        # "Not registered yet" is the only condition that should open a
        # workspace here; get_workspace_nowait raises exactly this. Catching
        # Exception also opened a fresh workspace on unrelated faults.
        await runtime.open_workspace(
            workspace_uri=workspace_uri,
            pack=resolve_pack_context(),
        )
    workspace_uri_by_id[workspace_id] = workspace_uri
    metadata = await runtime.open_document(
        workspace_id=workspace_id,
        uri=document.uri,
        language_id=document.language_id,
        version=document.version,
        text=document.text,
    )
    workspace_by_document[metadata["document_id"]] = workspace_id
    await evaluate_publish_and_track(
        workspace_id=workspace_id,
        document_id=metadata["document_id"],
    )


# Tasks scheduled by ``did_change``; the loop holds tasks only weakly, so a
# strong reference keeps each one alive until it finishes.
_change_tasks: set[asyncio.Task[None]] = set()


def _log_change_failure(task: asyncio.Task[None]) -> None:
    _change_tasks.discard(task)
    if task.cancelled():
        return
    error = task.exception()
    if error is not None:
        logger.error(
            "textDocument/didChange analysis failed",
            exc_info=(type(error), error, error.__traceback__),
        )


def _schedule_change(work: Coroutine[Any, Any, None]) -> None:
    task = asyncio.ensure_future(work)
    _change_tasks.add(task)
    task.add_done_callback(_log_change_failure)


@server.feature("textDocument/didChange")
def did_change(
    params: DidChangeTextDocumentParams,
) -> None:
    """Analyse the editor's whole buffer at the version this change produced.

    pygls applies every content change, ranged (incremental) or rangeless
    (whole document, per the LSP specification), to its workspace document
    before it calls this handler, so that document is the editor's buffer.
    The buffer is read here, synchronously, so a later change cannot be
    applied in between and be reported under this version.
    """
    uri = params.text_document.uri
    document_id = document_identity(uri)
    workspace_id = workspace_by_document.get(document_id)
    if workspace_id is None:
        return
    if not params.content_changes:
        return
    text = server.workspace.get_text_document(uri).source
    _schedule_change(
        _update_and_publish(
            workspace_id=workspace_id,
            document_id=document_id,
            version=params.text_document.version,
            text=text,
        )
    )


async def _update_and_publish(
    *,
    workspace_id: str,
    document_id: str,
    version: int,
    text: str,
) -> None:
    await runtime.update_document(
        workspace_id=workspace_id,
        document_id=document_id,
        version=version,
        text=text,
    )
    await evaluate_publish_and_track(
        workspace_id=workspace_id,
        document_id=document_id,
    )


@server.feature("textDocument/didClose")
async def did_close(
    params: DidCloseTextDocumentParams,
) -> None:
    uri = params.text_document.uri
    document_id = document_identity(uri)
    workspace_id = workspace_by_document.pop(
        document_id,
        None,
    )
    if workspace_id is None:
        return
    finding_outcomes.forget(workspace_id=workspace_id, document_id=document_id)
    one_shot_documents.pop(document_id, None)
    await diagnostic_service.close_document(
        workspace_id=workspace_id,
        document_id=document_id,
        document_uri=uri,
    )


@server.feature(
    TEXT_DOCUMENT_CODE_ACTION,
    CodeActionOptions(
        code_action_kinds=[CodeActionKind.QuickFix],
        resolve_provider=False,
    ),
)
def code_action(
    params: CodeActionParams,
) -> list[CodeAction]:
    uri = params.text_document.uri
    document_id = document_identity(uri)
    workspace_id = workspace_by_document.get(document_id)
    if workspace_id is None:
        return []
    workspace_uri = workspace_uri_by_id.get(workspace_id)
    if workspace_uri is None:
        return []
    actions: list[CodeAction] = []
    for diagnostic in params.context.diagnostics:
        data = _plain(diagnostic.data)
        if not isinstance(data, dict):
            continue
        for action in code_action_service.actions_for_diagnostic(
            workspace_id=workspace_id,
            workspace_uri=workspace_uri,
            document_id=document_id,
            diagnostic={"data": data},
        ):
            actions.append(to_lsp_code_action(action))
    return actions


@server.feature("l9/health")
def l9_health(
    _params: Any,
) -> dict[str, Any]:
    return runtime_health(
        runtime,
        active_pack_id=configured_active_pack_id(),
    )


@server.feature("l9/telemetry/report")
def l9_telemetry_report(
    params: Any,
) -> dict[str, Any]:
    """Record an editor-reported effectiveness event.

    Telemetry is client-driven: the editor decides — subject to the user's
    consent policy — when a diagnostic was shown or a quick fix applied, and
    reports it here. Emission still fails closed: a disabled policy persists
    nothing, and any failure is swallowed so telemetry never blocks the editor
    (ADR-LSP-021 through ADR-LSP-023).
    """
    payload = _plain(params)
    if not isinstance(payload, dict):
        return {"status": "ignored", "reason": "invalid payload"}
    event = payload.get("event")
    if not isinstance(event, str):
        return {"status": "ignored", "reason": "missing event"}
    # Deliberately broad, per ADR-LSP-021..023 quoted in the docstring above:
    # telemetry emission fails closed and must never block the editor, so an
    # unanticipated fault has to become {"status": "error"} rather than
    # propagate. Exception (not BaseException) keeps cancellation propagating.
    # nosemgrep: l9.baseline.python.broad-except
    try:
        action = _telemetry_action(event, payload)
        with _telemetry_lock:
            # Same consent gate as server-side emission (#94): spool only under
            # granted or organization_required consent. A missing policy is
            # read as not granted and is never created.
            if not telemetry_consent_granted(
                paths=state_paths, schema_root=SCHEMA_ROOT
            ):
                return {
                    "status": "refused",
                    "event": event,
                    "reason": "telemetry consent not granted",
                }
            action(effectiveness_telemetry())
    except Exception:
        return {"status": "error"}
    return {"status": "accepted", "event": event}


@server.feature("l9/telemetry/oneShotDocument")
def l9_telemetry_one_shot_document(params: Any) -> None:
    """Announce, before ``didOpen``, a document only one check will open.

    ``visibleLines`` are the inclusive 1-based ranges the client's reader is
    shown; absent or ``null`` means every line. An unreadable announcement is
    ignored, and the document is then treated like an editor's.
    """
    payload = _plain(params)
    if not isinstance(payload, dict) or not isinstance(payload.get("uri"), str):
        return
    lines = payload.get("visibleLines")
    try:
        visible = (
            None
            if lines is None
            else tuple((int(first), int(last)) for first, last in lines)
        )
    except (TypeError, ValueError):
        return
    one_shot_documents[document_identity(payload["uri"])] = visible


def _telemetry_action(
    event: str,
    payload: dict[str, Any],
) -> Callable[[EffectivenessTelemetry], None]:
    """Resolve a client report to the emission it asks for, without emitting.

    Raises ``ValueError`` for an unsupported event or payload shape, so the
    report is classified before any consent read or telemetry state exists.
    """
    diagnostic = payload.get("diagnostic")
    provenance = payload.get("provenance")
    action = payload.get("action")
    analysis = payload.get("analysis")
    if event == "diagnostic_shown" and isinstance(diagnostic, dict):
        return lambda telemetry: telemetry.diagnostic_shown(diagnostic)
    if event == "diagnostic_dismissed" and isinstance(diagnostic, dict):
        return lambda telemetry: telemetry.diagnostic_dismissed(diagnostic)
    if event == "false_positive_disposition" and isinstance(diagnostic, dict):
        disposition = str(payload.get("disposition", "unknown"))
        return lambda telemetry: telemetry.disposition(
            diagnostic=diagnostic,
            disposition=disposition,
        )
    if event == "quick_fix_offered" and isinstance(action, dict):
        return lambda telemetry: telemetry.quick_fix_offered(action)
    if event == "quick_fix_applied" and isinstance(provenance, dict):
        return lambda telemetry: telemetry.quick_fix_applied(provenance)
    if event == "quick_fix_rejected" and isinstance(provenance, dict):
        return lambda telemetry: telemetry.quick_fix_rejected(provenance)
    if event == "quick_fix_outcome" and isinstance(provenance, dict):
        outcome = str(payload.get("outcome", "outcome_unknown"))
        return lambda telemetry: telemetry.quick_fix_outcome(
            provenance=provenance,
            outcome=outcome,
        )
    if event == "latency_bucket" and isinstance(analysis, dict):
        return lambda telemetry: telemetry.analysis_latency(analysis)
    raise ValueError(f"unsupported telemetry event: {event}")


@server.feature("l9/serverCapabilities")
def l9_server_capabilities(
    _params: Any,
) -> dict[str, Any]:
    return phase_capabilities()


@server.command("l9.showServerCapabilities")
def show_server_capabilities(
    _arguments: list[Any],
) -> str:
    return json.dumps(
        phase_capabilities(),
        sort_keys=True,
        separators=(",", ":"),
    )


def main() -> None:
    server.start_io()


if __name__ == "__main__":
    main()
