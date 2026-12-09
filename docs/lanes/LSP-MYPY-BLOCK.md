# LSP-MYPY-BLOCK — make the mypy gate real on PR #100

Campaign CI-CONSTELLATION-OPERATIONAL-CONVERGENCE v4, amendment A3. Coordinator:
CTO-LSP. Operator decision FW-D18 (2026-12-09): transfer #100 to CTO-LSP,
preserve its work, pin mypy to 2.3.0 and add the permanent regression witness.
This is an FW-D10 exception for l9-ci-debt-lsp#100 only.

## Collision guard

- Lane PR: #100, branch `agent/claude-code/lsp-mypy-counts`, expected start head
  `ce330d63f04546f8cb2bb506215df2c3851ef0ba` (1 ahead, 0 behind main `a8cd17b2`).
- Commits are added on top of that head and pushed non-force. No rebase, amend,
  squash or rewrite. #100's commit (Repo.mk `@mypy`, types-jsonschema dev
  dependency) is kept. If main moves, main is merged into the branch.

## Evidence

S-MYPY verify PASS (master's auditor): lsp@2f912a7d and main a8cd17b2 have 0 mypy
errors under mypy 2.3.0. `--install-types` fetched types-Pygments at run time,
so the gate depended on the network.

## Spec

- `repo-check` in `Repo.mk` runs mypy unmasked (`@mypy`, never `-@mypy`).
- The dev extra pins mypy to exactly `2.3.0`, the version in l9-ci-core
  `.github/actions/install-consumer-ci/toolchain-lock.json` at Core commit
  `39b03bac9ef68d618989fc142424f0d860e30d38`. `uv.lock` is regenerated with
  `uv lock`, not by hand.
- Every stub package mypy needs (types-jsonschema, types-Pygments) is an exact
  dev pin, and the gate runs offline after `repo-setup`.
- A permanent witness under `tests/` proves that a deliberate type error fails
  the gate, that the clean tree passes it, and that the mypy pin equals Core's
  lock. The lock value is vendored so the test runs offline.
- `make repo-check` passes on the head with 0 mypy errors. A non-zero count in CI
  is reported as a finding and is never re-masked with `-@`.
- No test is skipped or weakened.

## Decisions

- **Offline, by dropping the flags.** `--install-types --non-interactive` is
  removed from the recipe, so mypy can never fetch at check time. The witness
  also asserts that mypy's cache records no `missing_stubs` after the clean run,
  so an online run would have nothing to fetch either.
- **Exact stub pins.** `repo-setup` installs with `pip install -e ".[dev]"`, which
  does not read `uv.lock`, so a range would let the gate's stubs drift. Both stubs
  are pinned to the versions `uv lock` resolved. `requirements-ci.txt` keeps its
  compatible `types-jsonschema` range (outside this lane's write paths).
- **Witness runs both gate entry points on the whole checkout.**
  `tests/architecture/test_mypy_gate.py` copies the whole checkout (minus `.git`,
  `.venv` and caches) and runs `make check` through the root `Makefile` facade
  (what Core runs) and bare `mypy src` (what the phase workflows run), clean and
  with an injected `[return-value]` error. A mask anywhere in the checkout, such
  as a root `mypy.ini` with `ignore_errors` (auditor F1) or `.IGNORE: repo-check`
  in the `Makefile` (auditor F2), makes it fail. The auditor's criteria for F1
  and F2 are in the same file, applied byte-identically (sha256 `2f71b18a…` at
  the commit that added them). It sits in `tests/architecture`, which the bounded
  PR selection runs.
- **Stack.** The ADR-0052 file-scope check kept the witness and this document
  out of #100, so they ship in stacked child #103 (CTO answer
  ans-mypy-stack-0153). #100 merged first.
- **Core lock vendored** as a constant with its source path and commit; re-vendor
  it when Core moves the pin.
