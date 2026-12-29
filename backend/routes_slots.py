# routes_slots.py
# Employer routes for physical interview slots: publish a slot and list slots with who booked them.
# It exists so the employer controls when interviews can happen. Candidate booking is in routes_candidate.py.
import sqlite3

from fastapi import APIRouter, Body, Depends, HTTPException

from backend import slots
from backend.deps import get_db, require_employer

router = APIRouter(prefix="/employer/slots", tags=["slots"], dependencies=[Depends(require_employer)])
STATUS = {"not_found": 404, "bad_input": 400, "conflict": 409, "forbidden": 403}


@router.post("/{role_id}")
def publish_slot(role_id: int, payload: dict = Body(...), conn: sqlite3.Connection = Depends(get_db)) -> dict:
    """Publish a slot. Input: {"start_time", "end_time" (ISO, e.g. 2027-03-05T10:00), "location", "capacity"}.
    Errors: 400 bad dates (end before start, or start in the past) or capacity, 404 no role."""
    try:
        return slots.create_slot(conn, role_id, payload.get("start_time"), payload.get("end_time"),
                                 str(payload.get("location") or ""), payload.get("capacity", 1))
    except slots.SlotError as error:
        raise HTTPException(status_code=STATUS[error.kind], detail=str(error))


@router.get("/{role_id}")
def list_slots(role_id: int, conn: sqlite3.Connection = Depends(get_db)) -> dict:
    """All slots of a role with their bookings (blind labels). 404 if the role is missing."""
    try:
        return {"role_id": role_id, "slots": slots.list_slots(conn, role_id)}
    except slots.SlotError as error:
        raise HTTPException(status_code=STATUS[error.kind], detail=str(error))
