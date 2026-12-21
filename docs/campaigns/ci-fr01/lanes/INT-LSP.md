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

## UPDATE 2026-12-19 — external-pack mode and paired cases

The Editor Prevention Witness (`tests/witness/test_editor_prevention_witness.py`,
helpers in `tests/witness/pack_source.py`, fast checks in
`tests/runtime/test_witness_pack_source.py`) now has two additions. The
committed record above is the earlier `v1` shape; records written from now on
are `l9.lsp-editor-prevention-witness/v2`.

- **External-pack mode.** With `L9_LSP_WITNESS_PACK_MANIFEST`,
  `L9_LSP_WITNESS_PACK_ARCHIVE` and `L9_LSP_WITNESS_PACK_PUBLIC_KEY` all set,
  the witness runs against that pack instead of the one it constructs. The key
  is base64 of the 32 raw Ed25519 bytes (the manifest `public_key` form); the
  trust registry the witness writes holds that key alone. Setting only some of
  the three, a manifest signed by another key, or a pack that does not carry
  `L9-PYTHON-BROAD-EXCEPT` fails the witness; none of them skips or falls back.
  `L9_LSP_WITNESS_PACK_ORIGIN` is an optional label recorded as declared, not
  verified. With none set the witness is the self-built pack, as before.
- **The record names its pack source.** `pack.source` is `self_built` or
  `external`, with the pack id, version, manifest and archive digests and
  signer key id, so a record cannot present a constructed pack as a learned
  one.
- **Paired cases.** Four editor sessions run for either source: pack ON /
  pack OFF (nothing activated, the `bootstrap_pack()` placeholder) by bad /
  corrected source (the bare `except:` narrowed to `except ValueError:`). All
  four outcomes are in the record under `cases`.
- **Dispatch.** `editor-witness.yml` takes optional `workflow_dispatch` inputs
  `defense_release_tag` and `defense_pack_public_key` (both or neither) and
  downloads `publication-manifest.json` and the archive it names from that
  `Quantum-L9/l9-ci-debt-intelligence` release. The release has no key asset,
  and the key embedded in the manifest cannot vouch for itself, so the key is
  an input. Pull-request and push runs are unchanged.

What the paired cases showed (Python 3.12.3, l9-ci 2.4.0, Semgrep 1.186.0;
same result for the self-built pack and for the test-only frozen pack of
`tests/fixtures/packs/test-only-frozen` in external mode):

| | bad source | corrected source |
|---|---|---|
| pack ON | `L9-PYTHON-BROAD-EXCEPT`, attributed to the pack | no rule diagnostic; published as `l9.analysis.incomplete` (the reference is confirmed only by a finding, `analysis/sdk_session.py` `_unconfirmed_references`) |
| pack OFF | `L9-PYTHON-BROAD-EXCEPT`, attributed to the placeholder `pack_000…0` / `unconfigured`, plus `l9.analysis.incomplete` (D14) | no rule diagnostic; `l9.analysis.incomplete` (D14) |

So `pack_effect.effect` is `attribution_only`: the server evaluates the SDK's
packaged `l9-baseline` profile whatever pack is active (SDK ADR 0026 decision
2a), and for a `semgrep_reference` to a rule that profile already packages the
pack changes whose finding it is, not whether the pattern is flagged. The
witness proves delivery and attribution of a pack. It does not prove that a
pack causes a detection.

**Learned-rule prevention remains unproven.** No learned production pack
exists: `Quantum-L9/l9-ci-debt-intelligence` has no `defense-v*` release
(checked 2026-12-19), so the dispatch path has never run against a real
release, and the only non-self-built pack witnessed is the test-only frozen
fixture.
