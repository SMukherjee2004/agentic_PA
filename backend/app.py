from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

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
    allow_origins=[
        settings.FRONTEND_URL,
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── Health check ──────────────────────────────────────────────────────────────
@app.get("/health")
async def health():
    return {"status": "ok"}


# ── Routers ───────────────────────────────────────────────────────────────────
app.include_router(auth_router, prefix="/auth", tags=["auth"])
app.include_router(chat_router, tags=["chat"])
app.include_router(rag_router, tags=["rag"])
