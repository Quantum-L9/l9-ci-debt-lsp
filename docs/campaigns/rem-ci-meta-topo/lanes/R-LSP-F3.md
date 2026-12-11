# R-LSP-F3 — evidence fidelity: docs and artifacts that contradict the code (F3–F6)

Brief-SHA256: 826cb0e15254c56c6dceb9d6c85b233caa1ba9fe3ec6e3e043f1c3df77aa6159

- Lane: R-LSP, rows F3–F6, scoped in by CTO ANSWER [R-16] (evidence fidelity; one docs PR plus a
  direct `project_severity` test; a regenerated artifact only from the repository's own generator).
- Repository: `Quantum-L9/l9-ci-debt-lsp`. Base: `main` @ `14bb4013ee95a55cc4d686cd62fd05f3c973acfe`.
- Authority: coding-agent projection `l9.projection/coding-agent-execution@1`, bundle
  `acbd296b0714`.

## Findings (each verified against the code at base)

| Row | Stale claim | What the code does | Change |
|---|---|---|---|
| F3 | `docs/inputs-v0.1.md`: `l9.sdk-finding/v1` "Planned", "Nothing emits it"; the severity mapping is unresolved and "has to be published by the SDK's projection layer" | Since #96 the LSP binds `l9_ci.evaluation` and owns the projection (`src/l9_debt_lsp/analysis/sdk_projection.py`, SDK ADR 0026 decision 6); `phase_capabilities()` reports the input active when the evaluator probe succeeds; `SEVERITY_MAP` maps every SDK severity; no test imported `project_severity` | Status rewritten as conditionally active; the #43 analysis kept as history; the mapping published as a table; new `tests/analysis/test_sdk_projection_severity.py` pins the mapping and holds the doc table to the code |
| F4 | `README.md` lists "rule outcome" among the telemetry event classes; `ROADMAP.md` lists "evaluation outcomes" as implemented | `rule_outcome` is a schema-permitted event class (`schemas/lsp/telemetry-event.schema.json`), but no code path emits it and `capabilities.py` advertises `rule_outcomes: False` (#93) | Both entries state that the class is defined but not emitted |
| F5 | `README.md`: "Until a concrete public SDK binding is configured, evaluations return incomplete" | The binding exists (#96); incomplete is returned only where the evaluator is absent or incompatible, or Semgrep is absent (#105) | Sentence corrected |
| F6 | `VALIDATION_REPORT.json` (2026-07-18, 72 tests) is presented by README as the integrated-phase record | The repository has no generator for it (no script, Makefile or workflow writes it); the suite is now far larger | Artifact left byte-identical (no generator exists, so it is not hand-regenerated); README labels it a historical v1.0.0 record and points to CI for current status |

`MANIFEST.sha256` already disagrees with README.md and ROADMAP.md on main and nothing reads it;
it is a historical record of the v1.0.0 overwrite and is left unchanged.

## Acceptance (evidenced)

- `tests/analysis/test_sdk_projection_severity.py` at base `14bb401`: 1 failed
  (`test_inputs_doc_publishes_the_mapping_the_code_applies`: the doc publishes no mapping), 16
  passed; at head: 17 passed. The 16 base-passing cases are direct coverage of correct code (the
  mapping was right; it was unpinned).
- `ruff check` / `ruff format --check` clean; `tests/contracts`, `tests/architecture`,
  `tests/runtime`, `tests/analysis` pass in the locked dev environment except
  `test_mypy_gate[make check]`, which locally lints the untracked `.cursor/` wiring of the agent
  worktree (absent from a CI checkout; the same two cases passed in CI on #110).
- No code behaviour changed; no test weakened.

## Non-goals

- The SDK exact pin `pyyaml==6.0.3` (R-SDK, per [R-16]).
- Client-side telemetry in the VS Code extension (F7, missing implementation); operator-reserved
  effectiveness blockers (F8, F9).
