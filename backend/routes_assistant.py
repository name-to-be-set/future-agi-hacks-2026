# routes_assistant.py
# Employer routes for the assistant: chat, list pending proposals, confirm or cancel a proposal.
# It exists so the employer talks to the assistant and stays the only one who can approve what it proposes.
import sqlite3

from fastapi import APIRouter, Body, Depends, HTTPException

from backend import assistant
from backend.deps import get_db, require_employer

router = APIRouter(prefix="/employer/assistant", tags=["assistant"], dependencies=[Depends(require_employer)])
STATUS = {"not_found": 404, "bad_input": 400, "conflict": 409}


def _raise(error: assistant.AssistantError):
    raise HTTPException(status_code=STATUS[error.kind], detail=str(error))


@router.post("/{role_id}/chat")
def chat(role_id: int, payload: dict = Body(...), conn: sqlite3.Connection = Depends(get_db)) -> dict:
    """Send a message. Input: {"message": text, "history": [earlier employer messages]}.
    Output: {reply, tool, result, pending_action}. A write tool only returns a pending proposal."""
    history = payload.get("history")
    try:
        return assistant.chat(conn, role_id, str(payload.get("message", "")), history if isinstance(history, list) else None)
    except assistant.AssistantError as error:
        _raise(error)


@router.get("/{role_id}/actions")
def pending_actions(role_id: int, conn: sqlite3.Connection = Depends(get_db)) -> dict:
    """Proposals still waiting for the employer's confirmation."""
    return {"pending": assistant.pending(conn, role_id)}


@router.post("/actions/{action_id}/confirm")
def confirm(action_id: int, payload: dict = Body(...), conn: sqlite3.Connection = Depends(get_db)) -> dict:
    """Confirm a proposal. Input: {"confirm": true, "by_human": "Name"}. Only now does it run.
    400 without confirm=true or a name, 404 unknown, 409 already decided or no longer possible."""
    if payload.get("confirm") is not True:
        raise HTTPException(status_code=400, detail="Send confirm=true to confirm this proposal.")
    try:
        return assistant.confirm(conn, action_id, str(payload.get("by_human") or ""))
    except assistant.AssistantError as error:
        _raise(error)


@router.post("/actions/{action_id}/cancel")
def cancel(action_id: int, payload: dict = Body(default={}), conn: sqlite3.Connection = Depends(get_db)) -> dict:
    """Cancel a proposal. Nothing is done."""
    try:
        return assistant.cancel(conn, action_id, str(payload.get("by_human") or "employer"))
    except assistant.AssistantError as error:
        _raise(error)
