"""LSP-PUBLISH-FIX: diagnostics reach the editor over real JSON-RPC.

The independent E2E at #96 (7a3ae4c7) received no ``textDocument/
publishDiagnostics`` for any evaluation: recording a document's dependencies
bumped the workspace generation after the freshness check, so every result
was stale against itself and the publisher dropped it silently. These tests
drive the real server process (``python -m l9_debt_lsp.server``) over stdio
with ``initialize``, ``didOpen`` and ``didChange`` and read what the editor
receives.

The SDK evaluator is a stand-in ``l9_ci.evaluation`` module placed first on
the server's ``PYTHONPATH``; it has the public names and record shapes of SDK
ADR 0026 so the run is deterministic without a Semgrep binary. Everything
else -- JSON-RPC, the adapter, scheduler, workspace, projection, builder and
publisher -- is the shipped code.
"""

from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
D14 = "pack identity incompatible, D14"
KNOWN_BAD = "def f():\n    try:\n        g()\n    except:\n        pass\n"
KNOWN_GOOD = "def f():\n    return 1\n"
TIMEOUT = 30.0

FAKE_EVALUATION = textwrap.dedent(
    '''
    """Deterministic stand-in for l9_ci.evaluation (SDK ADR 0026 names/shapes)."""
    import hashlib
    import time
    from dataclasses import dataclass, field

    SOURCE_EVALUATION_PROTOCOL = "l9.source-evaluation"
    SOURCE_EVALUATION_SCHEMA_VERSION = "1.0.0"


    class SourceEvaluationError(ValueError):
        pass


    @dataclass(frozen=True)
    class PackRuleset:
        pack_id: str


    @dataclass(frozen=True)
    class Location:
        normalized_path: str
        start_line: int
        start_column: int
        end_line: int
        end_column: int


    @dataclass(frozen=True)
    class Evidence:
        evidence_id: str
        evidence_type: str
        message: str
        locations: tuple


    @dataclass(frozen=True)
    class Finding:
        finding_id: str
        provider_id: str
        provider_rule_id: str
        canonical_rule_id: str
        message: str
        severity: str
        evidence_ids: tuple
        locations: tuple
        limitations: tuple = ()


    @dataclass(frozen=True)
    class SourceEvaluation:
        path: str
        content_sha256: str
        complete: bool
        findings: tuple = ()
        evidence: tuple = ()
        limitations: tuple = field(default_factory=tuple)


    def evaluate_source(path, content, ruleset, **_kwargs):
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
        if "SEMGREP_ABSENT" in content:
            return SourceEvaluation(
                path=path,
                content_sha256=digest,
                complete=False,
                limitations=(
                    "Semgrep is not installed: no `semgrep` executable on PATH",
                ),
            )
        if "SLOW_SUPERSEDED" in content:
            time.sleep(3.0)
        if "except:" not in content:
            return SourceEvaluation(path=path, content_sha256=digest, complete=True)
        line = content.split("\\n").index("    except:") + 1
        location = Location(path, line, 5, line, 12)
        message = "Broad exception handler"
        if "SLOW_SUPERSEDED" in content:
            message += " (SLOW)"
        return SourceEvaluation(
            path=path,
            content_sha256=digest,
            complete=True,
            findings=(
                Finding(
                    finding_id="finding_" + digest[:16],
                    provider_id="semgrep",
                    provider_rule_id="l9.baseline.python.broad-except",
                    canonical_rule_id="L9-PYTHON-BROAD-EXCEPT",
                    message=message,
                    severity="informational",
                    evidence_ids=("evidence_" + digest[:16],),
                    locations=(location,),
                ),
            ),
            evidence=(
                Evidence(
                    evidence_id="evidence_" + digest[:16],
                    evidence_type="semgrep_match",
                    message="except: catches everything",
                    locations=(location,),
                ),
            ),
        )
    '''
)


class LanguageClient:
    """Minimal stdio JSON-RPC client for one server process."""

    def __init__(self, tmp_path: Path) -> None:
        fake_root = tmp_path / "fake_sdk"
        package = fake_root / "l9_ci"
        package.mkdir(parents=True)
        (package / "__init__.py").write_text("", encoding="utf-8")
        (package / "evaluation.py").write_text(FAKE_EVALUATION, encoding="utf-8")
        env = {
            **os.environ,
            "PYTHONPATH": os.pathsep.join([str(fake_root), str(ROOT / "src")]),
            "L9_DEBT_LSP_STATE_ROOT": str(tmp_path / "state"),
        }
        self._process = subprocess.Popen(
            [sys.executable, "-m", "l9_debt_lsp.server"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            cwd=str(tmp_path),
        )
        self.notifications: queue.Queue[dict[str, Any]] = queue.Queue()
        self._responses: dict[int, dict[str, Any]] = {}
        self._next_id = 0
        self.stderr = b""
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=self._drain_stderr, daemon=True).start()

    def _drain_stderr(self) -> None:
        assert self._process.stderr is not None
        self.stderr = self._process.stderr.read()

    def _read(self) -> None:
        assert self._process.stdout is not None
        stream = self._process.stdout
        while True:
            headers: dict[str, str] = {}
            while True:
                line = stream.readline()
                if not line:
                    return
                if line in (b"\r\n", b"\n"):
                    break
                name, _, value = line.decode("ascii").partition(":")
                headers[name.strip().lower()] = value.strip()
            body = stream.read(int(headers["content-length"]))
            message = json.loads(body)
            if "id" in message and "method" not in message:
                self._responses[message["id"]] = message
            else:
                self.notifications.put(message)

    def _send(self, message: dict[str, Any]) -> None:
        assert self._process.stdin is not None
        payload = json.dumps({"jsonrpc": "2.0", **message}).encode("utf-8")
        self._process.stdin.write(
            b"Content-Length: " + str(len(payload)).encode("ascii") + b"\r\n\r\n"
        )
        self._process.stdin.write(payload)
        self._process.stdin.flush()

    def request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        self._next_id += 1
        request_id = self._next_id
        self._send({"id": request_id, "method": method, "params": params})
        deadline = time.monotonic() + TIMEOUT
        while request_id not in self._responses:
            if time.monotonic() > deadline:
                raise AssertionError(f"no response to {method}")
            time.sleep(0.01)
        return self._responses.pop(request_id)

    def notify(self, method: str, params: dict[str, Any]) -> None:
        self._send({"method": method, "params": params})

    def initialize(self, root: Path) -> None:
        self.request(
            "initialize",
            {"processId": None, "rootUri": root.as_uri(), "capabilities": {}},
        )
        self.notify("initialized", {})

    def open(self, uri: str, text: str, version: int = 1) -> None:
        self.notify(
            "textDocument/didOpen",
            {
                "textDocument": {
                    "uri": uri,
                    "languageId": "python",
                    "version": version,
                    "text": text,
                }
            },
        )

    def change(self, uri: str, text: str, version: int) -> None:
        self.notify(
            "textDocument/didChange",
            {
                "textDocument": {"uri": uri, "version": version},
                "contentChanges": [{"text": text}],
            },
        )

    def publications(self, uri: str, *, wait: float) -> list[list[dict[str, Any]]]:
        """Every publishDiagnostics for ``uri`` received within ``wait`` s."""
        received: list[list[dict[str, Any]]] = []
        deadline = time.monotonic() + wait
        while time.monotonic() < deadline:
            try:
                message = self.notifications.get(timeout=0.05)
            except queue.Empty:
                continue
            if (
                message.get("method") == "textDocument/publishDiagnostics"
                and message["params"]["uri"] == uri
            ):
                received.append(message["params"]["diagnostics"])
        return received

    def first_publication(self, uri: str) -> list[dict[str, Any]]:
        deadline = time.monotonic() + TIMEOUT
        while time.monotonic() < deadline:
            try:
                message = self.notifications.get(timeout=0.1)
            except queue.Empty:
                continue
            if (
                message.get("method") == "textDocument/publishDiagnostics"
                and message["params"]["uri"] == uri
            ):
                return list(message["params"]["diagnostics"])
        raise AssertionError(
            "no publishDiagnostics for "
            + uri
            + "\nserver stderr:\n"
            + self.stderr.decode("utf-8", "replace")[-4000:]
        )

    def close(self) -> None:
        try:
            self.request("shutdown", {})
            self.notify("exit", {})
            self._process.wait(timeout=10)
        except Exception:
            self._process.kill()
            self._process.wait(timeout=10)


@pytest.fixture
def client(tmp_path: Path) -> Any:
    language_client = LanguageClient(tmp_path)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    language_client.initialize(workspace)
    try:
        yield language_client, workspace
    finally:
        language_client.close()


def codes(diagnostics: list[dict[str, Any]]) -> list[str]:
    return [str(item.get("code")) for item in diagnostics]


def messages(diagnostics: list[dict[str, Any]]) -> str:
    return " ".join(str(item.get("message", "")) for item in diagnostics)


def test_known_bad_edit_publishes_the_finding_and_d14(client: Any) -> None:
    language_client, workspace = client
    uri = (workspace / "app.py").as_uri()
    language_client.open(uri, KNOWN_BAD)
    diagnostics = language_client.first_publication(uri)
    assert "L9-PYTHON-BROAD-EXCEPT" in codes(diagnostics)
    assert D14 in messages(diagnostics)


def test_known_good_edit_publishes_and_names_d14(client: Any) -> None:
    language_client, workspace = client
    uri = (workspace / "app.py").as_uri()
    language_client.open(uri, KNOWN_GOOD)
    diagnostics = language_client.first_publication(uri)
    assert "L9-PYTHON-BROAD-EXCEPT" not in codes(diagnostics)
    assert D14 in messages(diagnostics)


def test_incomplete_scan_is_published_as_incomplete_not_clean(client: Any) -> None:
    language_client, workspace = client
    uri = (workspace / "app.py").as_uri()
    language_client.open(uri, KNOWN_BAD + "# SEMGREP_ABSENT\n")
    diagnostics = language_client.first_publication(uri)
    assert "l9.analysis.incomplete" in codes(diagnostics)
    assert "Semgrep is not installed" in messages(diagnostics)


def test_a_superseded_version_is_not_published(client: Any) -> None:
    language_client, workspace = client
    uri = (workspace / "app.py").as_uri()
    # Version 1 is slow and has a finding; version 2 arrives while it runs.
    language_client.open(uri, KNOWN_BAD + "# SLOW_SUPERSEDED\n", version=1)
    time.sleep(0.5)
    language_client.change(uri, KNOWN_GOOD, version=2)
    published = language_client.publications(uri, wait=8.0)
    assert published, "the current version must be published"
    assert published[-1] and "L9-PYTHON-BROAD-EXCEPT" not in codes(published[-1])
    # Version 1's finding (marked SLOW) is never shown, at any point.
    assert all("(SLOW)" not in messages(item) for item in published)


def test_a_new_version_after_publication_is_published_again(client: Any) -> None:
    language_client, workspace = client
    uri = (workspace / "app.py").as_uri()
    language_client.open(uri, KNOWN_GOOD, version=1)
    assert "L9-PYTHON-BROAD-EXCEPT" not in codes(language_client.first_publication(uri))
    language_client.change(uri, KNOWN_BAD, version=2)
    assert "L9-PYTHON-BROAD-EXCEPT" in codes(language_client.first_publication(uri))
