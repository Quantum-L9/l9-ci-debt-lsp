"""Headless check: run the real language server over stdio on named files.

A host that cannot start a plugin language server (hosted Claude Code, a
scripted observer) still needs the editor's diagnosis. This module is the
LSP-owned adapter for that case. It is a language *client*, not a second
evaluator: it starts ``l9_debt_lsp.server`` with the same interpreter, so with
the same installed package, SDK evaluator, Semgrep, state root, trusted pack
and policy, opens each file the way an editor does, and returns exactly the
``textDocument/publishDiagnostics`` the server published, untouched. Canonical
rule identity, pack lineage, ``analysis_status`` and limitations therefore stay
the server's own.

Outcomes per file, never a guess:

``published``
    the server published diagnostics for document version 1; ``diagnostics``
    is that publication (an empty list is a clean, complete analysis only when
    the server said so, which it does by publishing nothing to flag).
``unsupported``
    the file's language is not one the SDK evaluator supports; it was not sent.
``timeout``
    no publication arrived within the budget; this is incomplete, never clean.
``unreadable``
    the file could not be read as UTF-8 text.

If the server itself cannot start or initialize, every requested file is
reported ``server_unavailable`` and the exit status is 1.

Usage::

    l9-debt-lsp-check [--root DIR] [--timeout SECONDS] FILE...

A host that shows its reader only some of the published findings names those
lines in ``L9_DEBT_LSP_VISIBLE_LINES``, a JSON object of absolute path to
inclusive 1-based ``[first, last]`` ranges. The output is the same; only a
finding on those lines counts as shown. A file it does not name, or an unset or
unreadable value, means every line.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import queue
import subprocess
import sys
import threading
import time
from collections.abc import Sequence
from pathlib import Path
from typing import IO, Any

from l9_debt_lsp import __version__

SCHEMA = "l9.lsp-check-result/v1"
SERVER_MODULE = "l9_debt_lsp.server"
VISIBLE_LINES_ENV = "L9_DEBT_LSP_VISIBLE_LINES"

# LSP language ids for the suffixes the SDK source evaluator supports
# (l9_debt_lsp.analysis.sdk_session.LANGUAGE_SUFFIX is the inverse map).
LANGUAGE_BY_SUFFIX = {
    ".py": "python",
    ".pyi": "python",
    ".ts": "typescript",
    ".tsx": "typescriptreact",
}

DEFAULT_TIMEOUT = 10.0
STARTUP_TIMEOUT = 20.0
SHUTDOWN_TIMEOUT = 5.0


class ServerUnavailableError(RuntimeError):
    """The language server did not start or did not answer ``initialize``."""


class _StdioSession:
    """One server process and its JSON-RPC stream."""

    def __init__(self, env: dict[str, str]) -> None:
        self._process = subprocess.Popen(
            [sys.executable, "-m", SERVER_MODULE],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
        )
        self.messages: queue.Queue[dict[str, Any]] = queue.Queue()
        self._stderr = b""
        self._next_id = 0
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=self._drain_stderr, daemon=True).start()

    def _drain_stderr(self) -> None:
        stream = self._process.stderr
        if stream is not None:
            self._stderr = stream.read()

    def _read(self) -> None:
        stream: IO[bytes] | None = self._process.stdout
        if stream is None:
            return
        while True:
            headers: dict[str, str] = {}
            while True:
                line = stream.readline()
                if not line:
                    return
                if line in (b"\r\n", b"\n"):
                    break
                name, _, value = line.decode("ascii", "replace").partition(":")
                headers[name.strip().lower()] = value.strip()
            length = headers.get("content-length")
            if length is None or not length.isdigit():
                return
            body = stream.read(int(length))
            try:
                self.messages.put(json.loads(body))
            except ValueError:
                return

    def send(self, message: dict[str, Any]) -> None:
        stdin = self._process.stdin
        if stdin is None:
            raise ServerUnavailableError("server stdin is closed")
        payload = json.dumps({"jsonrpc": "2.0", **message}).encode("utf-8")
        try:
            stdin.write(b"Content-Length: %d\r\n\r\n" % len(payload) + payload)
            stdin.flush()
        except (BrokenPipeError, OSError) as error:
            raise ServerUnavailableError(f"server stdin failed: {error}") from error

    def request(self, method: str, params: Any, timeout: float) -> dict[str, Any]:
        self._next_id += 1
        request_id = self._next_id
        self.send({"id": request_id, "method": method, "params": params})
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or self._process.poll() is not None:
                raise ServerUnavailableError(
                    f"no response to {method}: {self.stderr_tail()}"
                )
            try:
                message = self.messages.get(timeout=min(remaining, 0.1))
            except queue.Empty:
                continue
            if message.get("id") == request_id and "method" not in message:
                return message
            # Not this response: keep it for the notification readers.
            self.messages.put(message)
            time.sleep(0.005)

    def notify(self, method: str, params: Any) -> None:
        self.send({"method": method, "params": params})

    def stderr_tail(self) -> str:
        return self._stderr.decode("utf-8", "replace")[-2000:]

    def close(self) -> None:
        with contextlib.suppress(ServerUnavailableError):
            self.request("shutdown", None, SHUTDOWN_TIMEOUT)
        with contextlib.suppress(ServerUnavailableError):
            self.notify("exit", None)
        try:
            self._process.wait(timeout=SHUTDOWN_TIMEOUT)
        except subprocess.TimeoutExpired:
            self._process.kill()
            self._process.wait()
        # Close our end explicitly: a buffered write left for a server that
        # already exited would otherwise surface as BrokenPipeError at GC.
        for pipe in (self._process.stdin, self._process.stdout):
            if pipe is not None:
                with contextlib.suppress(OSError):
                    pipe.close()


def _visible_lines(value: str | None) -> dict[str, Any]:
    try:
        data = json.loads(value or "{}")
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _wait_for_publication(
    session: _StdioSession, uri: str, timeout: float
) -> list[dict[str, Any]] | None:
    deadline = time.monotonic() + timeout
    held: list[dict[str, Any]] = []
    try:
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            try:
                message = session.messages.get(timeout=min(remaining, 0.1))
            except queue.Empty:
                continue
            params = message.get("params")
            if (
                message.get("method") == "textDocument/publishDiagnostics"
                and isinstance(params, dict)
                and params.get("uri") == uri
            ):
                diagnostics = params.get("diagnostics")
                return list(diagnostics) if isinstance(diagnostics, list) else []
            held.append(message)
    finally:
        for message in held:
            session.messages.put(message)


def check_files(
    files: Sequence[Path],
    *,
    root: Path,
    timeout: float = DEFAULT_TIMEOUT,
    env: dict[str, str] | None = None,
) -> tuple[int, dict[str, Any]]:
    """Open ``files`` in one real server session; return (exit status, result)."""
    started = time.monotonic()
    results: list[dict[str, Any]] = []
    pending: list[tuple[dict[str, Any], str, str, str]] = []
    for path in files:
        resolved = path.resolve()
        entry: dict[str, Any] = {"path": str(resolved), "uri": resolved.as_uri()}
        results.append(entry)
        language = LANGUAGE_BY_SUFFIX.get(resolved.suffix)
        if language is None:
            entry["status"] = "unsupported"
            entry["reason"] = (
                f"no SDK source evaluator for {resolved.suffix or 'this file'}"
            )
            continue
        try:
            text = resolved.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as error:
            entry["status"] = "unreadable"
            entry["reason"] = str(error)
            continue
        entry["content_sha256"] = hashlib.sha256(text.encode("utf-8")).hexdigest()
        pending.append((entry, resolved.as_uri(), language, text))

    status = 0
    if pending:
        environment = env if env is not None else dict(os.environ)
        visible = _visible_lines(environment.get(VISIBLE_LINES_ENV))
        session = _StdioSession(environment)
        try:
            initialize = session.request(
                "initialize",
                {
                    "processId": os.getpid(),
                    "rootUri": root.resolve().as_uri(),
                    "capabilities": {},
                    "clientInfo": {"name": "l9-debt-lsp-check"},
                },
                STARTUP_TIMEOUT,
            )
            server_info = initialize.get("result", {}).get("serverInfo")
            session.notify("initialized", {})
            for entry, uri, language, text in pending:
                # The next check is another server process, so this server
                # keeps what the document showed (runtime/outcome_baselines).
                session.notify(
                    "l9/telemetry/oneShotDocument",
                    {"uri": uri, "visibleLines": visible.get(entry["path"])},
                )
                session.notify(
                    "textDocument/didOpen",
                    {
                        "textDocument": {
                            "uri": uri,
                            "languageId": language,
                            "version": 1,
                            "text": text,
                        }
                    },
                )
                diagnostics = _wait_for_publication(session, uri, timeout)
                if diagnostics is None:
                    entry["status"] = "timeout"
                    entry["reason"] = (
                        f"no publishDiagnostics within {timeout:g} s; "
                        "analysis incomplete, not clean"
                    )
                else:
                    entry["status"] = "published"
                    entry["document_version"] = 1
                    entry["diagnostics"] = diagnostics
                session.notify("textDocument/didClose", {"textDocument": {"uri": uri}})
        except ServerUnavailableError as error:
            status = 1
            for entry, *_ in pending:
                if "status" not in entry:
                    entry["status"] = "server_unavailable"
                    entry["reason"] = str(error)
            server_info = None
        finally:
            session.close()
    else:
        server_info = None

    return status, {
        "schema": SCHEMA,
        "server": server_info,
        "elapsed_ms": round((time.monotonic() - started) * 1000),
        "files": results,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="l9-debt-lsp-check",
        description=(
            "Open files in the real L9 CI Debt language server over stdio and "
            "print its published diagnostics as JSON."
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"l9-debt-lsp-check {__version__}",
    )
    parser.add_argument("files", nargs="+", type=Path)
    parser.add_argument(
        "--root",
        type=Path,
        default=Path.cwd(),
        help="workspace root sent as rootUri (default: the current directory)",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT,
        help="seconds to wait for each file's publication (default: %(default)s)",
    )
    args = parser.parse_args(argv)
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    status, result = check_files(args.files, root=args.root, timeout=args.timeout)
    json.dump(result, sys.stdout, sort_keys=True)
    sys.stdout.write("\n")
    return status


if __name__ == "__main__":
    raise SystemExit(main())
