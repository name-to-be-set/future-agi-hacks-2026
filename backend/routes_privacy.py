# routes_privacy.py
# Employer routes for data retention: read the setting, change it, and delete candidates past it.
# It exists so the employer controls how long candidate data is kept. Nothing is deleted without an explicit request.
import sqlite3

from fastapi import APIRouter, Body, Depends, HTTPException

from backend import privacy
from backend.deps import get_db, require_employer

router = APIRouter(prefix="/employer/privacy", tags=["privacy"], dependencies=[Depends(require_employer)])
STATUS = {"not_found": 404, "bad_input": 400, "conflict": 409}


def _raise(error: privacy.PrivacyError):
    raise HTTPException(status_code=STATUS[error.kind], detail=str(error))


@router.get("/{role_id}")
def get_status(role_id: int, conn: sqlite3.Connection = Depends(get_db)) -> dict:
    """The retention setting and how many candidates are past it."""
    try:
        return privacy.status(conn, role_id)
    except privacy.PrivacyError as error:
        _raise(error)


@router.put("/{role_id}/retention")
def set_retention(role_id: int, payload: dict = Body(...), conn: sqlite3.Connection = Depends(get_db)) -> dict:
    """Set retention. Input: {"days": 1-3650 or null (keep until deleted), "by_human": "Name"}."""
    try:
        return privacy.set_retention(conn, role_id, payload.get("days"), str(payload.get("by_human") or "employer"))
    except privacy.PrivacyError as error:
        _raise(error)


@router.post("/{role_id}/purge")
def purge(role_id: int, payload: dict = Body(...), conn: sqlite3.Connection = Depends(get_db)) -> dict:
    """Delete candidates past the retention limit. Input: {"confirm_count": <how many>, "by_human": "Name"}.
    400 if the count is wrong, 409 if no retention period is set."""
    try:
        return privacy.purge_expired(conn, role_id, payload.get("confirm_count"), str(payload.get("by_human") or "employer"))
    except privacy.PrivacyError as error:
        _raise(error)
