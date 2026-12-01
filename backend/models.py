from sqlalchemy import Column, Integer, String, DateTime, Text
from sqlalchemy.sql import func
from .db import Base

from .security import EncryptedText

class UserToken(Base):
    __tablename__ = "user_tokens"
    id = Column(Integer, primary_key=True, index=True)
    email = Column(String, unique=True, index=True, nullable=False)
    access_token = Column(EncryptedText, nullable=False)
    refresh_token = Column(EncryptedText, nullable=True)
    token_uri = Column(String, nullable=True)
    client_id = Column(String, nullable=True)
    client_secret = Column(String, nullable=True)
    scopes = Column(Text, nullable=True)
    expiry = Column(DateTime, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

class ChatLog(Base):
    __tablename__ = "chat_logs"
    id = Column(Integer, primary_key=True, index=True)
    email = Column(String, index=True)
    user_message = Column(Text)
    assistant_message = Column(Text)
    intent = Column(String)
    entities = Column(Text)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

class BrowserSession(Base):
    __tablename__ = "browser_sessions"
    id = Column(String, primary_key=True)
    email = Column(String, nullable=False)
    expires = Column(DateTime, nullable=False, index=True)


class PendingAction(Base):
    __tablename__ = "pending_actions"
    id = Column(String, primary_key=True)
    email = Column(String, nullable=False, index=True)
    tool = Column(String, nullable=False)
    arguments = Column(EncryptedText, nullable=True)
    result = Column(EncryptedText, nullable=True)
    state = Column(String, nullable=False)
    expires = Column(DateTime, nullable=False)


class SearchIndex(Base):
    __tablename__ = "search_indexes"
    email = Column(String, primary_key=True)
    collection = Column(String)
    job = Column(String)
    expires = Column(DateTime)
    status = Column(String, nullable=False, default="idle")
