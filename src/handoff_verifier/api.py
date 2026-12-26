"""Optional FastAPI application.

Install with ``pip install multi-agent-handoff-contract-verifier[api]`` and
run ``uvicorn handoff_verifier.api:app``. The core verifier never imports
FastAPI, so library and CLI users carry no web-framework dependency.
"""
from __future__ import annotations

from typing import Any

try:
    from fastapi import FastAPI, Request
    from fastapi.responses import JSONResponse
except ImportError as exc:  # pragma: no cover - exercised only without extra
    raise ImportError(
        "FastAPI is optional: pip install "
        "'multi-agent-handoff-contract-verifier[api]'"
    ) from exc

from .benchmark import run_benchmark
from .server import handle_verify

app = FastAPI(
    title="Multi-Agent Handoff Contract Verifier",
    description="Verify task handoffs between LLM agents against typed contracts, "
    "catching missing context, stale state, and unmet preconditions before "
    "the next agent runs.",
    version="0.1.0",
)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/eval")
def evaluate() -> dict[str, Any]:
    return run_benchmark()


@app.post("/verify")
async def verify_handoff(request: Request) -> JSONResponse:
    payload = await request.json()
    status, body = handle_verify(payload)
    return JSONResponse(status_code=status, content=body)
