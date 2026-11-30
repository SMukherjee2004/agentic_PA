from io import BytesIO
from googleapiclient.http import MediaIoBaseUpload
import logging
from .credentials import credentials_for
from googleapiclient.discovery import build
from typing import Dict, Any
from ..models import UserToken

logger = logging.getLogger(__name__)


class GoogleDocs:
    def __init__(self, token: UserToken):
        creds = credentials_for(token)
        self.service = build('docs', 'v1', credentials=creds)
        # Drive API for listing docs
        self._drive = build('drive', 'v3', credentials=creds)

    def create_doc(self, name: str, content: str):
        media = MediaIoBaseUpload(BytesIO(content.encode("utf-8")), mimetype="text/plain") if content else None
        try:
            result = self._drive.files().create(
                body={"name": name, "mimeType": "application/vnd.google-apps.document"},
                media_body=media, fields="id").execute()
            return {"success": True, "documentId": result["id"]}
        except Exception as exc:
            return {"success": False, "error": str(exc)}

    def list_docs(self, max_results: int = 20) -> list[dict]:
        """
        Fetch recent Google Docs for RAG indexing.
        Returns a list of dicts: {id, name, modifiedTime, content (first ~800 chars)}.
        """
        docs_out = []
        try:
            # List recent Docs files via Drive API
            result = (
                self._drive.files()
                .list(
                    q="mimeType='application/vnd.google-apps.document' and trashed=false",
                    pageSize=max_results,
                    orderBy="modifiedTime desc",
                    fields="files(id, name, modifiedTime)",
                )
                .execute()
            )
            files = result.get("files", [])

            for f in files:
                doc_entry: dict = {
                    "id": f["id"],
                    "name": f.get("name", "Untitled"),
                    "modifiedTime": f.get("modifiedTime", ""),
                    "content": "",
                }
                # Fetch document content
                try:
                    doc = self.service.documents().get(documentId=f["id"], includeTabsContent=True).execute()
                    doc_entry["content"] = "".join(_text_runs(doc.get("tabs") or doc.get("body", {})))
                except Exception as inner_exc:
                    raise RuntimeError("Could not read a document") from inner_exc

                docs_out.append(doc_entry)

        except Exception as exc:
            raise RuntimeError("Document sync failed") from exc

        return docs_out



def _text_runs(node):
    if isinstance(node, dict):
        if "textRun" in node:
            yield node["textRun"].get("content", "")
        else:
            for child in node.values():
                yield from _text_runs(child)
    elif isinstance(node, list):
        for child in node:
            yield from _text_runs(child)

