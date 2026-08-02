"""
RAG Indexer — fetches user's Google data and upserts into ChromaDB.

Indexes:
  - Google Calendar: upcoming events (title, description, date)
  - Gmail: recent emails (subject, snippet, sender)
  - Google Docs: recent docs (name + content excerpt)

Embeddings are generated with sentence-transformers (all-MiniLM-L6-v2).
ChromaDB persists to CHROMA_PATH (default: ./db/chroma).
"""
import hashlib
import logging

from ..models import UserToken
from ..google_api.calendar import GoogleCalendar
from ..google_api.gmail import GoogleGmail
from ..google_api.docs import GoogleDocs
from .shared import get_chroma_client, get_embed_model

logger = logging.getLogger(__name__)

# ── Helpers ───────────────────────────────────────────────────────────────────

def _collection_name(email: str) -> str:
    """ChromaDB collection names must be ASCII, no special chars — hash the email."""
    safe = hashlib.md5(email.encode()).hexdigest()
    return f"user_{safe}"


# ── Main entry point ──────────────────────────────────────────────────────────

def index_user_data(token: UserToken) -> dict:
    """
    Full re-sync: deletes the user's existing ChromaDB collection and rebuilds it
    from their live Google data.

    Returns a summary dict: {indexed: int, sources: {calendar, gmail, docs}}.
    """
    client = get_chroma_client()
    embed_model = get_embed_model()
    logger.info("Starting RAG indexing for %s ...", token.email)
    col_name = _collection_name(token.email)

    # Drop and recreate for a clean sync
    try:
        client.delete_collection(col_name)
    except Exception:
        pass
    collection = client.create_collection(col_name)

    documents: list[str] = []
    metadatas: list[dict] = []
    ids: list[str] = []
    source_counts = {"calendar": 0, "gmail": 0, "docs": 0}

    # ── Calendar Events ───────────────────────────────────────────────────────
    try:
        gcal = GoogleCalendar(token)
        events = gcal.list_events(max_results=30)
        for evt in events:
            title = evt.get("summary", "Untitled Event")
            start = (
                evt.get("start", {}).get("dateTime")
                or evt.get("start", {}).get("date", "")
            )
            desc = evt.get("description", "")
            text = f"[Calendar Event] {title}\nDate: {start}"
            if desc:
                text += f"\nDescription: {desc}"
            doc_id = f"cal_{evt.get('id', hashlib.md5(text.encode()).hexdigest())}"
            documents.append(text)
            metadatas.append({"source": "calendar", "email": token.email, "date": start})
            ids.append(doc_id)
            source_counts["calendar"] += 1
    except Exception as exc:
        logger.warning("Calendar indexing failed: %s", exc)

    # ── Gmail Messages ────────────────────────────────────────────────────────
    try:
        ggmail = GoogleGmail(token)
        msgs = ggmail.list_messages(max_results=50)
        for msg in msgs:
            sender = msg.get("from", "Unknown")
            subject = msg.get("subject", "(no subject)")
            snippet = msg.get("snippet", "")
            date = msg.get("date", "")
            text = f"[Email] From: {sender}\nSubject: {subject}\nSnippet: {snippet}"
            doc_id = f"gmail_{msg.get('id', hashlib.md5(text.encode()).hexdigest())}"
            documents.append(text)
            metadatas.append({"source": "gmail", "email": token.email, "date": date})
            ids.append(doc_id)
            source_counts["gmail"] += 1
    except Exception as exc:
        logger.warning("Gmail indexing failed: %s", exc)

    # ── Google Docs ───────────────────────────────────────────────────────────
    try:
        gdocs = GoogleDocs(token)
        docs = gdocs.list_docs(max_results=20)
        for doc in docs:
            name = doc.get("name", "Untitled")
            content = doc.get("content", "")
            modified = doc.get("modifiedTime", "")
            text = f"[Google Doc] {name}"
            if content:
                # Store only first 600 chars to keep embeddings manageable
                text += f"\nContent: {content[:600]}"
            doc_id = f"docs_{doc.get('id', hashlib.md5(text.encode()).hexdigest())}"
            documents.append(text)
            metadatas.append({"source": "docs", "email": token.email, "date": modified})
            ids.append(doc_id)
            source_counts["docs"] += 1
    except Exception as exc:
        logger.warning("Docs indexing failed: %s", exc)

    # ── Embed & Store ─────────────────────────────────────────────────────────
    if documents:
        logger.info("Embedding %d documents for %s ...", len(documents), token.email)
        embeddings = embed_model.encode(documents, show_progress_bar=False).tolist()
        collection.add(
            documents=documents,
            embeddings=embeddings,
            metadatas=metadatas,
            ids=ids,
        )
        logger.info("Indexed %d documents for %s", len(documents), token.email)

    return {"indexed": len(documents), "sources": source_counts}
