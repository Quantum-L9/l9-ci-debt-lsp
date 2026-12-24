"""Build this package's wheel and install it into a directory of its own.

``pip`` is not part of every environment that runs these tests: a virtual
environment made by ``uv`` carries none. The tests that use this are about the
installed artifact, not about the installer, so ``uv`` does both steps there.
"""

from __future__ import annotations

import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path


def _installer() -> tuple[list[str], list[str]]:
    """The build and the install command, each up to its directory argument."""
    if importlib.util.find_spec("pip") is not None:
        pip = [sys.executable, "-m", "pip"]
        return (
            [*pip, "wheel", "--no-deps", "--quiet", "--wheel-dir"],
            [*pip, "install", "--no-deps", "--quiet", "--target"],
        )
    uv = shutil.which("uv")
    if uv is None:
        raise RuntimeError(
            f"cannot build the wheel: {sys.executable} has no pip, "
            "and uv is not on PATH"
        )
    python = ["--python", sys.executable]
    return (
        [uv, "build", "--wheel", "--quiet", *python, "--out-dir"],
        [uv, "pip", "install", "--no-deps", "--quiet", *python, "--target"],
    )


def build_and_install_wheel(source: Path, tmp_path: Path) -> tuple[Path, Path]:
    """Return the wheel built from ``source`` and the directory it is in."""
    build, install = _installer()
    dist = tmp_path / "dist"
    subprocess.run([*build, str(dist), str(source)], check=True)
    (wheel,) = dist.glob("l9_ci_debt_lsp-*.whl")
    site = tmp_path / "site"
    subprocess.run([*install, str(site), str(wheel)], check=True)
    return wheel, site
