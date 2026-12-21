"""HR Assistant chat: a streamed conversation and the confirm/cancel step for write actions."""
import json
import logging
from collections.abc import Iterator
from typing import Literal

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from agent import confirm
from agent.agent import run_agent
from agent.llm import llm_configured
from agent.tools import tools_for
from api.deps import AUTHENTICATED, Caller
from api.limiter import chat_limit, limiter
from hrms import auth_service
from hrms.audit import log_event
from hrms.config import get_settings

logger = logging.getLogger("atliq.api.chat")

router = APIRouter(prefix="/api/chat", tags=["chat"], dependencies=AUTHENTICATED)


class ChatTurn(BaseModel):
    """One earlier message. Only plain user/assistant text is accepted - never system or tool messages."""

    model_config = ConfigDict(extra="forbid")
    role: Literal["user", "assistant"]
    content: str = Field(..., min_length=1, max_length=4000)


class ChatBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    messages: list[ChatTurn] = Field(..., min_length=1, max_length=40)


class ConfirmBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(..., min_length=10, max_length=4000)
    approve: bool


def _sse(event: dict) -> str:
    return f"event: {event['type']}\ndata: {json.dumps(event, default=str)}\n\n"


@router.get("/status", summary="Is the AI assistant set up, and which tools do I get?")
def status(user: Caller) -> dict:
    return {
        "configured": llm_configured(),
        "max_tool_steps": get_settings().agent_max_tool_steps,
        "tools": [{"name": t.name, "write": t.write} for t in tools_for(user)],
    }


@router.post("", summary="Ask the HR Assistant (server-sent events)")
@limiter.limit(chat_limit)
def chat(request: Request, body: ChatBody, user: Caller) -> StreamingResponse:
    """Streams events: ``tool_call``, ``tool_result``, ``confirmation_required``, ``message``, ``error``, ``done``.

    The assistant acts as the logged-in user only. Write actions are never executed here: they come back
    as ``confirmation_required`` and run through ``POST /api/chat/confirm``.
    """
    history = [{"role": m.role, "content": m.content} for m in body.messages]
    if history[-1]["role"] != "user":
        raise ValueError("The last message must come from the user.")
    name = auth_service.get_user_profile(user.emp_id)["name"]
    log_event(action="agent.chat", actor_id=user.emp_id, entity_type="agent", entity_id="chat", outcome="success",
              details={"turns": len(history)})

    def events() -> Iterator[str]:
        try:
            for event in run_agent(user, name, history):
                yield _sse(event)
        except Exception:
            logger.exception("chat stream failed")
            yield _sse({"type": "error", "code": "internal", "message": "Something went wrong. Please try again."})
            yield _sse({"type": "done", "steps": 0})

    return StreamingResponse(
        events(), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/confirm", summary="Confirm or cancel an action the assistant proposed")
@limiter.limit(chat_limit)
def confirm_action(request: Request, body: ConfirmBody, user: Caller) -> dict:
    """Runs the proposed action as the logged-in user, through the guard layer, exactly once."""
    return confirm.execute(body.token, user) if body.approve else confirm.decline(body.token, user)
