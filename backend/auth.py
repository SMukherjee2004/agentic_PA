from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import RedirectResponse
from starlette.requests import Request
from starlette.responses import JSONResponse
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db
from .models import UserToken
from .dependencies import create_access_token
import os

# Allow OAuth over HTTP for local development (Google permits localhost as an exception).
os.environ.setdefault("OAUTHLIB_INSECURE_TRANSPORT", "1")
# Don't raise when Google grants a subset of the requested scopes.
# This happens when some APIs aren't yet enabled in the Google Cloud project.
os.environ.setdefault("OAUTHLIB_RELAX_TOKEN_SCOPE", "1")

router = APIRouter()

# PKCE bridge: maps OAuth state → code_verifier.
# Newer versions of requests-oauthlib (2.x) auto-generate a PKCE code_challenge
# in authorization_url() and store the verifier on the OAuth2Session object.
# Since google_callback creates a fresh Flow (stateless server), we must
# persist the verifier here so we can pass it to fetch_token().
_pkce_store: dict[str, str] = {}

# BUG-3 FIX: Removed Base.metadata.create_all() from here.
# DB initialisation is done exclusively in app.py's on_startup hook.

SCOPES = [
    'https://www.googleapis.com/auth/userinfo.email',
    'https://www.googleapis.com/auth/userinfo.profile',
    'openid',
    'https://www.googleapis.com/auth/calendar',
    'https://www.googleapis.com/auth/spreadsheets',
    'https://www.googleapis.com/auth/documents',
    'https://www.googleapis.com/auth/drive.readonly',  # needed by list_docs
    'https://www.googleapis.com/auth/gmail.modify',
]


def get_flow():
    # Flow.from_client_config() is the documented class method for building a
    # Flow from a config dict. Flow.__init__() does NOT accept 'scopes' directly.
    return Flow.from_client_config(
        client_config={
            'web': {
                'client_id': settings.GOOGLE_CLIENT_ID,
                'client_secret': settings.GOOGLE_CLIENT_SECRET,
                'redirect_uris': [settings.GOOGLE_REDIRECT_URI],
                'auth_uri': 'https://accounts.google.com/o/oauth2/auth',
                'token_uri': 'https://oauth2.googleapis.com/token',
            }
        },
        scopes=SCOPES,
        redirect_uri=settings.GOOGLE_REDIRECT_URI,
    )


@router.get('/google')
async def google_login_alias():
    return await google_login()


@router.get('/google/login')
async def google_login():
    flow = get_flow()
    auth_url, state = flow.authorization_url(
        access_type='offline',
        include_granted_scopes='true',
        prompt='consent',
    )
    # Extract the PKCE code_verifier if requests-oauthlib auto-generated one.
    # Check all known storage locations across library versions.
    code_verifier = (
        getattr(flow.oauth2session, '_code_verifier', None)
        or getattr(getattr(flow.oauth2session, '_client', None), 'code_verifier', None)
        or getattr(flow, 'code_verifier', None)
    )
    if code_verifier:
        _pkce_store[state] = code_verifier
    return JSONResponse({"auth_url": auth_url, "state": state})


@router.get('/google/callback')
async def google_callback(request: Request, db: Session = Depends(get_db)):
    code = request.query_params.get('code')
    state = request.query_params.get('state')
    if not code:
        raise HTTPException(status_code=400, detail='Missing code')

    # Recover the PKCE code_verifier for this state (if one was generated at login).
    # pop() cleans it up so stale entries don't accumulate.
    code_verifier = _pkce_store.pop(state, None)

    flow = get_flow()
    flow.fetch_token(code=code, code_verifier=code_verifier)
    credentials = flow.credentials

    # Get user email
    oauth2 = build('oauth2', 'v2', credentials=credentials)
    user_info = oauth2.userinfo().get().execute()
    email = user_info.get('email')

    # BUG-7 FIX: Store credentials.expiry alongside the other token fields.
    token = db.query(UserToken).filter_by(email=email).first()
    if not token:
        token = UserToken(
            email=email,
            access_token=credentials.token,
            refresh_token=credentials.refresh_token,
            token_uri=credentials.token_uri,
            client_id=credentials.client_id,
            client_secret=credentials.client_secret,
            scopes=' '.join(credentials.scopes) if credentials.scopes else None,
            expiry=credentials.expiry,  # BUG-7 FIX
        )
        db.add(token)
    else:
        token.access_token = credentials.token
        token.refresh_token = credentials.refresh_token or token.refresh_token
        token.token_uri = credentials.token_uri
        token.client_id = credentials.client_id
        token.client_secret = credentials.client_secret
        token.scopes = ' '.join(credentials.scopes) if credentials.scopes else token.scopes
        token.expiry = credentials.expiry  # BUG-7 FIX
    db.commit()

    # Issue a signed JWT — the frontend stores this and sends it as a Bearer token.
    # We no longer expose the raw email in the redirect URL.
    access_token = create_access_token(email)
    redirect = f"{settings.FRONTEND_URL}/?token={access_token}"
    return RedirectResponse(url=redirect)
