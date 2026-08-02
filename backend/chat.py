from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from .db import get_db
from .dependencies import get_current_user
from .llm.agent import get_agent
from .models import ChatLog, UserToken


router = APIRouter()


class ChatRequest(BaseModel):
    message: str
    history: list[dict] = []  # [{role: "user"|"assistant", content: str}]
    # NOTE: email is intentionally absent — the caller is identified by the
    # JWT in the Authorization header, not by a self-reported email string.


class ChatResponse(BaseModel):
    reply: str
    tools_called: list[dict] = []


@router.post('/chat', response_model=ChatResponse)
async def chat(
    req: ChatRequest,
    current_user: Annotated[UserToken, Depends(get_current_user)],
    db: Session = Depends(get_db),
):
    """
    Send a message to the agentic loop.

    Requires a valid Bearer JWT in the Authorization header.
    The authenticated user's Google credentials are looked up server-side —
    the client never needs to (or can) specify whose account to use.
    """
    agent = get_agent(current_user)
    reply, tools_called = agent.run(req.message, history=req.history)

    # Persist to chat log
    log = ChatLog(
        email=current_user.email,
        user_message=req.message,
        assistant_message=reply,
        intent=tools_called[0]["tool"] if tools_called else "conversation",
        entities=str(tools_called),
    )
    db.add(log)
    db.commit()

    return ChatResponse(reply=reply, tools_called=tools_called)
