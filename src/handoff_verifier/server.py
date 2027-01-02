"""Zero-dependency HTTP API built on http.server.

Endpoints:
    GET  /health   -> {"status": "ok"}
    POST /verify   -> {"contract": {...}, "handoff": {...}} returns the report
    GET  /eval     -> labeled benchmark result

For production deployments use the optional FastAPI app in ``api.py``
(``pip install multi-agent-handoff-contract-verifier[api]``); this server
exists so the project runs anywhere Python runs, with nothing to install.
"""
from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlsplit

from .benchmark import run_benchmark
from .models import Contract, Handoff
from .verifier import verify

# A handoff payload is JSON metadata plus optional inline artifact text;
# anything past this is not a handoff. Without a cap, a declared
# Content-Length of gigabytes made the handler block reading (and
# buffering) a body that may never arrive.
MAX_BODY_BYTES = 5_000_000


def handle_verify(payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    try:
        contract = Contract.from_dict(payload["contract"])
        handoff = Handoff.from_dict(payload["handoff"])
    except (KeyError, TypeError, ValueError) as exc:
        return 400, {"error": f"invalid payload: {exc}"}
    report = verify(contract, handoff)
    return (200 if report.accepted else 422), report.to_dict()


class Handler(BaseHTTPRequestHandler):
    def _send(self, status: int, body: dict[str, Any]) -> None:
        raw = json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:  # noqa: N802 - http.server API
        # Route on the path only: health checks and proxies commonly add
        # a query string (/health?probe=1), which used to 404.
        path = urlsplit(self.path).path
        if path == "/health":
            self._send(200, {"status": "ok"})
        elif path == "/eval":
            self._send(200, run_benchmark())
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802 - http.server API
        if urlsplit(self.path).path != "/verify":
            self._send(404, {"error": "not found"})
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if length < 0:
            # A malformed or negative Content-Length used to crash the
            # handler (or block reading to EOF); answer 400 instead.
            self._send(400, {"error": "invalid Content-Length"})
            return
        if length > MAX_BODY_BYTES:
            self._send(413, {"error": f"body exceeds {MAX_BODY_BYTES} bytes"})
            return
        try:
            payload = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            self._send(400, {"error": "body must be JSON"})
            return
        status, body = handle_verify(payload)
        self._send(status, body)

    def log_message(self, *_args: Any) -> None:
        pass


def serve(host: str = "127.0.0.1", port: int = 8000) -> None:
    server = ThreadingHTTPServer((host, port), Handler)
    print(f"handoff verifier listening on http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()
