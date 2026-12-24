"""A local HTTP mirror for the source gateway tests (EPIC-027): a trusted-network server
on 127.0.0.1 with one route per behaviour the gateway must accept or refuse."""

import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, ClassVar

import pytest

BODY = bytes(range(256)) * 400  # 102 400 bytes


class Handler(BaseHTTPRequestHandler):
    routes: ClassVar[dict[str, Any]] = {}
    asked: ClassVar[list[str]] = []  # the ranges asked for

    def log_message(self, *args: Any) -> None:
        pass

    def do_GET(self) -> None:
        route = self.routes.get(self.path.split("?")[0], (404, {}, b""))
        status, headers, body = route
        if status in ("pieces", "flaky"):
            return self._piece(status, headers, body)
        pause = status == "pause"  # headers and half the body, then silence (EPIC-058)
        if status == "slow":
            time.sleep(1.5)
        if status in ("slow", "pause"):
            status = 200
        self.send_response(status)
        for key, value in headers.items():
            self.send_header(key, value)
        if "Content-Length" not in headers:
            self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if pause:
            self.wfile.write(body[: len(body) // 2])
            self.wfile.flush()
            time.sleep(1.5)
        self.wfile.write(body)

    def _piece(self, status: str, headers: dict[str, str], body: bytes) -> None:
        """A server of pieces; the flaky one cuts every connection after 5 000 bytes the first
        time each piece is asked for."""
        asked = self.headers.get("Range") or f"bytes=0-{len(body) - 1}"
        self.asked.append(asked)
        first, last = (int(v) for v in asked.removeprefix("bytes=").split("-"))
        part = body[first : last + 1]
        self.send_response(206)
        for key, value in headers.items():
            self.send_header(key, value)
        self.send_header("Content-Range", f"bytes {first}-{last}/{len(body)}")
        self.send_header("Content-Length", str(len(part)))
        self.end_headers()
        cut = status == "flaky" and self.asked.count(asked) == 1
        self.wfile.write(part[:5000] if cut else part)


@pytest.fixture(scope="session")
def mirror() -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    base = f"http://127.0.0.1:{server.server_address[1]}"
    tiff = {"Content-Type": "image/tiff"}
    Handler.routes = {
        "/ok.tif": (200, tiff, BODY),
        "/pagina": (200, {"Content-Type": "text/html"}, b"<html>"),
        "/comprimido": (200, {**tiff, "Content-Encoding": "gzip"}, b"x"),
        "/declara-grande": (200, {**tiff, "Content-Length": "999999999"}, b""),
        "/grande": (200, tiff, BODY * 3),
        "/pedacos.tif": ("pieces", tiff, BODY),
        "/instavel.tif": ("flaky", tiff, BODY),
        "/cortado.tif": (200, {**tiff, "Content-Length": str(len(BODY) + 1)}, BODY),
        "/redireciona": (302, {"Location": "/ok.tif"}, b""),
        "/laco": (302, {"Location": "/laco"}, b""),
        "/metadados": (302, {"Location": "http://169.254.169.254/latest/meta-data/"}, b""),
        "/lento": ("slow", tiff, BODY),
        "/pausa": ("pause", tiff, BODY),
        "/sem-location": (302, {}, b""),
        "/dois-tamanhos": (200, {**tiff, "Content-Length": "10, 20"}, b""),
    }
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield base
    server.shutdown()
