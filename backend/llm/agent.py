"""
Agentic loop powered by Ollama.

Flow per request:
  1. Semantic search (RAG) over the user's indexed Google data
  2. Build a system prompt injecting today's date + retrieved context
  3. Call Ollama with the full message history + tool definitions
  4. If the model returns tool_calls → execute each tool → append results → repeat
  5. When the model returns a plain text response → return it to the caller

Max iterations: 5 (prevents infinite loops).

Uses a per-user Agent cache so models/tokens are not rebuilt on every request.
"""
import json
import logging
from datetime import datetime
from typing import Optional

import ollama

from ..config import settings
from ..models import UserToken
from ..google_api.calendar import GoogleCalendar
from ..google_api.gmail import GoogleGmail
from ..google_api.docs import GoogleDocs
from ..google_api.sheets import GoogleSheets
from ..rag.retriever import search as rag_search
from .tools import TOOLS

logger = logging.getLogger(__name__)

# ── System prompt ─────────────────────────────────────────────────────────────

_SYSTEM_TEMPLATE = """\
You are a helpful, concise personal assistant with access to the user's Google \
services (Calendar, Gmail, Google Docs, Google Sheets).

Current date and time: {now}

{rag_section}

Guidelines:
- Use the available tools to act on the user's behalf.
- After executing a tool, always summarise what you did in plain language.
- If a tool fails, explain the error clearly and suggest what the user can do.
- If the request is ambiguous (e.g., missing date or recipient), ask one \
  clarifying question rather than guessing.
- Keep responses short and friendly.
"""


def _build_system_prompt(rag_snippets: list[str]) -> str:
    now = datetime.now().strftime("%A, %d %B %Y — %H:%M")
    if rag_snippets:
        rag_section = (
            "Relevant information retrieved from the user's synced Google data:\n"
            + "\n---\n".join(rag_snippets)
        )
    else:
        rag_section = (
            "No synced data available yet. If the user asks about their emails, "
            "calendar, or docs, suggest they click the 'Sync My Data' button first."
        )
    return _SYSTEM_TEMPLATE.format(now=now, rag_section=rag_section)


# ── Agent ─────────────────────────────────────────────────────────────────────

class Agent:
    """Stateless per-request agentic loop; holds the user token and Ollama client."""

    MAX_ITERATIONS = 5

    def __init__(self, token: UserToken, model: str | None = None):
        self.token = token
        self.model = model or settings.OLLAMA_MODEL
        self._client = ollama.Client(host=settings.OLLAMA_HOST)

    # ── Tool dispatcher ───────────────────────────────────────────────────────

    def _execute_tool(self, name: str, args: dict) -> str:
        """Route a tool call to the appropriate Google API wrapper."""
        logger.info("Tool call: %s  args=%s", name, args)
        try:
            if name == "create_calendar_event":
                gcal = GoogleCalendar(self.token)
                result = gcal.create_event(args)
                if result.get("success"):
                    evt = result["event"]
                    return (
                        f"✅ Calendar event '{evt.get('summary')}' created for "
                        f"{evt.get('start')}. Link: {evt.get('htmlLink')}"
                    )
                return f"❌ Calendar error: {result.get('error')}"

            elif name == "send_email":
                ggmail = GoogleGmail(self.token)
                result = ggmail.send_email(
                    to=args["to"], subject=args["subject"], body=args["body"]
                )
                if result.get("success"):
                    return f"✅ Email sent to {args['to']}."
                return f"❌ Gmail error: {result.get('error')}"

            elif name == "create_document":
                gdocs = GoogleDocs(self.token)
                result = gdocs.create_doc(name=args["name"], content=args["content"])
                if result.get("success"):
                    return f"✅ Google Doc '{args['name']}' created (ID: {result.get('documentId')})."
                return f"❌ Docs error: {result.get('error')}"

            elif name == "append_to_sheet":
                gsheets = GoogleSheets(self.token)
                result = gsheets.append_row(
                    spreadsheet_id=args["spreadsheet_id"],
                    sheet_name=args["sheet_name"],
                    row=args["row"],
                )
                if result.get("success"):
                    return f"✅ Row appended to sheet '{args['sheet_name']}'."
                return f"❌ Sheets error: {result.get('error')}"

            elif name == "list_sheets":
                gsheets = GoogleSheets(self.token)
                sheets = gsheets.list_sheets(max_results=20)
                if not sheets:
                    return (
                        "No Google Sheets found in your Drive. "
                        "Create a spreadsheet at sheets.google.com and try again."
                    )
                lines = [f"• {s['name']}  (ID: `{s['id']}`)" for s in sheets]
                return "Your Google Sheets:\n" + "\n".join(lines)

            elif name == "search_my_data":
                snippets = rag_search(self.token.email, args["query"], top_k=5)
                if snippets:
                    return "Found in your data:\n" + "\n---\n".join(snippets)
                return "No relevant information found in your synced data."

            else:
                return f"Unknown tool '{name}'."

        except Exception as exc:
            logger.exception("Unhandled exception in tool %s", name)
            return f"Error running {name}: {exc}"

    # ── Main loop ─────────────────────────────────────────────────────────────

    def run(
        self,
        user_message: str,
        history: Optional[list[dict]] = None,
    ) -> tuple[str, list[dict]]:
        """
        Execute the agentic loop.

        Args:
            user_message: The latest user message.
            history:      Previous turns in [{role, content}] format (last N pairs).

        Returns:
            (reply, tools_called) where tools_called is a list of
            {tool, args, result} dicts.
        """
        # 1. Retrieve relevant context via RAG
        rag_snippets = rag_search(self.token.email, user_message, top_k=5)

        # 2. Assemble message list
        messages: list[dict] = [
            {"role": "system", "content": _build_system_prompt(rag_snippets)}
        ]
        # Inject last 6 turns of history for multi-turn context
        if history:
            messages.extend(history[-6:])
        messages.append({"role": "user", "content": user_message})

        tools_called: list[dict] = []

        # 3. Agentic loop
        for iteration in range(self.MAX_ITERATIONS):
            try:
                response = self._client.chat(
                    model=self.model,
                    messages=messages,
                    tools=TOOLS,
                )
            except Exception as exc:
                logger.error("Ollama chat error: %s", exc)
                return (
                    "⚠️ Could not reach Ollama. Make sure it is running and the model is pulled.\n"
                    f"Run: `ollama pull {self.model}`",
                    tools_called,
                )

            msg = response.message

            # Serialise the assistant turn back into the conversation
            assistant_turn: dict = {"role": "assistant", "content": msg.content or ""}
            if msg.tool_calls:
                assistant_turn["tool_calls"] = [
                    {
                        "function": {
                            "name": tc.function.name,
                            "arguments": (
                                tc.function.arguments
                                if isinstance(tc.function.arguments, dict)
                                else json.loads(tc.function.arguments or "{}")
                            ),
                        }
                    }
                    for tc in msg.tool_calls
                ]
            messages.append(assistant_turn)

            # No tool calls → final answer
            if not msg.tool_calls:
                return (msg.content or "Done.", tools_called)

            # Execute each requested tool
            for tc in msg.tool_calls:
                tool_name = tc.function.name
                try:
                    args = (
                        tc.function.arguments
                        if isinstance(tc.function.arguments, dict)
                        else json.loads(tc.function.arguments or "{}")
                    )
                except Exception:
                    args = {}

                result = self._execute_tool(tool_name, args)
                tools_called.append({"tool": tool_name, "args": args, "result": result})
                messages.append({"role": "tool", "content": result})

        return (
            "I reached the maximum number of steps without completing the task. "
            "Please try rephrasing your request.",
            tools_called,
        )


# ── Module-level cache (singleton per user) ───────────────────────────────────

_cache: dict[str, Agent] = {}


def get_agent(token: UserToken) -> Agent:
    """
    Return a cached Agent for the given user, creating one if needed.
    Always refreshes the token reference in case it was updated after re-auth.
    """
    if token.email not in _cache:
        _cache[token.email] = Agent(token, model=settings.OLLAMA_MODEL)
    else:
        _cache[token.email].token = token  # keep token fresh
    return _cache[token.email]
