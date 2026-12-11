# R-LSP-F1 — declare PEP 503-normalized dependency names (Dependabot uv)

Brief-SHA256: 826cb0e15254c56c6dceb9d6c85b233caa1ba9fe3ec6e3e043f1c3df77aa6159

- Lane: R-LSP (CTO ASSIGN, coordinator session_01X2K62L3G2ZWMH7gdw9B5Ko), campaign rem-ci-meta-topo.
- Repository: `Quantum-L9/l9-ci-debt-lsp`. Base: `main` @ `22e641ca9fe07289bc84942ddef29ecb551e7b69`.
- Authority: coding-agent projection `l9.projection/coding-agent-execution@1`, bundle
  `acbd296b0714`, current at `Quantum-L9/.github` origin/main `8dfbd788`.

## Seed finding revalidated

The seed asked whether lsp has the l9-ci-sdk#177 cause: a non-normalized (capitalized)
dependency name that dependabot-core's case-sensitive uv updater cannot match.

| Observation | Evidence | Conclusion |
|---|---|---|
| Every Dependabot uv update since 2026-12-05 failed | runs 47470800021, 47481862041, 48010111224, 48219336140, 48237182003, 48237183845: `Handled error whilst updating pyyaml: dependency_file_not_resolvable` — "l9-ci==2.1.0 depends on pyyaml==6.0.3 … your project depends on pyyaml==6.0.4" | **Not** the #177 cause. The l9-ci SDK pins its runtime dependency exactly (`pyyaml==6.0.3`, l9-ci-sdk `pyproject.toml:15`, still on SDK main `2d5671f`), so no consumer can take a pyyaml patch. Shared SDK defect, routed to the CTO (not fixable here without weakening lsp's own range). |
| lsp declares `types-Pygments==2.21.0.20261122` | `pyproject.toml:45`; Dependabot tracks it as `types-pygments` (run 48219336140) | **The #177 cause, latent.** The pin equals the latest release today, so no failure yet; the first newer stub would fail with `dependency_file_content_not_changed` exactly as SDK #177 did. |

Upstream mechanism (official sources read): dependabot-core
`uv/lib/dependabot/uv/file_updater/lock_file_updater.rb` `replace_dep` builds
`/(["']#{escaped_name})([^"']+)(["'])/x` from `escape_package_name`, which folds `-`, `_`, `.`
but has no case-insensitive flag. The packaging name-normalization specification makes names
that differ only in case or separators the same project, so the spelling changes no resolution.

## Change

- `pyproject.toml`: `types-Pygments` → `types-pygments` (version unchanged; `uv.lock` already
  records `types-pygments`, so it does not move).
- `tests/architecture/test_dependency_name_normalization.py`: every runtime, optional and
  build requirement is declared under its PEP 503 normalized name (mirrors l9-ci-sdk #177's test),
  with a non-vacuity guard.

## Acceptance (evidenced)

- The regression test fails at base `22e641c`: `AssertionError: … declare the PEP 503 normalized
  name: ['types-Pygments (declare types-pygments)']`; it passes at head.
- `ruff check` / `ruff format --check` clean; `tests/architecture` + `tests/contracts` pass in the
  locked dev environment (`uv sync --extra dev --frozen`), except `test_mypy_gate[make check]`,
  which locally lints an untracked `.cursor/` wiring directory of the agent worktree (not present in
  a CI checkout); CI is the authority for that case.
- No version, lock, gate, or test weakened.

## Non-goals

- The SDK exact pin (`pyyaml==6.0.3`) — l9-ci-sdk owns it (CTO-QUESTION R-LSP).
- Editor prevention / diagnostic fidelity findings — separate R-LSP rows.
