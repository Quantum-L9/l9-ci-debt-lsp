"""An active pack that cannot be used is named, never read as "no pack".

Three states must stay distinguishable to whoever receives the diagnostics:

- nothing is installed and activated ("No defense pack is active");
- a pack is active but its state on disk cannot be loaded;
- a pack is active but has been retired since it was activated.

The last two serve the baseline placeholder. #134 gave that placeholder one
fixed limitation and dropped the reason it was being served, so a corrupt pack
read as no pack. Retirement was checked at install and activation only, so a
pack retired afterwards kept being evaluated and attributed.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest

import l9_debt_lsp.server as server_module
from l9_debt_lsp.packs.activation import ActivationManager
from l9_debt_lsp.packs.errors import PackRetiredError, RollbackError
from l9_debt_lsp.packs.paths import StatePaths
from tests.analysis.test_semgrep_reference import (
    SCHEMAS,
    VERSION,
    install_and_activate,
)
from tests.runtime.test_activation import create_installed_pack
from tests.runtime.test_publish_over_jsonrpc import (
    KNOWN_BAD,
    LanguageClient,
    codes,
    messages,
)

NO_ACTIVE_PACK = "No defense pack is active"


def retire(paths: StatePaths, pack_id: str, version: str) -> None:
    paths.retired_packs.parent.mkdir(parents=True, exist_ok=True)
    paths.retired_packs.write_text(
        json.dumps(
            {
                "schema_version": "l9.retired-pack-registry/v1",
                "retired": [
                    {
                        "pack_id": pack_id,
                        "pack_version": version,
                        "reason": "withdrawn by the publisher",
                        "retired_at": "2026-12-21T00:00:00Z",
                        "issuer": "test",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )


@pytest.fixture
def workspace(tmp_path: Path) -> Iterator[Path]:
    root = tmp_path / "workspace"
    root.mkdir()
    yield root


def published(tmp_path: Path, workspace: Path) -> tuple[list[str], str, str]:
    """Codes, messages and raw text the server publishes for a known-bad file."""
    client = LanguageClient(tmp_path)
    try:
        client.initialize(workspace)
        uri = (workspace / "app.py").as_uri()
        client.open(uri, KNOWN_BAD)
        diagnostics = client.first_publication(uri)
    finally:
        client.close()
    return codes(diagnostics), messages(diagnostics), json.dumps(diagnostics)


def test_a_corrupt_active_pack_is_not_reported_as_no_pack(
    tmp_path: Path, workspace: Path
) -> None:
    paths, _pack_id = install_and_activate(tmp_path / "state", tmp_path)
    paths.active.write_text("not json", encoding="utf-8")

    found, text, _raw = published(tmp_path, workspace)
    assert "The active defense pack could not be loaded" in text
    assert NO_ACTIVE_PACK not in text
    assert "L9-PYTHON-BROAD-EXCEPT" in found  # the baseline still runs


def test_a_pack_retired_after_activation_is_not_served(
    tmp_path: Path, workspace: Path
) -> None:
    paths, pack_id = install_and_activate(tmp_path / "state", tmp_path)
    retire(paths, pack_id, VERSION)

    found, text, raw = published(tmp_path, workspace)
    assert "retired" in text and pack_id in text
    assert NO_ACTIVE_PACK not in text
    assert "L9-PYTHON-BROAD-EXCEPT" in found
    # Nothing is attributed to the retired pack.
    assert f'"rule_pack_id": "{pack_id}"' not in raw


def test_a_retired_active_pack_is_not_the_configured_pack(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths, pack_id = install_and_activate(tmp_path / "state", tmp_path)
    monkeypatch.setattr(server_module, "state_paths", paths)
    assert server_module.configured_active_pack_id() == pack_id
    retire(paths, pack_id, VERSION)
    assert server_module.configured_active_pack_id() is None


def test_retirement_refuses_activation_and_rollback_and_keeps_the_active_pack(
    tmp_path: Path,
) -> None:
    paths = StatePaths(tmp_path / "state")
    paths.initialize()
    old, new = "pack_" + "1" * 64, "pack_" + "2" * 64
    for pack_id, version in ((old, "1.0.0"), (new, "2.0.0")):
        create_installed_pack(
            paths, pack_id=pack_id, version=version, archive_hash="e" * 64
        )
    manager = ActivationManager(paths=paths, schema_root=SCHEMAS)
    manager.activate(old)
    manager.activate(new)
    retire(paths, old, "1.0.0")

    with pytest.raises(PackRetiredError):
        manager.activate(old)
    with pytest.raises(RollbackError, match="retired"):
        manager.rollback()
    active = manager.load_active()
    assert active is not None and active.pack_id == new
