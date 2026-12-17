"""One bounded local language-server request. Only use in a trusted workspace."""
import json
import os
import select
import signal
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.parse import unquote, urlsplit

LIMIT = 4 * 1024 * 1024


def stop(process):
    """Reap the server and its helper group, even after a failed initialize."""
    process.stdin.close()
    try:
        process.wait(timeout=1)
    except subprocess.TimeoutExpired:
        pass
    finally:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait()
        process.stdout.close()


class Client:
    def __init__(self, process):
        self.reader = process.stdout.fileno()
        self.writer = process.stdin.fileno()
        self.pending = bytearray()
        self.sequence = 0
        self.deadline = time.monotonic() + 45  # Local language server I/O only.
        os.set_blocking(self.writer, False)

    def wait(self, writing=False):
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("language server stalled")
        reads, writes = ([], [self.writer]) if writing else ([self.reader], [])
        if not any(select.select(reads, writes, [], remaining)):
            raise TimeoutError("language server stalled")

    def send(self, **fields):
        body = json.dumps({"jsonrpc": "2.0", **fields}).encode()
        packet = memoryview(f"Content-Length: {len(body)}\r\n\r\n".encode() + body)
        while packet:
            self.wait(True)
            packet = packet[os.write(self.writer, packet):]

    def read_more(self):
        self.wait()
        block = os.read(self.reader, 65536)
        if not block:
            raise EOFError("server closed stream")
        self.pending.extend(block)

    def receive(self):
        while b"\r\n\r\n" not in self.pending:
            if len(self.pending) > 8192:
                raise ValueError("invalid LSP header")
            self.read_more()
        header, _, self.pending = self.pending.partition(b"\r\n\r\n")
        sizes = [int(line.partition(b":")[2]) for line in header.splitlines()
                 if line.lower().startswith(b"content-length:")]
        if len(sizes) != 1 or not 0 < sizes[0] <= LIMIT:
            raise ValueError("invalid LSP size")
        size = sizes[0]
        while len(self.pending) < size:
            self.read_more()
        body = self.pending[:size]
        del self.pending[:size]
        return json.loads(body)

    def call(self, method, params):
        self.sequence += 1
        self.send(method=method, params=params, id=self.sequence)
        while True:
            message = self.receive()
            if "method" in message:
                if "id" in message:
                    self.reply(message)
                continue
            if message.get("id") == self.sequence:
                if "error" in message:
                    raise ValueError("server rejected request")
                return message["result"]

    def reply(self, message):
        method = message["method"]
        if method == "workspace/configuration":
            self.send(id=message["id"], result=[None] * len(message["params"]["items"]))
        elif method in ("client/registerCapability", "window/workDoneProgress/create"):
            self.send(id=message["id"], result=None)
        else:
            self.send(id=message["id"], error={"code": -32601, "message": "unsupported"})


_native_restrict_call = None
_native_restrict_loaded = False


def _native_restrict_bound(depth, kind, length):
    """Resolve the optional bridge once and accept only its exact bounded result."""
    global _native_restrict_call, _native_restrict_loaded
    if not _native_restrict_loaded:
        # Mark first so a reentrant import uses the Python fallback.
        _native_restrict_loaded = True
        try:
            from native_metrics import call
        except Exception:
            pass
        else:
            _native_restrict_call = call
    if _native_restrict_call is None:
        return None
    try:
        result = _native_restrict_call("ccc_lsp", depth, kind, length)
    except Exception:
        return None
    if type(result) is not int:
        return None
    expected = (-2 if depth > 8 else min(length, 100) if kind == 0
                else min(length, 4096) if kind == 1 else 0)
    return result if result == expected else None


def restrict(value, root, depth=0):
    """Filter external locations. LSP ranges remain zero based."""
    bound = None
    if type(depth) is int and 0 <= depth <= (1 << 63) - 1:
        if type(value) is list:
            bound = _native_restrict_bound(depth, 0, len(value))
        elif type(value) is str and (depth > 8 or len(value) > 4096):
            bound = _native_restrict_bound(depth, 1, len(value))
        elif type(value) is dict:
            bound = _native_restrict_bound(depth, 2, 0)
    if bound == -2 or depth > 8:
        return None
    if isinstance(value, list):
        limit = 100 if bound is None else bound
        return [v for x in value[:limit] if (v := restrict(x, root, depth+1)) is not None]
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            if key in ("uri", "targetUri"):
                url = urlsplit(item)
                if url.scheme != "file" or url.netloc:
                    return None
                path = Path(unquote(url.path)).resolve()
                if not path.is_relative_to(root):
                    return None
                result[key] = str(path.relative_to(root))
            else:
                result[key] = restrict(item, root, depth+1)
                if key == "location" and result[key] is None:
                    return None
        return result
    if isinstance(value, str):
        return value[:4096 if bound is None else bound]
    return value


def query(command, root, path, language, text, operation, line, col, env):
    with tempfile.TemporaryDirectory() as scratch:
        if Path(command[0]).name == "jdtls":
            command = command + ["-data", scratch]
        process = subprocess.Popen(command, cwd=root, env=env, start_new_session=True,
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, bufsize=0)
        try:
            client = Client(process)
            caps = client.call("initialize", {
                "processId": os.getpid(), "rootUri": root.as_uri(),
                "workspaceFolders": [{"uri": root.as_uri(), "name": root.name}],
                "capabilities": {"general": {"positionEncodings": ["utf-16"]}},
            })["capabilities"]
            if caps.get("positionEncoding", "utf-16") != "utf-16":
                raise ValueError("unsupported position encoding")
            client.send(method="initialized", params={})
            document = {"uri": path.as_uri()}
            client.send(method="textDocument/didOpen", params={"textDocument": {
                **document, "languageId": language, "version": 1, "text": text}})
            params = {"textDocument": document}
            if operation != "documentSymbol":
                params["position"] = {"line": line - 1, "character": col - 1}
            if operation == "references":
                params["context"] = {"includeDeclaration": True}
            result = client.call("textDocument/" + operation, params)
            client.call("shutdown", None)
            client.send(method="exit")
            return restrict(result, root)
        finally:
            stop(process)
