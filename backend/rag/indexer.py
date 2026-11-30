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

def index_user_data(token: UserToken, col_name: str) -> dict:
    client = get_chroma_client()
    documents: list[str] = []
    metadatas: list[dict] = []
    ids: list[str] = []
    source_counts = {"calendar": 0, "gmail": 0, "docs": 0}

    # ── Calendar Events ───────────────────────────────────────────────────────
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

    # ── Gmail Messages ────────────────────────────────────────────────────────
    ggmail = GoogleGmail(token)
    msgs = ggmail.list_messages(max_results=50)
    for msg in msgs:
        sender = msg.get("from", "Unknown")
        subject = msg.get("subject", "(no subject)")
        snippet = msg.get("snippet", "")
        date = msg.get("date", "")
        text = f"[Email] From: {sender}\nDate: {date}\nSubject: {subject}\nSnippet: {snippet}"
        doc_id = f"gmail_{msg.get('id', hashlib.md5(text.encode()).hexdigest())}"
        documents.append(text)
        metadatas.append({"source": "gmail", "email": token.email, "date": date})
        ids.append(doc_id)
        source_counts["gmail"] += 1

    # ── Google Docs ───────────────────────────────────────────────────────────
    gdocs = GoogleDocs(token)
    docs = gdocs.list_docs(max_results=20)
    for doc in docs:
        name = doc.get("name", "Untitled")
        content = doc.get("content", "")
        modified = doc.get("modifiedTime", "")
        for offset in range(0, max(len(content), 1), 600):
            documents.append(f"[Google Doc] {name}\nModified: {modified}\n{content[offset:offset + 600]}")
            metadatas.append({"source": "docs", "email": token.email, "date": modified})
            ids.append(f"docs_{doc['id']}_{offset}")
        source_counts["docs"] += 1

    # ── Embed & Store ─────────────────────────────────────────────────────────
    collection = client.create_collection(col_name, metadata={"hnsw:space": "cosine"})
    for offset in range(0, len(documents), 128):
        batch = slice(offset, offset + 128)
        embeddings = get_embed_model().encode(documents[batch], show_progress_bar=False).tolist()
        collection.add(documents=documents[batch], embeddings=embeddings,
                       metadatas=metadatas[batch], ids=ids[batch])
    return {"indexed": len(documents), "sources": source_counts}
