# routes_messages.py
# Employer routes for message templates, drafting, editing, approving, sending and bulk sending.
# It exists so a person approves every message before it is sent. Sending puts the message in the candidate's
# inbox on their status page; no email is sent from this app.
import sqlite3

from fastapi import APIRouter, Body, Depends, HTTPException

from backend import bulk_messages, messages
from backend.deps import get_db, require_employer
from db.database import list_rows

router = APIRouter(prefix="/message", tags=["messages"], dependencies=[Depends(require_employer)])
STATUS = {"not_found": 404, "decision_needed": 409, "bad_input": 400, "state": 409}


def _raise(error: messages.MessageError):
    raise HTTPException(status_code=STATUS[error.kind], detail=str(error))


# Bulk routes come first so "bulk" is never read as a candidate id.
@router.post("/bulk/preview")
def bulk_preview(payload: dict = Body(...), conn: sqlite3.Connection = Depends(get_db)) -> dict:
    """Preview a bulk send. Input: {"role_id", "candidate_ids": [...], "kind", "include_rejected"?: false}.
    Output: every message with merge fields filled, who is excluded and why, the recipient count and a preview hash."""
    try:
        return bulk_messages.preview(conn, int(payload.get("role_id") or 0), payload.get("candidate_ids"),
                                     str(payload.get("kind", "")), payload.get("include_rejected") is True)
    except messages.MessageError as error:
        _raise(error)


@router.post("/bulk/send")
def bulk_send(payload: dict = Body(...), conn: sqlite3.Connection = Depends(get_db)) -> dict:
    """Send a previewed bulk message.
    Input: the preview request plus {"confirm_count": <recipient count>, "preview_hash": "...", "by_human": "Name"}.
    400 if the count is wrong, 409 if the preview changed since it was shown."""
    try:
        return bulk_messages.send(conn, int(payload.get("role_id") or 0), payload.get("candidate_ids"),
                                  str(payload.get("kind", "")), payload.get("confirm_count"),
                                  str(payload.get("preview_hash", "")), str(payload.get("by_human") or "employer"),
                                  payload.get("include_rejected") is True)
    except messages.MessageError as error:
        _raise(error)


@router.get("/templates/{role_id}")
def list_templates(role_id: int, conn: sqlite3.Connection = Depends(get_db)) -> dict:
    """The four templates of a role (built-in text unless the employer saved their own)."""
    return {"templates": [messages.get_template(conn, role_id, t) for t in messages.DEFAULT_SUBJECT],
            "merge_fields": list(messages.MERGE_FIELDS)}


@router.put("/templates/{role_id}/{template_type}")
def save_template(role_id: int, template_type: str, payload: dict = Body(...),
                  conn: sqlite3.Connection = Depends(get_db)) -> dict:
    """Save the employer's own template. Input: {"subject", "body"} with merge fields like {name}."""
    try:
        return messages.save_template(conn, role_id, template_type, str(payload.get("subject", "")), str(payload.get("body", "")))
    except messages.MessageError as error:
        _raise(error)


@router.post("/{candidate_id}/draft")
def draft(candidate_id: int, payload: dict = Body(...), conn: sqlite3.Connection = Depends(get_db)) -> dict:
    """Draft a message. Input: {"kind" (or "type"): "...", "details": "optional text"}. Output: the saved draft."""
    try:
        return messages.draft_message(conn, candidate_id, str(payload.get("kind") or payload.get("type") or ""),
                                      str(payload.get("details") or ""))
    except messages.MessageError as error:
        _raise(error)


@router.post("/{candidate_id}/send")
def send(candidate_id: int, payload: dict = Body(...), conn: sqlite3.Connection = Depends(get_db)) -> dict:
    """Send one approved message to the candidate's inbox. Input: {"message_id", "by_human"}.
    409 unless the message is approved, belongs to this candidate, and its rules still hold."""
    message_id = payload.get("message_id")
    message = next((m for m in list_rows(conn, "messages", candidate_id=candidate_id) if m["id"] == message_id), None)
    if message is None:
        raise HTTPException(status_code=404, detail="Message not found for this candidate.")
    try:
        return messages.send_message(conn, message["id"], str(payload.get("by_human") or "employer"))
    except messages.MessageError as error:
        _raise(error)


@router.get("/{candidate_id}")
def list_for_candidate(candidate_id: int, conn: sqlite3.Connection = Depends(get_db)) -> list[dict]:
    """All drafts, approved and sent messages for a candidate."""
    return list_rows(conn, "messages", candidate_id=candidate_id)


@router.put("/item/{message_id}")
def edit(message_id: int, payload: dict = Body(...), conn: sqlite3.Connection = Depends(get_db)) -> dict:
    """Edit a message's text (sets it back to draft)."""
    try:
        return messages.edit_message(conn, message_id, str(payload.get("body", "")))
    except messages.MessageError as error:
        _raise(error)


@router.post("/item/{message_id}/approve")
def approve(message_id: int, payload: dict = Body(default={}), conn: sqlite3.Connection = Depends(get_db)) -> dict:
    """Approve a message (records who). It is not sent until /message/{candidate_id}/send."""
    try:
        return messages.approve_message(conn, message_id, str(payload.get("by_human") or "employer"))
    except messages.MessageError as error:
        _raise(error)
