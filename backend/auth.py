import json
import secrets
from cryptography.fernet import InvalidToken
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from oauthlib.oauth2 import OAuth2Error
from requests import RequestException
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db
from .dependencies import get_current_user, session_id
from .models import BrowserSession, UserToken
from .security import cipher, new_session

router = APIRouter()
SCOPES = [
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/userinfo.profile",
    "openid",
    "https://www.googleapis.com/auth/calendar",
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/documents",
    "https://www.googleapis.com/auth/drive.file",  # create documents with their content in one request
    "https://www.googleapis.com/auth/drive.readonly",  # needed by list_docs
    "https://www.googleapis.com/auth/gmail.modify",
]


def get_flow():
    # Flow.from_client_config() is the documented class method for building a
    # Flow from a config dict. Flow.__init__() does NOT accept 'scopes' directly.
    return Flow.from_client_config(
        client_config={
            "web": {
                "client_id": settings.GOOGLE_CLIENT_ID,
                "client_secret": settings.GOOGLE_CLIENT_SECRET,
                "redirect_uris": [settings.GOOGLE_REDIRECT_URI],
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
            }
        },
        scopes=SCOPES,
        redirect_uri=settings.GOOGLE_REDIRECT_URI,
    )


@router.get("/google")
@router.get("/google/login")
def google_login():
    if not settings.GOOGLE_CLIENT_ID or not settings.GOOGLE_CLIENT_SECRET:
        raise HTTPException(503, "Google login is not configured")
    flow = get_flow()
    url, state = flow.authorization_url(access_type="offline", prompt="consent")
    envelope = cipher().encrypt(json.dumps([state, flow.code_verifier]).encode()).decode()
    response = JSONResponse(
        {"auth_url": url, "state": state}, headers={"Cache-Control": "no-store"}
    )
    response.set_cookie(
        "pa_login",
        envelope,
        max_age=600,
        httponly=True,
        samesite="lax",
        secure=settings.GOOGLE_REDIRECT_URI.startswith("https:"),
        path="/auth/google/callback",
    )
    return response


@router.get("/google/callback")
def google_callback(request: Request, db: Session = Depends(get_db)):
    try:
        state, verifier = json.loads(
            cipher().decrypt(request.cookies.get("pa_login", "").encode(), ttl=600)
        )
    except (InvalidToken, ValueError):
        raise HTTPException(400, "Login expired. Start sign-in again.")
    if not secrets.compare_digest(state, request.query_params.get("state", "")) or not verifier:
        raise HTTPException(400, "Invalid login state")
    code = request.query_params.get("code")
    if not code:
        raise HTTPException(400, "Google login was not completed")
    flow = get_flow()
    try:
        flow.fetch_token(code=code, code_verifier=verifier)
        credentials = flow.credentials
        profile = build("oauth2", "v2", credentials=credentials).userinfo().get().execute()
    except (OAuth2Error, Warning):
        raise HTTPException(
            400, "Google authorization expired or required permissions were declined"
        )
    except (RequestException, HttpError):
        raise HTTPException(502, "Google sign-in is temporarily unavailable")
    email = profile.get("email")
    if not email or not profile.get("verified_email"):
        raise HTTPException(403, "Verified Google email required")
    token = db.query(UserToken).filter_by(email=email).first()
    if token is None:
        token = UserToken(email=email)
        db.add(token)
    token.access_token = credentials.token
    token.refresh_token = credentials.refresh_token or token.refresh_token
    token.expiry = credentials.expiry
    token.client_id = credentials.client_id
    token.token_uri = credentials.token_uri
    token.scopes = " ".join(credentials.granted_scopes or credentials.scopes or [])
    response = RedirectResponse(settings.FRONTEND_URL, headers={"Cache-Control": "no-store"})
    response.set_cookie(
        "pa_session",
        new_session(db, email),
        max_age=43200,
        httponly=True,
        secure=settings.GOOGLE_REDIRECT_URI.startswith("https:"),
        samesite="lax",
    )
    response.delete_cookie("pa_login", path="/auth/google/callback")
    return response


@router.get("/me")
def me(user: UserToken = Depends(get_current_user)):
    return JSONResponse({"email": user.email}, headers={"Cache-Control": "no-store"})


@router.post("/logout")
def logout(session: str = Depends(session_id), db: Session = Depends(get_db)):
    db.query(BrowserSession).filter_by(id=session).delete()
    db.commit()
    response = JSONResponse({"signed_out": True})
    response.delete_cookie("pa_session")
    return response
