"""
RAG API routes.

POST /rag/index  — triggers a background re-sync of the user's Google data into ChromaDB
GET  /rag/status — returns the current indexing status for the authenticated user

Both endpoints require a valid Bearer JWT in the Authorization header.
The user's identity is derived from the token — never from a request body field.
"""
import logging
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends
from sqlalchemy.orm import Session

from .db import get_db
from .dependencies import get_current_user
from .models import UserToken

logger = logging.getLogger(__name__)
router = APIRouter()

# In-memory status tracker: email -> "idle" | "indexing" | "done" | "error:<msg>"
_status: dict[str, str] = {}


@router.post("/rag/index")
async def index_user_data(
    background_tasks: BackgroundTasks,
    current_user: Annotated[UserToken, Depends(get_current_user)],
):
    """
    Kick off a background RAG indexing job for the authenticated user.

    Idempotent: if indexing is already in progress for this user, returns
    immediately with status "indexing".
    """
    if _status.get(current_user.email) == "indexing":
        return {"status": "indexing", "message": "Indexing already in progress."}

    _status[current_user.email] = "indexing"
    background_tasks.add_task(_run_indexing, current_user, current_user.email)
    return {"status": "indexing", "message": "Indexing started in background."}


@router.get("/rag/status")
async def get_status(
    current_user: Annotated[UserToken, Depends(get_current_user)],
):
    """Poll indexing status for the authenticated user."""
    status = _status.get(current_user.email, "idle")
    return {"status": status}


def _run_indexing(token: UserToken, email: str) -> None:
    """Background task: index user data and update _status."""
    try:
        from .rag.indexer import index_user_data
        result = index_user_data(token)
        _status[email] = "done"
        logger.info(
            "RAG indexing complete for %s: %d documents (%s)",
            email, result["indexed"], result["sources"],
        )
    except Exception as exc:
        _status[email] = f"error:{exc}"
        logger.error("RAG indexing failed for %s: %s", email, exc)
