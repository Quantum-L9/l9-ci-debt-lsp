# LSP-PREVENTION-ACTIVATION — lane spec, L0 census and completion matrix

Ledger L-4 (CC-LAUNCH-LSP). Mesh lanes U6 (original L0, L2–L5; Q01–Q10) and the
LSP side of U7 (original L6; Q11–Q13), plus Q13–Q15 where they apply.

## Authority

Read these files; this spec does not restate them.

| Mandate | Path (Quantum-L9/Cursor-Governance, branch `agent/cto-master/ci-learning-mesh-mandates` @ `6cb0f32`, then main) | sha256 |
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

Status values: PASS, SATISFIED (already, with evidence), WAITING (named upstream), BLOCKED (owner and smallest unblocker), OPEN.

| ID | Status | Evidence / owner / unblocker |
|---|---|---|
| L0 | PASS | this file |
| L1 | moved | INTEL-LEARNING (CC-18) |
| L2 | PASS | `v1.2.0` (2026-12-21) ships L5a and is the version Cursor-Governance installs; `v1.3.0` followed on 2026-12-22 |
| L3 | OPEN → BLOCKED for qualification | needs a desktop Cursor host |
| L4 | OPEN → BLOCKED for qualification | needs a local terminal host |
| L5 | OPEN | L5a in this lane, then L5b |
| L6 | WAITING | U5 pack only. Consent approved (founder decision D4, CI-INTELLIGENCE-LOOP-CONVERGENCE-01, 2026-12-22). The bearer exists: it is the vault's `L9_INTELLIGENCE_INGRESS_TOKEN`. Consent and delivery are wired in Cursor-Governance #2315, which grants consent only under a published pack |
| Q01 | WAITING | U5 (no published pack) |
| Q02 | OPEN | L2 |
| Q03 | OPEN | existing pack lifecycle tests plus an installed-runtime run |
| Q04 | baseline OPEN; pack-backed WAITING U5 | — |
| Q05 | OPEN | — |
| Q06 | BLOCKED | desktop Cursor host |
| Q07 | BLOCKED | local terminal host |
| Q08 | OPEN | L5b |
| Q09 | OPEN | — |
| Q10 | OPEN | — |
| Q11 | WAITING | U5 pack (approval given, see L6) |
| Q12 | WAITING | U5, U7 |
| Q13 | OPEN | — |
| Q14 | OPEN | per PR: CI |
| Q15 | OPEN | per PR: CI |
