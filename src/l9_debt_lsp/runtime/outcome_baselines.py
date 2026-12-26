"""Baselines that outlive one server process, for the headless check.

An editor keeps one server running, so what a document showed stays in memory.
``l9-debt-lsp-check`` starts a server per check: without a kept baseline every
check would show the same findings again and could never see one resolved.

One small file per document under ``<state root>/outcome-baselines/``. It holds
the attribution an outcome event may carry (rule, finding and pack ids) and a
count per rule; the document is named by its hashed identity. No source, no
path and no message. Nothing here is ever sent, and a file unused for
``RETENTION_DAYS`` is removed.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from l9_debt_lsp.packs.jsonio import load_json, write_canonical_json
from l9_debt_lsp.packs.paths import StatePaths
from l9_debt_lsp.runtime.rule_outcomes import Baseline

SCHEMA = "l9.outcome-baseline/v1"
RETENTION_DAYS = 30
_KEPT_KEYS = (
    "rule_pack_id",
    "rule_pack_version",
    "corpus_snapshot",
    "canonical_rule_id",
    "provider_rule_id",
    "finding_id",
    "analysis_request_id",
)


def _directory(paths: StatePaths) -> Path:
    return paths.root / "outcome-baselines"


def load(paths: StatePaths, document_id: str) -> Baseline | None:
    """The kept baseline, or ``None`` when there is none that can be read."""
    try:
        data = load_json(_directory(paths) / f"{document_id}.json")
        if data["schema_version"] != SCHEMA:
            return None
        findings: Any = data["findings"]
        return Baseline(
            document_version=-1,
            rule_pack_id=str(data["rule_pack_id"]),
            rule_pack_version=str(data["rule_pack_version"]),
            findings=None
            if findings is None
            else tuple({key: one.get(key) for key in _KEPT_KEYS} for one in findings),
            shown={str(rule): int(count) for rule, count in data["shown"].items()},
        )
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def save(paths: StatePaths, document_id: str, baseline: Baseline) -> None:
    directory = _directory(paths)
    directory.mkdir(parents=True, exist_ok=True)
    directory.chmod(0o700)
    write_canonical_json(
        directory / f"{document_id}.json",
        {
            "schema_version": SCHEMA,
            "rule_pack_id": baseline.rule_pack_id,
            "rule_pack_version": baseline.rule_pack_version,
            "findings": None
            if baseline.findings is None
            else [
                {key: one.get(key) for key in _KEPT_KEYS} for one in baseline.findings
            ],
            "shown": baseline.shown,
        },
    )
    _prune(directory)


def _prune(directory: Path) -> None:
    oldest = time.time() - RETENTION_DAYS * 86400
    for path in directory.glob("doc_*.json"):
        try:
            if path.stat().st_mtime < oldest:
                path.unlink()
        except FileNotFoundError:
            continue
