"""
Tool definitions for the Ollama agentic loop.

Uses OpenAI function-calling format, which Ollama supports natively for
models like mistral, llama3.1, llama3.2, and qwen2.5.
"""

TOOLS: list[dict] = [
    {"type": "function", "function": {"name": "list_tabs", "description": "Get exact tab names before appending a row.",
     "parameters": {"type": "object", "properties": {"spreadsheet_id": {"type": "string"}}, "required": ["spreadsheet_id"]}}},
    {
        "type": "function",
        "function": {
            "name": "create_calendar_event",
            "description": (
                "Create a new event on the user's Google Calendar. "
                "Use this when the user asks to schedule, book, or add a meeting/event/appointment."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {
                        "type": "string",
                        "description": "The event title or name.",
                    },
                    "date": {
                        "type": "string",
                        "description": (
                            "Date for the event. Use YYYY-MM-DD format, or natural language "
                            "like 'tomorrow' or 'next Monday'."
                        ),
                    },
                    "time": {
                        "type": "string",
                        "description": "Time for the event, e.g. '3pm', '15:00', '9:30am'.",
                    },
                    "duration_minutes": {"type": "integer", "minimum": 1, "maximum": 10080},
                    "description": {
                        "type": "string",
                        "description": "Optional notes or description for the event.",
                    },
                    "attendees": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Optional list of attendee email addresses.",
                    },
                    "reminder_minutes": {
                        "type": "integer",
                        "description": "Optional reminder time in minutes before the event (e.g. 30).",
                    },
                },
                "required": ["title", "date", "time"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "send_email",
            "description": (
                "Send an email via the user's Gmail account. "
                "Use this when the user asks to email, write to, or message someone."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "to": {
                        "type": "string",
                        "description": "Recipient's email address.",
                    },
                    "subject": {
                        "type": "string",
                        "description": "Email subject line.",
                    },
                    "body": {
                        "type": "string",
                        "description": "Full email body text.",
                    },
                },
                "required": ["to", "subject", "body"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_document",
            "description": (
                "Create a new Google Doc with given content. "
                "Use this when the user asks to write, draft, or create a document."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {
                        "type": "string",
                        "description": "Title of the new document.",
                    },
                    "content": {
                        "type": "string",
                        "description": "Text content to write into the document.",
                    },
                },
                "required": ["name", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_sheets",
            "description": (
                "List the user's Google Sheets spreadsheets, returning their names and IDs. "
                "ALWAYS call this tool first when the user mentions a spreadsheet by name, "
                "so you can look up the correct spreadsheet_id before calling append_to_sheet. "
                "Never guess or hallucinate a spreadsheet_id."
            ),
            "parameters": {
                "type": "object",
                "properties": {},
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "append_to_sheet",
            "description": (
                "Append a row of data to a specific Google Sheet. "
                "PREREQUISITE: you must already know the spreadsheet_id — call list_sheets first "
                "if you don't have it. Use this when the user wants to log, record, or add data "
                "to a named spreadsheet."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "spreadsheet_id": {
                        "type": "string",
                        "description": "The Google Sheets spreadsheet ID (found in the sheet URL).",
                    },
                    "sheet_name": {
                        "type": "string",
                        "description": "Name of the sheet tab, e.g. 'Sheet1'.",
                    },
                    "row": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "List of cell values to append as a new row.",
                    },
                },
                "required": ["spreadsheet_id", "sheet_name", "row"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_my_data",
            "description": (
                "Search through the user's synced Google data (emails, calendar events, docs) "
                "to find relevant information. Use this when the user asks about past emails, "
                "upcoming meetings, their documents, or any personal information they may have "
                "in their Google workspace."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": (
                            "Natural language search query, "
                            "e.g. 'emails from Alice about the budget' or 'meeting with Bob next week'."
                        ),
                    },
                },
                "required": ["query"],
            },
        },
    },
]
