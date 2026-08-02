"""
Integration tests for the FastAPI application.

Coverage:
  - Health check
  - Authentication boundary (unauthenticated / invalid token rejection)
  - Google OAuth login flow
  - POST /chat  — authenticated, response shape, tool surfacing, history forwarding, DB persistence
  - GET  /rag/status — authenticated, idle state
  - POST /rag/index  — authenticated, starts background job, idempotent while running

All tests requiring authentication use a session-scoped UserToken seeded into the
test database and generate JWTs via the same create_access_token() used in production.
Google API and Ollama calls are mocked so tests run offline and deterministically.
"""
import pytest
from unittest.mock import MagicMock, patch
from fastapi.testclient import TestClient

from backend.app import app
from backend.db import SessionLocal
from backend.dependencies import create_access_token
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
    """Return an Authorization header containing a valid JWT for the test user."""
    token = create_access_token(test_user.email)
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
    """POST /chat with a malformed JWT must return 401."""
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


def test_chat_persists_message_to_db(auth_headers):
    """Each chat request must create exactly one new ChatLog row."""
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
    last_log = (
        db.query(ChatLog)
        .filter_by(email=_TEST_EMAIL)
        .order_by(ChatLog.id.desc())
        .first()
    )
    db.close()

    assert count_after == count_before + 1
    assert last_log.user_message == "Save this to the DB"
    assert last_log.assistant_message == "Persisted reply."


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
    import backend.rag_routes as rag_routes
    rag_routes._status[_TEST_EMAIL] = "indexing"

    with patch("backend.rag_routes._run_indexing") as mock_indexer:
        r = client.post("/rag/index", headers=auth_headers)

    assert r.status_code == 200
    assert r.json()["status"] == "indexing"
    # Must NOT start a second job when one is already running
    mock_indexer.assert_not_called()
