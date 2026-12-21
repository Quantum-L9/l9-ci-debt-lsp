# LSP-EFFECTIVENESS — the editor outcome return path

CI Activation Sprint II, lane A. Built on `main` at `9987d41` (after #107).
Intelligence read at `0a0a740f`, the revision deployed behind
`https://feedback.quantumaipartners.com` (`5243362` on `main` differs only in
the publish workflow and docs).

## OBJECTIVE

Activate the existing consented telemetry policy on one pilot installation and
prove that one real, attributable editor outcome reaches the effectiveness
machinery:

LSP telemetry delivery → hosted Intelligence ingress → durable readback →
`materialize-outcomes` → effectiveness report.

No new feature, no architectural change, and no write to `Quantum-L9/.github`.

## SPEC

1. The per-hop map below, with file:line, consent policy, endpoint and
   credential names.
2. One real editor outcome event from a consented pilot installation is
   accepted by the hosted ingress and read back durably (event id, record
   path), or the exact operator steps are recorded as a CTO-BLOCKER.
3. `materialize-outcomes` and the effectiveness report run over that outcome,
   with the output recorded, or the blocking hop is named with its owner and
   the smallest unblocker.
4. Required checks green before merge.

## HOP MAP

| # | Hop | Command / code | Endpoint / credential name | Runs it | State |
|---|---|---|---|---|---|
| 0 | Consent | `policy/org-default.telemetry-policy.json:1-12` (`user_opt_in`, `granted`, `quantum-l9-core`, 30 days); `l9-debt-lsp-contracts telemetry-policy-apply --source` (`src/l9_debt_lsp/cli.py:85,174`); validation `telemetry/policy.py:77-118` (HTTPS, allowlisted endpoint) | — | installation owner | present |
| 1 | Emit | `server.py:116-161` spools one `diagnostic_shown` per published diagnostic, consent read per event; fields `runtime/telemetry_service.py:30-48`; privacy gate `telemetry/privacy.py:483-507` | spool `<state-root>/telemetry/events` (`telemetry/paths.py`) | LSP process | present |
| 2 | Deliver | `l9-debt-lsp-contracts telemetry-deliver` (`cli.py:82,207`) → `telemetry/transport.py:42-115`, gzip NDJSON | `https://feedback.quantumaipartners.com/api/v1/events`; bearer env `L9_TELEMETRY_AUTH_TOKEN` (`telemetry/service.py:85`) | installation owner | endpoint live; token held by operator |
| 3 | Ingress | Intelligence `serve-feedback-ingress` (`cli.py:192,623-668`); batch path `ingestion/http_ingress.py:183-184,280-370`; projection `ingestion/lsp_telemetry.py:101-132` | server env `L9_INTELLIGENCE_INGRESS_TOKEN` (`cli.py:626`), same value as hop 2 | C1 service `l9-intelligence-ingress` | deployed `0a0a740f` |
| 4 | Readback | `l9-intelligence verify-store --storage-root /srv/l9-intelligence/corpus` (`cli.py:231,672`; `ingestion/verify.py:14`) | — | operator, C1 | C1 only |
| 5 | Materialize | `l9-intelligence materialize-outcomes <events> --corpus-root --store-root --pack` (`cli.py:517,789`); outcome types `effectiveness/outcomes.py:83-86`; pack/rule resolution `outcomes.py:316-333`, pack id recomputed `outcomes.py:107-122` | — | operator, C1 | needs a published pack |
| 6 | Report | `build-effectiveness-report` (`cli.py:464,779`) → `verify-effectiveness-report <dir>` → `compare-effectiveness --baseline <dir> --current <dir>` (`cli.py:493,828`) | — | operator, C1 | C1 only |

Pilot installation: the policy schema has no installation-class field
(`schemas/lsp/telemetry-policy.schema.json:6`, `additionalProperties: false`),
so a cloud container is an acceptable pilot installation.

Privacy: `schemas/lsp/telemetry-event.schema.json:6` is
`additionalProperties: false`, and the delivered event carries no
`repository_*`, path, URI or commit key (receipt `hops.1_emit.event_keys`).
The Intelligence `_scope` defect (`ingestion/learning.py:102-114` reading a raw
`repository_pseudonym`) cannot be reached from this producer.

## DELIVERY

### Loopback rehearsal (run in this container)

Receipt: `docs/campaigns/ci-fr01/evidence/LSP-EFFECTIVENESS-loopback-return-path.json`.

- **Installed wheel** `l9_ci_debt_lsp-1.0.0-py3-none-any.whl` (sha256
  `7f03c552…01ebc`) built from `9987d41` and installed by `--target`, not
  the checkout.
- **Pack** built through Intelligence's own pipeline (ingest → snapshot →
  analytics → compile with the real SDK evaluator → `assemble_pack` →
  `sign-defense-pack --channel experimental`) with a throwaway local key:
  `pack_0e39127d…ef33` v`0.1.0`, rule `L9-PYTHON-BROAD-EXCEPT`
  (`semgrep_reference`). The LSP installed, activated and verified it.
- **Hop 0**: the org default applied as shipped (`delivery_enabled: true`). The
  rehearsal then moved only `endpoint` / `endpoint_allowlist` to
  `https://localhost:18443/`.
- **Hop 1**: JSON-RPC `initialize` / `didOpen` on a bare `except:` produced
  `L9-PYTHON-BROAD-EXCEPT` and spooled one `diagnostic_shown`,
  `event_f834ce38…6531`, naming that pack, version and rule.
- **Hop 2–3**: `telemetry-deliver` over verified TLS to an ingress built from
  `0a0a740f`: `succeeded:201`, health `healthy`, queue 0, dead letters 0.
- **Hop 4**: `verify-store` `valid` (accepted 1, quarantined 0), record
  `corpus/records/cr_9b735f4d…778a.json`.
- **Hop 5**: `materialize-outcomes` `accepted 1`,
  `outcome_cf4a0a59…3059` (`diagnostic_shown`). Replay: `duplicate 1`.
- **Hop 6**: report `effect_70d13e16…4327`, verify `valid`; compare against the
  empty baseline is `insufficient_evidence`, coverage delta `+1.0`.
  Recommendations are `insufficient_evidence` (rule needs 20 observations,
  pack 100). Thresholds were not changed.

The witness fixture pack (`tests/analysis/test_semgrep_reference.py:139`)
cannot be used for hop 5. Its `pack_id` is a synthetic hash, so
`materialize-outcomes` refuses it ("defense pack id does not match its
identity fields"). That is correct fail-closed behaviour, not a defect.

### Hosted probe

An unauthenticated `POST` of an empty gzip body to the hosted endpoint, using the
LSP's own `httpx` client with verified TLS, returned `401`
`bearer authentication failed`, server `l9-intelligence-ingress/1`. The ingress
is live and reachable; no event was sent.

### Production run (CTO-BLOCKER, owner: operator)

Two things block the hosted outcome:

- **B1, the bearer.** `L9_TELEMETRY_AUTH_TOKEN` must equal C1's
  `L9_INTELLIGENCE_INGRESS_TOKEN`. A `401` is not retryable
  (`telemetry/transport.py:17-25,96-101`), so a delivery without it
  dead-letters the real event permanently. Smallest unblocker: the operator
  runs step 2 below on their workstation, or saves the bearer as this
  environment's network secret for `feedback.quantumaipartners.com`, so the
  proxy injects it.
- **B2, the pack.** Intelligence has no published defense pack (0 releases;
  sibling lane LEARNED-RULE-E2E). The production event must name a published
  pack, or `materialize-outcomes` on C1 answers `unknown_pack`. Delivering a
  throwaway-key pack's event into the production corpus would pollute it, so
  this lane does not do that. Smallest unblocker: the experimental pack
  release.

Update 2026-12-19: the Editor Prevention Witness can now run against a
published pack (external-pack mode, `editor-witness.yml` dispatch inputs) and
records pack ON / OFF by bad / corrected source; see `INT-LSP.md`, "UPDATE
2026-12-19". B2 still stands: there is no `defense-v*` release, so no learned
production pack exists and learned-rule prevention remains unproven.

Operator steps, once B2 has landed. Pilot host: the operator workstation or this
container.

```bash
# 1. Pilot installation (installed wheel, published pack, consent)
#    install the l9-ci-debt-lsp wheel built from main into a venv; its CLI is
#    l9-debt-lsp-contracts and its server l9-debt-lsp (pyproject.toml:47-49)
l9-debt-lsp-contracts telemetry-policy-apply --source policy/org-default.telemetry-policy.json
# trust registry: <state-root>/trust/trusted-keys.json (LEARNED-RULE-E2E runbook §5)
l9-debt-lsp-contracts install-pack --manifest publication-manifest.json --archive <archive>
l9-debt-lsp-contracts activate-pack --pack-id <pack_id>
l9-debt-lsp-contracts verify-installed-pack --pack-id <pack_id>
# open a .py file with a bare `except:` in the editor, then keep a copy of the
# spooled events for hop 5 (delivery acknowledges and removes them):
find "<state-root>/telemetry/events" -type f -name 'event_*.json' -exec jq -c . {} + > lsp-events.ndjson

# 2. Deliver (token from Infisical; never on the command line or in chat)
test -n "$L9_TELEMETRY_AUTH_TOKEN" || { echo "token missing: do not deliver"; exit 1; }
l9-debt-lsp-contracts telemetry-deliver              # expect last_delivery_status succeeded:2xx
l9-debt-lsp-contracts telemetry-health               # queued 0, dead_letter 0

# 3. On C1, as l9intel (deployed install only)
OUT=/srv/l9-intelligence/work/lsp-effectiveness-$(date -u +%Y%m%dT%H%M%SZ)
L="sudo -u l9intel uv run --directory /opt/l9-ci-debt-intelligence l9-intelligence"
$L verify-store --storage-root /srv/l9-intelligence/corpus --output "$OUT/store.json"
sudo -u l9intel grep -rl <event_id> /srv/l9-intelligence/corpus/records   # record path
$L build-effectiveness-report --store-root /srv/l9-intelligence/outcomes \
  --defense-pack <published defense-pack.json> --reports-root "$OUT/baseline"
$L materialize-outcomes "$OUT/lsp-events.ndjson" --corpus-root /srv/l9-intelligence/corpus \
  --store-root /srv/l9-intelligence/outcomes --pack <published defense-pack.json> \
  --output "$OUT/materialize.json"
$L build-effectiveness-report --store-root /srv/l9-intelligence/outcomes \
  --defense-pack <published defense-pack.json> --reports-root "$OUT/current"
$L verify-effectiveness-report "$OUT/current/<effect_id>"
$L compare-effectiveness --baseline "$OUT/baseline/<effect_id>" --current "$OUT/current/<effect_id>"
```

`lsp-events.ndjson` reaches C1 by `scp`. It holds only the delivered event
documents (no secrets, no source). `/srv/l9-intelligence/outcomes` is the
OutcomeStore root this run proposes; if C1 already has one, use it (UNKNOWN
from here).

## DECISIONS

- **No code change.** Every hop exists and works at the current revisions. The
  only failures observed were fail-closed refusals of bad inputs (a
  non-assembled pack id, a missing bearer).
- **Rehearsal pack.** Assembled by Intelligence rather than the LSP fixture,
  so hop 5 exercises real catalog identity.
- **No production delivery** without the bearer and without a published pack,
  for the reasons in B1 and B2.

## NOTES (outside this lane)

- Intelligence `verify-effectiveness-report` takes the report directory. Given
  a file, it raises `EffectivenessVerificationError` as a traceback, because
  `cli.py` catches only `OSError`, `ValueError` and `ContractError`. This is
  cosmetic, and it is in Intelligence's paths.
- `telemetry-deliver` is the only delivery trigger (the server never delivers
  on its own), so a pilot must run it.
