import logging
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from typing import Dict, Any
from ..models import UserToken

logger = logging.getLogger(__name__)


class GoogleDocs:
    def __init__(self, token: UserToken):
        creds = Credentials(
            token=token.access_token,
            refresh_token=token.refresh_token,
            token_uri=token.token_uri,
            client_id=token.client_id,
            client_secret=token.client_secret,
            scopes=token.scopes.split() if token.scopes else None,
        )
        self.service = build('docs', 'v1', credentials=creds)
        # Drive API for listing docs
        self._drive = build('drive', 'v3', credentials=creds)

    def create_doc(self, name: str, content: str):
        try:
            doc = self.service.documents().create(body={"title": name}).execute()
            doc_id = doc.get("documentId")
            if content:
                requests = [{
                    'insertText': {
                        'location': {'index': 1},
                        'text': content
                    }
                }]
                self.service.documents().batchUpdate(documentId=doc_id, body={'requests': requests}).execute()
            return {"success": True, "documentId": doc_id}
        except Exception as e:
            return {"success": False, "error": str(e)}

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
                    q="mimeType='application/vnd.google-apps.document'",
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
                    doc = self.service.documents().get(documentId=f["id"]).execute()
                    content_parts = []
                    for elem in doc.get("body", {}).get("content", []):
                        para = elem.get("paragraph")
                        if para:
                            for pe in para.get("elements", []):
                                txt = pe.get("textRun", {}).get("content", "")
                                if txt.strip():
                                    content_parts.append(txt)
                    doc_entry["content"] = "".join(content_parts)[:800]
                except Exception as inner_exc:
                    logger.debug("Could not fetch doc content %s: %s", f["id"], inner_exc)

                docs_out.append(doc_entry)

        except Exception as exc:
            logger.warning("list_docs failed: %s", exc)

        return docs_out

