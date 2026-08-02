"""
RAG Retriever — semantic search over a user's ChromaDB collection.

Embeds the query with the same model used during indexing (all-MiniLM-L6-v2)
and returns the top-k most relevant text snippets.
"""
import hashlib
import logging

from ..config import settings
from .shared import get_chroma_client, get_embed_model

logger = logging.getLogger(__name__)


def _collection_name(email: str) -> str:
    safe = hashlib.md5(email.encode()).hexdigest()
    return f"user_{safe}"


# ── Public API ────────────────────────────────────────────────────────────────

def search(email: str, query: str, top_k: int = 5) -> list[str]:
    """
    Perform a semantic search over the user's indexed Google data.

    Returns a list of up to `top_k` relevant text snippets.
    Returns an empty list if the collection hasn't been created yet
    (user hasn't synced) or if an error occurs.
    """
    try:
        client = get_chroma_client()
        col_name = _collection_name(email)
        collection = client.get_collection(col_name)

        total = collection.count()
        if total == 0:
            return []

        embed_model = get_embed_model()
        query_embedding = embed_model.encode([query], show_progress_bar=False).tolist()[0]

        results = collection.query(
            query_embeddings=[query_embedding],
            n_results=min(top_k, total),
            include=["documents", "metadatas"],
        )
        return results.get("documents", [[]])[0]

    except Exception as exc:
        logger.debug("RAG search skipped for %s: %s", email, exc)
        return []
