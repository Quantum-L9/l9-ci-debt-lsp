# Changelog

Notable changes to `l9-ci-debt-lsp`. The release engine reads the section that
matches the version in `pyproject.toml`, so headings are versioned and dated
exactly.

## 1.5.0 - 2026-12-26

What an outcome event counts is corrected (ADR-LSP-026). No event schema, pack
protocol, command or result format changes.

### Telemetry

- `diagnostic_shown` is sent once per finding, when a publication first shows
  it. It was sent again for every publication, so an unrelated edit counted the
  same finding again. Counts from earlier versions are higher; `lsp_version`
  tells them apart.
- `l9-debt-lsp-check` can now report a corrected finding. Each check is a new
  server, so 1.4.0 could never see one from there. What a document last showed
  is kept, as ids and counts only, under `<state root>/outcome-baselines/`,
  under granted consent, for 30 days at most.
- A host that shows its reader only some lines names them in
  `L9_DEBT_LSP_VISIBLE_LINES`; a finding outside them is published but not
  counted as shown.
- `l9/telemetry/report` works over the wire. The server read the decoded
  parameters as a plain list and answered `ignored`, so an editor's dismissals,
  dispositions and quick-fix outcomes were never recorded.

## 1.4.0 - 2026-12-24

One feature since 1.3.1: the server reports a corrected finding. No schema,
contract or command changes.

### Telemetry

- The server now emits the declared `rule_outcome` event with outcome
  `finding_resolved` when a finding it published is gone from the next complete
  analysis of the same open document under the same pack, and advertises the
  `rule_outcomes` capability. Until now a corrected warning was only ever
  recorded as shown. Findings are counted per rule, because a finding id
  changes when the finding moves; the event names a finding id only when
  exactly the resolved findings' ids are gone. A closed document, an incomplete
  or limited analysis and a pack change report nothing. No schema or contract
  change; events are spooled only under granted consent.

### Documentation

- The prevention completion matrix is refreshed against the first published
  defense pack.

### Tests

- Three server tests that assert the no-active-pack behaviour now use an empty
  state root of their own. They read the machine's state root before, so they
  failed on a machine with an activated pack. No product change.

## 1.3.1 - 2026-12-22

One fix since 1.3.0. No contract, schema or command changes.

### Telemetry

- The server's own `l9.analysis.incomplete` note is no longer counted as a
  finding. It is still published to the editor. `diagnostic_shown`,
  `diagnostic_dismissed` and `false_positive_disposition` now skip it, whether
  the server emits the event or an editor reports it: the note names the active
  pack but no rule of it, so each one would have reported an exposure for a rule
  that does not exist. Events are spooled only under granted consent, which no
  installation has yet.

## 1.3.0 - 2026-12-22

Changes since 1.2.0. One tightening: a defense pack whose declared SDK range
excludes the installed `l9-ci` is now refused at `install-pack`, where it was
accepted before. No published pack exists, so no installed pack is affected.
The SDK pin moves to l9-ci 2.5.0 (#139), which is what makes the analysis
change below take effect.

### Pack compatibility

- A pack's declared SDK range is enforced. `evaluate_compatibility` (and so
  `install-pack` and `evaluate-compatibility`) adds the check
  `sdk_version_supported`: the installed `l9-ci` version must be inside the
  pack's `[minimum_version, maximum_version_exclusive)`. An absent SDK, an
  absent bound or an unreadable version is incompatible. The range was read
  from the pack before and never compared with anything.
- `.l9/compatibility-policy.yaml` lists `semgrep_reference` among the accepted
  rule kinds, which the code has accepted since #101.
- The fixture `tests/fixtures/packs/compatible-defense-pack.json` declared SDK
  `[0.1.0, 2.0.0)`, which excludes the SDK this repository pins. It now
  declares `[2.1.0, 3.0.0)`.

### Analysis

- A defense pack's `semgrep_reference` is confirmed executed when the SDK
  lists its rule in `SourceEvaluation.evaluated_rules` (`l9_ci.evaluation`
  schema 1.1.0, l9-ci 2.5.0), not only when a finding of that rule exists. A
  clean document under an active pack is then published as clean instead of
  `l9.analysis.incomplete`. With an SDK that lists nothing (l9-ci 2.4.0 and
  earlier) behaviour is unchanged and still fails closed.

### Removed

- `server/corpus_refresh.py`. It copied unsigned rules from a corpus directory
  around the signed defense pack, had no caller, and wrote the compiled-rules
  file `tests/architecture/test_serving_boundary.py` forbids.

## 1.2.0 - 2026-12-21

Changes since 1.1.0, all backward compatible. One console script is added, none
is removed, and no wire contract changes; the pack protocol and
`l9.telemetry-event/v1` are unchanged.

### Headless delivery

- `l9-debt-lsp-check` opens files in the real `l9_debt_lsp.server` over stdio
  and prints the diagnostics the server published, as `l9.lsp-check-result/v1`
  JSON. It is for hosts that do not start plugin language servers and evaluates
  nothing itself. A publication that does not arrive is reported `timeout`,
  never clean (#133).

### Analysis

- With no defense pack active, the limitation says so ("No defense pack is
  active; only the packaged SDK baseline profile was evaluated.") instead of
  reporting an incompatible pack identity (D14). An installed pack keeps the D14
  limitation (#134).
- An active pack that cannot be used (corrupt state on disk, or retired since it
  was activated) is named as the reason only the baseline ran. A pack retired
  after activation is no longer evaluated or attributed (#136).

### SDK binding and packaging

- The `l9-ci` SDK is bound to 2.4.0 (#127), and Core's engine may auto-merge this
  repository's pin bumps (#128). PyYAML is updated (#121).

### Verification

- The editor witness can run against an external published pack and pairs pack
  on/off with bad/corrected content (#132, carried from #130). No learned pack
  is published yet, so the learned-rule case stays unproven.
- An installed-wheel witness covers `l9-debt-lsp-check` with the real SDK and
  Semgrep (#133).
- Each CI obligation has one owner: phase workflows keep only their phase tests
  (#129, #131).

The VS Code extension is not part of this release: Core's release engine builds
and verifies only the wheel and sdist.

## 1.1.0 - 2026-12-16

Changes since 1.0.0, all backward compatible. No CLI is removed and no wire
contract changes; the pack protocol and `l9.telemetry-event/v1` are unchanged.

### Analysis

- `AnalysisSession` is bound to the SDK's public source evaluator
  (`l9_ci.evaluation`, SDK ADR 0026) (#96), and defense-pack rules with a
  `semgrep_reference` are consumed through that SDK path (#101).
- Fresh diagnostics are always published; a stale publication is logged, never
  silent (#98). A timed-out evaluation is published as incomplete, never
  dropped (#119).
- The server honours the text-document sync kind it advertises (#102).
- A missing Semgrep fails closed and is named (#105); malformed pack state fails
  closed (#107).

### Telemetry and editor

- Attributed pack and diagnostic events are emitted under granted consent, and
  `rule_outcomes` matches emission (#93). Consent gates every spooled event, and
  `l9/telemetry/report` refuses without consent (#95).
- The VS Code client reports applied quick fixes and dismissed diagnostics
  (#122). Delivery remains off by default (ADR-LSP-021).

### SDK binding and packaging

- The `l9-ci` SDK edge is declared for Core convergence (#113) and bound to SDK
  2.3.0 (#114, #117, #120, #123).
- LSP schemas resolve outside the checkout (#92); `types-pygments` is declared
  under its normalized name (#110).

### Verification

- A test-only frozen defense pack proves install, trust verification,
  activation, refusal without the right key, and diagnostic-to-published-rule
  lineage (#125). It is a test fixture, not a published pack.
- mypy gates `repo-check`, pinned to Core's mypy (#100, #103). The copied
  `l9-analysis.yml` caller pinned to an old Core is retired (#115).

## 1.0.0 - 2026-11-24

First tagged release. The repository has carried version 1.0.0 since the LSP
architectural roadmap completed; this is the commit that makes that version
installable.

### Editor serving

- JSON-RPC and LSP lifecycle, document synchronization, workspace lifecycle
- immutable signed defense packs from `l9-ci-debt-intelligence`, with trusted
  signer resolution, Ed25519 verification, bounded extraction and per-member
  checksums
- incremental analysis behind a public SDK `AnalysisSession` boundary, with
  supersession, cancellation, freshness validation and stale-result suppression
- canonical diagnostics and bounded, explicitly approved quick fixes

### Effectiveness telemetry

- privacy-validated `l9.telemetry-event/v1` events, spooled locally and
  delivered as allowlisted HTTPS batches
- `policy/org-default.telemetry-policy.json`, the organization default that
  enables delivery (`user_opt_in` + `granted`) against the constellation ingress
- `telemetry-policy-apply` and `telemetry-policy-show`, which validate a policy
  document against the schema and the semantic rules before writing it
