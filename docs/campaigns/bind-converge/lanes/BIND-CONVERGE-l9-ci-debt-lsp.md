# BIND-CONVERGE — l9-ci-debt-lsp declares its SDK edge

Brief-SHA256: 4aa8e85f9234c0c1faa2904e712819afd38a98eb466769fe128d1c1478dfcb1d

Lane repository: `Quantum-L9/l9-ci-debt-lsp` (base `main` @ `cfeb9795`).
Authorized by the lane owner (CTO-CI+META). Engine: Quantum-L9/l9-ci-core
`tools/l9_bindings` at `00762ed3`, which includes #543 and #547.

## Change

Adds `.l9/bindings.yaml`, declaring one `library` binding:

- producer `Quantum-L9/l9-ci-sdk`, channel `v2`;
- package `l9-ci`, lock `uv.lock`;
- refresh:

  ```
  uv add --raw --no-sync "{package} @ git+https://github.com/Quantum-L9/l9-ci-sdk@v{version} ; python_version >= '3.12'"
  ```

- `auto_merge: false`.

No semantic-authority pin and no major change: the channel is v2 and the
consumer is on 2.1.0 metadata.

### Why the engine now sees the drift

`pyproject.toml:23` pins `l9-ci @ git+…@65bb58a4`, which is SDK main before the
`v2.1.0` tag (the tag peels to `2b5e8bd8`). Both commits declare version 2.1.0.
Before Core #547 the engine compared versions and called this converged. With
#547, a uv git source compares by commit, so `65bb58a4` ≠ `2b5e8bd8` is drift.

### Refresh behaviour (verified in a scratch copy of this repository)

- `--raw` keeps the inline direct-URL requirement in `project.dependencies`.
  Without it, `uv add` moves the git reference into `[tool.uv.sources]`
  (Context7 `/astral-sh/uv`). The line stays in place and the comment block
  above it is preserved.
- uv rewrites the marker `python_version >= '3.12'` to the equivalent
  `python_full_version >= '3.12'`. It also adds a trailing comma after the
  last dependency.
- The lock entry becomes
  `source = { git = "…l9-ci-sdk?rev=v2.1.0#2b5e8bd8…" }` at version 2.1.0.
  That is the release commit, so the engine's read-back is satisfied.
- `--no-sync` stops the refresh from installing into an environment.

### Pin form

The pin moves from an exact SHA to the exact release tag (`@v2.1.0`), and
`uv.lock` still records the resolved commit. The lane owner accepted this as
the engine model. The comment above `pyproject.toml:23`, and
`docs/campaigns/rem-ci-meta-topo/lanes/R-LSP-SDK-65BB58A4.md`, describe the
previous hand pin. That lane document is a historical record and is not
edited.

## Acceptance

- `python -m l9_bindings validate` at Core `00762ed3` reports
  `bindings: 1 declared for Quantum-L9/l9-ci-debt-lsp`.
- A dry or scheduled convergence run, after the template pins Core
  `00762ed3`, discovers this repository and plans `ci-sdk` 65bb58a4 → 2.1.0
  (`2b5e8bd8`). The run id is cited on the PR.
- No test, assertion or coverage changes. Every check on the PR head is green.
