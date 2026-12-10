# INT-LSP — defense-pack consumption end to end, with an editor prevention witness

Campaign FACTORY-RELIABILITY-01 (ci-fr01), lane INT-LSP. Built on main after
#79, #103 and #101 merged (base `ca4d7de`).

## OBJECTIVES

- End-to-end defense-pack consumption.
- A real editor prevention witness: an installed signed defense pack makes the
  LSP flag a known prevented pattern in an editor session over JSON-RPC, with
  installed-wheel evidence.

## FOLLOW-UPS FROM THE #101 AUDIT

- A post-activation `defense-pack.json` with `source_path` `"."` or `"./"`, or
  a rule missing `canonical_rule_id`, raises `IndexError` / `KeyError` in
  `pack_references.py:68-100`, and `resolve_pack_context` (`server.py:204-217`)
  catches only `RuntimeError`.
- No test discriminates the schema changes in `pack-descriptor.schema.json`,
  `runtime-rule.schema.json` and `contracts/descriptor.py`.
- `SUPPORTED_RULE_KINDS` is unreferenced.

## SPEC

1. `pack_references` and `resolve_pack_context` turn malformed
   post-activation pack data into a limitation instead of an `IndexError` or
   `KeyError`, with tests.
2. An installed-wheel JSON-RPC session with an installed signed defense pack
   reports a diagnostic for a known prevented pattern, recorded as the editor
   prevention witness.
3. Schema changes in the pack-descriptor and runtime-rule schemas each have a
   test that fails without them.
4. Required checks green before merge.

## RULES

`gh api` REST only; dedicated branch from fetched `origin/main`; publish only
through `PR_REMEDIATE=0 make pr` after `l4_local begin` and `authorize-release`
(separate calls); never import SDK internals; stay fail closed; never write
`Quantum-L9/.github`; never weaken tests; no secrets.

## DELIVERY

| Spec | Where | Evidence |
|---|---|---|
| 1 | `src/l9_debt_lsp/analysis/pack_references.py`, `src/l9_debt_lsp/server.py` | `tests/analysis/test_malformed_pack_state.py`: 18 tests, 11 fail on base `ca4d7de` (IndexError, JSONDecodeError, ValueError, SchemaValidationError escape) |
| 2 | `tests/witness/test_editor_prevention_witness.py`, `.github/workflows/editor-witness.yml` | `docs/campaigns/ci-fr01/evidence/INT-LSP-editor-prevention-witness.json` |
| 3 | `tests/contracts/test_rule_kinds.py`; `SUPPORTED_RULE_KINDS` now owns `ACCEPTED_RULE_KINDS` | removing `semgrep_reference` from each schema enum or the constant fails 1–2 tests |

## DECISIONS

- **Malformed state.** A rule row without a string `canonical_rule_id` and
  `candidate_id`, or with a `source_path` shorter than `rules/<name>`, is a
  limitation naming the row; the pack keeps its identity. An unreadable
  activation pointer serves the placeholder pack *with* a limitation ("the
  active defense pack could not be loaded"), never a silent clean
  configuration. `RuntimeError` (no active pack) keeps its old behaviour.
- **One owner of rule kinds.** `compatibility.ACCEPTED_RULE_KINDS` is
  `descriptor.SUPPORTED_RULE_KINDS`, so the constant is referenced and the two
  cannot drift (L9-OWNER-001).
- **Witness precondition.** The SDK needs Python >= 3.12 and runs Semgrep
  from PATH; the phase workflows run 3.11 without Semgrep. The witness skips
  there with the missing piece named, and the new `editor-witness` workflow
  runs it on 3.12 with Semgrep 1.186.0 and `L9_LSP_EDITOR_WITNESS=required`,
  where a missing precondition fails. Removal trigger for the skip: the phase
  workflows move to Python >= 3.12 with Semgrep installed.
- **No SDK internals.** The witness drives only the installed package's CLI
  and server; evaluation runs through `l9_ci.evaluation.evaluate_source`.
