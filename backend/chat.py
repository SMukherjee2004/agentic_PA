import json
from datetime import timedelta
from typing import Annotated, Literal
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.orm import Session

from .db import get_db
from .dependencies import get_current_user
from .llm.agent import WRITE_TOOLS, get_agent
from .models import PendingAction, UserToken
from .security import utcnow

router = APIRouter()
User = Annotated[UserToken, Depends(get_current_user)]


class Turn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["user", "assistant"]
    content: str = Field(max_length=32000)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=16000)
    history: list[Turn] = Field(default_factory=list, max_length=6)
    timezone: str = "UTC"

    @field_validator("timezone")
    @classmethod
    def valid_zone(cls, value):
        try:
            ZoneInfo(value)
        except (ValueError, ZoneInfoNotFoundError):
            raise ValueError("Unknown IANA time zone")
        return value


@router.post("/chat")
def chat(req: ChatRequest, current_user: User, db: Session = Depends(get_db)):
    agent = get_agent(current_user)
    agent.zone = req.timezone
    try:
        reply, tools = agent.run(req.message, history=[turn.model_dump() for turn in req.history])
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    db.query(PendingAction).filter(PendingAction.expires <= utcnow()).delete()
    for tool in tools:
        if tool["tool"] in WRITE_TOOLS:
            action = PendingAction(
                id=uuid4().hex,
                email=current_user.email,
                tool=tool["tool"],
                arguments=json.dumps(tool["args"]),
                state="pending",
                expires=utcnow() + timedelta(minutes=15),
            )
            db.add(action)
            tool["action_id"] = action.id
    db.commit()
    return {"reply": reply, "tools_called": tools}


@router.post("/actions/{action_id}/confirm")
def confirm(action_id: str, current_user: User, db: Session = Depends(get_db)):
    actions = db.query(PendingAction).filter_by(id=action_id, email=current_user.email)
    claimed = actions.filter(
        PendingAction.state == "pending", PendingAction.expires > utcnow()
    ).update({"state": "executing"}, synchronize_session=False)
    db.commit()
    action = actions.first()
    if action is None or action.expires <= utcnow():
        raise HTTPException(404, "Action expired or unavailable")
    if not claimed:
        if action.state == "finished":
            return {"result": action.result}
        raise HTTPException(409, "Action already submitted. Check Google before repeating it.")
    result = get_agent(current_user)._execute_tool(action.tool, json.loads(action.arguments))
    action.state = "finished"
    action.result = result
    action.arguments = None
    db.commit()
    return {"result": result}
