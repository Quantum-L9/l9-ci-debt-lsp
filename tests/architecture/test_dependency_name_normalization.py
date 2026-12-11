"""pyproject.toml declares every dependency under its PEP 503 normalized name.

Dependabot's uv updater rewrites a requirement in pyproject.toml with a
case-sensitive regular expression built from the dependency's normalized name
(dependabot-core ``uv/lib/dependabot/uv/file_updater/lock_file_updater.rb``,
``replace_dep`` / ``escape_package_name``: it folds ``-``, ``_`` and ``.``
together but not letter case). A declaration spelled ``"types-Pygments==..."``
is never matched by ``types-pygments``, so its update fails with
``dependency_file_content_not_changed`` and the stub is never bumped. That is
the failure l9-ci-sdk hit for ``PyYAML`` (run 47722513487, fixed by
l9-ci-sdk#177). Here the dev pin ``types-Pygments`` carried the same latent
defect: Dependabot already tracks it as ``types-pygments`` (run 48219336140),
and the first newer stub release would fail to apply.

Declaring the normalized name keeps every runtime, dev and build dependency
reachable by the repository's managed Dependabot configuration. Installers
compare names after normalization, so the spelling changes no resolution.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PYPROJECT = ROOT / "pyproject.toml"

# PEP 508 distribution name at the start of a requirement string.
_NAME = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")


def _normalize(name: str) -> str:
    """PEP 503 normalized form."""
    return re.sub(r"[-_.]+", "-", name).lower()


def _declared_requirements() -> list[str]:
    pyproject = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
    project = pyproject["project"]
    requirements = list(project.get("dependencies", []))
    for group in project.get("optional-dependencies", {}).values():
        requirements.extend(group)
    requirements.extend(pyproject.get("build-system", {}).get("requires", []))
    return requirements


def test_pyproject_declares_requirements() -> None:
    # Guard against a vacuous pass: the check below must see real entries.
    names = {
        _normalize(m.group(1))
        for r in _declared_requirements()
        if (m := _NAME.match(r))
    }
    assert {"l9-ci", "pyyaml", "types-pygments", "hatchling"} <= names


def test_every_requirement_uses_its_normalized_name() -> None:
    offenders = []
    for requirement in _declared_requirements():
        match = _NAME.match(requirement)
        assert match is not None, f"unparseable requirement: {requirement!r}"
        declared = match.group(1)
        if declared != _normalize(declared):
            offenders.append(f"{declared} (declare {_normalize(declared)})")
    assert offenders == [], (
        "Dependabot's uv updater matches pyproject requirements case-sensitively; "
        f"declare the PEP 503 normalized name: {offenders}"
    )
