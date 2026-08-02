from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .config import settings
from .db import Base, engine
from . import models  # ensure models are registered with Base
from .auth import router as auth_router
from .chat import router as chat_router
from .rag_routes import router as rag_router

app = FastAPI(title="Agentic Personal Assistant", version="0.2.0")

# ── Middleware (must be registered before routes) ─────────────────────────────
# BUG-1 FIX: CORSMiddleware is now added immediately after app creation,
# before any route or router is included.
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


# ── Startup ───────────────────────────────────────────────────────────────────
# BUG-3 FIX: create_all is called only here (removed duplicate in auth.py).
@app.on_event("startup")
def on_startup():
    Base.metadata.create_all(bind=engine)


# ── Health check ──────────────────────────────────────────────────────────────
@app.get("/health")
async def health():
    return {"status": "ok"}


# ── Routers ───────────────────────────────────────────────────────────────────
app.include_router(auth_router, prefix="/auth", tags=["auth"])
app.include_router(chat_router, tags=["chat"])
app.include_router(rag_router, tags=["rag"])
