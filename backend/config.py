"""
Application settings — loaded from environment variables via pydantic-settings.

All values can be set as environment variables (case-insensitive).
See .env.example at the project root for a full list with descriptions.

Quick start:
    export SECRET_KEY=$(python -c "import secrets; print(secrets.token_hex(32))")
    export GOOGLE_CLIENT_ID=...
    export GOOGLE_CLIENT_SECRET=...
"""
from urllib.parse import urlsplit

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # ── Frontend / Backend URLs ───────────────────────────────────────────────
    FRONTEND_URL: str = "http://localhost:5173"
    BACKEND_URL: str = "http://localhost:8000"

    # ── Google OAuth ──────────────────────────────────────────────────────────
    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""
    GOOGLE_REDIRECT_URI: str = "http://localhost:8000/auth/google/callback"

    @field_validator("GOOGLE_REDIRECT_URI", "FRONTEND_URL")
    @classmethod
    def secure_browser_url(cls, value):
        url = urlsplit(value)
        if not url.hostname or url.scheme not in {"https", "http"}:
            raise ValueError("Provide an absolute HTTP(S) URL")
        if url.scheme == "http" and url.hostname not in {"localhost", "127.0.0.1", "::1"}:
            raise ValueError("HTTPS is required outside loopback")
        return value.rstrip("/")

    # ── Database ──────────────────────────────────────────────────────────────
    DATABASE_URL: str = "sqlite:///db/app.db"

    # ── Security ──────────────────────────────────────────────────────────────
    # REQUIRED — no default.  Generate with:
    #   python -c "import secrets; print(secrets.token_hex(32))"
    # The application will refuse to start if this is not set.
    SECRET_KEY: str

    @field_validator("SECRET_KEY")
    @classmethod
    def secret_key_must_be_strong(cls, v: str) -> str:
        known_weak = {"dev-secret-key", "secret", "change-me", "changeme", ""}
        if v.lower() in known_weak:
            raise ValueError(
                "SECRET_KEY is set to a known-weak value. "
                "Generate a strong key with: "
                "python -c \"import secrets; print(secrets.token_hex(32))\""
            )
        if len(v) < 32:
            raise ValueError(
                f"SECRET_KEY is too short ({len(v)} chars). "
                "Must be at least 32 characters. "
                "Generate one with: "
                "python -c \"import secrets; print(secrets.token_hex(32))\""
            )
        return v

    # ── Ollama (local LLM) ────────────────────────────────────────────────────
    OLLAMA_HOST: str = "http://localhost:11434"
    OLLAMA_MODEL: str = "mistral"

    # ── RAG / ChromaDB ────────────────────────────────────────────────────────
    CHROMA_PATH: str = "./db/chroma"


settings = Settings()
