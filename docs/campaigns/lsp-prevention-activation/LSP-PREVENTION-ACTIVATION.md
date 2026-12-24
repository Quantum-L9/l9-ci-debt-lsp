# LSP-PREVENTION-ACTIVATION — lane spec, L0 census and completion matrix

Ledger L-4 (CC-LAUNCH-LSP). Mesh lanes U6 (original L0, L2–L5; Q01–Q10) and the
LSP side of U7 (original L6; Q11–Q13), plus Q13–Q15 where they apply.

## Authority

Read these files; this spec does not restate them.

| Mandate | Path (Quantum-L9/Cursor-Governance, main) | sha256 |
|---|---|---|
| CI Learning and Prevention Leverage Mesh (controls) | `docs/campaigns/ci-learning-mesh/CI-LEARNING-PREVENTION-MESH-MANDATE.md` | `d3e0b7b5b28a24053f6ca70b607c1a878acd5a22e545463837038f73988b006f` |
| LSP Prevention Activation (its Appendix A) | `docs/campaigns/ci-learning-mesh/LSP-PREVENTION-ACTIVATION-MANDATE.md` | `28c37a6c325511069ff8525a849a95da038bdb4c511e80179e8af6035e6ac4a9` |

CTO DIRECTIVE CC-18 narrowed the scope:
- Original L1 (corpus to Defense Pack) belongs to INTEL-LEARNING (mesh U1, U4, U5).
- `l9-ci-debt-intelligence` is read-only for this lane.
- Witnesses that need a learned pack (Q01, Q04 pack-backed, Q11, Q12) wait on U5.

Writable here: this repository, plus these Cursor-Governance paths:
- `environment/ide/extensions.core.json`, `ops/scripts/adapters/cursor.sh` and the IDE managed settings;
- `environment/agents/adapters/claude-code/plugins.desired.json`, `ops/scripts/claude_projection.py` and `ops/scripts/setup_claude_code_plugins.sh`;
- `environment/agents/adapters/claude-code/hooks/ci_parity_posttool.py` and `ops/ci_parity/*`.

## L0 census (2026-12-21, read-only, re-observed)

A dated baseline from before the work below. §7 holds the current state.

| Subject | Observed | Classification |
|---|---|---|
| LSP main | `a3cff0d8`; `pyproject.toml` declares 1.1.0 and depends on `l9-ci-sdk@v2.4.0`. The resolved SDK in a fresh venv is `l9-ci` 2.4.0. | current |
| LSP release | `v1.1.0` (tag → `c7e0a474`) ships a wheel, an sdist, `l9-release.json` and `SHA256SUMS`. That tag pins SDK v2.3.0; main has v2.4.0 through Core's binding engine (#127). There is **no release from main yet**. | release lags main by the SDK binding and #129–#131 |
| VS Code extension | `vscode/` is `quantum-l9.l9-ci-debt` 0.2.0. Its selector covers python/yaml/toml plus `workspaceContains:.github/workflows/*`. No VSIX is in any release. | source only, not distributable |
| Headless entry point | The console scripts are `l9-debt-lsp` (the stdio server) and `l9-debt-lsp-contracts` (pack/telemetry lifecycle CLI). **No command analyzes a file.** | gap for hosted delivery (L5) |
| Baseline engine, hosted container | Fresh venv: Python 3.13.18, `l9-ci-debt-lsp` 1.1.0 from main, `l9-ci` 2.4.0, Semgrep 1.186.0. Over real stdio with no pack, a bare `except:` publishes `L9-PYTHON-BROAD-EXCEPT` (`provider_rule_id l9.baseline.python.broad-except`, `rule_pack_version unconfigured`) plus `l9.analysis.incomplete` naming the missing pack. 4.3 s cold, including server start. | baseline works and states its limitation |
| Defense packs | No pack published on any channel. The only `publish-defense-pack.yml` run (48408146939, 2026-12-09) failed, and no pack release or tag exists in `l9-ci-debt-intelligence`. | Q01 waits on U5 (INTEL-LEARNING) |
| Open draft lsp#130 | Witness external-pack mode, pack ON/OFF × bad/corrected. Green, clean. | carried here by cherry-pick (see below) |
| Open draft intel#181 | Incident-candidate CLI. | REPAIR-LOOP's (CC-18); not carried |
| Cursor-Governance @ `e4b6e5cf` | `extensions.core.json`, `plugins.desired.json`, `ops/ci_parity/*` and `ci_parity_posttool.py` all exist; none mentions this LSP. The observer's fast lanes are ruff, shellcheck, actionlint, zizmor, yamllint and biome. | wiring absent on every surface |

### Surfaces

| Surface | Delivery path (mandate §1) | Classification |
|---|---|---|
| Cursor Desktop | existing extension through the CG IDE adapter and managed settings | supported native; needs a VSIX release artifact (L2/L3). Qualification needs a desktop Cursor host, which this hosted session lacks: **externally blocked here**, routed to the CTO for an operator/agent with a desktop host |
| Claude Code terminal/local | native plugin `lspServers` declaration through CG plugin reconciliation | supported native. Qualification needs a local terminal session: **externally blocked here**, same routing |
| Hosted Claude Code | existing edit-scoped CI-parity observer, using the same engine through a stdio client of the real server | supported fallback; qualifiable in this session (Q08) |
| Cursor cloud/headless | — | not used by this campaign as far as observed; Q09 records that with evidence or names the owner |

### #130 reconciliation

- `be1c0de` and `06e9c8f` are cherry-picked (`-x`) onto `agent/lsp-prev/u6-l0-spec` from `a3cff0d8`. Both applied cleanly over #131.
- Local result: `tests/runtime/test_witness_pack_source.py` plus `tests/witness`, `L9_LSP_EDITOR_WITNESS=required`, real SDK and Semgrep: 20 passed.
- This PR supersedes lsp#130. The CTO closes the old draft.

## Plan, in mandate order

| WP | Repo / paths | What | Depends on |
|---|---|---|---|
| L0 | this file | census, surfaces, matrix | — |
| L5a | LSP `src/l9_debt_lsp/check.py`, a console script | The smallest owner-side headless adapter: a stdio client that starts the **real** `l9_debt_lsp.server`, opens the given files, and prints the server's own `publishDiagnostics` (canonical identity, pack lineage, limitations). It has no evaluator of its own. Timeout or a missing publication is reported incomplete, never clean. | — |
| L2 | LSP release + CG `ops/ci_parity/tools.yaml` | Release that includes L5a through Core's release engine (**founder approval needed**, CTO-QUESTION), then pin it in the CG tool manifest and install it with the existing idempotent `install.py` (`uv_tool`). | L5a, release approval |
| L5b | CG `ops/ci_parity/run.py`, `tools.yaml`, `ci_parity_posttool.py` | One fast lane `l9-debt-lsp` on admitted languages, inside the existing 12 s file timeout. Findings go to the agent as `additionalContext`. Fail-open; incompleteness is explicit. | L2 |
| L4 | CG `plugins.desired.json`, `claude_projection.py`, `setup_claude_code_plugins.sh` | A declarative LSP plugin naming the installed `l9-debt-lsp` executable, with extensions routed only to proven languages. Hosted marketplace skip is kept. | L2 |
| L3 | LSP release (VSIX) + CG `extensions.core.json`, `cursor.sh` | The VSIX as an immutable release asset, reconciled by the existing adapter. `l9CiDebt.server.pythonPath` resolves to the locked runtime. | L2 |
| L6 | LSP telemetry | Reuse the existing consent, spool and `telemetry-*` lifecycle. Enabling consent and the ingress secret need **founder approval**. | U5, approval |

## §7 completion matrix

Refreshed 2026-12-23, after the first defense pack was published.

Status values: PASS (with evidence and its limits), PARTIAL (the named part is
unproven), WAITING (named upstream), BLOCKED (owner and smallest unblocker), OPEN.

Evidence sources:

- **Direct** — run for this refresh on a hosted Claude Code container with the
  runtime Cursor-Governance installs: LSP 1.3.1 (`f867743`), SDK 2.5.0,
  Semgrep 1.186.0. The pack was the real `defense-v0.1.0-exp.1`
  (`pack_79bd41aba5ad…`, channel `experimental`, one rule,
  `L9-PYTHON-BROAD-EXCEPT`), in a separate state root whose telemetry was never
  granted, so no test edit was reported as a real outcome.
- **Loop campaign** — `l9-ci-debt-intelligence`
  `docs/campaigns/ci-intelligence-loop-convergence-01/README.md` ("Production
  cycle, 2026-12-23"). Cited, not re-run here.

| ID | Status | Evidence, limits, owner |
|---|---|---|
| L0 | PASS | this file |
| L1 | moved | INTEL-LEARNING (CC-18) |
| L2 | PASS | Cursor-Governance installs the release that Core's binding engine pins (Cursor-Governance #2288; 1.2.0 by #2292, 1.3.1 by #2318) |
| L3 | BLOCKED | No VSIX is published: Core's `l9.release/v1` contract admits no extra asset. Then a desktop Cursor host. Owners: Core for the asset, the founder for the host |
| L4 | BLOCKED for qualification | Built and merged (Cursor-Governance #2273). Install, idempotent rerun and stepping aside for another `.py` server were run with the real CLI in a throwaway home. Needs Q07 |
| L5 | PASS | L5a #133, L5b Cursor-Governance #2270; pack provisioning Cursor-Governance #2285 |
| L6 | PASS | Consent and delivery wired (Cursor-Governance #2315, founder decision D4), consent only while a published pack is active. See Q11 |
| Q01 | PASS | Loop campaign: corpus read back at 348 records, pack published by run 51213335868. Direct: the released `verification.json` says `valid`, and the LSP accepted the signature with the vault's publisher key. Limit: one rule |
| Q02 | PASS | Direct: SessionStart installed the exact pinned revision with no manual step. With Semgrep off PATH the result is `l9.analysis.incomplete`, not clean. An SDK outside the pack's range is refused (#138, `tests/contracts/test_compatibility.py`) |
| Q03 | PASS | Direct, real pack: refused with no trust registry, with a tampered archive and with a bad signature; accepted with the publisher key; a refused activation left the active pack in place. Rollback, retirement and recovery: `tests/packs` and `tests/security`, 49 passed. Limit: rollback has not been run between two published packs, because only one exists |
| Q04 | PASS | Direct, see the table below. Limit: the pack changes attribution, not detection. The SDK baseline already flags this rule |
| Q05 | PASS | `tests/concurrency` and `tests/resilience`, 5 passed. An unsupported file reports `unsupported`. The lane is silent where the native plugin delivers (Cursor-Governance `tests/ops/ci_parity/test_lsp_plugin.py`) |
| Q06 | BLOCKED | L3, then a desktop Cursor host. Owner: the founder |
| Q07 | BLOCKED | A local Claude terminal. Owner: the founder. Steps below |
| Q08 | PASS | Loop campaign, step 10: an agent told nothing about the pack wrote `except Exception`, the observer named the rule, the agent narrowed it and the next check was silent. Direct: marketplace skip still set, native plugin skipped, no CI-parity job in `make pr`. Limit: one prompted edit on a scratch file, not ordinary work |
| Q09 | BLOCKED | No Cursor cloud or headless use was observed, and none can be ruled out from here. Unblocker: the founder says whether it is used |
| Q10 | PARTIAL | Direct: SessionStart installed the runtime and activated the pack unaided. A repeat took 0.08 s (runtime) and 0.9 s (pack), reinstalled nothing and added no activation; the observer is registered once. Unproven: isolation between concurrent worktrees |
| Q11 | PASS | Loop campaign: a real event from the published pack was accepted by production ingress (HTTP 201) and the corpus went from 348 to 349 records. Duplicate (200) and wrong bearer (401) were shown in its rehearsal, not in production. Direct: without the organization policy, consent is `not_granted` and nothing is persisted. `tests/telemetry` and `tests/privacy`, 53 passed |
| Q12 | WAITING | Needs more outcomes. The rehearsal's effectiveness report says `insufficient_evidence` (1 of 20). Limit: the event records that a warning was shown, not that it was acted on (loop campaign F05) |
| Q13 | PARTIAL | Direct: one Python edit, 5 interleaved runs, median 4.53 s with the lane (4.50–4.68) and 0.01 s without it. No whole-tree run and nothing added to `make pr`. Unproven: work avoided |
| Q14 | PARTIAL | Each change passed its repository's CI at its exact head. Not claimed: an independent Harness or Assurance verdict on this lane |
| Q15 | PARTIAL | No change to State, Memory, the PR path, the hook template or signing keys was made by this lane's PRs. One existing SessionStart script gained a detached step (Cursor-Governance #2285). Self-reported; no independent review |

### Changes since the refresh, 2026-12-24

These replace the rows above where they differ.

| ID | Status | What changed |
|---|---|---|
| L3, Q06 | NOT RUN, out of scope | Founder, 2026-12-24: "skip this focus on Claude Code only for now". No VSIX is published and no Cursor host was used |
| L4, Q07 | NOT RUN, out of scope | Same decision: a local Claude terminal was not qualified. The steps below still apply |
| Q02 | PASS | A session whose pack install failed kept the failure for six hours. Cursor-Governance #2340 retries it after five minutes and at every SessionStart |
| Q08 | PASS | Repeated in a hosted session with the published pack: `except Exception:` was reported right after the write, and `except OSError:` was not. The report is on the `try` statement, where the SDK rule is anchored. Limit unchanged: a scratch file, not ordinary work |
| Q12 | WAITING | 1.4.0 emits `rule_outcome` / `finding_resolved` when a published finding is gone from the next complete analysis (#143). Intelligence counts it in a class of its own, never as prevented or accepted (`l9-ci-debt-intelligence` #215, ADR-INTEL-035). Still missing: delivered events are not retained, so no outcome is computed from production |

The warning stays advisory. Founder, 2026-12-24, on a defense-pack step in
`make pr`: "no, not now. Keep the edit-time warning. Ask again when a stable pack
has several rules and a measured false-positive rate."

### Q04 cases (direct)

| Case | Published by the server |
|---|---|
| No pack, bare `except:` | `L9-PYTHON-BROAD-EXCEPT` with pack `unconfigured`, plus `l9.analysis.incomplete` naming the missing pack |
| No pack, corrected | `l9.analysis.incomplete` only |
| Published pack, bare `except:` | `L9-PYTHON-BROAD-EXCEPT` attributed to `pack_79bd41aba5ad…` 0.1.0-exp.1 |
| Published pack, corrected | nothing: complete and clean |

### Q07 witness (founder's Claude terminal)

1. Start `claude` in any governed git repository. Then run
   `python3 ~/.cursor-governance/ops/ci_parity/lsp_plugin.py ensure --check --json`
   and keep the output. `native: true` means the plugin delivers; `conflicts`
   names another server that owns `.py`, and the observer delivers instead.
2. Ask Claude to create a scratch Python file containing a bare `except:`,
   without mentioning this check.
3. Record whether `L9-PYTHON-BROAD-EXCEPT` reaches Claude, whether Claude
   corrects it, and whether the diagnostic then clears.
4. Delete the scratch file; do not commit it.

A terminal follows the `stable` channel by default, so until a stable pack exists
the diagnostic comes from the SDK baseline and says that no pack is active.

### Q06 witness (founder's Cursor)

Waits on L3. With the extension installed, repeat steps 2 to 4 in Cursor's agent.
