"""
Tests for the agentic loop (mocked Ollama + mocked Google APIs).
"""
import json
from unittest.mock import MagicMock, patch

import pytest

from backend.llm.agent import Agent
from backend.models import UserToken


def _make_token(email="test@example.com"):
    t = MagicMock(spec=UserToken)
    t.email = email
    t.access_token = "tok"
    t.refresh_token = "ref"
    t.token_uri = "https://oauth2.googleapis.com/token"
    t.client_id = "cid"
    t.client_secret = "csec"
    t.scopes = "https://www.googleapis.com/auth/calendar"
    return t


# ── Tool routing ──────────────────────────────────────────────────────────────

class TestAgentToolRouting:
    """Verify that the agent dispatches tool calls to the right wrappers."""

    def setup_method(self):
        self.token = _make_token()
        self.agent = Agent(self.token, model="mistral")

    def test_calendar_tool_dispatched(self, monkeypatch):
        mock_cal = MagicMock()
        mock_cal.create_event.return_value = {
            "success": True,
            "event": {"summary": "Test", "start": "2025-01-02T10:00:00", "htmlLink": "http://x"},
        }
        monkeypatch.setattr("backend.llm.agent.GoogleCalendar", lambda tok: mock_cal)
        result = self.agent._execute_tool(
            "create_calendar_event",
            {"title": "Test", "date": "2025-01-02", "time": "10:00"},
        )
        assert "Test" in result
        mock_cal.create_event.assert_called_once()

    def test_send_email_tool_dispatched(self, monkeypatch):
        mock_gmail = MagicMock()
        mock_gmail.send_email.return_value = {"success": True, "id": "abc"}
        monkeypatch.setattr("backend.llm.agent.GoogleGmail", lambda tok: mock_gmail)
        result = self.agent._execute_tool(
            "send_email",
            {"to": "a@b.com", "subject": "Hi", "body": "Hello"},
        )
        assert "sent" in result.lower()
        mock_gmail.send_email.assert_called_once_with(to="a@b.com", subject="Hi", body="Hello")

    def test_create_document_tool_dispatched(self, monkeypatch):
        mock_docs = MagicMock()
        mock_docs.create_doc.return_value = {"success": True, "documentId": "doc123"}
        monkeypatch.setattr("backend.llm.agent.GoogleDocs", lambda tok: mock_docs)
        result = self.agent._execute_tool(
            "create_document",
            {"name": "My Doc", "content": "Hello world"},
        )
        assert "doc123" in result
        mock_docs.create_doc.assert_called_once_with(name="My Doc", content="Hello world")

    def test_unknown_tool_returns_error_string(self):
        result = self.agent._execute_tool("nonexistent_tool", {})
        assert "Unknown" in result

    def test_tool_failure_returns_error_string(self, monkeypatch):
        mock_cal = MagicMock()
        mock_cal.create_event.return_value = {"success": False, "error": "quota exceeded"}
        monkeypatch.setattr("backend.llm.agent.GoogleCalendar", lambda tok: mock_cal)
        result = self.agent._execute_tool(
            "create_calendar_event",
            {"title": "Fail", "date": "2025-01-02", "time": "10:00"},
        )
        assert "quota exceeded" in result


# ── Full agentic loop (Ollama mocked) ─────────────────────────────────────────

class _FakeFunctionCall:
    def __init__(self, name, arguments):
        self.name = name
        self.arguments = arguments


class _FakeToolCall:
    def __init__(self, name, arguments):
        self.function = _FakeFunctionCall(name, arguments)


class _FakeMessage:
    def __init__(self, content, tool_calls=None):
        self.content = content
        self.tool_calls = tool_calls


class _FakeResponse:
    def __init__(self, content, tool_calls=None):
        self.message = _FakeMessage(content, tool_calls)


def test_agent_run_no_tool_call(monkeypatch):
    """When Ollama returns a plain message, run() returns it immediately."""
    token = _make_token()
    agent = Agent(token)

    def fake_chat(**kwargs):
        return _FakeResponse("Sure, I can help with that!")

    monkeypatch.setattr(agent._client, "chat", fake_chat)
    monkeypatch.setattr("backend.llm.agent.rag_search", lambda *a, **kw: [])

    reply, tools = agent.run("Hello!")
    assert reply == "Sure, I can help with that!"
    assert tools == []


def test_agent_run_with_tool_call(monkeypatch):
    """When Ollama returns a tool_call, agent executes it then gets final response."""
    token = _make_token()
    agent = Agent(token)

    call_count = {"n": 0}

    def fake_chat(**kwargs):
        call_count["n"] += 1
        if call_count["n"] == 1:
            # First call: return a tool call
            return _FakeResponse(
                "",
                tool_calls=[_FakeToolCall("create_calendar_event", {"title": "Meeting", "date": "tomorrow", "time": "3pm"})],
            )
        # Second call: return final answer
        return _FakeResponse("Done! Meeting scheduled.")

    monkeypatch.setattr(agent._client, "chat", fake_chat)
    monkeypatch.setattr("backend.llm.agent.rag_search", lambda *a, **kw: [])

    # Mock the actual Google API call
    mock_cal = MagicMock()
    mock_cal.create_event.return_value = {
        "success": True,
        "event": {"summary": "Meeting", "start": "2025-07-06T15:00:00", "htmlLink": "http://x"},
    }
    monkeypatch.setattr("backend.llm.agent.GoogleCalendar", lambda tok: mock_cal)

    reply, tools = agent.run("Schedule a meeting tomorrow at 3pm")
    assert "Done" in reply
    assert len(tools) == 1
    assert tools[0]["tool"] == "create_calendar_event"


def test_agent_run_ollama_unreachable(monkeypatch):
    """When Ollama is down, run() returns a friendly error."""
    token = _make_token()
    agent = Agent(token)

    def fake_chat(**kwargs):
        raise ConnectionError("Connection refused")

    monkeypatch.setattr(agent._client, "chat", fake_chat)
    monkeypatch.setattr("backend.llm.agent.rag_search", lambda *a, **kw: [])

    reply, tools = agent.run("Hello")
    assert "Ollama" in reply
    assert tools == []
