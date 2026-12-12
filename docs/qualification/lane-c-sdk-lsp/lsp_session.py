"""LANE C steps 3-4: a real stdio LSP session against l9-ci-debt-lsp.

Usage:
    python lsp_session.py --server-python <venv python> --out <dir>
        [--path-prefix <dir holding semgrep>]

It copies the *.fixture files beside this script into a fresh temporary
workspace (dropping the .fixture suffix, so this repository's own CI never
scans them), starts ``python -m l9_debt_lsp.server`` over stdio with an
isolated HOME and state root, and drives:

1. initialize / initialized;
2. didOpen of the Python fixture, then waits for its publishDiagnostics;
3. a burst of three didChange notifications (versions 2, 3, 4) sent with no
   wait between them, then waits for the publication that follows; earlier
   versions must not be published (stale-result suppression);
4. didOpen of the YAML and TOML fixtures, each awaited;
5. l9/health and l9/serverCapabilities requests;
6. shutdown / exit.

Every frame in both directions is written to ``<out>/transcript.jsonl`` with
a monotonic timestamp; the server's stderr goes to ``<out>/server-stderr.log``;
``<out>/summary.json`` lists each publication by URI and version.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
FIXTURES = HERE / "fixtures"
PUBLISH = "textDocument/publishDiagnostics"
WAIT_SECONDS = 120.0


class Client:
    def __init__(self, process: asyncio.subprocess.Process, transcript: Path) -> None:
        self._process = process
        self._transcript = transcript.open("w", encoding="utf-8")
        self._started = time.monotonic()
        self._next_id = 1
        self._pending: dict[int, asyncio.Future[Any]] = {}
        self.publications: list[dict[str, Any]] = []
        self._publication_event = asyncio.Event()
        self._reader = asyncio.ensure_future(self._read_loop())

    def _log(self, direction: str, message: dict[str, Any]) -> None:
        record = {
            "t": round(time.monotonic() - self._started, 3),
            "dir": direction,
            "msg": message,
        }
        self._transcript.write(json.dumps(record, sort_keys=True) + "\n")
        self._transcript.flush()

    async def _send(self, message: dict[str, Any]) -> None:
        body = json.dumps(message).encode("utf-8")
        header = f"Content-Length: {len(body)}\r\n\r\n".encode("ascii")
        assert self._process.stdin is not None
        self._process.stdin.write(header + body)
        await self._process.stdin.drain()
        self._log("client->server", message)

    async def request(self, method: str, params: Any) -> Any:
        request_id = self._next_id
        self._next_id += 1
        future: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        self._pending[request_id] = future
        await self._send(
            {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}
        )
        return await asyncio.wait_for(future, WAIT_SECONDS)

    async def notify(self, method: str, params: Any) -> None:
        await self._send({"jsonrpc": "2.0", "method": method, "params": params})

    async def _read_loop(self) -> None:
        stdout = self._process.stdout
        assert stdout is not None
        while True:
            headers: dict[str, str] = {}
            while True:
                line = await stdout.readline()
                if not line:
                    return
                text = line.decode("ascii").strip()
                if not text:
                    break
                name, _, value = text.partition(":")
                headers[name.strip().lower()] = value.strip()
            length = int(headers["content-length"])
            message = json.loads((await stdout.readexactly(length)).decode("utf-8"))
            self._log("server->client", message)
            await self._dispatch(message)

    async def _dispatch(self, message: dict[str, Any]) -> None:
        if "id" in message and "method" in message:
            # A server-to-client request (for example window/workDoneProgress
            # or client/registerCapability): answer with a null result.
            await self._send({"jsonrpc": "2.0", "id": message["id"], "result": None})
            return
        if "id" in message:
            future = self._pending.pop(message["id"], None)
            if future is not None and not future.done():
                if "error" in message:
                    future.set_exception(RuntimeError(json.dumps(message["error"])))
                else:
                    future.set_result(message.get("result"))
            return
        if message.get("method") == PUBLISH:
            self.publications.append(message["params"])
            self._publication_event.set()

    async def wait_for_publication(self, uri: str, after: int) -> dict[str, Any]:
        """Return the first publication for ``uri`` at index >= ``after``."""
        deadline = time.monotonic() + WAIT_SECONDS
        while True:
            for value in self.publications[after:]:
                if value["uri"] == uri:
                    return value
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"no publication for {uri}")
            self._publication_event.clear()
            try:
                await asyncio.wait_for(self._publication_event.wait(), remaining)
            except TimeoutError:
                continue

    async def close(self) -> None:
        self._reader.cancel()
        self._transcript.close()


def _workspace(root: Path) -> dict[str, Path]:
    files: dict[str, Path] = {}
    for fixture in sorted(FIXTURES.glob("*.fixture")):
        target = root / fixture.name.removesuffix(".fixture")
        shutil.copyfile(fixture, target)
        files[target.suffix] = target
    return files


def _change(uri: str, version: int, text: str) -> dict[str, Any]:
    return {
        "textDocument": {"uri": uri, "version": version},
        "contentChanges": [{"text": text}],
    }


async def run(server_python: str, out: Path, path_prefix: str | None) -> int:
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="l9-lane-c-") as scratch:
        scratch_path = Path(scratch)
        workspace = scratch_path / "workspace"
        workspace.mkdir()
        files = _workspace(workspace)
        env = {
            "PATH": os.pathsep.join(
                value for value in (path_prefix, "/usr/bin", "/bin") if value
            ),
            "HOME": str(scratch_path / "home"),
            "L9_DEBT_LSP_STATE_ROOT": str(scratch_path / "state"),
            "LANG": "C.UTF-8",
        }
        stderr = (out / "server-stderr.log").open("wb")
        process = await asyncio.create_subprocess_exec(
            server_python,
            "-m",
            "l9_debt_lsp.server",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=stderr,
            cwd=str(workspace),
            env=env,
        )
        client = Client(process, out / "transcript.jsonl")
        root_uri = workspace.as_uri()
        initialize = await client.request(
            "initialize",
            {
                "processId": os.getpid(),
                "rootUri": root_uri,
                "workspaceFolders": [{"uri": root_uri, "name": "workspace"}],
                "capabilities": {
                    "textDocument": {
                        "publishDiagnostics": {"versionSupport": True},
                        "synchronization": {"didSave": False},
                    }
                },
            },
        )
        await client.notify("initialized", {})

        python_file = files[".py"]
        python_uri = python_file.as_uri()
        python_text = python_file.read_text(encoding="utf-8")
        mark = len(client.publications)
        await client.notify(
            "textDocument/didOpen",
            {
                "textDocument": {
                    "uri": python_uri,
                    "languageId": "python",
                    "version": 1,
                    "text": python_text,
                }
            },
        )
        await client.wait_for_publication(python_uri, mark)

        # Burst: v2 removes the credential, v3 restores it, v4 removes the
        # broad except. Only the newest version may be published.
        # Drop the fixture's credential line by its name prefix, so this
        # script carries no credential-shaped literal of its own.
        no_secret = "".join(
            line
            for line in python_text.splitlines(keepends=True)
            if not line.startswith("DATABASE_")
        )
        no_broad = python_text.replace(
            "    except Exception as error:\n        return str(error)\n",
            "    except subprocess.CalledProcessError as error:\n"
            "        return str(error)\n",
        )
        burst_mark = len(client.publications)
        for version, text in ((2, no_secret), (3, python_text), (4, no_broad)):
            await client.notify(
                "textDocument/didChange", _change(python_uri, version, text)
            )
        await client.wait_for_publication(python_uri, burst_mark)
        # Give any straggling evaluation of v2/v3 time to finish, so a stale
        # publication, if the server ever sent one, is in the transcript.
        await asyncio.sleep(10)

        missing: list[str] = []
        for suffix, language in ((".yml", "yaml"), (".toml", "toml")):
            target = files[suffix]
            uri = target.as_uri()
            mark = len(client.publications)
            await client.notify(
                "textDocument/didOpen",
                {
                    "textDocument": {
                        "uri": uri,
                        "languageId": language,
                        "version": 1,
                        "text": target.read_text(encoding="utf-8"),
                    }
                },
            )
            try:
                await client.wait_for_publication(uri, mark)
            except TimeoutError:
                # Every opened document must be published, even one the SDK
                # cannot evaluate (it reports l9.analysis.incomplete). A
                # missing publication is recorded and fails the run below.
                missing.append(target.name)

        health = await client.request("l9/health", {})
        capabilities = await client.request("l9/serverCapabilities", {})
        await client.request("shutdown", None)
        await client.notify("exit", None)
        try:
            await asyncio.wait_for(process.wait(), 15)
        except TimeoutError:
            process.kill()
        await client.close()
        stderr.close()

        summary = {
            "server_exit": process.returncode,
            "initialize_server_info": (initialize or {}).get("serverInfo"),
            "text_document_sync": (initialize or {})
            .get("capabilities", {})
            .get("textDocumentSync"),
            "publications": [
                {
                    "file": Path(value["uri"]).name,
                    "version": value.get("version"),
                    "diagnostics": [
                        {
                            "code": item.get("code"),
                            "severity": item.get("severity"),
                            "line": item["range"]["start"]["line"] + 1,
                            "message": item.get("message"),
                        }
                        for item in value.get("diagnostics", [])
                    ],
                }
                for value in client.publications
            ],
            "health": health,
            "server_capabilities": capabilities,
            "missing_publications": missing,
        }
        (out / "summary.json").write_text(
            json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
    return 1 if missing else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server-python", required=True)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--path-prefix")
    args = parser.parse_args()
    # The server starts inside a temporary workspace, so make every
    # caller-relative path absolute against the caller's directory first.
    # absolute(), not resolve(): a venv's python is a symlink to the base
    # interpreter, and following it would start the server outside the venv.
    server_python = shutil.which(args.server_python)
    if server_python is None:
        parser.error(f"--server-python not found: {args.server_python}")
    path_prefix = str(Path(args.path_prefix).absolute()) if args.path_prefix else None
    return asyncio.run(
        run(str(Path(server_python).absolute()), args.out.absolute(), path_prefix)
    )


if __name__ == "__main__":
    raise SystemExit(main())
