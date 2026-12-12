"""LANE C step 1: the released SDK's source evaluator imports in the LSP venv.

Run with the qualification venv's interpreter. It prints one JSON object: the
installed distributions, the module file that `evaluate_source` resolves from,
and the evaluator protocol constants. It changes nothing.
"""

from __future__ import annotations

import importlib.metadata
import inspect
import json
import sys

from l9_ci.evaluation import evaluate_source
from l9_ci.evaluation import source as source_module


def main() -> int:
    report = {
        "python": sys.version.split()[0],
        "l9-ci": importlib.metadata.version("l9-ci"),
        "l9-ci-debt-lsp": importlib.metadata.version("l9-ci-debt-lsp"),
        "evaluate_source": (
            f"{evaluate_source.__module__}.{evaluate_source.__qualname__}"
        ),
        "evaluate_source_file": inspect.getsourcefile(evaluate_source),
        "signature": str(inspect.signature(evaluate_source)),
        "protocol": source_module.SOURCE_EVALUATION_PROTOCOL,
        "schema_version": source_module.SOURCE_EVALUATION_SCHEMA_VERSION,
    }
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
