"""
Integration tests for the FastAPI application.

Coverage:
  - Health check
  - Authentication boundary (unauthenticated / invalid token rejection)
  - Google OAuth login flow
  - POST /chat  — authenticated, response shape, tool surfacing, history forwarding, DB persistence
  - GET  /rag/status — authenticated, idle state
  - POST /rag/index  — authenticated, starts background job, idempotent while running

Authenticated tests seed a user and issue a revocable session in the disposable database.
Google API and Ollama calls are mocked so tests run offline and deterministically.
"""
import pytest
from unittest.mock import MagicMock, patch
from fastapi.testclient import TestClient

from backend.app import app
from backend.db import SessionLocal
from backend.security import new_session
from backend.models import ChatLog, UserToken

client = TestClient(app, raise_server_exceptions=False)

_TEST_EMAIL = "integration_test@example.com"


# ── Fixtures ───────────────────────────────────────────────────────────────────

@pytest.fixture(scope="session")
def test_user():
    """
    Seed a UserToken for _TEST_EMAIL once per test session.
    The row is reused by all authenticated tests; the test DB is isolated
    from the real app.db via the DATABASE_URL set in conftest.py.
    """
    db = SessionLocal()
    # Guard against duplicate inserts if the fixture runs more than once
    existing = db.query(UserToken).filter_by(email=_TEST_EMAIL).first()
    if existing:
        db.close()
        return existing

    user = UserToken(
        email=_TEST_EMAIL,
        access_token="fake-access-token",
        refresh_token="fake-refresh-token",
        token_uri="https://oauth2.googleapis.com/token",
        client_id="test-client-id",
        client_secret="test-client-secret",
        scopes="https://www.googleapis.com/auth/calendar",
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    db.close()
    return user


@pytest.fixture(scope="session")
def auth_headers(test_user):
    """Return an Authorization header containing a valid session token for the test user."""
    with SessionLocal() as db:
        token = new_session(db, test_user.email)
    return {"Authorization": f"Bearer {token}"}


# ── Health check ───────────────────────────────────────────────────────────────

def test_health():
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json().get("status") == "ok"


# ── Authentication boundary ────────────────────────────────────────────────────

def test_chat_requires_auth():
    """POST /chat with no Authorization header must return 401."""
    r = client.post("/chat", json={"message": "hello"})
    assert r.status_code == 401


def test_chat_rejects_invalid_token():
    """POST /chat with a malformed session token must return 401."""
    r = client.post(
        "/chat",
        json={"message": "hello"},
        headers={"Authorization": "Bearer this.is.not.a.valid.jwt"},
    )
    assert r.status_code == 401


def test_rag_status_requires_auth():
    """GET /rag/status with no Authorization header must return 401."""
    r = client.get("/rag/status")
    assert r.status_code == 401


def test_rag_index_requires_auth():
    """POST /rag/index with no Authorization header must return 401."""
    r = client.post("/rag/index")
    assert r.status_code == 401


# ── Google OAuth flow ──────────────────────────────────────────────────────────

def test_google_login_returns_auth_url():
    """
    GET /auth/google/login must return a JSON object containing a Google
    OAuth2 authorization URL and a CSRF state token.

    The OAuth flow is mocked so this test runs without real Google credentials.
    """
    mock_flow = MagicMock()
    mock_flow.code_verifier = "test-verifier"
    mock_flow.authorization_url.return_value = (
        "https://accounts.google.com/o/oauth2/auth?client_id=test&scope=email",
        "csrf-state-token-abc123",
    )
    with patch("backend.auth.get_flow", return_value=mock_flow):
        r = client.get("/auth/google/login")

    assert r.status_code == 200, r.text
    data = r.json()
    assert "auth_url" in data, "Response must contain 'auth_url'"
    assert data["auth_url"].startswith(
        "https://accounts.google.com/o/oauth2/auth"
    ), f"Unexpected auth_url: {data['auth_url']}"
    assert "state" in data, "Response must contain 'state' for CSRF protection"


# ── POST /chat (authenticated) ─────────────────────────────────────────────────

def test_chat_returns_valid_response_shape(auth_headers):
    """
    Authenticated POST /chat must return a JSON object with:
      - reply: str
      - tools_called: list
    """
    mock_agent = MagicMock()
    mock_agent.run.return_value = ("Hello from the mocked agent.", [])

    with patch("backend.chat.get_agent", return_value=mock_agent):
        r = client.post(
            "/chat",
            json={"message": "Hello, assistant!", "history": []},
            headers=auth_headers,
        )

    assert r.status_code == 200, r.text
    data = r.json()
    assert data["reply"] == "Hello from the mocked agent."
    assert isinstance(data["tools_called"], list)
    assert data["tools_called"] == []


def test_chat_surfaces_tool_calls_in_response(auth_headers):
    """Tools executed by the agent are returned in tools_called."""
    tool_result = [{"tool": "create_calendar_event", "args": {"title": "Meeting"}, "result": "✅ Created"}]
    mock_agent = MagicMock()
    mock_agent.run.return_value = ("I scheduled your meeting.", tool_result)

    with patch("backend.chat.get_agent", return_value=mock_agent):
        r = client.post(
            "/chat",
            json={"message": "Schedule a meeting tomorrow at 3pm"},
            headers=auth_headers,
        )

    assert r.status_code == 200
    data = r.json()
    assert data["reply"] == "I scheduled your meeting."
    assert len(data["tools_called"]) == 1
    assert data["tools_called"][0]["tool"] == "create_calendar_event"


def test_chat_forwards_history_to_agent(auth_headers):
    """The history field is forwarded verbatim to agent.run()."""
    mock_agent = MagicMock()
    mock_agent.run.return_value = ("Follow-up reply.", [])
    history = [
        {"role": "user", "content": "What's on my calendar?"},
        {"role": "assistant", "content": "You have a meeting at 3pm."},
    ]

    with patch("backend.chat.get_agent", return_value=mock_agent):
        client.post(
            "/chat",
            json={"message": "Reschedule it to 4pm", "history": history},
            headers=auth_headers,
        )

    mock_agent.run.assert_called_once_with("Reschedule it to 4pm", history=history)


def test_chat_does_not_retain_transcript(auth_headers):
    """Chat requests must not store private transcript text."""
    db = SessionLocal()
    count_before = db.query(ChatLog).filter_by(email=_TEST_EMAIL).count()
    db.close()

    mock_agent = MagicMock()
    mock_agent.run.return_value = ("Persisted reply.", [])

    with patch("backend.chat.get_agent", return_value=mock_agent):
        r = client.post(
            "/chat",
            json={"message": "Save this to the DB"},
            headers=auth_headers,
        )

    assert r.status_code == 200

    db = SessionLocal()
    count_after = db.query(ChatLog).filter_by(email=_TEST_EMAIL).count()
    db.close()

    assert count_after == count_before


# ── GET /rag/status (authenticated) ───────────────────────────────────────────

def test_rag_status_returns_valid_state_for_authenticated_user(auth_headers):
    """
    GET /rag/status must return a JSON object with a 'status' field.
    For a user who has never synced, status is 'idle'.
    """
    r = client.get("/rag/status", headers=auth_headers)
    assert r.status_code == 200
    data = r.json()
    assert "status" in data
    assert data["status"] in ("idle", "indexing", "done")


# ── POST /rag/index (authenticated) ───────────────────────────────────────────

def test_rag_index_starts_background_job(auth_headers):
    """
    POST /rag/index must respond immediately with {status: 'indexing'}
    and kick off the background indexing task.
    """
    with patch("backend.rag_routes._run_indexing") as mock_indexer:
        r = client.post("/rag/index", headers=auth_headers)

    assert r.status_code == 200
    assert r.json()["status"] == "indexing"
    # Background task fires (TestClient runs background tasks synchronously)
    mock_indexer.assert_called_once()


def test_rag_index_is_idempotent_while_running(auth_headers):
    """
    Calling /rag/index a second time while indexing is in progress must
    return 'indexing' immediately without starting a second job.
    """
    # Ensure status is already 'indexing' by importing and setting directly
    from backend.models import SearchIndex
    from backend.security import utcnow
    from datetime import timedelta
    with SessionLocal.begin() as db:
        db.merge(SearchIndex(email=_TEST_EMAIL, job="existing", status="indexing",
                             expires=utcnow() + timedelta(minutes=10)))

    with patch("backend.rag_routes._run_indexing") as mock_indexer:
        r = client.post("/rag/index", headers=auth_headers)

    assert r.status_code == 200
    assert r.json()["status"] == "indexing"
    # Must NOT start a second job when one is already running
    mock_indexer.assert_not_called()


def test_oauth_callback_session_and_logout():
    from backend.config import settings
    from sqlalchemy import text

    flow = MagicMock()
    flow.code_verifier = "private-verifier"
    flow.authorization_url.return_value = ("https://accounts.google.com/example", "known-state")
    flow.credentials.token = "sensitive-access"
    flow.credentials.refresh_token = "sensitive-refresh"
    flow.credentials.client_id = "test-client-id"
    flow.credentials.token_uri = "https://oauth2.googleapis.com/token"
    flow.credentials.granted_scopes = ["openid"]
    flow.credentials.expiry = None
    profile = {"email": "callback@example.com", "verified_email": True}
    url = "/auth/google/callback?code=test-code&state=known-state"
    browser = TestClient(app)
    with patch("backend.auth.get_flow", return_value=flow), patch("backend.auth.build") as google:
        google.return_value.userinfo.return_value.get.return_value.execute.return_value = profile
        assert browser.get(url).status_code == 400
        browser.get("/auth/google/login")
        assert browser.get(url.replace("known-state", "different")).status_code == 400
        assert TestClient(app).get(url).status_code == 400
        flow.fetch_token.assert_not_called()
        response = browser.get(url, follow_redirects=False)
        assert response.headers["location"] == settings.FRONTEND_URL
        assert "HttpOnly" in response.headers["set-cookie"]
        flow.fetch_token.assert_called_once_with(code="test-code", code_verifier="private-verifier")
        assert browser.get(url).status_code == 400
    bearer = browser.cookies.get("pa_session")
    assert browser.get("/auth/me").json()["email"] == profile["email"]
    assert browser.post("/auth/logout", headers={"Origin": "https://another.example"}).status_code == 403
    assert browser.post("/auth/logout", headers={"Origin": settings.FRONTEND_URL}).status_code == 200
    assert browser.get("/auth/me", headers={"Authorization": "Bearer " + bearer}).status_code == 401
    with SessionLocal() as db:
        stored = db.execute(text("SELECT access_token,refresh_token,client_secret FROM user_tokens WHERE email=:email"),
                            {"email": profile["email"]}).one()
        assert stored.access_token.startswith("enc:v1:")
        assert stored.refresh_token.startswith("enc:v1:")
        assert stored.client_secret is None


def test_credential_migration_preserves_legacy_tokens():
    from sqlalchemy import text
    from backend.db import engine
    from backend.security import migrate_credentials
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO user_tokens(email,access_token,refresh_token,client_secret) "
                          "VALUES('legacy@example.com','old-access','old-refresh','old-secret')"))
    migrate_credentials(engine)
    migrate_credentials(engine)
    with SessionLocal() as db:
        row = db.query(UserToken).filter_by(email="legacy@example.com").one()
        assert (row.access_token, row.refresh_token, row.client_secret) == ("old-access", "old-refresh", None)


def test_confirm_replay_ownership_and_payload(auth_headers):
    from backend.security import new_session
    with SessionLocal.begin() as db:
        db.add(UserToken(email="other@example.com", access_token="other"))
    with SessionLocal() as db:
        other = {"Authorization": "Bearer " + new_session(db, "other@example.com")}
    args = {"to": "chosen@example.com", "subject": "Test", "body": "Original"}
    with patch("backend.chat.get_agent") as factory:
        agent = factory.return_value
        agent.run.return_value = ("Review", [{"tool":"send_email", "args":args, "result":"Pending"}])
        reply = client.post("/chat", headers=auth_headers, json={"message":"Draft a message"}).json()
        url = "/actions/" + reply["tools_called"][0]["action_id"] + "/confirm"
        agent._execute_tool.assert_not_called()
        assert client.post(url, headers=other).status_code == 404
        agent._execute_tool.return_value = "Sent"
        first = client.post(url, headers=auth_headers, json={"to":"different@example.com"})
        assert first.json() == {"result":"Sent"}
        assert client.post(url, headers=auth_headers).json() == first.json()
        agent._execute_tool.assert_called_once_with("send_email", args)


@pytest.mark.parametrize("history", [
    [{"role":"system","content":"extra role"}],
    [{"role":"user","content":"x"}] * 7,
    [{"role":"assistant","content":"x", "tool_calls":[]}],
])
def test_chat_rejects_invalid_history(auth_headers, history):
    assert client.post("/chat", headers=auth_headers, json={"message":"hi","history":history}).status_code == 422


def test_failed_sync_preserves_published_collection(test_user):
    from backend.models import SearchIndex
    from backend.rag_routes import _run_indexing
    with SessionLocal.begin() as db:
        db.merge(SearchIndex(email=test_user.email, collection="previous-good", job="job", status="indexing"))
    with patch("backend.rag_routes.build_index", side_effect=RuntimeError("source offline")), \
         patch("backend.rag_routes.discard") as discard:
        _run_indexing(test_user.email, "job")
    with SessionLocal() as db:
        row = db.get(SearchIndex, test_user.email)
        assert (row.collection, row.status, row.job) == ("previous-good", "error", None)
    discard.assert_called_once_with("index_job")



def test_concurrent_confirm_dispatches_once(auth_headers):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    entered = Event()
    release = Event()

    def send_once(*args):
        entered.set()
        assert release.wait(10)
        return "Sent once"

    with patch("backend.chat.get_agent") as factory:
        agent = factory.return_value
        agent.run.return_value = ("Review", [{"tool":"send_email", "args":{}, "result":"Pending"}])
        agent._execute_tool.side_effect = send_once
        proposal = client.post("/chat", headers=auth_headers, json={"message":"prepare"}).json()
        url = "/actions/" + proposal["tools_called"][0]["action_id"] + "/confirm"
        with ThreadPoolExecutor() as pool:
            first = pool.submit(client.post, url, headers=auth_headers)
            try:
                assert entered.wait(10)
                assert client.post(url, headers=auth_headers).status_code == 409
            finally:
                release.set()
            assert first.result().json() == {"result":"Sent once"}
        agent._execute_tool.assert_called_once()


def test_readiness_requires_configured_model():
    from backend.config import settings
    with patch("backend.app.httpx.get") as fetch:
        fetch.return_value.json.return_value = {"models":[]}
        assert client.get("/ready").status_code == 503
        fetch.return_value.json.return_value = {"models":[{"name":settings.OLLAMA_MODEL + ":latest"}]}
        assert client.get("/ready").status_code == 200
