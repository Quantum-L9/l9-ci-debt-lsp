# R-LSP-SDK-65BB58A4: advance l9-ci to SDK main 65bb58a4

Brief-SHA256: c4ce833b0623617d794697332a3059b1828a27ea9cb3806043df054cc30385e1

Campaign `rem-ci-meta-topo`. CTO REMEDIATE [R-29] asks for the `l9-ci` git
revision to move to l9-ci-sdk main `65bb58a4` or later. The move has to use
the mechanism this repository already has, and any new finding gets a code fix
first.

## Mechanism

No automation owns this pin. `.github/dependabot.yml` ignores
`Quantum-L9/l9-ci-sdk*`, and no tool advances it. The previous repin (#99,
`e6db9e72` → `3595cfa7`) was a reviewed PR that edited the `pyproject.toml`
pin and its comment, then ran `uv lock`. This change follows the same path:

- The runtime dependency pin goes from `3595cfa78f693f14a0932a31b7fb2f424532cb1c`
  to `65bb58a4314fcf21314c5965bb13744c6ea740e0`, SDK `main` at the time of
  the change. `l9-ci` stays at 2.1.0.
- The pin comment now names #178 and #180.
- `uv lock` updated the two `l9-ci` lines of `uv.lock` and kept lockfile
  revision 5.

SDK changes picked up (3595cfa7..65bb58a4):

- #163: manifest exclusions.
- #165: provider-rule-id path.
- #169: AST-ROUTING-003.
- #170: coverage PARTIAL.
- #173: gitleaks fixtures.
- #177: normalized dependency names.
- #178: broad-except also flags bound, tuple, BaseException and else/finally
  forms.
- #180: runtime dependencies are patch-compatible ranges, not exact pins.

## Findings

None. The LSP surfaces SDK findings and does not encode the broad-except
rule's coverage. With the new SDK:

- No test changed result.
- No new finding appears in this repository's code or fixtures.
- No source change was needed.

The historical evidence in `docs/lanes/LSP-SYNC-KIND.md` and
`docs/lanes/LSP-SEMGREP-DEP.md` names the SDK revision it was measured at, so
it is left as recorded.

## Acceptance criteria

- **Tests:** the full suite (every `tests/*` directory) passes at head with
  the 65bb58a4 SDK installed: 287 passed, 0 skipped. No existing test,
  assertion or coverage is removed, skipped or weakened.
- **Checks:** `ruff check`, `ruff format --check` and `mypy src` are clean.
- **Paths touched:** `pyproject.toml`, `uv.lock` and this spec only.
- **CI:** every check on the PR head is green; the evidence is on the PR.
- **Downstream consumers:** the VS Code client in `vscode/` and LSP clients
  see the same protocol. SDK #178 may add broad-except diagnostics on code
  that uses the newly covered forms. That is the intended SDK behaviour, not
  an LSP contract change.
