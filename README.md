# Agentic Personal Assistant

A tool-augmented LLM agent that acts as your personal assistant across Google Workspace.
It uses Ollama's function-calling API to dispatch structured tool calls to Google Calendar,
Gmail, Google Docs, and Google Sheets — running 100% locally, no cloud LLM required.

## Architecture

```
User message
    │
    ▼
[RAG: semantic search over synced Google data]
    │  ChromaDB + sentence-transformers (all-MiniLM-L6-v2)
    │  injected as context on every turn
    ▼
[Ollama LLM — Mistral / Llama3 / Qwen2.5]
    │  function-calling / tool-use
    ▼
[Tool dispatcher]  (up to 5 agentic iterations)
    ├─ create_calendar_event  → Google Calendar API
    ├─ send_email             → Gmail API
    ├─ create_document        → Drive API (Google Docs format)
    ├─ list_sheets            → Drive API  (discovers spreadsheet IDs)
    ├─ append_to_sheet        → Google Sheets API
    └─ search_my_data         → ChromaDB semantic search
```

## What's Implemented

All four Google Workspace integrations are fully wired end-to-end:

| Service | Action tool | RAG indexing |
|---|---|---|
| **Google Calendar** | `create_calendar_event` — creates event, supports attendees & reminders | upcoming events synced |
| **Gmail** | `send_email` — MIME-encoded, sent via Gmail API | recent inbox synced |
| **Google Docs** | `create_document` — uploads the title and text together through Drive | recent docs + content synced |
| **Google Sheets** | `list_sheets` then `append_to_sheet` — two-step agentic flow to avoid ID hallucination | not indexed (write-only) |

The agent uses an iterative ReAct loop: for Sheets, it calls `list_sheets` first to
discover the user's spreadsheets by name, then calls `append_to_sheet` with the real ID.

## Features

- **Google OAuth 2.0** — tokens encrypted in SQLite, scoped to Calendar, Gmail, Docs, Drive, Sheets
- **Browser sessions** — revocable 12-hour HttpOnly cookies issued after browser-bound OAuth with PKCE
- **Agentic loop** — up to 5 iterations; LLM decides which tools to call, runs read tools and proposes Google writes for explicit confirmation
- **RAG pipeline** — syncs live Google data into a per-user ChromaDB collection; injected as context on every turn
- **Multi-turn conversation** — last 6 messages of history sent to the LLM on every request
- **React + Tailwind UI** — live typing indicator, collapsible tool-call trace per message
- **Dockerized** — one `docker compose up --build` runs Ollama + FastAPI backend + React frontend
- **Offline regression tests** cover authentication, tool dispatch, request handling, and sync failures.

## Prerequisites

- Docker & Docker Compose
- Google Cloud project with OAuth 2.0 credentials (Web application)
  - Authorized redirect URI: `http://localhost:8000/auth/google/callback`
- An Ollama model with native function-calling support (see Notes)

## Environment Setup

Copy `.env.example` to `.env` and fill in your values:

```bash
cp .env.example .env
```

**Required variables:**

| Variable | Description |
|---|---|
| `SECRET_KEY` | Persistent encryption key — generate with `python -c "import secrets; print(secrets.token_hex(32))"` |
| `GOOGLE_CLIENT_ID` | From Google Cloud Console → APIs & Services → Credentials |
| `GOOGLE_CLIENT_SECRET` | From Google Cloud Console → APIs & Services → Credentials |

> **The app will refuse to start if `SECRET_KEY` is missing or shorter than 32 characters.**

## Run with Docker

```bash
docker compose up --build
```

- Backend: `http://localhost:8000` (liveness: `GET /health`, readiness: `GET /ready`)
- Frontend: `http://localhost:5173`

Ollama runs as a sidecar container. On first start, pull your model:

```bash
docker compose exec ollama ollama pull mistral
```

## Existing installations

Keep a protected copy of the database and its existing `SECRET_KEY` before upgrading. Startup encrypts existing Google access and refresh tokens and removes duplicated client secrets. The key is required to read encrypted records. Existing backups and historical chat logs can still contain plaintext. New chats are not logged. Existing users must sign in again. Serve the frontend and backend on the same site for cookie authentication, using HTTPS outside localhost.

Sign-in now requests the Google Drive `drive.file` scope so the application can create a document with its text in a single upload.

Google writes show their complete arguments before confirmation. Proposals expire after 15 minutes. Confirming the same proposal twice submits it to Google at most once. If the server loses contact during a write, inspect the Google account before creating a new proposal.

## Local Development

**Backend:**
```bash
pip install -r backend/requirements.txt
uvicorn backend.app:app --reload
```

**Frontend:**
```bash
cd frontend && npm ci && npm run dev
```

## Google Cloud Setup

1. Create a project at https://console.cloud.google.com/
2. Configure the OAuth consent screen (External or Internal)
3. Enable APIs: Calendar, Gmail, Drive, Docs, Sheets
4. Create an OAuth 2.0 Client ID (Web application)
5. Add Authorized redirect URI: `http://localhost:8000/auth/google/callback`
6. Copy client ID and secret into your `.env` file

## Testing

```bash
python -m pytest -q
```

For browser regressions, run `npm ci`, `npx playwright install chromium`, and `npm test` in `frontend`.

Tests create disposable SQLite and Chroma directories. Google and Ollama are mocked.

## Notes

- **Supported models** (native function-calling): `mistral`, `llama3.1`, `llama3.2`, `qwen2.5`.
  Set via `OLLAMA_MODEL` env var (default: `mistral`).
- **SQLite DB** at `db/app.db` — Docker volume, persists across restarts.
- **ChromaDB** at `db/chroma/` — Docker volume, persists across restarts.
- On first `Sync My Data`, sentence-transformers downloads `all-MiniLM-L6-v2` (~90 MB) and caches it.
