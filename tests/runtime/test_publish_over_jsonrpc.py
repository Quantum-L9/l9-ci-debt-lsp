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

import hashlib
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

from l9_debt_lsp import __version__

ROOT = Path(__file__).resolve().parents[2]
D14 = "pack identity incompatible, D14"
NO_ACTIVE_PACK = "No defense pack is active; only the packaged SDK baseline profile"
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
        if "eval(" in content:
            # One finding per eval( line, located where it is in the buffer
            # the server evaluated; the message names that buffer's digest so
            # a test can compare it with the editor's buffer.
            findings = []
            evidence = []
            for index, text in enumerate(content.split("\\n")):
                if "eval(" not in text:
                    continue
                column = text.index("eval(") + 1
                location = Location(path, index + 1, column, index + 1, column + 5)
                key = digest[:12] + "_" + str(index)
                evidence.append(
                    Evidence(
                        evidence_id="evidence_" + key,
                        evidence_type="semgrep_match",
                        message="eval( executes arbitrary code",
                        locations=(location,),
                    )
                )
                findings.append(
                    Finding(
                        finding_id="finding_" + key,
                        provider_id="semgrep",
                        provider_rule_id="l9.baseline.python.exec-eval-use",
                        canonical_rule_id="L9-PYTHON-EXEC-EVAL-USE",
                        message="Use of eval() [buffer sha256 " + digest + "]",
                        severity="informational",
                        evidence_ids=("evidence_" + key,),
                        locations=(location,),
                    )
                )
            return SourceEvaluation(
                path=path,
                content_sha256=digest,
                complete=True,
                findings=tuple(findings),
                evidence=tuple(evidence),
            )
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

    def __init__(self, tmp_path: Path, *, pythonpath: list[Path] | None = None) -> None:
        """Serve from the checkout with the stand-in SDK, or, given
        ``pythonpath``, from exactly those entries (an installed wheel) with
        the interpreter's real ``l9_ci`` SDK and no stand-in."""
        if pythonpath is None:
            fake_root = tmp_path / "fake_sdk"
            package = fake_root / "l9_ci"
            package.mkdir(parents=True)
            (package / "__init__.py").write_text("", encoding="utf-8")
            (package / "evaluation.py").write_text(FAKE_EVALUATION, encoding="utf-8")
            pythonpath = [fake_root, ROOT / "src"]
        env = {
            **os.environ,
            "PYTHONPATH": os.pathsep.join(str(entry) for entry in pythonpath),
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
        self.initialize_result: dict[str, Any] = {}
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
        response = self.request(
            "initialize",
            {"processId": None, "rootUri": root.as_uri(), "capabilities": {}},
        )
        self.initialize_result = response["result"]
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

    def change_ranges(
        self, uri: str, changes: list[dict[str, Any]], version: int
    ) -> None:
        """Send ``changes`` verbatim: ranged (incremental) and/or rangeless."""
        self.notify(
            "textDocument/didChange",
            {
                "textDocument": {"uri": uri, "version": version},
                "contentChanges": changes,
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


# With no pack installed the server serves the unconfigured placeholder. The
# result is still explicitly baseline-only (an incompleteness limitation), but
# it must not blame a pack identity that does not exist (D14 is about packs).


def test_known_bad_edit_without_a_pack_is_flagged_and_baseline_only(
    client: Any,
) -> None:
    language_client, workspace = client
    uri = (workspace / "app.py").as_uri()
    language_client.open(uri, KNOWN_BAD)
    diagnostics = language_client.first_publication(uri)
    assert "L9-PYTHON-BROAD-EXCEPT" in codes(diagnostics)
    assert NO_ACTIVE_PACK in messages(diagnostics)
    assert D14 not in messages(diagnostics)


def test_known_good_edit_without_a_pack_names_baseline_only(client: Any) -> None:
    language_client, workspace = client
    uri = (workspace / "app.py").as_uri()
    language_client.open(uri, KNOWN_GOOD)
    diagnostics = language_client.first_publication(uri)
    assert "L9-PYTHON-BROAD-EXCEPT" not in codes(diagnostics)
    assert NO_ACTIVE_PACK in messages(diagnostics)
    assert D14 not in messages(diagnostics)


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


# LSP-SYNC-KIND: the text-document sync kind the client receives is the one
# didChange honours. On a8cd17b2 pygls advertised Incremental (its default),
# the custom initialize result (Full, quickfix CodeActionOptions) never reached
# the client, and didChange took the last change's text as the whole buffer.

EVAL_BASE = "def f(value):\n    x = 1\n    return value\n"
EVAL_RULE = "L9-PYTHON-EXEC-EVAL-USE"


def ranged(start: tuple[int, int], end: tuple[int, int], text: str) -> dict[str, Any]:
    return {
        "range": {
            "start": {"line": start[0], "character": start[1]},
            "end": {"line": end[0], "character": end[1]},
        },
        "text": text,
    }


def eval_diagnostics(diagnostics: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [item for item in diagnostics if item.get("code") == EVAL_RULE]


def buffer_digest(text: str) -> str:
    return "[buffer sha256 " + hashlib.sha256(text.encode("utf-8")).hexdigest() + "]"


def test_initialize_advertises_the_sync_kind_and_capabilities_the_server_declares(
    client: Any,
) -> None:
    language_client, _workspace = client
    result = language_client.initialize_result
    sync = result["capabilities"]["textDocumentSync"]
    # Exactly one sync kind is advertised, and it is Incremental (2).
    assert isinstance(sync, dict)
    assert sync["change"] == 2
    assert sync["openClose"] is True
    assert result["capabilities"]["codeActionProvider"] == {
        "codeActionKinds": ["quickfix"],
        "resolveProvider": False,
    }
    assert result["serverInfo"] == {"name": "l9-ci-debt-lsp", "version": __version__}


def test_a_ranged_change_is_analysed_at_the_edited_line(client: Any) -> None:
    language_client, workspace = client
    uri = (workspace / "app.py").as_uri()
    language_client.open(uri, EVAL_BASE, version=1)
    assert not eval_diagnostics(language_client.first_publication(uri))
    # value -> eval(value) on line 2 (0-based), characters 11..16, unsaved.
    language_client.change_ranges(uri, [ranged((2, 11), (2, 16), "eval(value)")], 2)
    expected = "def f(value):\n    x = 1\n    return eval(value)\n"
    found = eval_diagnostics(language_client.first_publication(uri))
    assert len(found) == 1
    assert found[0]["range"]["start"]["line"] == 2
    assert found[0]["range"]["start"]["character"] == 11
    assert buffer_digest(expected) in found[0]["message"]


def test_the_server_buffer_equals_the_editor_buffer_after_every_change(
    client: Any,
) -> None:
    language_client, workspace = client
    uri = (workspace / "app.py").as_uri()
    editor = "x = eval(a)\n"
    language_client.open(uri, editor, version=1)
    found = eval_diagnostics(language_client.first_publication(uri))
    assert buffer_digest(editor) in found[0]["message"]
    steps: list[tuple[list[dict[str, Any]], str]] = [
        # Insert two lines before line 0: the finding moves to line 2.
        ([ranged((0, 0), (0, 0), "import os\n\n")], "import os\n\nx = eval(a)\n"),
        # Several ranged changes in one notification, applied in order.
        (
            [
                ranged((2, 9), (2, 10), "b"),
                ranged((3, 0), (3, 0), "y = eval(b)\n"),
            ],
            "import os\n\nx = eval(b)\ny = eval(b)\n",
        ),
        # A deletion spanning lines.
        ([ranged((0, 0), (2, 0), "")], "x = eval(b)\ny = eval(b)\n"),
    ]
    for version, (changes, expected) in enumerate(steps, start=2):
        language_client.change_ranges(uri, changes, version)
        found = eval_diagnostics(language_client.first_publication(uri))
        lines = [n for n, text in enumerate(expected.split("\n")) if "eval(" in text]
        assert [item["range"]["start"]["line"] for item in found] == lines
        assert all(buffer_digest(expected) in item["message"] for item in found)


def test_a_change_without_a_range_replaces_the_whole_document(client: Any) -> None:
    language_client, workspace = client
    uri = (workspace / "app.py").as_uri()
    language_client.open(uri, EVAL_BASE, version=1)
    assert not eval_diagnostics(language_client.first_publication(uri))
    replacement = "\n\n\nz = eval(q)\n"
    language_client.change_ranges(uri, [{"text": replacement}], 2)
    found = eval_diagnostics(language_client.first_publication(uri))
    assert [item["range"]["start"]["line"] for item in found] == [3]
    assert buffer_digest(replacement) in found[0]["message"]
