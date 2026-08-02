import logging
from typing import Any, Dict, List

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

from ..models import UserToken

logger = logging.getLogger(__name__)


class GoogleSheets:
    def __init__(self, token: UserToken):
        creds = Credentials(
            token=token.access_token,
            refresh_token=token.refresh_token,
            token_uri=token.token_uri,
            client_id=token.client_id,
            client_secret=token.client_secret,
            scopes=token.scopes.split() if token.scopes else None,
        )
        self._creds = creds  # stored so we can build secondary services (Drive)
        self.service = build("sheets", "v4", credentials=creds)

    def list_sheets(self, max_results: int = 20) -> list[dict]:
        """
        Return a list of the user's Google Sheets files via the Drive API.

        Each item is a dict with keys: id, name, modifiedTime.
        The drive.readonly scope (already requested at OAuth time) is sufficient.
        """
        try:
            drive = build("drive", "v3", credentials=self._creds)
            result = (
                drive.files()
                .list(
                    q="mimeType='application/vnd.google-apps.spreadsheet' and trashed=false",
                    pageSize=max_results,
                    fields="files(id, name, modifiedTime)",
                    orderBy="modifiedTime desc",
                )
                .execute()
            )
            return result.get("files", [])
        except Exception as exc:
            logger.warning("list_sheets failed: %s", exc)
            return []

    def append_row(self, spreadsheet_id: str, sheet_name: str, row: List[str]) -> Dict[str, Any]:
        """Append a row of values to the given sheet tab."""
        body = {"values": [row]}
        try:
            result = (
                self.service.spreadsheets()
                .values()
                .append(
                    spreadsheetId=spreadsheet_id,
                    range=f"{sheet_name}!A1",
                    valueInputOption="RAW",
                    body=body,
                )
                .execute()
            )
            return {"success": True, "result": result}
        except Exception as exc:
            return {"success": False, "error": str(exc)}
