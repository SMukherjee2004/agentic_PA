"""
Shared ChromaDB client + embedding model for the RAG layer.

Both indexer.py and retriever.py import from here so they share
a single PersistentClient instance, avoiding SQLite locking issues.
"""
from typing import Optional
import chromadb
from sentence_transformers import SentenceTransformer
from ..config import settings

_chroma_client: Optional[chromadb.PersistentClient] = None
_embed_model: Optional[SentenceTransformer] = None


def get_chroma_client() -> chromadb.PersistentClient:
    global _chroma_client
    if _chroma_client is None:
        _chroma_client = chromadb.PersistentClient(path=settings.CHROMA_PATH)
    return _chroma_client


def get_embed_model() -> SentenceTransformer:
    global _embed_model
    if _embed_model is None:
        _embed_model = SentenceTransformer("all-MiniLM-L6-v2")
    return _embed_model
