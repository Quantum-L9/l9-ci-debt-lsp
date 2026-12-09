"""Presence of the Semgrep executable the SDK source evaluator runs.

LSP-SEMGREP-DEP, outcome (b): the LSP does not install Semgrep. The SDK
(``l9_ci.evaluation``) runs the packaged Semgrep profile through a ``semgrep``
executable found on PATH and owns the supported version range; neither the SDK
nor this package declares Semgrep as an installable dependency. A host without
it must therefore fail closed, visibly: every publication for an analysed
document and ``l9/health`` name Semgrep as missing, and no publication reads as
clean.

This module is the single LSP-side probe. It only looks for the executable;
whether its version is supported is the SDK's decision and is reported by the
SDK as an incomplete evaluation.
"""

from __future__ import annotations

import shutil
from collections.abc import Callable

SEMGREP_EXECUTABLE = "semgrep"
SEMGREP_MISSING_LIMITATION = (
    "Semgrep is missing: no `semgrep` executable is on PATH, so the SDK source "
    "evaluator cannot complete any analysis. The LSP does not install Semgrep; "
    "install it on this host."
)

Which = Callable[[str], str | None]


def semgrep_missing_limitation(which: Which | None = None) -> str | None:
    """The limitation to report when Semgrep is absent, else ``None``.

    Probed on every call: PATH can change while the server runs, and the probe
    is a PATH lookup, not a process launch.
    """
    lookup = shutil.which if which is None else which
    if lookup(SEMGREP_EXECUTABLE) is None:
        return SEMGREP_MISSING_LIMITATION
    return None
