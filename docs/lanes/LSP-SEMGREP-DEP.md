# LSP-SEMGREP-DEP — make the Semgrep dependency explicit or fail closed

Campaign CI-CONSTELLATION-OPERATIONAL-CONVERGENCE v4, amendment A3. Opened from
the E2E-EDITOR-SDK residual (2026-12-09 02:52Z): "declare it, or fail closed
with a clear message".

## EVIDENCE

- Four independent E2E runs on LSP main (a8cd17b2, then 8c3f5d4c) with SDK
  3595cfa7 found Semgrep 1.186.0 on the host PATH.
- Neither the LSP nor the SDK package installs Semgrep. A host without Semgrep
  was never tested (NOT_RUN).
- The SDK source evaluator runs the packaged Semgrep profile; see
  `src/l9_debt_lsp/runtime/capabilities.py:39-40` and
  `src/l9_debt_lsp/analysis/sdk_session.py`.

## COLLISION GUARD

- Open PR #101 belongs to another campaign and is read-only (FW-D10). It
  touches `src/l9_debt_lsp/analysis/{models,pack_references,sdk_session}.py`,
  `src/l9_debt_lsp/contracts/{compatibility,descriptor}.py`,
  `src/l9_debt_lsp/runtime/analysis_service.py`, `schemas/lsp/*` and
  `tests/analysis/test_semgrep_reference.py`. Do not edit those files.
  - If the right fix needs one of them, write a CTO-QUESTION naming the file
    and why. Keep investigating, but do not edit it.
- `pyproject.toml` and `uv.lock` are owned by PR #100 (LSP-MYPY-BLOCK). If
  needed, base the branch on main after #100 merges.

## SPEC

Acceptance criteria:

- First observe, and record in the PR, what the installed LSP with the SDK does
  today over stdio when `semgrep` is NOT on PATH: what it publishes, what
  `l9/health` reports, and whether any publication reads as clean. Do this in
  a fresh venv from an empty temp directory, with PATH stripped of Semgrep.
- Then exactly one of the two outcomes, as a recorded lane-local decision with
  its reason:
  - (a) Semgrep is declared as an installable dependency, pinned to the
    version the SDK supports, so a fresh `pip install` of the LSP provides a
    working `semgrep`.
  - (b) A missing Semgrep fails closed. Every publication for an analysed
    document carries an `l9.analysis.incomplete`-class limitation that names
    Semgrep as missing. `l9/health` names it too. No publication is ever empty
    or clean while Semgrep is absent.
- A regression test proves the chosen behaviour with Semgrep absent: it fails
  on main and passes on the head. It drives the real server path with no fake
  AnalysisSession. If the SDK evaluator itself must be the boundary, use the
  same SDK-evaluator stand-in convention the runtime tests already use and say
  so. Show red on base and green on head.
- With Semgrep present, the existing behaviour is unchanged and existing tests
  stay green. No test is skipped or weakened.

Write paths: `src/l9_debt_lsp/runtime/` (except `analysis_service.py`),
`src/l9_debt_lsp/analysis/` (except `models.py`, `pack_references.py`,
`sdk_session.py`), `pyproject.toml` and `uv.lock` (only after #100 merged),
`tests/runtime/`, `tests/analysis/` (new files only), this file.

## OBSERVATION (base main 4f3f346, before the change)

Fresh Python 3.12 venv, `pip install` of the LSP checkout (resolves l9-ci 2.1.0
at SDK 3595cfa7; no `semgrep` executable is installed), server started over
stdio from an empty temp directory with every PATH entry holding `semgrep`
removed, `didOpen` of a Python document containing a bare `except:`.

- Publication: one diagnostic, `l9.analysis.incomplete` (severity 2), message
  naming D14 and the SDK's own text `Semgrep is not installed: no `semgrep`
  executable on PATH`. The `L9-PYTHON-BROAD-EXCEPT` finding present with
  Semgrep on PATH is absent. The publication did not read as clean, but only
  because the SDK reports the scanner failure as an incomplete evaluation; the
  LSP itself made no such guarantee.
- `l9/health`: `status: degraded`, limitations only
  `["No active defense pack is configured."]`. Semgrep was not named; with an
  active pack configured the same host would have reported `healthy`.
- `l9/serverCapabilities`: `l9.sdk-finding/v1` listed active; no limitation
  named Semgrep.

## DECISION: outcome (b), fail closed

Reasons:

1. The supported Semgrep version is owned by the SDK as a range
   (`l9_ci.providers.semgrep.versioning.DEFAULT_SEMGREP_VERSION_POLICY`:
   `>=1.100.0,<2.0.0`), and the SDK declares no Semgrep dependency. Pinning a
   Semgrep package in the LSP would make the LSP a second owner of that scanner
   contract (L9-OWNER-001) and drift from the SDK's range.
2. Outcome (b) needs no change to `pyproject.toml` / `uv.lock` and keeps the
   editor install unchanged on hosts that already provide Semgrep.

## CHANGE

- `src/l9_debt_lsp/runtime/scanner.py`: the single LSP-side probe
  (`shutil.which("semgrep")`, evaluated per call) and the limitation text.
- `src/l9_debt_lsp/runtime/diagnostic_service.py`: when Semgrep is absent, a
  `complete` analysis is published as `incomplete` and every analysis carries
  the Semgrep limitation, so the builder always emits
  `l9.analysis.incomplete` naming Semgrep.
- `src/l9_debt_lsp/runtime/health.py`: `l9/health` names Semgrep and is
  `degraded` when it is absent.
- `src/l9_debt_lsp/runtime/capabilities.py`: `l9/serverCapabilities` names
  Semgrep in its limitations when it is absent.

The probe checks presence only; an unsupported Semgrep version remains the
SDK's verdict, reported as an incomplete evaluation.

## TESTS

`tests/runtime/test_semgrep_absent.py` drives the real server process over
stdio with PATH stripped of Semgrep. The SDK evaluator is the boundary and
uses the existing stand-in `l9_ci.evaluation` convention from
`tests/runtime/test_publish_over_jsonrpc.py`; for a clean document the
stand-in returns a complete, finding-free evaluation, so the guarantee under
test is the LSP's own. A present-Semgrep case puts a stand-in `semgrep`
executable on PATH and checks nothing names it missing.

`tests/runtime/test_runtime_services.py::test_runtime_health_is_healthy_with_active_pack`
now pins Semgrep present through the new `which` parameter: healthy requires
every dependency, and the assertion must not depend on the host PATH. Its
assertions are unchanged.
