from contextlib import asynccontextmanager

import httpx
from sqlalchemy import text
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from .security import migrate_credentials
from .config import settings
from .db import Base, engine
from . import models  # ensure models are registered with Base
from .auth import router as auth_router
from .chat import router as chat_router
from .rag_routes import router as rag_router


# ── Lifespan (replaces deprecated @app.on_event) ─────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    # startup: create all DB tables
    Base.metadata.create_all(bind=engine)
    migrate_credentials(engine)
    yield
    # shutdown: nothing to clean up currently


app = FastAPI(
    title="Agentic Personal Assistant",
    version="0.2.0",
    lifespan=lifespan,
)

# ── Middleware (must be registered before routes) ─────────────────────────────
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.FRONTEND_URL],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── Health check ──────────────────────────────────────────────────────────────
@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/ready")
def ready():
    if not settings.GOOGLE_CLIENT_ID or not settings.GOOGLE_CLIENT_SECRET:
        raise HTTPException(503, "Google credentials missing")
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        response = httpx.get(settings.OLLAMA_HOST.rstrip("/") + "/api/tags", timeout=3)
        response.raise_for_status()
        names = {item["name"] for item in response.json()["models"]}
    except Exception:
        raise HTTPException(503, "Database or Ollama unavailable")
    if not names.intersection({settings.OLLAMA_MODEL, settings.OLLAMA_MODEL + ":latest"}):
        raise HTTPException(503, "Configured model unavailable")
    return {"status": "ready"}


# ── Routers ───────────────────────────────────────────────────────────────────
app.include_router(auth_router, prefix="/auth", tags=["auth"])
app.include_router(chat_router, tags=["chat"])
app.include_router(rag_router, tags=["rag"])
