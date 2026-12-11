# LSP upstream inputs in constellation v0.1

## Active

| Contract | Producer | Status |
|---|---|---|
| `l9.debt-defense/v1` | `Quantum-L9/l9-ci-debt-intelligence` | Active |

Defense-pack consumption is the editor path in v0.1. This is the one
cross-repository contract pair in the constellation whose producer and consumer
schemas actually agree: `schemas/lsp/defense-pack-consumer.schema.json` is a
deliberately looser copy of the intelligence producer schema — consumer-looser
being the safe direction — with one field where it is stricter,
`SDK_contract_version`, and that value matches.

## Conditionally active: SDK findings

| Contract | Producer | Status |
|---|---|---|
| `l9.sdk-finding/v1` | `Quantum-L9/l9-ci-sdk` (via the LSP projection) | Active when the SDK source evaluator is installed and compatible; otherwise inactive |

Since #96 the LSP binds `AnalysisSession` to the SDK's public source evaluator
(`l9_ci.evaluation.evaluate_source`, `l9.source-evaluation` v1, SDK ADR 0026).
The SDK still emits `l9.finding-bundle/v1`, not `l9.sdk-finding/v1`; the LSP
owns the projection between them because it owns the target contract
(`src/l9_debt_lsp/analysis/sdk_projection.py`, SDK ADR 0026 decision 6).
`phase_capabilities()` reports the input as active only when
`probe_source_evaluator()` finds the evaluator, and as inactive (`planned`)
otherwise — for example on Python 3.11, where the SDK is not installed
(`src/l9_debt_lsp/runtime/capabilities.py`, asserted by
`tests/runtime/test_capabilities.py`). The SDK's own tokens are
`l9.finding-bundle/v1`, `l9.observation`, `l9.gate-result/v1`, and
`l9.agent-review-projection/v1`.

### History: why this was not a renaming exercise

When this input was declared inactive (#43) nothing emitted
`l9.sdk-finding/v1`, and the analysis below explained why activating it needed
an explicit projection contract. #96 supplied that projection on the LSP side;
the analysis is kept because the projection implements exactly these
differences.

Activating this seam needs an explicit projection contract, not a field map.
The shapes disagree structurally: this consumer requires `canonical_rule_id`
(optional in the SDK), a singular `source_location` carrying
`document_identity` with zero-based coordinates (the SDK has a `locations`
tuple with one-based lines), and `evidence` as objects with `kind` and
`summary` (the SDK carries `evidence_ids` strings).

The severity vocabularies barely intersect:

| | Values |
|---|---|
| This consumer accepts | `critical`, `error`, `warning`, `information`, `info`, `hint`, `unknown` |
| The SDK produces | `critical`, `high`, `medium`, `low`, `informational`, `unknown` |
| Common | `critical`, `unknown` |

Four of the six real SDK severities are invalid to this consumer. Mapping them
by coincidence of spelling would silently mis-rank findings, so the mapping had
to be published as an explicit, reviewed contract.

## The severity projection (published)

The mapping is published in code, as `SEVERITY_MAP` in
`src/l9_debt_lsp/analysis/sdk_projection.py`, and projected into an LSP
`DiagnosticSeverity` by `src/l9_debt_lsp/diagnostics/severity.py`:

| SDK severity (`l9_ci.contracts.Severity`) | Consumer severity (`l9.sdk-finding/v1`) | LSP `DiagnosticSeverity` |
|---|---|---|
| `critical` | `critical` | 1 (Error) |
| `high` | `error` | 1 (Error) |
| `medium` | `warning` | 2 (Warning) |
| `low` | `information` | 3 (Information) |
| `informational` | `info` | 3 (Information) |
| `unknown` | `unknown` | 2 (Warning) |

Any value outside the SDK vocabulary projects to `unknown`, never to a guessed
rank. The SDK's Semgrep provider maps Semgrep `ERROR` to `high`, `WARNING` to
`medium` and `INFO` / `INVENTORY` to `informational`, so a Semgrep `INFO` rule
such as `L9-PYTHON-BROAD-EXCEPT` is published at Information. The table is held
to the code by `tests/analysis/test_sdk_projection_severity.py`.

## Closing this

The second route named when this input was declared inactive — retargeting the
consumer onto `l9.finding-bundle/v1` — is what #96 did, by projecting that
bundle into `l9.sdk-finding/v1` inside the LSP. The input is active wherever
the SDK evaluator is available, and stays declared inactive elsewhere rather
than implying a live editor integration.
