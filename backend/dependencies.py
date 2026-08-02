"""
JWT-based authentication dependency.

Usage in any route:
    from .dependencies import get_current_user
    from .models import UserToken

    @router.post("/some/route")
    async def my_route(current_user: UserToken = Depends(get_current_user)):
        # current_user.email is guaranteed to be the authenticated caller
        ...

Token format:
    {"sub": "<email>", "iat": <issued-at>, "exp": <expiry>}
    Signed with HS256 using settings.SECRET_KEY.
"""

from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db
from .models import UserToken

# ── Constants ──────────────────────────────────────────────────────────────────
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_DAYS = 30

_bearer = HTTPBearer(auto_error=True)


# ── Token helpers ──────────────────────────────────────────────────────────────

def create_access_token(email: str) -> str:
    """Return a signed JWT for the given user email."""
    now = datetime.now(timezone.utc)
    payload = {
        "sub": email,
        "iat": now,
        "exp": now + timedelta(days=ACCESS_TOKEN_EXPIRE_DAYS),
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=ALGORITHM)


def _decode_token(token: str) -> str:
    """Decode a JWT and return the email (sub claim). Raises HTTPException on failure."""
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[ALGORITHM])
        email: str | None = payload.get("sub")
        if not email:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Token is missing subject claim.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        return email
    except JWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid or expired token: {exc}",
            headers={"WWW-Authenticate": "Bearer"},
        )


# ── FastAPI dependency ─────────────────────────────────────────────────────────

def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials, Depends(_bearer)],
    db: Session = Depends(get_db),
) -> UserToken:
    """
    Validate the Bearer JWT in the Authorization header and return the
    corresponding UserToken row from the database.

    Raises HTTP 401 if:
     - No Authorization header is present
     - The token is malformed, expired, or has an invalid signature
     - The email in the token has no matching row in the DB (account deleted / never authed)
    """
    email = _decode_token(credentials.credentials)
    user: UserToken | None = db.query(UserToken).filter_by(email=email).first()
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found. Please log in again.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user
