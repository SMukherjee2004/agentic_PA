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
    ├─ create_document        → Google Docs API
    ├─ list_sheets            → Drive API  (discovers spreadsheet IDs)
    ├─ append_to_sheet        → Google Sheets API
    └─ search_my_data         → ChromaDB semantic search
```

## What's Implemented

All four Google Workspace integrations are fully wired end-to-end:

| Service | Action tool | RAG indexing |
|---|---|---|
| **Google Calendar** | `create_calendar_event` — creates event, supports attendees & reminders | ✅ upcoming events synced |
| **Gmail** | `send_email` — MIME-encoded, sent via Gmail API | ✅ recent inbox synced |
| **Google Docs** | `create_document` — creates doc and writes content via `batchUpdate` | ✅ recent docs + content synced |
| **Google Sheets** | `list_sheets` then `append_to_sheet` — two-step agentic flow to avoid ID hallucination | ❌ not indexed (write-only) |

The agent uses an iterative ReAct loop: for Sheets, it calls `list_sheets` first to
discover the user's spreadsheets by name, then calls `append_to_sheet` with the real ID.

## Features

- **Google OAuth 2.0** — tokens stored in SQLite, scoped to Calendar, Gmail, Docs, Drive, Sheets
- **JWT authentication** — issued at OAuth callback, validated on every API call (`python-jose`)
- **Agentic loop** — up to 5 iterations; LLM decides which tools to call, executes them, reasons over results
- **RAG pipeline** — syncs live Google data into a per-user ChromaDB collection; injected as context on every turn
- **Multi-turn conversation** — last 6 turns of history sent to the LLM on every request
- **React + Tailwind UI** — live typing indicator, collapsible tool-call trace per message
- **Dockerized** — one `docker compose up --build` runs Ollama + FastAPI backend + React frontend
- **22 automated tests** — agent loop, tool dispatch, auth boundaries, route integration, DB persistence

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
| `SECRET_KEY` | JWT signing key — generate with `python -c "import secrets; print(secrets.token_hex(32))"` |
| `GOOGLE_CLIENT_ID` | From Google Cloud Console → APIs & Services → Credentials |
| `GOOGLE_CLIENT_SECRET` | From Google Cloud Console → APIs & Services → Credentials |

> **The app will refuse to start if `SECRET_KEY` is missing or shorter than 32 characters.**

## Run with Docker

```bash
docker compose up --build
```

- Backend: `http://localhost:8000` (health check: `GET /health`)
- Frontend: `http://localhost:5173`

Ollama runs as a sidecar container. On first start, pull your model:

```bash
docker exec -it <ollama-container-id> ollama pull mistral
```

## Local Development

**Backend:**
```bash
pip install -r backend/requirements.txt
uvicorn backend.app:app --reload
```

**Frontend:**
```bash
cd frontend && npm install && npm run dev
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
pytest -q
```

22 tests covering: JWT auth boundaries, chat route (response shape, tool surfacing,
history forwarding, DB persistence), RAG index/status routes, OAuth flow, and the
full agentic tool-dispatch + Calendar wrapper.

## Notes

- **Supported models** (native function-calling): `mistral`, `llama3.1`, `llama3.2`, `qwen2.5`.
  Set via `OLLAMA_MODEL` env var (default: `mistral`).
- **SQLite DB** at `db/app.db` — Docker volume, persists across restarts.
- **ChromaDB** at `db/chroma/` — Docker volume, persists across restarts.
- On first `Sync My Data`, sentence-transformers downloads `all-MiniLM-L6-v2` (~90 MB) and caches it.
