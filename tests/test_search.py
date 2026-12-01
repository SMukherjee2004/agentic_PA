from unittest.mock import MagicMock
import chromadb
import numpy as np

from backend.db import SessionLocal
from backend.models import SearchIndex, UserToken
from backend.rag import indexer, retriever


def test_publish_searchable_dates_and_full_document(monkeypatch):
    client = chromadb.EphemeralClient()
    monkeypatch.setattr(indexer, "get_chroma_client", lambda: client)
    monkeypatch.setattr(retriever, "get_chroma_client", lambda: client)
    model = MagicMock()
    model.encode.side_effect = lambda texts, **kw: np.array(
        [[1.0, 0.0] if "invoice" in text else [0.0, 1.0] for text in texts]
    )
    for module in (indexer, retriever):
        monkeypatch.setattr(module, "get_embed_model", lambda: model)
    calendar, gmail, docs = MagicMock(), MagicMock(), MagicMock()
    calendar.return_value.list_events.return_value = []
    gmail.return_value.list_messages.return_value = [
        {"id": "mail", "date": "2026-11-30", "subject": "invoice"}
    ]
    docs.return_value.list_docs.return_value = [
        {"id": "doc", "name": "Notes", "content": "a" * 700 + "invoice appendix"}
    ]
    monkeypatch.setattr(indexer, "GoogleCalendar", calendar)
    monkeypatch.setattr(indexer, "GoogleGmail", gmail)
    monkeypatch.setattr(indexer, "GoogleDocs", docs)
    user = UserToken(email="search@example.com")
    name = "index_search_test"
    summary = indexer.index_user_data(user, name)
    assert summary["indexed"] == 3
    with SessionLocal.begin() as db:
        db.add(SearchIndex(email=user.email, collection=name, status="done"))
    results = retriever.search(user.email, "invoice")
    assert len(results) == 2
    assert any("2026-11-30" in record for record in results)
    assert any("invoice appendix" in record for record in results)
