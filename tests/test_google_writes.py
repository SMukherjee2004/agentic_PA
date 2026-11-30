from unittest.mock import MagicMock

from backend.google_api.docs import GoogleDocs
from backend.google_api.sheets import GoogleSheets


def test_document_upload_contains_title_and_body_in_the_same_request():
    docs = object.__new__(GoogleDocs)
    docs._drive = MagicMock()
    create = docs._drive.files.return_value.create
    create.return_value.execute.return_value = {"id": "new-doc"}
    result = docs.create_doc("Notes", "café")
    assert result == {"success": True, "documentId": "new-doc"}
    assert create.call_args.kwargs["body"]["name"] == "Notes"
    media = create.call_args.kwargs["media_body"]
    assert media.getbytes(0, media.size()) == "café".encode()


def test_sheet_discovery_follows_pagination_and_tab_names(monkeypatch):
    sheets = object.__new__(GoogleSheets)
    sheets._creds = MagicMock()
    sheets.service = MagicMock()
    drive = MagicMock()
    listing = drive.files.return_value.list
    listing.return_value.execute.side_effect = [
        {"files": [], "nextPageToken": "next"},
        {"files": [{"id": "target"}]},
    ]
    monkeypatch.setattr("backend.google_api.sheets.build", lambda *args, **kw: drive)
    assert sheets.list_sheets() == [{"id": "target"}]
    assert listing.call_args.kwargs["pageToken"] == "next"
    sheets.service.spreadsheets.return_value.get.return_value.execute.return_value = {
        "sheets": [{"properties": {"title": "Owner's notes"}}]
    }
    assert sheets.list_tabs("target") == ["Owner's notes"]
    sheets.append_row("target", "Owner's notes", ["text"])
    append = sheets.service.spreadsheets.return_value.values.return_value.append
    assert append.call_args.kwargs["range"] == "'Owner''s notes'!A1"


def test_refreshed_google_token_is_persisted(monkeypatch):
    from datetime import datetime, timedelta
    from google.oauth2.credentials import Credentials
    from backend.db import SessionLocal
    from backend.google_api.credentials import credentials_for
    from backend.models import UserToken

    previous = datetime(2025, 1, 1)
    updated = previous + timedelta(hours=1)
    with SessionLocal.begin() as db:
        db.add(
            UserToken(
                email="refresh@example.com",
                access_token="expired",
                refresh_token="refresh",
                expiry=previous,
            )
        )
    with SessionLocal() as db:
        creds = credentials_for(db.query(UserToken).filter_by(email="refresh@example.com").one())
    assert creds.expiry == previous

    def refresh(self, request):
        self.token = "renewed"
        self.expiry = updated

    monkeypatch.setattr(Credentials, "refresh", refresh)
    creds.refresh(None)
    with SessionLocal() as db:
        user = db.query(UserToken).filter_by(email="refresh@example.com").one()
        assert (user.access_token, user.expiry) == ("renewed", updated)
