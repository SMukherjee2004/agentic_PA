"""
Pytest configuration — runs before any test module is imported.

Sets required environment variables so that pydantic-settings can construct
the Settings object without needing a real .env file during CI/local testing.
These values are intentionally fake and only valid within the test process.
"""
import os
import pytest

# ── Environment variables ──────────────────────────────────────────────────────
# Must be set before backend.config is imported (which happens when any backend
# module is first imported). conftest.py is executed before test collection.

os.environ.setdefault(
    "SECRET_KEY",
    # 64 hex chars = 256 bits of entropy — exceeds the 32-char minimum
    "0000000000000000000000000000000000000000000000000000000000000001",
)
os.environ.setdefault("GOOGLE_CLIENT_ID", "test-client-id")
os.environ.setdefault("GOOGLE_CLIENT_SECRET", "test-client-secret")
# Use a dedicated test database so tests never touch the real app.db
os.environ.setdefault("DATABASE_URL", "sqlite:///./tests/test_app.db")


# ── Database lifecycle ─────────────────────────────────────────────────────────

@pytest.fixture(scope="session", autouse=True)
def setup_test_database():
    """
    Create all tables in the test database before the session starts,
    then drop them (and the file) after the session ends.

    autouse=True means this runs automatically for every test session
    without needing to be explicitly requested.
    """
    # Import here (after env vars are set) so the engine points at the test DB
    from backend.db import Base, engine

    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)
    # Dispose the connection pool so Windows releases the file lock,
    # then remove the test DB file so it doesn't accumulate between runs.
    engine.dispose()
    db_path = "./tests/test_app.db"
    if os.path.exists(db_path):
        os.remove(db_path)
