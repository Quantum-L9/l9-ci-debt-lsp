"""``AnalysisSession`` over the SDK's public stateless source evaluator.

SDK ADR 0026: the SDK exports ``l9_ci.evaluation.evaluate_source`` (stateless,
synchronous); the LSP owns session state. This adapter therefore keeps the
document overlays and versions, runs ``evaluate_source`` on a worker thread and
never on the event loop, honours cancellation, binds every result to the
evaluated text by ``content_sha256`` and to the document version, drops a
stale or cancelled result, and projects findings into ``l9.sdk-finding/v1``.

The SDK is reached only through ``importlib.import_module("l9_ci.evaluation")``
after a capability probe of ``SOURCE_EVALUATION_PROTOCOL`` and the major of
``SOURCE_EVALUATION_SCHEMA_VERSION``. A missing module or an incompatible
version keeps the fail-closed ``UnavailableAnalysisSession``; there is no
fallback to any other ``l9_ci`` module.
"""

from __future__ import annotations

import asyncio
import hashlib
import importlib
import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from types import ModuleType
from typing import Any
from urllib.parse import unquote, urlsplit

from .cancellation import CancellationToken
from .errors import (
    AnalysisCancelledError,
    DocumentNotFoundError,
    SDKAdapterError,
    StaleAnalysisResultError,
    WorkspaceNotFoundError,
)
from .latency import SDK_EVALUATION_TIMEOUT_MS
from .models import PackContext, SDKAnalysisResult
from .sdk_projection import project_findings

EVALUATION_MODULE = "l9_ci.evaluation"
SUPPORTED_PROTOCOL = "l9.source-evaluation"
SUPPORTED_MAJOR = 1
# l9-baseline is the packaged profile that runs offline; l9-standard adds the
# community registry ruleset and needs network access. A workspace may name
# another packaged profile through L9_SDK_RULESET.
DEFAULT_RULESET = "l9-baseline"
RULESET_ENV = "L9_SDK_RULESET"
# SDK evaluations (one Semgrep process each) that may run at once, counted
# until each worker thread finishes, not until its request returns: a worker
# cannot be interrupted, so a cancelled request keeps holding its slot.
MAX_SDK_WORKERS = 2

# Document path suffix by LSP language id, for documents (such as ``untitled:``)
# whose URI carries no usable file name. The SDK derives the language from it.
# Only languages the SDK evaluator supports (l9_ci 2.1.0: .py, .pyi, .ts, .tsx);
# any other document is refused by the SDK and reported incomplete.
LANGUAGE_SUFFIX = {
    "python": ".py",
    "typescript": ".ts",
    "typescriptreact": ".tsx",
}
# A PackRuleset pack_id must match the SDK's pack identity form (ADR 0026,
# l9_ci.evaluation at a187568: lowercase, at most 64 characters). Intelligence
# pack ids (pack_<64 hex>) do not; operator decision D14 is pending.
_PACK_RULESET_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
# The limitation when no defense pack is installed and activated.
NO_ACTIVE_PACK = (
    "No defense pack is active; only the packaged SDK baseline profile was evaluated."
)
_SAFE_NAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.]*$")

ImportModule = Callable[[str], ModuleType]


@dataclass(frozen=True)
class EvaluatorProbe:
    """Result of the capability probe; ``module`` is set only when available."""

    available: bool
    reason: str
    module: ModuleType | None = None
    schema_version: str | None = None


def probe_source_evaluator(
    import_module: ImportModule = importlib.import_module,
) -> EvaluatorProbe:
    """Probe ``l9_ci.evaluation`` for a compatible public source evaluator."""
    try:
        module = import_module(EVALUATION_MODULE)
    except ImportError:
        return EvaluatorProbe(False, f"{EVALUATION_MODULE} is not installed")
    protocol = getattr(module, "SOURCE_EVALUATION_PROTOCOL", None)
    version = getattr(module, "SOURCE_EVALUATION_SCHEMA_VERSION", None)
    if protocol != SUPPORTED_PROTOCOL:
        return EvaluatorProbe(
            False,
            f"{EVALUATION_MODULE} protocol {protocol!r} is not {SUPPORTED_PROTOCOL!r}",
        )
    major = version.split(".", 1)[0] if isinstance(version, str) else ""
    if not major.isdigit() or int(major) != SUPPORTED_MAJOR:
        return EvaluatorProbe(
            False,
            f"{EVALUATION_MODULE} schema version {version!r} is not major "
            f"{SUPPORTED_MAJOR}",
        )
    if not callable(getattr(module, "evaluate_source", None)):
        return EvaluatorProbe(
            False, f"{EVALUATION_MODULE} does not export evaluate_source"
        )
    return EvaluatorProbe(True, "compatible", module=module, schema_version=version)


def evaluation_path(uri: str, language_id: str) -> str:
    """A safe repository-relative file name for the SDK's private tree.

    The path decides the language and the reported location only; the SDK
    never reads it from disk. Locations are re-bound to the document's own
    identity and URI by the projection.
    """
    name = unquote(urlsplit(uri).path.rsplit("/", 1)[-1])
    suffix = LANGUAGE_SUFFIX.get(language_id, "")
    if _SAFE_NAME.fullmatch(name) and "." in name:
        return name
    if suffix:
        return f"document{suffix}"
    return name if _SAFE_NAME.fullmatch(name) else "document"


def content_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _sha_matches(reported: Any, expected: str) -> bool:
    value = str(reported or "").lower().removeprefix("sha256:")
    return value == expected


@dataclass
class _Overlay:
    uri: str
    language_id: str
    version: int
    text: str


class SourceEvaluatorSession:
    """Real ``AnalysisSession`` binding to ``l9_ci.evaluation.evaluate_source``."""

    def __init__(
        self,
        probe: EvaluatorProbe,
        *,
        ruleset: str | None = None,
        timeout_seconds: int = int(SDK_EVALUATION_TIMEOUT_MS / 1000) - 1,
    ) -> None:
        if not probe.available or probe.module is None:
            raise SDKAdapterError(f"source evaluator unavailable: {probe.reason}")
        self._module = probe.module
        self._ruleset = ruleset or os.environ.get(RULESET_ENV) or DEFAULT_RULESET
        self._timeout_seconds = timeout_seconds
        self._packs: dict[str, PackContext] = {}
        self._documents: dict[tuple[str, str], _Overlay] = {}
        self._max_workers = MAX_SDK_WORKERS
        self._worker_slots: asyncio.Semaphore | None = None

    def _unconfirmed_references(
        self,
        pack: PackContext,
        findings: tuple[dict[str, Any], ...],
        evaluation: Any = None,
    ) -> list[str]:
        """References to the evaluated profile this evaluation did not confirm.

        A reference is confirmed executed in one of two ways. The SDK says so:
        its public result lists the packaged rules that ran as
        ``evaluated_rules`` (``l9_ci.evaluation``, ADR 0026 Amendment 1, schema
        1.1.0). Or a finding of this evaluation carries both the reference's
        canonical and provider rule id. Without either, a rule the profile
        does not package, packages under another canonical id, or did not run
        would read exactly like a clean document, so it is named instead (fail
        closed). An SDK older than 1.1.0 lists nothing, so only a finding
        confirms a reference there.
        """
        confirmed = {
            (str(item.get("canonical_rule_id")), str(item.get("provider_rule_id")))
            for item in findings
        }
        for rule in getattr(evaluation, "evaluated_rules", ()) or ():
            canonical = getattr(rule, "canonical_rule_id", None)
            provider = getattr(rule, "provider_rule_id", None)
            if isinstance(canonical, str) and isinstance(provider, str):
                confirmed.add((canonical, provider))
        return [
            f"Defense rule {reference.canonical_rule_id} "
            f"({reference.candidate_id}) in pack {pack.pack_id} "
            f"{pack.pack_version}: the SDK did not report that profile "
            f"{self._ruleset} ran rule {reference.provider_rule_id} as "
            f"{reference.canonical_rule_id}, and no finding confirmed it; "
            "it was not evaluated as clean."
            for reference in pack.semgrep_references
            if reference.ruleset == self._ruleset
            and (reference.canonical_rule_id, reference.provider_rule_id)
            not in confirmed
        ]

    async def open_workspace(self, *, workspace_id: str, pack: PackContext) -> None:
        self._packs[workspace_id] = pack

    async def close_workspace(self, *, workspace_id: str) -> None:
        self._packs.pop(workspace_id, None)
        for key in [key for key in self._documents if key[0] == workspace_id]:
            del self._documents[key]

    async def open_document(
        self,
        *,
        workspace_id: str,
        document_id: str,
        uri: str,
        language_id: str,
        version: int,
        text: str,
    ) -> None:
        if workspace_id not in self._packs:
            raise WorkspaceNotFoundError(workspace_id)
        self._documents[(workspace_id, document_id)] = _Overlay(
            uri=uri, language_id=language_id, version=version, text=text
        )

    async def update_document(
        self,
        *,
        workspace_id: str,
        document_id: str,
        version: int,
        text: str,
    ) -> None:
        overlay = self._overlay(workspace_id, document_id)
        overlay.version = version
        overlay.text = text

    async def close_document(self, *, workspace_id: str, document_id: str) -> None:
        self._documents.pop((workspace_id, document_id), None)

    async def invalidate_dependencies(
        self,
        *,
        workspace_id: str,
        document_ids: tuple[str, ...],
    ) -> None:
        # One file is evaluated alone (ADR 0026 decision 5): no dependency state.
        del workspace_id, document_ids

    async def evaluate_document(
        self,
        *,
        workspace_id: str,
        document_id: str,
        version: int,
        pack: PackContext,
        cancellation: CancellationToken,
    ) -> SDKAnalysisResult:
        cancellation.raise_if_cancelled()
        overlay = self._overlay(workspace_id, document_id)
        if overlay.version != version:
            raise StaleAnalysisResultError("document version advanced")
        # Snapshot the exact version being evaluated before leaving the loop.
        uri = overlay.uri
        text = overlay.text
        path = evaluation_path(uri, overlay.language_id)
        expected_sha = content_sha256(text)
        pack_limitations = self._pack_limitations(pack)

        work = await self._start_worker(path, text, cancellation)
        cancelled = asyncio.ensure_future(cancellation.wait())
        try:
            done, _ = await asyncio.wait(
                {work, cancelled}, return_when=asyncio.FIRST_COMPLETED
            )
        finally:
            cancelled.cancel()
        if work not in done:
            # The worker thread cannot be interrupted; its result is discarded,
            # but its slot stays taken until the thread finishes.
            raise AnalysisCancelledError(cancellation.reason or "cancelled")
        evaluation = work.result()
        cancellation.raise_if_cancelled()

        current = self._documents.get((workspace_id, document_id))
        if current is None or current.version != version:
            raise StaleAnalysisResultError("document version advanced")
        if evaluation is None:
            return SDKAnalysisResult(
                findings=(),
                limitations=(
                    f"SDK source evaluation refused {path}.",
                    "No complete analysis was performed.",
                    *pack_limitations,
                    *self._unconfirmed_references(pack, ()),
                ),
                complete=False,
            )
        if not _sha_matches(getattr(evaluation, "content_sha256", None), expected_sha):
            raise StaleAnalysisResultError(
                "SDK result content_sha256 does not match the evaluated version"
            )

        projection = project_findings(
            findings=getattr(evaluation, "findings", ()),
            evidence=getattr(evaluation, "evidence", ()),
            document_id=document_id,
            uri=uri,
        )
        complete = bool(getattr(evaluation, "complete", False))
        limitations = [
            str(value) for value in getattr(evaluation, "limitations", ()) or ()
        ]
        limitations.extend(projection.limitations)
        limitations.extend(pack_limitations)
        limitations.extend(
            self._unconfirmed_references(pack, projection.findings, evaluation)
        )
        if not complete and not limitations:
            limitations.append("SDK reported incomplete analysis without details.")
        return SDKAnalysisResult(
            findings=projection.findings,
            limitations=tuple(dict.fromkeys(limitations)),
            complete=complete,
            dependencies=(),
        )

    async def _start_worker(
        self,
        path: str,
        text: str,
        cancellation: CancellationToken,
    ) -> asyncio.Future[Any]:
        """Take a worker slot (or stop on cancellation), then start the SDK call.

        The slot is released by the worker's completion, never by the request,
        so abandoned evaluations stay counted against MAX_SDK_WORKERS.
        """
        if self._worker_slots is None:
            self._worker_slots = asyncio.Semaphore(self._max_workers)
        slots = self._worker_slots
        acquire = asyncio.ensure_future(slots.acquire())
        cancelled = asyncio.ensure_future(cancellation.wait())
        try:
            await asyncio.wait(
                {acquire, cancelled}, return_when=asyncio.FIRST_COMPLETED
            )
        except BaseException:
            # This request itself was cancelled (for example by the scheduler's
            # timeout) while waiting for a slot.
            acquire.cancel()
            if acquire.done() and not acquire.cancelled():
                slots.release()
            raise
        finally:
            cancelled.cancel()
        if not acquire.done():
            acquire.cancel()
            raise AnalysisCancelledError(cancellation.reason or "cancelled")
        if cancellation.cancelled:
            slots.release()
            raise AnalysisCancelledError(cancellation.reason or "cancelled")
        work = asyncio.ensure_future(asyncio.to_thread(self._evaluate, path, text))
        work.add_done_callback(lambda _finished: slots.release())
        return work

    def _overlay(self, workspace_id: str, document_id: str) -> _Overlay:
        if workspace_id not in self._packs:
            raise WorkspaceNotFoundError(workspace_id)
        overlay = self._documents.get((workspace_id, document_id))
        if overlay is None:
            raise DocumentNotFoundError(document_id)
        return overlay

    def _evaluate(self, path: str, text: str) -> Any | None:
        """Runs on a worker thread. ``None`` means the SDK refused the arguments."""
        refused = getattr(self._module, "SourceEvaluationError", None)
        if not (isinstance(refused, type) and issubclass(refused, Exception)):
            raise SDKAdapterError(
                f"{EVALUATION_MODULE} does not export SourceEvaluationError"
            )
        try:
            return self._module.evaluate_source(
                path,
                text,
                self._ruleset,
                pack=None,
                timeout_seconds=self._timeout_seconds,
            )
        except refused:
            # An invalid argument (path, profile, language, bounds). A scanner
            # failure is not raised; it arrives as complete=False (ADR 0026).
            return None

    def _pack_limitations(self, pack: PackContext) -> tuple[str, ...]:
        """Why the active pack is not passed to the SDK; never a failure.

        Under operator decision D14 (pending) no pack is passed to the SDK, so
        an evaluation names D14 whatever the pack_id form, unless every rule
        of the pack is a ``semgrep_reference`` (below), which D14 does not
        stop. The profile findings are returned either way (ADR 0026 decision
        2a).

        A ``semgrep_reference`` rule needs no PackRuleset: it names a rule the
        SDK already packages and the profile that runs it, so it executes in
        the profile evaluation and its findings are matched by canonical rule
        id. A reference to a profile other than the one this session evaluates
        is not executed here and is named, never treated as clean; so is any
        reference the pack loader could not use.
        """
        if pack.unconfigured:
            # The placeholder has no pack identity to be incompatible (D14 is
            # about packs). When it stands in for an active pack that could not
            # be used, it carries the reason, which must not be replaced by "no
            # pack". Either way a limitation is stated, so the result stays
            # explicitly baseline-only and never pack-backed.
            return pack.reference_limitations or (NO_ACTIVE_PACK,)
        limitations = list(pack.reference_limitations)
        for reference in pack.semgrep_references:
            if reference.ruleset != self._ruleset:
                limitations.append(
                    f"Defense rule {reference.canonical_rule_id} "
                    f"({reference.candidate_id}) in pack {pack.pack_id} "
                    f"{pack.pack_version} references SDK profile "
                    f"{reference.ruleset}, but this session evaluates "
                    f"{self._ruleset}; it was not evaluated."
                )
        reference_rules = bool(pack.semgrep_references or pack.reference_limitations)
        if reference_rules:
            # A semgrep_reference needs no PackRuleset, so D14 (pack identity)
            # does not stop it: each reference is evaluated by the profile or
            # named above, or by _unconfirmed_references, as not evaluated.
            # Only the pack's other rules are stopped, and they are what is
            # named; the pack as a whole is not "not executable".
            if pack.other_rule_kinds:
                limitations.insert(
                    0,
                    f"Active pack {pack.pack_id}: its "
                    f"{', '.join(pack.other_rule_kinds)} rules were not "
                    "evaluated (D14, pack identity not accepted by the SDK); "
                    "only its semgrep_reference rules ran, through the "
                    "packaged SDK profile.",
                )
            return tuple(limitations)
        d14 = (
            f"Active pack {pack.pack_id} not executable: pack identity "
            "incompatible, D14; only the packaged SDK profile was evaluated."
        )
        limitations.insert(0, d14)
        if not _PACK_RULESET_ID.fullmatch(pack.pack_id):
            return tuple(limitations)
        # The id fits the SDK PackRuleset form, but no consumer rule kind is a
        # Semgrep rule body (a semgrep_reference names a packaged rule and
        # carries no body), so no installed pack can supply a PackRuleset.
        limitations.append(f"Active pack {pack.pack_id} has no Semgrep-kind rules.")
        return tuple(limitations)
