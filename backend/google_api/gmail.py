from email.mime.text import MIMEText
import base64
import logging
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from ..models import UserToken

logger = logging.getLogger(__name__)


class GoogleGmail:
    def __init__(self, token: UserToken):
        creds = Credentials(
            token=token.access_token,
            refresh_token=token.refresh_token,
            token_uri=token.token_uri,
            client_id=token.client_id,
            client_secret=token.client_secret,
            scopes=token.scopes.split() if token.scopes else None,
        )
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
                    logger.debug("Skipping message %s: %s", stub['id'], inner_exc)
            return messages
        except Exception as exc:
            logger.warning("list_messages failed: %s", exc)
            return []

