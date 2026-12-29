from __future__ import annotations

import json
import os
import queue
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import __version__
from .config import bridge_path
from .core import CommandFailure


class MainThreadBridge:
    """HTTP worker threads submit commands here; the Tk thread executes them safely."""

    def __init__(self):
        self.requests: queue.Queue = queue.Queue()
        self.fast_handler = None

    def dispatch(self, name: str, args: dict) -> dict:
        # Long-poll must not block the Tk thread: events can be produced by the GUI.
        if name == "events.wait" and self.fast_handler is not None:
            return self.fast_handler(name, args)
        slot = {"event": threading.Event(), "result": None}
        self.requests.put((name, args, slot))
        if not slot["event"].wait(12):
            return {"ok": False, "error": {"code": "timeout", "message": "Desktop app did not answer in time.", "retryable": True}}
        return slot["result"]

    def pump(self, handler) -> None:
        while True:
            try:
                name, args, slot = self.requests.get_nowait()
            except queue.Empty:
                break
            try:
                result = handler(name, args)
            except CommandFailure as exc:
                result = exc.payload()
            except Exception as exc:
                result = {"ok": False, "error": {"code": "internal_error", "message": str(exc), "retryable": False}}
            slot["result"] = result
            slot["event"].set()


class LocalBridge:
    def __init__(self, dispatcher):
        self.dispatcher = dispatcher
        self.token = secrets.token_urlsafe(24)
        self.server = None
        self.thread = None
        self.port = None

    def start(self) -> None:
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def _send(self, status: int, payload: dict) -> None:
                data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _authorized(self) -> bool:
                return self.headers.get("Authorization", "") == "Bearer " + owner.token

            def do_GET(self):
                if self.path == "/v1/ping" and self._authorized():
                    self._send(200, {"ok": True, "app": "samassh", "version": __version__})
                else:
                    self._send(403 if self.path == "/v1/ping" else 404, {"ok": False, "error": {"code": "forbidden" if self.path == "/v1/ping" else "not_found"}})

            def do_POST(self):
                if not self._authorized():
                    self._send(403, {"ok": False, "error": {"code": "forbidden", "message": "Bad local token."}})
                    return
                if self.path != "/v1/command":
                    self._send(404, {"ok": False, "error": {"code": "not_found"}})
                    return
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    if not 0 < length <= 1_000_000:
                        raise ValueError()
                    body = json.loads(self.rfile.read(length).decode("utf-8"))
                    name = body.get("name")
                    args = body.get("args", {})
                    if not isinstance(name, str) or not isinstance(args, dict):
                        raise ValueError()
                except Exception:
                    self._send(400, {"ok": False, "error": {"code": "bad_request", "message": "Expected {name:string,args:object}."}})
                    return
                self._send(200, owner.dispatcher(name, args))

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True, name="samassh-bridge")
        self.thread.start()
        path = bridge_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"port": self.port, "token": self.token, "pid": os.getpid(), "started": time.time(), "version": __version__}), encoding="utf-8")
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass

    def stop(self) -> None:
        try:
            path = bridge_path()
            if path.exists():
                info = json.loads(path.read_text(encoding="utf-8"))
                if info.get("token") == self.token:
                    path.unlink()
        except Exception:
            pass
        if self.server is not None:
            try:
                self.server.shutdown()
            except Exception:
                pass
            try:
                self.server.server_close()
            except Exception:
                pass
            self.server = None


class BridgeClient:
    def __init__(self, path=None):
        self.path = path or bridge_path()

    def _info(self) -> dict:
        import urllib.request
        import urllib.error
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise CommandFailure("bridge_unavailable", "No running SamaSSH desktop app was found.", "Start the SamaSSH GUI first; the alpha CLI uses its unlocked session.") from exc

    def call(self, name: str, args: dict | None = None) -> dict:
        import urllib.request
        import urllib.error
        info = self._info()
        data = json.dumps({"name": name, "args": args or {}}).encode("utf-8")
        request = urllib.request.Request(f"http://127.0.0.1:{info['port']}/v1/command", data=data, method="POST",
                                         headers={"Content-Type": "application/json", "Authorization": "Bearer " + info["token"]})
        try:
            with urllib.request.urlopen(request, timeout=40) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            try:
                return json.loads(exc.read().decode("utf-8"))
            except Exception:
                raise CommandFailure("bridge_http_error", f"Local bridge returned HTTP {exc.code}.") from exc
        except Exception as exc:
            raise CommandFailure("bridge_unreachable", "Cannot reach the running desktop app.", "Make sure SamaSSH is still open and connected.") from exc
