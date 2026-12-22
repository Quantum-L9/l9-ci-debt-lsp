"""LSP-SDK-BIND: the AnalysisSession adapter over ``l9_ci.evaluation``.

The SDK's source evaluator is stateless (SDK ADR 0026); the LSP owns overlays,
versions, cancellation, stale-result suppression and the projection into
``l9.sdk-finding/v1``. The SDK module is replaced here by a stand-in with the
ADR's public names and record shapes, injected only through the probe's
``import_module`` hook; nothing private is imported.
"""

from __future__ import annotations

import asyncio
import hashlib
import threading
import types
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from l9_debt_lsp.analysis.cancellation import CancellationToken
from l9_debt_lsp.analysis.errors import (
    AnalysisCancelledError,
    StaleAnalysisResultError,
)
from l9_debt_lsp.analysis.models import (
    UNCONFIGURED_PACK_ID,
    UNCONFIGURED_PACK_VERSION,
    PackContext,
)
from l9_debt_lsp.analysis.null_sdk import UnavailableAnalysisSession
from l9_debt_lsp.analysis.runtime import IncrementalAnalysisRuntime
from l9_debt_lsp.analysis.sdk_protocol import AnalysisSession
from l9_debt_lsp.analysis.sdk_session import (
    NO_ACTIVE_PACK,
    EvaluatorProbe,
    SourceEvaluatorSession,
    probe_source_evaluator,
)
from l9_debt_lsp.contracts.schema import SchemaValidator
from l9_debt_lsp.runtime.analysis_service import build_default_runtime
from l9_debt_lsp.runtime.capabilities import phase_capabilities

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = ROOT / "schemas" / "lsp" / "sdk-finding-consumer.schema.json"
WORKSPACE = "workspace_" + "a" * 64
DOCUMENT = "doc_" + "b" * 64
URI = "file:///repo/src/app.py"
PACK = PackContext(
    pack_id="pack_" + "c" * 64,
    pack_version="1.0.0",
    corpus_snapshot="cs_" + "d" * 64,
    compiler_version="l9-intelligence/0.2.0",
    taxonomy_version="1",
    sdk_contract_version="l9.integration-contract/v1",
)
TEXT = "try:\n    run()\nexcept:\n    pass\n"


@dataclass(frozen=True)
class Location:
    normalized_path: str
    start_line: int | None = None
    start_column: int | None = None
    end_line: int | None = None
    end_column: int | None = None


@dataclass(frozen=True)
class Evidence:
    evidence_id: str
    evidence_type: str
    message: str
    locations: tuple[Location, ...]


@dataclass(frozen=True)
class Finding:
    finding_id: str
    provider_id: str
    provider_rule_id: str
    message: str
    evidence_ids: tuple[str, ...]
    locations: tuple[Location, ...]
    canonical_rule_id: str | None = "L9-PYTHON-BROAD-EXCEPT"
    severity: str | None = "informational"
    limitations: tuple[str, ...] = ()


@dataclass(frozen=True)
class Evaluation:
    content_sha256: str
    findings: tuple[Finding, ...] = ()
    evidence: tuple[Evidence, ...] = ()
    limitations: tuple[str, ...] = ()
    complete: bool = True
    path: str = "app.py"
    ruleset: str = "l9-baseline"
    # Packaged rules the SDK reports as run (l9_ci.evaluation schema 1.1.0);
    # empty stands for an SDK that does not list them.
    evaluated_rules: tuple[Any, ...] = ()


@dataclass(frozen=True)
class EvaluatedRule:
    canonical_rule_id: str
    provider_rule_id: str


class Refused(Exception):
    pass


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def broad_except(text: str) -> Evaluation:
    location = Location(
        "app.py", start_line=3, start_column=1, end_line=3, end_column=8
    )
    return Evaluation(
        content_sha256=sha(text),
        findings=(
            Finding(
                finding_id="finding_1",
                provider_id="semgrep",
                provider_rule_id="l9.baseline.python.broad-except",
                message="Broad exception handler.",
                evidence_ids=("evidence_1",),
                locations=(location,),
            ),
        ),
        evidence=(
            Evidence(
                evidence_id="evidence_1",
                evidence_type="semgrep_match",
                message="except: catches everything",
                locations=(location,),
            ),
        ),
    )


@dataclass
class FakeSDK:
    """Records calls; ``respond`` builds the evaluation for (path, text)."""

    respond: Any = broad_except
    calls: list[tuple[str, str, str]] = field(default_factory=list)
    threads: list[str] = field(default_factory=list)

    def module(self) -> types.ModuleType:
        module = types.ModuleType("l9_ci.evaluation")
        module.SOURCE_EVALUATION_PROTOCOL = "l9.source-evaluation"  # type: ignore[attr-defined]
        module.SOURCE_EVALUATION_SCHEMA_VERSION = "1.0.0"  # type: ignore[attr-defined]
        module.SourceEvaluationError = Refused  # type: ignore[attr-defined]

        def evaluate_source(path: str, content: str, ruleset: str, **_: Any) -> Any:
            self.calls.append((path, content, ruleset))
            self.threads.append(threading.current_thread().name)
            return self.respond(content)

        module.evaluate_source = evaluate_source  # type: ignore[attr-defined]
        return module

    def probe(self) -> EvaluatorProbe:
        module = self.module()
        return probe_source_evaluator(lambda name: module)


async def opened(sdk: FakeSDK, text: str = TEXT) -> SourceEvaluatorSession:
    session = SourceEvaluatorSession(sdk.probe())
    await session.open_workspace(workspace_id=WORKSPACE, pack=PACK)
    await session.open_document(
        workspace_id=WORKSPACE,
        document_id=DOCUMENT,
        uri=URI,
        language_id="python",
        version=1,
        text=text,
    )
    return session


async def evaluate(session: SourceEvaluatorSession, version: int = 1) -> Any:
    return await session.evaluate_document(
        workspace_id=WORKSPACE,
        document_id=DOCUMENT,
        version=version,
        pack=PACK,
        cancellation=CancellationToken(),
    )


def test_adapter_is_an_analysis_session() -> None:
    assert isinstance(SourceEvaluatorSession(FakeSDK().probe()), AnalysisSession)


async def test_projection_validates_against_the_consumer_schema() -> None:
    sdk = FakeSDK()
    result = await evaluate(await opened(sdk))
    assert result.complete is True
    validator = SchemaValidator(SCHEMA)
    assert len(result.findings) == 1
    for finding in result.findings:
        validator.validate(finding)
    finding = result.findings[0]
    assert finding["canonical_rule_id"] == "L9-PYTHON-BROAD-EXCEPT"
    assert finding["severity"] == "info"
    # 1-based SDK line 3, column 1 -> 0-based line 2, character 0.
    assert finding["source_location"] == {
        "document_identity": DOCUMENT,
        "uri": URI,
        "start_line": 2,
        "start_character": 0,
        "end_line": 2,
        "end_character": 7,
    }
    assert [item["evidence_id"] for item in finding["evidence"]] == ["evidence_1"]
    assert sdk.calls == [("app.py", TEXT, "l9-baseline")]


async def test_evaluation_runs_on_a_worker_thread() -> None:
    sdk = FakeSDK()
    await evaluate(await opened(sdk))
    assert sdk.threads and sdk.threads[0] != threading.main_thread().name


async def test_result_for_an_advanced_version_is_dropped() -> None:
    sdk = FakeSDK()
    session = await opened(sdk)

    def advance_then_answer(text: str) -> Evaluation:
        # The document moves on while the SDK evaluates version 1.
        session._documents[(WORKSPACE, DOCUMENT)].version = 2
        return broad_except(text)

    sdk.respond = advance_then_answer
    with pytest.raises(StaleAnalysisResultError):
        await evaluate(session)


async def test_result_for_other_content_is_dropped() -> None:
    sdk = FakeSDK(respond=lambda text: broad_except(text + "# changed\n"))
    with pytest.raises(StaleAnalysisResultError):
        await evaluate(await opened(sdk))


async def test_request_for_an_older_version_is_refused() -> None:
    sdk = FakeSDK()
    session = await opened(sdk)
    await session.update_document(
        workspace_id=WORKSPACE, document_id=DOCUMENT, version=2, text=TEXT + "\n"
    )
    with pytest.raises(StaleAnalysisResultError):
        await evaluate(session, version=1)
    assert sdk.calls == []


async def test_cancellation_drops_the_result() -> None:
    release = threading.Event()
    started = threading.Event()

    def slow(text: str) -> Evaluation:
        started.set()
        release.wait(timeout=10)
        return broad_except(text)

    sdk = FakeSDK(respond=slow)
    session = await opened(sdk)
    token = CancellationToken()
    task = asyncio.ensure_future(
        session.evaluate_document(
            workspace_id=WORKSPACE,
            document_id=DOCUMENT,
            version=1,
            pack=PACK,
            cancellation=token,
        )
    )
    await asyncio.to_thread(started.wait, 10)
    token.cancel("document_updated")
    try:
        with pytest.raises(AnalysisCancelledError):
            await task
    finally:
        release.set()


async def test_incomplete_with_no_findings_is_never_clean() -> None:
    sdk = FakeSDK(
        respond=lambda text: Evaluation(
            content_sha256=sha(text),
            complete=False,
            limitations=("semgrep: executable not found",),
        )
    )
    result = await evaluate(await opened(sdk))
    assert result.complete is False
    assert result.findings == ()
    assert "semgrep: executable not found" in result.limitations


async def test_runtime_marks_an_incomplete_sdk_result_incomplete() -> None:
    sdk = FakeSDK(
        respond=lambda text: Evaluation(content_sha256=sha(text), complete=False)
    )
    runtime = IncrementalAnalysisRuntime(SourceEvaluatorSession(sdk.probe()))
    workspace = await runtime.open_workspace(workspace_uri="file:///repo", pack=PACK)
    document = await runtime.open_document(
        workspace_id=workspace["workspace_id"],
        uri=URI,
        language_id="python",
        version=1,
        text=TEXT,
    )
    result = await runtime.evaluate_document(
        workspace_id=workspace["workspace_id"],
        document_id=document["document_id"],
    )
    await runtime.shutdown()
    assert result["status"] == "incomplete"
    assert result["findings"] == []
    assert result["limitations"]


async def test_sdk_refusal_is_incomplete_not_clean() -> None:
    def refuse(text: str) -> Evaluation:
        raise Refused("unsupported language for path document")

    result = await evaluate(await opened(FakeSDK(respond=refuse)))
    assert result.complete is False
    assert result.findings == ()


async def test_unprojectable_findings_are_dropped_with_a_limitation() -> None:
    def unattributed(text: str) -> Evaluation:
        evaluation = broad_except(text)
        finding = evaluation.findings[0]
        return Evaluation(
            content_sha256=evaluation.content_sha256,
            findings=(
                Finding(**{**finding.__dict__, "canonical_rule_id": None}),
                Finding(
                    **{
                        **finding.__dict__,
                        "finding_id": "finding_2",
                        "evidence_ids": ("evidence_missing",),
                    }
                ),
            ),
            evidence=evaluation.evidence,
        )

    result = await evaluate(await opened(FakeSDK(respond=unattributed)))
    assert result.findings == ()
    assert any("no canonical rule id" in item for item in result.limitations)
    assert any("unknown evidence" in item for item in result.limitations)


async def test_incompatible_pack_identity_is_a_named_limitation() -> None:
    """D14: an Intelligence pack id (pack_<64 hex>) is not a PackRuleset id."""
    sdk = FakeSDK()
    result = await evaluate(await opened(sdk))
    assert result.complete is True
    assert len(result.findings) == 1
    assert any(
        PACK.pack_id in item
        and "not executable: pack identity incompatible, D14" in item
        for item in result.limitations
    )


async def test_no_active_pack_is_baseline_only_not_d14() -> None:
    """The no-pack placeholder is not a pack: no D14, still a limitation."""
    bootstrap = PackContext(
        **{
            **PACK.__dict__,
            "pack_id": UNCONFIGURED_PACK_ID,
            "pack_version": UNCONFIGURED_PACK_VERSION,
        }
    )
    session = await opened(FakeSDK())
    result = await session.evaluate_document(
        workspace_id=WORKSPACE,
        document_id=DOCUMENT,
        version=1,
        pack=bootstrap,
        cancellation=CancellationToken(),
    )
    assert result.limitations == (NO_ACTIVE_PACK,)
    assert not any("D14" in item for item in result.limitations)


async def test_a_real_pack_with_the_unconfigured_version_still_names_d14() -> None:
    """Only the exact placeholder identity is exempt from D14."""
    pack = PackContext(**{**PACK.__dict__, "pack_version": UNCONFIGURED_PACK_VERSION})
    session = await opened(FakeSDK())
    result = await session.evaluate_document(
        workspace_id=WORKSPACE,
        document_id=DOCUMENT,
        version=1,
        pack=pack,
        cancellation=CancellationToken(),
    )
    assert any("D14" in item for item in result.limitations)


async def test_pack_without_semgrep_rules_is_a_limitation_not_a_failure() -> None:
    pack = PackContext(**{**PACK.__dict__, "pack_id": "l9-defense"})
    sdk = FakeSDK()
    session = await opened(sdk)
    result = await session.evaluate_document(
        workspace_id=WORKSPACE,
        document_id=DOCUMENT,
        version=1,
        pack=pack,
        cancellation=CancellationToken(),
    )
    assert result.complete is True
    assert any(
        "l9-defense" in item and "no Semgrep-kind rules" in item
        for item in result.limitations
    )


def test_missing_sdk_fails_closed() -> None:
    def missing(name: str) -> types.ModuleType:
        raise ModuleNotFoundError(name)

    probe = probe_source_evaluator(missing)
    assert probe.available is False
    runtime = build_default_runtime(probe)
    assert isinstance(runtime.sdk, UnavailableAnalysisSession)
    capabilities = phase_capabilities(probe)
    inactive = capabilities["input_status"]["inactive"]
    assert [entry["contract"] for entry in inactive] == ["l9.sdk-finding/v1"]


@pytest.mark.parametrize(
    ("protocol", "version"),
    [
        ("l9.something-else", "1.0.0"),
        ("l9.source-evaluation", "2.0.0"),
        ("l9.source-evaluation", None),
    ],
)
def test_incompatible_sdk_fails_closed(protocol: str, version: str | None) -> None:
    module = FakeSDK().module()
    module.SOURCE_EVALUATION_PROTOCOL = protocol  # type: ignore[attr-defined]
    module.SOURCE_EVALUATION_SCHEMA_VERSION = version  # type: ignore[attr-defined]
    probe = probe_source_evaluator(lambda name: module)
    assert probe.available is False
    assert isinstance(build_default_runtime(probe).sdk, UnavailableAnalysisSession)


def test_compatible_sdk_flips_the_capability_active() -> None:
    probe = FakeSDK().probe()
    assert isinstance(build_default_runtime(probe).sdk, SourceEvaluatorSession)
    status = phase_capabilities(probe)["input_status"]
    assert "l9.sdk-finding/v1" in {entry["contract"] for entry in status["active"]}
    assert status["inactive"] == []


def test_sdk_binding_gets_its_own_budget() -> None:
    """15 s for the SDK evaluator; the fail-closed path keeps 5 s."""
    from l9_debt_lsp.analysis.latency import (
        EVALUATION_TIMEOUT_MS,
        SDK_EVALUATION_TIMEOUT_MS,
    )

    assert SDK_EVALUATION_TIMEOUT_MS == 15000.0
    assert EVALUATION_TIMEOUT_MS == 5000.0
    bound = build_default_runtime(FakeSDK().probe())
    assert bound.timeout_ms == SDK_EVALUATION_TIMEOUT_MS
    assert bound.scheduler._timeout_seconds == 15.0
    unavailable = build_default_runtime(EvaluatorProbe(False, "not installed"))
    assert unavailable.timeout_ms == EVALUATION_TIMEOUT_MS
    assert unavailable.scheduler._timeout_seconds == 5.0


async def test_sdk_is_asked_to_finish_inside_the_budget() -> None:
    seen: dict[str, Any] = {}
    module = FakeSDK().module()
    inner = module.evaluate_source

    def recording(path: str, content: str, ruleset: str, **kwargs: Any) -> Any:
        seen.update(kwargs)
        return inner(path, content, ruleset, **kwargs)

    module.evaluate_source = recording  # type: ignore[attr-defined]
    session = SourceEvaluatorSession(probe_source_evaluator(lambda name: module))
    await session.open_workspace(workspace_id=WORKSPACE, pack=PACK)
    await session.open_document(
        workspace_id=WORKSPACE,
        document_id=DOCUMENT,
        uri=URI,
        language_id="python",
        version=1,
        text=TEXT,
    )
    await evaluate(session)
    assert seen["timeout_seconds"] < 15


async def test_abandoned_sdk_workers_stay_bounded() -> None:
    """Cancelled requests keep their SDK worker counted until it finishes.

    The worker thread cannot be interrupted, so a cancelled request must not
    free its slot early: rapid edits must not stack Semgrep processes.
    """
    from l9_debt_lsp.analysis.sdk_session import MAX_SDK_WORKERS

    release = threading.Event()
    lock = threading.Lock()
    running = 0
    peak = 0

    def blocking(text: str) -> Evaluation:
        nonlocal running, peak
        with lock:
            running += 1
            peak = max(peak, running)
        release.wait(timeout=10)
        with lock:
            running -= 1
        return broad_except(text)

    sdk = FakeSDK(respond=blocking)
    runtime = IncrementalAnalysisRuntime(SourceEvaluatorSession(sdk.probe()))
    workspace = await runtime.open_workspace(workspace_uri="file:///repo", pack=PACK)
    document = await runtime.open_document(
        workspace_id=workspace["workspace_id"],
        uri=URI,
        language_id="python",
        version=1,
        text=TEXT,
    )
    tasks = []
    for version in range(1, 9):
        if version > 1:
            await runtime.update_document(
                workspace_id=workspace["workspace_id"],
                document_id=document["document_id"],
                version=version,
                text=TEXT + "#" * version,
            )
        tasks.append(
            asyncio.ensure_future(
                runtime.evaluate_document(
                    workspace_id=workspace["workspace_id"],
                    document_id=document["document_id"],
                )
            )
        )
        await asyncio.sleep(0.05)
    try:
        await asyncio.sleep(0.2)
        assert peak <= MAX_SDK_WORKERS
    finally:
        release.set()
        await asyncio.gather(*tasks, return_exceptions=True)
        await runtime.shutdown()
    assert peak <= MAX_SDK_WORKERS


# --- Auditor findings (CI-CONSTELLATION v4, lane LSP-SDK-BIND, PR #96; auditor-2)
# The builder never edits this block. Audit at 8ea25867 / 757dfaf7: the CTO
# scope and the PR body require the operator-decision D14 limitation on every
# evaluation ("every evaluation carries the limitation 'pack not executable:
# pack identity incompatible, D14'"). The adapter names D14 only when the
# pack_id fails the SDK PackRuleset pattern; a slug-form pack (l9-defense,
# l9-debt) gets "no Semgrep-kind rules" with no D14 entry, although pack
# identity is undecided (D14 pending) for every pack. Measured with the real
# pinned SDK (a187568) and Semgrep 1.186.0: pack l9-debt evaluated
# complete=True with no D14 limitation.


async def test_audit_d14_limitation_is_on_every_evaluation() -> None:
    for pack_id in (PACK.pack_id, "l9-defense", "l9-debt"):
        pack = PackContext(**{**PACK.__dict__, "pack_id": pack_id})
        session = await opened(FakeSDK())
        result = await session.evaluate_document(
            workspace_id=WORKSPACE,
            document_id=DOCUMENT,
            version=1,
            pack=pack,
            cancellation=CancellationToken(),
        )
        assert any("D14" in item for item in result.limitations), (
            pack_id,
            result.limitations,
        )
