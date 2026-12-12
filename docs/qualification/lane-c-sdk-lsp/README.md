# LANE C qualification: SDK v2.1.1 → l9-ci-debt-lsp 1.0.0 (2026-12-12)

Campaign `ci-activation-12-12`, lane C (P0), SDK→LSP. The lane connects,
activates and integrates what exists; it adds nothing to the product. Nothing
under `src/`, `server/`, `tests/` or `vscode/` changed. The SDK pin in
`pyproject.toml` (`v2.1.0`) is untouched: it is due to converge to 2.1.1 through
the scheduled binding update.

## Environment

| Item | Value |
|---|---|
| Interpreter | CPython 3.12.3, fresh venv |
| SDK | `l9-ci` 2.1.1, tag `v2.1.1` → commit `0ce94d7dff969cc0dc2c5474875ed33774ef796a`, installed from the tag's archive |
| LSP | `l9-ci-debt-lsp` 1.0.0, this repository at `aa609191c608d835bcc09ba5e91749eac68b5c93`, installed with `--no-deps` so the `v2.1.0` pin did not replace 2.1.1; its other dependencies were installed to the declared ranges |
| Semgrep | 1.188.0 (Core's `install-semgrep` lock), in its own venv on `PATH` only. Installing it into the LSP venv downgraded `jsonschema` below the SDK's `~=4.26.0`, so it is kept apart. `pip check` on the LSP venv: no broken requirements |
| Node / TypeScript | Node 22.23.5, TypeScript 5.9.3, `vscode-languageclient` 9.0.1 |

Pinned set: [`evidence/venv-freeze.txt`](evidence/venv-freeze.txt),
[`evidence/semgrep-version.txt`](evidence/semgrep-version.txt).

## Results

| Step | Result | Evidence |
|---|---|---|
| 1. `l9_ci.evaluation.evaluate_source` imports from the released SDK | PASS | [`evidence/import-check.json`](evidence/import-check.json): resolves from the venv's `l9_ci/evaluation/source.py`; protocol `l9.source-evaluation` 1.0.0 |
| 2. Build the existing extension; digest | PASS | `npm install` + `npm run compile` in `vscode/` (the package's own `compile` script). `dist/extension.js` sha256 `0ff2b824a7844b4cbf3353d93c5b3f9a40c869423b250385af4e986675b1bb75`, identical on a second build. A `.vsix` was not packaged (see Limits) |
| 3. Real stdio session: initialize, didOpen, didChange over Python, YAML, TOML | PASS | [`evidence/transcript.jsonl`](evidence/transcript.jsonl), every frame both ways, driven by [`lsp_session.py`](lsp_session.py) |
| 4. publishDiagnostics, including stale-result suppression | PASS | [`evidence/summary.json`](evidence/summary.json); timeline below |
| 5. Usable-without-pack diagnostics table | PASS | table below |
| 6. Defense-pack consumer refuses untrusted, unsigned and retired packs | PASS, with one ADVISORY finding | [`test_pack_refusal.py`](test_pack_refusal.py), 7 passed: [`evidence/pack-refusal-tests.txt`](evidence/pack-refusal-tests.txt) |

The repository's own stale-suppression, JSON-RPC publication, security and
pack-reference tests also pass in this venv: `tests/concurrency/test_stale_result_suppression.py`,
`tests/runtime/test_publish_over_jsonrpc.py`, `tests/security`,
`tests/analysis/test_semgrep_reference.py`, 42 passed
([`evidence/repo-tests.txt`](evidence/repo-tests.txt)). The full suite was not
run here; CI is its record.

### Session timeline (step 3 and 4)

Server: `l9-ci-debt-lsp` 1.0.0, `textDocumentSync.change` 2 (Incremental). The
fixtures are copied into a temporary workspace from
[`fixtures/`](fixtures/) (stored as `*.fixture` so this repository's own CI
never scans them). HOME and `L9_DEBT_LSP_STATE_ROOT` are fresh and empty, so
no pack is installed.

| t (s) | Direction | Message | Document, version | Codes published |
|---|---|---|---|---|
| 0.475 | → | didOpen | `service.py` v1 | |
| 3.557 | ← | publishDiagnostics | `service.py` | incomplete, HARDCODED-CREDENTIAL, BROAD-EXCEPT, SUBPROCESS-SHELL-TRUE |
| 3.557 | → | didChange | `service.py` v2 (credential removed) | |
| 3.557 | → | didChange | `service.py` v3 (credential restored) | |
| 3.557 | → | didChange | `service.py` v4 (broad except narrowed) | |
| 7.476 | ← | publishDiagnostics | `service.py` | incomplete, HARDCODED-CREDENTIAL, SUBPROCESS-SHELL-TRUE |
| 17.484 | → | didOpen | `workflow.yml` v1 | |
| 17.486 | ← | publishDiagnostics | `workflow.yml` | incomplete |
| 17.487 | → | didOpen | `pyproject.toml` v1 | |
| 17.488 | ← | publishDiagnostics | `pyproject.toml` | incomplete |

Stale-result suppression: three versions arrive in one burst and exactly one
publication follows. Its content is version 4's alone: the credential is
present (absent in v2) and the broad except is gone (present in v2 and v3).
Versions 2 and 3 were never published, and the client waited a further 10 s
after it to catch any late one. The server logged nothing
([`evidence/server-stderr.log`](evidence/server-stderr.log) is empty).
Every `didChange` first cancels the document's in-flight evaluation
(`IncrementalAnalysisRuntime.update_document`, reason `document_updated`), and
a cancelled result is not published or logged. A result that does finish after
a newer change is dropped at publication instead, with a WARNING; none
occurred in this run. The repository's `tests/concurrency/test_stale_result_suppression.py`
covers that second path and passes here.

### Usable-without-pack diagnostics (step 5)

With no defense pack installed the server serves its bootstrap placeholder
pack, evaluates the SDK's packaged `l9-baseline` profile, and says so on
every publication.

| File | Language | SDK evaluates it | Line | Severity | Code | Message (abridged) |
|---|---|---|---|---|---|---|
| `service.py` | python | yes | 1 | Warning | `l9.analysis.incomplete` | Active pack `pack_000…` not executable: pack identity incompatible, D14; only the packaged SDK profile was evaluated |
| `service.py` | python | yes | 5 | Warning | `L9-PYTHON-HARDCODED-CREDENTIAL` | Hardcoded credential-looking assignment |
| `service.py` | python | yes | 9 | Information | `L9-PYTHON-BROAD-EXCEPT` | Bare or overly broad except clause |
| `service.py` | python | yes | 10 | Warning | `L9-PYTHON-SUBPROCESS-SHELL-TRUE` | subprocess call with `shell=True` |
| `workflow.yml` | yaml | no | 1 | Warning | `l9.analysis.incomplete` | as above, plus: No complete analysis was performed. SDK source evaluation refused `workflow.yml` |
| `pyproject.toml` | toml | no | 1 | Warning | `l9.analysis.incomplete` | as above, plus: SDK source evaluation refused `pyproject.toml` |

Severity numbers are LSP's: 2 Warning, 3 Information. `l9/health` reports
`status: degraded`, `active_pack_id: null`, limitation "No active defense pack
is configured."

Reading: without a pack the LSP is usable for Python (and TypeScript, by the
SDK's suffix table: `.py`, `.pyi`, `.ts`, `.tsx`). It finds the SDK baseline
debt and never presents the result as complete. YAML and TOML are not analysed
at all: the SDK evaluator has no rules or language for them, so the known
workflow and manifest debt in those fixtures (`permissions: write-all`, an
unpinned `actions/checkout@main`, an unbounded and a branch-pinned dependency)
is not reported. The server says so explicitly instead of publishing an empty,
clean-looking result.

### Defense-pack refusal (step 6)

Each pack comes from the repository's own `build_signed_pack` helper. The
control test installs and activates the same pack when its signer is trusted
and it is not retired.

| Case | Refused by | Error |
|---|---|---|
| No trust registry | installer | `TrustError`: trusted key registry does not exist |
| Signer not in the registry (another key trusted) | installer | `TrustError`: unknown signer key |
| Signature by a different key over the same digest | installer | `SignatureError` |
| Signature field absent (unsigned) | installer | `ManifestValidationError` |
| Retired before install | installer | `PackRetiredError` |
| Retired after install, before activation | activation | `PackRetiredError` |

In every refusal nothing is installed and no pack becomes active.

## Findings

- **ADVISORY: an active pack retired afterwards is still served.** Install and
  activate a pack, then add it to the retired registry.
  `load_active_pack_context`, which the server calls through
  `resolve_pack_context`, still returns that pack, with no limitation.
  `ActivationManager.recover()` does report it (`status: degraded`, "active pack
  invalid: defense pack is retired"), but the server's load path does not
  consult retirement (`src/l9_debt_lsp/runtime/analysis_service.py`
  `load_active_pack_context`, `src/l9_debt_lsp/packs/activation.py`
  `load_active`). Reproduced in this venv. Fixing it changes `src/`, outside
  this lane's write paths.
- **ADVISORY: publications carry no document version.** The client advertised
  `publishDiagnostics.versionSupport`; every publication omits `version`
  (`server.publish_diagnostics(uri, diagnostics)` in `src/l9_debt_lsp/server.py`).
  Stale suppression happens server-side as shown, but a client cannot itself
  tell which version a publication describes.

## Limits

- No `.vsix` was packaged. The repository defines no packaging step (only
  `compile` and `check`), and packaging with `vsce` was not run in this
  session. The digest above is of the existing build's output.
- The session ran once on Linux x86-64; latency figures are indicative.

## Reproduce

```bash
python3.12 -m venv lsp && lsp/bin/pip install <l9-ci-sdk at v2.1.1>
lsp/bin/pip install --no-deps .
lsp/bin/pip install "jsonschema>=4.23,<5" "pyyaml>=6.0,<7" "pygls>=1.3,<2" \
  "lsprotocol>=2023.0.1,<2024" "cryptography>=43,<51" "httpx>=0.27,<1" \
  "pytest>=9.0.3,<10" "pytest-asyncio>=0.24,<2"
python3.12 -m venv sg && sg/bin/pip install semgrep==1.188.0
lsp/bin/python -I docs/qualification/lane-c-sdk-lsp/import_check.py
lsp/bin/python -I docs/qualification/lane-c-sdk-lsp/lsp_session.py \
  --server-python lsp/bin/python --out out --path-prefix sg/bin
PATH=lsp/bin:sg/bin:$PATH pytest docs/qualification/lane-c-sdk-lsp/test_pack_refusal.py
(cd vscode && npm install && npm run compile && sha256sum dist/extension.js)
```
