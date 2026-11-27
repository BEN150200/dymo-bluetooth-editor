"""Local web server for the editor (standard library only)."""

from __future__ import annotations

import base64
import binascii
import io
import json
import mimetypes
import threading
import time
import traceback
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .fonts import FontError, registry, save_user_font
from .images import ImageError, save_image
from .printing import PrinterBusy, PrintError, print_image
from .render import DesignError, is_blank, render

STATIC_DIR = (Path(__file__).parent / "static").resolve()
MAX_BODY = 40 * 1024 * 1024
ALLOWED_HOSTS = ("127.0.0.1", "localhost", "[::1]")


class ApiError(Exception):
    def __init__(self, status: HTTPStatus, message: str) -> None:
        super().__init__(message)
        self.status = status


def _b64(data: dict, key: str = "data") -> bytes:
    try:
        return base64.b64decode(data[key], validate=True)
    except (KeyError, TypeError, binascii.Error):
        raise ApiError(HTTPStatus.BAD_REQUEST, "Invalid file data")


def _stretch(design: dict) -> int:
    return max(1, min(4, int(design.get("stretch", 2) or 1)))


def _render_payload(data: dict) -> dict:
    design = data.get("design") or {}
    image, warnings = render(design)
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return {
        "png": base64.b64encode(buffer.getvalue()).decode(),
        "width": image.width,
        "height": image.height,
        "printed_width": image.width * _stretch(design),
        "warnings": warnings,
    }


def _print_payload(data: dict) -> dict:
    design = data.get("design") or {}
    image, _ = render(design)
    if is_blank(image):
        raise DesignError("The label is blank; there is nothing to print.")
    timeout = max(2, min(60, int(design.get("timeout", 10) or 10)))
    return {"result": print_image(image, stretch=_stretch(design), timeout=timeout)}


def _upload_font(data: dict) -> dict:
    info = save_user_font(str(data.get("filename", "")), _b64(data))
    return {"font": info.as_dict(), "fonts": [f.as_dict() for f in registry.list()]}


def _upload_image(data: dict) -> dict:
    return {"id": save_image(_b64(data))}


def _rescan(_: dict) -> dict:
    registry.scan()
    return {"fonts": [f.as_dict() for f in registry.list()]}


POST_ROUTES = {
    "/api/render": _render_payload,
    "/api/print": _print_payload,
    "/api/fonts": _upload_font,
    "/api/fonts/rescan": _rescan,
    "/api/images": _upload_image,
}


class Handler(BaseHTTPRequestHandler):
    server_version = "DymoLabelEditor/0.1"

    def log_message(self, format: str, *args) -> None:  # noqa: A002 - keep the console quiet
        pass

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, payload: dict, status: int = 200) -> None:
        self._send(status, json.dumps(payload).encode(), "application/json; charset=utf-8")

    def _check_host(self) -> None:
        # Guards against DNS rebinding: only requests addressed to localhost are served.
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
        if host not in ALLOWED_HOSTS:
            raise ApiError(HTTPStatus.FORBIDDEN, "Host not allowed")

    def do_GET(self) -> None:  # noqa: N802
        try:
            self._check_host()
        except ApiError as exc:
            return self._json({"error": str(exc)}, exc.status)
        path = self.path.split("?", 1)[0]
        if path == "/api/fonts":
            return self._json({"fonts": [f.as_dict() for f in registry.list()]})
        if path == "/":
            path = "/index.html"
        target = (STATIC_DIR / path.lstrip("/")).resolve()
        if STATIC_DIR not in target.parents or not target.is_file():
            return self._json({"error": "Not found"}, HTTPStatus.NOT_FOUND)
        content_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if content_type.startswith("text/") or content_type.endswith("javascript"):
            content_type += "; charset=utf-8"
        self._send(200, target.read_bytes(), content_type)

    def do_POST(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        try:
            self._check_host()
            # Requiring JSON forces other websites through a CORS preflight, which we never answer.
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                raise ApiError(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, "Expected JSON")
            route = POST_ROUTES.get(path)
            if route is None:
                raise ApiError(HTTPStatus.NOT_FOUND, "Not found")
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                raise ApiError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "File too large")
            try:
                data = json.loads(self.rfile.read(length) or b"{}")
            except json.JSONDecodeError:
                raise ApiError(HTTPStatus.BAD_REQUEST, "Invalid JSON")
            self._json(route(data))
        except ApiError as exc:
            self._json({"error": str(exc)}, exc.status)
        except (DesignError, FontError, ImageError) as exc:
            self._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
        except PrinterBusy as exc:
            self._json({"error": str(exc)}, HTTPStatus.CONFLICT)
        except PrintError as exc:
            self._json({"error": str(exc)}, HTTPStatus.BAD_GATEWAY)
        except Exception as exc:  # Bluetooth errors and the like
            traceback.print_exc()
            self._json({"error": f"{type(exc).__name__}: {exc}"}, HTTPStatus.INTERNAL_SERVER_ERROR)


def serve(host: str = "127.0.0.1", port: int = 8030, open_browser: bool = True) -> None:
    started = time.perf_counter()
    count = registry.scan()
    print(f"Found {count} fonts ({time.perf_counter() - started:.2f} s)")
    httpd = ThreadingHTTPServer((host, port), Handler)
    url = f"http://localhost:{port}/"
    print(f"Label editor running at {url}  (Ctrl+C to quit)")
    if open_browser:
        threading.Timer(0.4, webbrowser.open, [url]).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print()
    finally:
        httpd.server_close()
