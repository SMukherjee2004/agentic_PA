from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db
from .models import BrowserSession, UserToken
from .security import digest, utcnow


def session_id(request: Request):
    authorization = request.headers.get("authorization", "")
    if authorization:
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "bearer":
            raise HTTPException(401, "Invalid authorization scheme")
    else:
        token = request.cookies.get("pa_session")
        if token and request.method not in {"GET", "HEAD", "OPTIONS"}:
            if request.headers.get("origin") != settings.FRONTEND_URL.rstrip("/"):
                raise HTTPException(403, "Invalid request origin")
    if not token:
        raise HTTPException(401, "Sign in required")
    return digest(token)


def get_current_user(session: str = Depends(session_id), db: Session = Depends(get_db)):
    user = (
        db.query(UserToken)
        .join(BrowserSession, BrowserSession.email == UserToken.email)
        .filter(BrowserSession.id == session, BrowserSession.expires > utcnow())
        .first()
    )
    if user is None:
        raise HTTPException(401, "Session expired. Please sign in again.")
    return user
