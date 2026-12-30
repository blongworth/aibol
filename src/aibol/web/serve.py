"""Web server for the schedule page, schedule.json and the edit view's API.

Only the page's own files, schedule.json and the API addresses below can be
fetched (no directory listings). The API exists only when the server runs inside
`aibol run` (`api` given); `aibol serve` is a read-only mirror of schedule.json.

    GET  /api/events         published list, draft, lock holder (edit view)
    GET  /api/editing        who is editing and when the list was last edited
    GET  /api/draft          predictions for the draft
    POST /api/lock           take the edit lock (or take over with force)
    POST /api/lock/renew     keep it
    POST /api/lock/release   give it up (also sent by the browser when the page closes)
    PUT  /api/draft          replace the draft; returns its predictions
    POST /api/draft/discard  drop the draft
    POST /api/publish        make the draft the published list
    POST /api/status         mark a row done or not done at once

Changes take JSON only, so a plain HTML form on another site cannot send them,
and need the edit lock's token. Every other write is refused with 405.
"""

from __future__ import annotations

import json
import mimetypes
import socket
import threading
import time
from functools import partial
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from urllib.parse import urlparse

from aibol.web.editor import EditApi, EditError

STATIC_FILES = ("index.html", "app.js", "edit.js", "edit-drag.js", "style.css")
MAX_BODY = 1_000_000
# Every connection has its own thread and carries one request, so a client that stalls
# (or trickles bytes) must not keep it.
IDLE_TIMEOUT_S = 20.0  # nothing received or sent for this long
MAX_CONNECTION_S = 60.0  # the whole request, however slowly it arrives
MAX_CONNECTIONS = 64  # more than this at once are closed unanswered

GET_ROUTES = {"/api/events": "state", "/api/editing": "editing", "/api/draft": "draft_predictions"}
WRITE_ROUTES = {
    ("POST", "/api/lock"): "take_lock",
    ("POST", "/api/lock/renew"): "renew",
    ("POST", "/api/lock/release"): "release",
    ("PUT", "/api/draft"): "save_draft",
    ("POST", "/api/draft/discard"): "discard",
    ("POST", "/api/publish"): "publish",
    ("POST", "/api/status"): "set_status",
}
# navigator.sendBeacon (used when the page closes) can only send text/plain.
BEACON_OK = {"/api/lock/release"}


def client_addr(peer: str, forwarded_for: str | None) -> str:
    """The browser's address, used to name an editor who gave no name.

    Behind the ship box's nginx (taffrail's setup_proxy.sh, at /aibol/) every request
    comes from 127.0.0.1 and the real address is the last X-Forwarded-For entry.
    The header is trusted only from the local machine: anyone else could forge it.
    """
    if forwarded_for and peer in ("127.0.0.1", "::1"):
        return forwarded_for.split(",")[-1].strip() or peer
    return peer


class ScheduleHandler(BaseHTTPRequestHandler):
    server_version = "aibol"
    timeout = IDLE_TIMEOUT_S

    def __init__(self, *args, out_dir: Path, static_dir: Path, api: EditApi | None, **kwargs):
        self.out_dir = out_dir
        self.static_dir = static_dir
        self.api = api
        super().__init__(*args, **kwargs)

    @property
    def route(self) -> str:
        return urlparse(self.path).path

    def _resolve(self) -> tuple[Path | None, str]:
        path = self.route
        name = "index.html" if path in ("/", "") else path.lstrip("/")
        if name == "schedule.json":
            return self.out_dir / "schedule.json", "no-store"
        if name in STATIC_FILES:
            return self.static_dir / name, "no-cache"
        return None, ""

    def _send(self, head_only: bool) -> None:
        file, cache = self._resolve()
        if file is None or not file.is_file():
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        body = file.read_bytes()
        ctype = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", f"{ctype}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if not head_only:
            self.wfile.write(body)

    def _json(self, status: int, data: dict, head_only: bool = False) -> None:
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if not head_only:
            self.wfile.write(body)

    def _get(self, head_only: bool) -> None:
        method = GET_ROUTES.get(self.route) if self.api is not None else None
        if method is None:
            self._send(head_only)
            return
        try:
            self._json(HTTPStatus.OK, getattr(self.api, method)(), head_only)
        except EditError as e:
            self._json(e.status, e.body(), head_only)

    def do_GET(self) -> None:
        self._get(head_only=False)

    def do_HEAD(self) -> None:
        self._get(head_only=True)

    def _write(self) -> None:
        method = WRITE_ROUTES.get((self.command, self.route)) if self.api is not None else None
        if method is None:
            self._refuse()
            return
        ctype = self.headers.get("Content-Type", "").split(";")[0].strip().lower()
        allowed = {"application/json"} | ({"text/plain"} if self.route in BEACON_OK else set())
        if ctype not in allowed:
            self._json(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, {"error": "send application/json"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = -1
        if not 0 < length <= MAX_BODY:
            self._json(HTTPStatus.BAD_REQUEST, {"error": "missing or too large request body"})
            return
        try:
            raw = self.rfile.read(length)
        except OSError:  # stalled (TimeoutError) or gone
            raw = b""
        if len(raw) < length:
            self.close_connection = True
            return
        try:
            body = json.loads(raw)
            if not isinstance(body, dict):
                raise ValueError("not an object")
        except ValueError:
            self._json(HTTPStatus.BAD_REQUEST, {"error": "request body is not a JSON object"})
            return
        try:
            if method == "take_lock":
                addr = client_addr(self.client_address[0], self.headers.get("X-Forwarded-For"))
                result = self.api.take_lock(body, addr)
            else:
                result = getattr(self.api, method)(body)
            self._json(HTTPStatus.OK, result)
        except EditError as e:
            self._json(e.status, e.body())

    do_POST = do_PUT = _write

    def _refuse(self) -> None:
        self.send_response(HTTPStatus.METHOD_NOT_ALLOWED)
        self.send_header("Allow", "GET, HEAD")
        self.send_header("Content-Length", "0")
        self.end_headers()

    do_DELETE = do_PATCH = do_OPTIONS = _refuse

    def log_message(self, format: str, *args) -> None:
        pass  # quiet; the run loop does the logging


class ScheduleServer(ThreadingHTTPServer):
    """A thread per connection, limited in number and in how long each may last."""

    max_connections = MAX_CONNECTIONS
    max_connection_s = MAX_CONNECTION_S

    def __init__(self, *args, **kwargs):
        self._open: dict[socket.socket, float] = {}  # connection -> when to cut it off
        self._mx = threading.Lock()
        super().__init__(*args, **kwargs)

    def verify_request(self, request, client_address) -> bool:
        with self._mx:
            if len(self._open) >= self.max_connections:
                return False
            self._open[request] = time.monotonic() + self.max_connection_s
        return True

    def shutdown_request(self, request) -> None:
        with self._mx:
            self._open.pop(request, None)
        super().shutdown_request(request)

    def service_actions(self) -> None:
        """Called by serve_forever at least every half second."""
        now = time.monotonic()
        with self._mx:
            for conn in [c for c, end in self._open.items() if now > end]:
                del self._open[conn]
                try:
                    conn.shutdown(socket.SHUT_RDWR)  # its thread's read or write ends
                except OSError:
                    pass  # already gone


def static_dir() -> Path:
    return Path(str(resources.files("aibol.web").joinpath("static")))


def make_server(
    host: str, port: int, out_dir: Path, api: EditApi | None = None
) -> ThreadingHTTPServer:
    handler = partial(ScheduleHandler, out_dir=Path(out_dir), static_dir=static_dir(), api=api)
    return ScheduleServer((host, port), handler)
