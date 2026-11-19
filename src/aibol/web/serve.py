"""Read-only web server for the schedule page and schedule.json.

Serves GET and HEAD only. Every other method is refused with 405, and only the
page's own files and schedule.json can be fetched (no directory listings).
"""

from __future__ import annotations

import mimetypes
from functools import partial
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from urllib.parse import urlparse

STATIC_FILES = ("index.html", "app.js", "style.css")


class ScheduleHandler(BaseHTTPRequestHandler):
    server_version = "aibol"

    def __init__(self, *args, out_dir: Path, static_dir: Path, **kwargs):
        self.out_dir = out_dir
        self.static_dir = static_dir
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

    def do_GET(self) -> None:
        self._send(head_only=False)

    def do_HEAD(self) -> None:
        self._send(head_only=True)

    def _refuse(self) -> None:
        self.send_response(HTTPStatus.METHOD_NOT_ALLOWED)
        self.send_header("Allow", "GET, HEAD")
        self.send_header("Content-Length", "0")
        self.end_headers()

    do_POST = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = _refuse

    def log_message(self, format: str, *args) -> None:
        pass  # quiet; the run loop does the logging


def static_dir() -> Path:
    return Path(str(resources.files("aibol.web").joinpath("static")))


def make_server(host: str, port: int, out_dir: Path) -> ThreadingHTTPServer:
    handler = partial(ScheduleHandler, out_dir=Path(out_dir), static_dir=static_dir())
    return ThreadingHTTPServer((host, port), handler)
