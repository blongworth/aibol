"""Web server for the schedule page and schedule.json.

Only the page's own files, schedule.json and /api/events can be fetched (no
directory listings). The one input is `PUT /api/events`, which replaces the
upcoming events list from the edit view (see `editor.py`). It takes JSON only,
so a plain HTML form on another site cannot send it, and it is refused when
editing is off. Every other write is refused with 405.
"""

from __future__ import annotations

import json
import mimetypes
from functools import partial
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from urllib.parse import urlparse

from aibol.web.editor import EditError, EventsEditor

STATIC_FILES = ("index.html", "app.js", "edit.js", "style.css")
EVENTS_API = "/api/events"
MAX_BODY = 1_000_000


class ScheduleHandler(BaseHTTPRequestHandler):
    server_version = "aibol"

    def __init__(
        self, *args, out_dir: Path, static_dir: Path, editor: EventsEditor | None, **kwargs
    ):
        self.out_dir = out_dir
        self.static_dir = static_dir
        self.editor = editor
        super().__init__(*args, **kwargs)

    def _resolve(self) -> tuple[Path | None, str]:
        path = urlparse(self.path).path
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

    def _is_api(self) -> bool:
        return self.editor is not None and urlparse(self.path).path == EVENTS_API

    def do_GET(self) -> None:
        if self._is_api():
            self._json(HTTPStatus.OK, self.editor.read())
        else:
            self._send(head_only=False)

    def do_HEAD(self) -> None:
        if self._is_api():
            self._json(HTTPStatus.OK, self.editor.read(), head_only=True)
        else:
            self._send(head_only=True)

    def do_PUT(self) -> None:
        if not self._is_api():
            self._refuse()
            return
        ctype = self.headers.get("Content-Type", "").split(";")[0].strip().lower()
        if ctype != "application/json":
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
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict):
                raise ValueError("not an object")
        except ValueError:
            self._json(HTTPStatus.BAD_REQUEST, {"error": "request body is not a JSON object"})
            return
        try:
            self._json(HTTPStatus.OK, self.editor.save(body))
        except EditError as e:
            self._json(e.status, {"error": e.message, "errors": e.errors})

    def _refuse(self) -> None:
        self.send_response(HTTPStatus.METHOD_NOT_ALLOWED)
        self.send_header("Allow", "GET, HEAD, PUT" if self._is_api() else "GET, HEAD")
        self.send_header("Content-Length", "0")
        self.end_headers()

    do_POST = do_DELETE = do_PATCH = do_OPTIONS = _refuse

    def log_message(self, format: str, *args) -> None:
        pass  # quiet; the run loop does the logging


def static_dir() -> Path:
    return Path(str(resources.files("aibol.web").joinpath("static")))


def make_server(
    host: str, port: int, out_dir: Path, editor: EventsEditor | None = None
) -> ThreadingHTTPServer:
    handler = partial(
        ScheduleHandler, out_dir=Path(out_dir), static_dir=static_dir(), editor=editor
    )
    return ThreadingHTTPServer((host, port), handler)
