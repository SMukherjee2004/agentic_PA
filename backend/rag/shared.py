"""
Shared ChromaDB client + embedding model for the RAG layer.

Both indexer.py and retriever.py import from here so they share
a single PersistentClient instance, avoiding SQLite locking issues.
"""
from threading import Lock
from typing import Optional
import chromadb
from sentence_transformers import SentenceTransformer
from ..config import settings

_init_lock = Lock()
_chroma_client: Optional[chromadb.PersistentClient] = None
_embed_model: Optional[SentenceTransformer] = None


def get_chroma_client() -> chromadb.PersistentClient:
    global _chroma_client
    with _init_lock:
        if _chroma_client is None:
            _chroma_client = chromadb.PersistentClient(path=settings.CHROMA_PATH)
    return _chroma_client


def get_embed_model() -> SentenceTransformer:
    global _embed_model
    with _init_lock:
        if _embed_model is None:
            _embed_model = SentenceTransformer("all-MiniLM-L6-v2")
    return _embed_model
