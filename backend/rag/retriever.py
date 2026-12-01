from chromadb.errors import NotFoundError

from ..db import SessionLocal
from ..models import SearchIndex
from .indexer import _collection_name
from .shared import get_chroma_client, get_embed_model


def search(email: str, query: str, top_k: int = 5) -> list[str]:
    client = get_chroma_client()
    for attempt in range(2):
        with SessionLocal() as db:
            row = db.get(SearchIndex, email)
            active = row.collection if row else None
        try:
            collection = client.get_collection(active or _collection_name(email))
            count = collection.count()
            if not count:
                return []
            vector = get_embed_model().encode([query], show_progress_bar=False).tolist()
            result = collection.query(
                query_embeddings=vector,
                n_results=min(count, top_k),
                include=["documents", "distances", "metadatas"],
            )
            cosine = (collection.metadata or {}).get("hnsw:space") == "cosine"
            return [
                f"{metadata.get('date', '')} {document}".strip()
                for document, distance, metadata in zip(
                    result["documents"][0], result["distances"][0], result["metadatas"][0]
                )
                if distance <= (0.72 if cosine else 1.44)
            ]
        except NotFoundError:
            if attempt and active:
                raise
    return []
