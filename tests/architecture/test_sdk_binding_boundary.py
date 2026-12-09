"""LSP-SDK-BIND: the LSP reaches the SDK only through its public evaluator.

SDK ADR 0026 decision 7 and `.l9/public-api.yaml`: the adapter imports
`l9_ci.evaluation` (and may use the public `l9_ci.contracts`), never
`l9_ci.pipeline`, provider internals or any other `l9_ci` module, whether by an
import statement or by a module name passed to `importlib`.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE_ROOT = ROOT / "src" / "l9_debt_lsp"
ALLOWED = ("l9_ci.evaluation", "l9_ci.contracts")


def is_sdk_module(name: str) -> bool:
    return name == "l9_ci" or name.startswith("l9_ci.")


def is_allowed(name: str) -> bool:
    return any(name == allowed or name.startswith(allowed + ".") for allowed in ALLOWED)


def sdk_references(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.add(node.module)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            # Module names handed to importlib.import_module and friends.
            if is_sdk_module(node.value):
                names.add(node.value)
    return {name for name in names if is_sdk_module(name)}


def test_no_private_sdk_module_is_referenced() -> None:
    offenders = {
        f"{path.relative_to(ROOT)}: {name}"
        for path in SOURCE_ROOT.rglob("*.py")
        for name in sdk_references(path)
        if not is_allowed(name)
    }
    assert offenders == set()


def test_the_adapter_names_the_public_evaluator() -> None:
    session = SOURCE_ROOT / "analysis" / "sdk_session.py"
    assert sdk_references(session) == {"l9_ci.evaluation"}
