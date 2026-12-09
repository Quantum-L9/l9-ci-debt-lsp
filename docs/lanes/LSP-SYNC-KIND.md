# LSP-SYNC-KIND — honour the advertised text-document sync kind

Campaign CI-CONSTELLATION-OPERATIONAL-CONVERGENCE v4, amendment A3. Defect found
by E2E-EDITOR-SDK run 2 (acceptance B05, B07). Base: `main`
`a8cd17b2571650ca43a714549dbc2ef6938a3137`.

## DEFECT (evidence, run 2 at a8cd17b2, SDK 3595cfa7, pygls 1.3.1)

- `src/l9_debt_lsp/server.py:69-72` builds `LanguageServer(SERVER_NAME, SERVER_VERSION)`
  without `text_document_sync_kind`, so pygls advertises Incremental
  (`textDocumentSync.change: 2`).
- The custom `@server.feature("initialize")` result (`server.py:241-257`: Full
  sync, quickfix `CodeActionOptions`) is not what the client receives; the live
  result showed `change: 2` and `codeActionProvider: true`.
- `did_change` (`server.py:292-313`) takes `content_changes[-1].text` as the
  whole buffer. A ranged change turning `value` into `eval(value)` at 2:11–2:16
  made the SDK evaluate only `eval(value)` and publish `L9-PYTHON-EXEC-EVAL-USE`
  at 0:0–0:11 instead of line 2.

## SPEC

Acceptance criteria:

- The `initialize` result a real client receives over stdio advertises exactly
  one sync kind, and `did_change` handles exactly that kind correctly.
- With the sync kind the server advertises, a ranged (incremental) `didChange`
  that inserts `eval(` … `)` at line 2 of an unsaved buffer yields the rule
  diagnostic at line 2 (edited line), not line 0; the server's buffer equals the
  editor's buffer after every change.
- A full-text `didChange` still works (if Full is advertised, full replacement;
  if Incremental, a change without a range replaces the whole document per LSP
  spec).
- The intended capabilities (quickfix `CodeActionOptions`, server name/version)
  are what the client actually receives, or the dead custom `initialize` handler
  is removed with the capability set through the supported pygls mechanism; no
  capability silently differs from what the code declares.
- A regression test that drives the real server over JSON-RPC (extend
  `tests/runtime/test_publish_over_jsonrpc.py` /
  `tests/runtime/test_server_wiring.py` or add a sibling) fails on `a8cd17b2`
  and passes on the lane head. Show the red run on base and the green run on
  head.
- No mock or fake AnalysisSession in the path being proven; existing tests stay
  green; no test skipped or weakened.

Full vs Incremental is a lane-local decision, recorded in the PR. pygls API
facts come from the installed pygls version in the lockfile.

## Decision (lane-local)

Incremental, declared once (`TEXT_DOCUMENT_SYNC_KIND`) and passed to
`LanguageServer(..., text_document_sync_kind=...)`, the supported pygls 1.3.1
mechanism. pygls's built-in `didChange` applies every change, ranged or
rangeless, to its workspace document before the user handler runs, so
`did_change` reads that document's `source` synchronously as the buffer at this
version. The dead `initialize` feature is removed; the quickfix
`CodeActionOptions` are declared as the `textDocument/codeAction` feature
options, and server name/version come from the `LanguageServer` constructor.
