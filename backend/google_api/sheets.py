import logging
from typing import Any, Dict, List

from .credentials import credentials_for
from googleapiclient.discovery import build

from ..models import UserToken

logger = logging.getLogger(__name__)


class GoogleSheets:
    def __init__(self, token: UserToken):
        creds = credentials_for(token)
        self._creds = creds  # stored so we can build secondary services (Drive)
        self.service = build("sheets", "v4", credentials=creds)

    def list_sheets(self, max_results: int | None = None) -> list[dict]:
        """
        Return a list of the user's Google Sheets files via the Drive API.

        Each item is a dict with keys: id, name, modifiedTime.
        The drive.readonly scope (already requested at OAuth time) is sufficient.
        """
        drive = build("drive", "v3", credentials=self._creds)
        page = None
        files = []
        while True:
            result = drive.files().list(
                q="mimeType='application/vnd.google-apps.spreadsheet' and trashed=false",
                fields="nextPageToken,files(id,name,modifiedTime)", pageSize=100, pageToken=page,
                orderBy="modifiedTime desc").execute()
            files.extend(result.get("files", []))
            if max_results is not None and len(files) >= max_results:
                return files[:max_results]
            page = result.get("nextPageToken")
            if not page:
                return files

    def list_tabs(self, spreadsheet_id):
        result = self.service.spreadsheets().get(spreadsheetId=spreadsheet_id,
                                                 fields="sheets(properties(title))").execute()
        return [sheet["properties"]["title"] for sheet in result.get("sheets", [])]

    def append_row(self, spreadsheet_id: str, sheet_name: str, row: List[str]) -> Dict[str, Any]:
        """Append a row of values to the given sheet tab."""
        escaped = sheet_name.replace("'", "''")
        body = {"values": [row]}
        try:
            result = (
                self.service.spreadsheets()
                .values()
                .append(
                    spreadsheetId=spreadsheet_id,
                    range=f"'{escaped}'!A1",
                    valueInputOption="RAW",
                    body=body,
                )
                .execute()
            )
            return {"success": True, "result": result}
        except Exception as exc:
            return {"success": False, "error": str(exc)}
