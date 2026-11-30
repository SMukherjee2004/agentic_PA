from datetime import timedelta
import logging
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, Depends
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .db import get_db, SessionLocal
from .dependencies import get_current_user
from .models import SearchIndex, UserToken
from .rag.indexer import _collection_name, index_user_data as build_index
from .rag.shared import get_chroma_client
from .security import utcnow

router = APIRouter()
logger = logging.getLogger(__name__)


@router.post("/rag/index")
def index_user_data(
    background_tasks: BackgroundTasks,
    current_user: UserToken = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    email = current_user.email
    if db.get(SearchIndex, email) is None:
        db.add(SearchIndex(email=email))
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
    job = uuid4().hex
    claimed = (
        db.query(SearchIndex)
        .filter_by(email=email)
        .filter(or_(SearchIndex.job.is_(None), SearchIndex.expires <= utcnow()))
        .update(
            {"job": job, "status": "indexing", "expires": utcnow() + timedelta(minutes=30)},
            synchronize_session=False,
        )
    )
    db.commit()
    if claimed:
        background_tasks.add_task(_run_indexing, email, job)
    return {"status": "indexing"}


@router.get("/rag/status")
def get_status(current_user: UserToken = Depends(get_current_user), db: Session = Depends(get_db)):
    row = db.get(SearchIndex, current_user.email)
    if row and row.job and row.expires <= utcnow():
        return {"status": "error"}
    return {"status": row.status if row else "idle"}


def discard(name):
    from chromadb.errors import NotFoundError

    try:
        get_chroma_client().delete_collection(name)
    except NotFoundError:
        pass
    except Exception:
        logger.warning("Could not retire search collection")


def _run_indexing(email, job):
    name = "index_" + job
    with SessionLocal() as db:
        rows = db.query(SearchIndex).filter_by(email=email, job=job)
        row = rows.first()
        if row is None:
            return
        old = row.collection or _collection_name(email)
        try:
            user = db.query(UserToken).filter_by(email=email).one()
            build_index(user, name)
            published = rows.update(
                {"collection": name, "status": "done", "job": None, "expires": None}
            )
            db.commit()
        except Exception:
            db.rollback()
            rows.update({"status": "error", "job": None, "expires": None})
            db.commit()
            discard(name)
            logger.warning("Search sync failed")
            return
        discard(old if published else name)
