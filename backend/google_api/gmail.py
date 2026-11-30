from email.mime.text import MIMEText
import base64
import logging
from .credentials import credentials_for
from googleapiclient.discovery import build
from ..models import UserToken

logger = logging.getLogger(__name__)


class GoogleGmail:
    def __init__(self, token: UserToken):
        creds = credentials_for(token)
        self.service = build('gmail', 'v1', credentials=creds)

    def send_email(self, to: str, subject: str, body: str):
        try:
            message = MIMEText(body)
            message['to'] = to
            message['subject'] = subject
            raw = base64.urlsafe_b64encode(message.as_bytes()).decode()
            result = self.service.users().messages().send(userId='me', body={'raw': raw}).execute()
            return {"success": True, "id": result.get('id')}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def list_messages(self, max_results: int = 50) -> list[dict]:
        """
        Fetch recent Gmail messages for RAG indexing.
        Returns a list of dicts with keys: id, from, subject, snippet, date.
        """
        try:
            list_result = (
                self.service.users()
                .messages()
                .list(userId='me', maxResults=max_results, labelIds=['INBOX'])
                .execute()
            )
            message_stubs = list_result.get('messages', [])
            messages = []
            for stub in message_stubs:
                try:
                    msg = (
                        self.service.users()
                        .messages()
                        .get(userId='me', id=stub['id'], format='metadata',
                             metadataHeaders=['From', 'Subject', 'Date'])
                        .execute()
                    )
                    headers = {
                        h['name']: h['value']
                        for h in msg.get('payload', {}).get('headers', [])
                    }
                    messages.append({
                        'id': stub['id'],
                        'from': headers.get('From', ''),
                        'subject': headers.get('Subject', '(no subject)'),
                        'date': headers.get('Date', ''),
                        'snippet': msg.get('snippet', ''),
                    })
                except Exception as inner_exc:
                    raise RuntimeError("Could not read an inbox message") from inner_exc
            return messages
        except Exception as exc:
            raise RuntimeError("Inbox sync failed") from exc

