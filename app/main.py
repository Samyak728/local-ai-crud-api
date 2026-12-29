"""FastAPI application entrypoint."""

from contextlib import asynccontextmanager
import logging
import time

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db, init_db
from app.routers import ai, records
from app.schemas import HealthResponse, OllamaHealth
from app.services.ollama import OllamaClient, get_ollama_client

settings = get_settings()

logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
logger = logging.getLogger("local_ai_crud_api")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize database schema on startup and log lifecycle transitions."""
    init_db()
    logger.info(
        "Started %s (env=%s, db=%s, ollama=%s, model=%s)",
        settings.app_name,
        settings.environment,
        settings.database_url,
        settings.ollama_base_url,
        settings.ollama_model,
    )
    yield
    logger.info("Shutting down %s", settings.app_name)


app = FastAPI(
    title=settings.app_name,
    version="1.0.0",
    description=(
        "A local AI-powered CRUD backend combining FastAPI, SQLAlchemy (SQLite), "
        "and a local Llama model served by Ollama — no paid API keys required."
    ),
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=settings.cors_origin_list != ["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def log_requests(request: Request, call_next):
    started = time.perf_counter()
    response = await call_next(request)
    duration_ms = (time.perf_counter() - started) * 1000
    logger.info(
        "%s %s -> %s (%.1fms)",
        request.method,
        request.url.path,
        response.status_code,
        duration_ms,
    )
    return response


@app.get("/", tags=["meta"], summary="Service metadata")
def root() -> dict[str, str]:
    """Basic discovery endpoint pointing to interactive docs and key routes."""
    return {
        "service": settings.app_name,
        "version": "1.0.0",
        "docs": "/docs",
        "health": "/health",
        "records": "/records",
        "ai_ask": "/ai/ask",
        "ai_history": "/ai/history",
    }


@app.get("/health", response_model=HealthResponse, tags=["meta"], summary="Health check")
async def health_check(
    db: Session = Depends(get_db),
    ollama: OllamaClient = Depends(get_ollama_client),
) -> HealthResponse:
    """Report database and local Ollama model readiness."""
    db_status = "ok"
    try:
        db.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - defensive health check
        logger.exception("Database health check failed: %s", exc)
        db_status = "error"

    ollama_info = OllamaHealth(**(await ollama.check_health()))
    overall = "ok" if db_status == "ok" and ollama_info.status == "ok" else "degraded"
    return HealthResponse(status=overall, database=db_status, ollama=ollama_info)


app.include_router(records.router)
app.include_router(ai.router)
