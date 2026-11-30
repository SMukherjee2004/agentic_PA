import base64
import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from cryptography.fernet import Fernet
from sqlalchemy import text
from sqlalchemy.types import Text, TypeDecorator

from .config import settings


def cipher():
    key = hashlib.sha256(("google-storage:" + settings.SECRET_KEY).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


class EncryptedText(TypeDecorator):
    impl = Text
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        return "enc:v1:" + cipher().encrypt(value.encode()).decode()

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        return cipher().decrypt(value.removeprefix("enc:v1:").encode()).decode()


def migrate_credentials(engine):
    with engine.begin() as connection:
        for row in (
            connection.execute(text("SELECT id, access_token, refresh_token FROM user_tokens"))
            .mappings()
            .all()
        ):
            for column in ("access_token", "refresh_token"):
                value = row[column]
                if value is not None and not value.startswith("enc:v1:"):
                    encoded = EncryptedText().process_bind_param(value, None)
                    connection.execute(
                        text(
                            f"UPDATE user_tokens SET {column}=:encoded WHERE id=:id AND {column}=:old"
                        ),
                        dict(encoded=encoded, id=row["id"], old=value),
                    )
        connection.execute(
            text("UPDATE user_tokens SET client_secret=NULL WHERE client_secret IS NOT NULL")
        )


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def new_session(db, email):
    from .models import BrowserSession

    token = secrets.token_urlsafe(32)
    db.query(BrowserSession).filter(BrowserSession.expires <= utcnow()).delete()
    db.add(BrowserSession(id=digest(token), email=email, expires=utcnow() + timedelta(hours=12)))
    db.commit()
    return token
