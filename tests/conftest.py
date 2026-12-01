"""Keep every test process inside its own disposable directory."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

_sandbox = TemporaryDirectory(prefix="agentic-pa-tests-")
_root = Path(_sandbox.name)
os.environ.update(
    DATABASE_URL="sqlite:///" + (_root / "test.db").as_posix(),
    CHROMA_PATH=str(_root / "chroma"),
    SECRET_KEY="0000000000000000000000000000000000000000000000000000000000000001",
    GOOGLE_CLIENT_ID="test-client-id",
    GOOGLE_CLIENT_SECRET="test-client-secret",
)

@pytest.fixture(scope="session", autouse=True)
def setup_test_database():
    from backend.db import Base, engine

    assert Path(engine.url.database).resolve() == _root / "test.db"
    Base.metadata.create_all(engine)
    try:
        yield
    finally:
        engine.dispose()
        _sandbox.cleanup()
