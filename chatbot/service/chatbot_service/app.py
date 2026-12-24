"""HTTP API for the chatbot.

POST /v1/chat            {"message": "...", "session_id": "..."}  header X-User-Id (optional)
POST /v1/admin/reindex   header Authorization: Bearer $ADMIN_TOKEN
GET  /healthz            liveness
GET  /readyz             models loaded, store reachable, documents indexed
GET  /                   minimal test page
"""

from __future__ import annotations

import logging
import os
import secrets
import threading
from contextlib import asynccontextmanager
from importlib import resources

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from chatbot_core import ChatPipeline, ChatResponse, build_pipeline, ingest, load_config
from chatbot_core.observability import setup_otel

logger = logging.getLogger("chatbot_service")


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    session_id: str | None = Field(default=None, max_length=128)


class State:
    pipeline: ChatPipeline | None = None
    indexed_chunks: int = 0
    reindex_lock = threading.Lock()


state = State()


def _reindex() -> dict:
    with state.reindex_lock:
        report = ingest(state.pipeline)
        state.indexed_chunks = report.chunks
        return report.__dict__


def create_app(pipeline: ChatPipeline | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if pipeline is not None:
            state.pipeline = pipeline
        else:
            cfg = load_config(os.environ.get("CHATBOT_CONFIG", "project/project.yaml"))
            setup_otel(os.environ.get("OTEL_SERVICE_NAME", f"chatbot-{cfg.project.id}"))
            state.pipeline = build_pipeline(cfg)
        cfg = state.pipeline.c.config
        if cfg.documents.auto_ingest or cfg.store.backend == "memory":
            report = await run_in_threadpool(_reindex)
            logger.info("indexed %s chunks from %s documents", report["chunks"], report["documents"])
        else:
            state.indexed_chunks = len(state.pipeline.c.store.all_chunks())
        yield

    app = FastAPI(title="Chatbot API", version="0.1.0", lifespan=lifespan)
    origins = [o for o in os.environ.get("CORS_ORIGINS", "").split(",") if o]
    if origins:
        app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["GET", "POST"], allow_headers=["*"])
    try:
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

        FastAPIInstrumentor.instrument_app(app, excluded_urls="healthz,readyz")
    except ImportError:
        pass

    def require_admin(authorization: str = Header(default="")) -> None:
        token = os.environ.get("ADMIN_TOKEN", "")
        if not token or not secrets.compare_digest(authorization, f"Bearer {token}"):
            raise HTTPException(status_code=401, detail="unauthorized")

    trust_user_header = os.environ.get("TRUST_USER_ID_HEADER", "false").lower() in ("1", "true", "yes")

    @app.post("/v1/chat", response_model=ChatResponse)
    async def chat(body: ChatRequest, request: Request, x_user_id: str | None = Header(default=None)):
        # X-User-Id is only trusted when YOUR backend sets it after authenticating the user.
        # Otherwise anyone could rotate it to dodge the rate limit, so the client IP is used.
        client_ip = request.client.host if request.client else "unknown"
        user_id = x_user_id if trust_user_header else None
        return await run_in_threadpool(
            state.pipeline.ask, body.message, user_id=user_id, session_id=body.session_id,
            client_id=user_id or client_ip,
        )

    @app.post("/v1/admin/reindex", dependencies=[Depends(require_admin)])
    async def reindex():
        return await run_in_threadpool(_reindex)

    @app.get("/healthz")
    async def healthz():
        return {"status": "ok"}

    @app.get("/readyz")
    async def readyz():
        c = state.pipeline.c if state.pipeline else None
        checks = {
            "pipeline": c is not None,
            "store": bool(c and c.store.ping()),
            "documents_indexed": state.indexed_chunks > 0,
            "injection_model": bool(c and c.input_guard.detector.classifier is not None),
            "cache": bool(c and c.cache.ping()),
        }
        ready = checks["pipeline"] and checks["store"] and checks["documents_indexed"]
        if not ready:
            raise HTTPException(status_code=503, detail=checks)
        return {"status": "ready", "checks": checks}

    @app.get("/", response_class=HTMLResponse)
    async def index():
        return resources.files("chatbot_service").joinpath("static/index.html").read_text(encoding="utf-8")

    return app


app = create_app()


def run() -> None:
    import uvicorn

    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"))
    uvicorn.run("chatbot_service.app:app", host="0.0.0.0", port=int(os.environ.get("PORT", "8000")))
