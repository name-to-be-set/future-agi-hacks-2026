# routes_candidate.py
# Candidate-facing routes that use the candidate's private status token: status, own summary, review request.
# It exists so a candidate can follow their application without an account and without seeing anyone else's data.
# (Slot booking routes are added to this router in a later phase.)
import sqlite3

from fastapi import APIRouter, Body, Depends, HTTPException

from backend import candidate_portal, slots
from backend.deps import get_db

router = APIRouter(prefix="/candidate", tags=["candidate"])
STATUS = {"not_found": 404, "bad_input": 400, "conflict": 409}


def raise_http(error: candidate_portal.PortalError):
    """Turn a portal error into an HTTP error with the right status code."""
    raise HTTPException(status_code=STATUS[error.kind], detail=str(error))


@router.get("/{token}/status")
def get_status(token: str, conn: sqlite3.Connection = Depends(get_db)) -> dict:
    """Status timeline, estimated review time and what happens next. 404 for a wrong token."""
    try:
        return candidate_portal.status(conn, token)
    except candidate_portal.PortalError as error:
        raise_http(error)


@router.get("/{token}/summary")
def get_summary(token: str, conn: sqlite3.Connection = Depends(get_db)) -> dict:
    """The candidate's own evidence summary. 409 until a person has decided, 404 for a wrong token."""
    try:
        return candidate_portal.summary(conn, token)
    except candidate_portal.PortalError as error:
        raise_http(error)


@router.get("/{token}/slots")
def get_slots(token: str, conn: sqlite3.Connection = Depends(get_db)) -> dict:
    """Free interview times for a shortlisted candidate, and their own booking. Nothing about other candidates."""
    try:
        return slots.slots_for_candidate(conn, candidate_portal.candidate_by_token(conn, token))
    except candidate_portal.PortalError as error:
        raise_http(error)


@router.post("/{token}/book/{slot_id}")
def book_slot(token: str, slot_id: int, conn: sqlite3.Connection = Depends(get_db)) -> dict:
    """Book a slot. 403 if not shortlisted, 409 if full, already booked or already started, 404 if the slot is unknown."""
    try:
        return slots.book(conn, candidate_portal.candidate_by_token(conn, token), slot_id)
    except candidate_portal.PortalError as error:
        raise_http(error)
    except slots.SlotError as error:
        raise HTTPException(status_code={"not_found": 404, "conflict": 409, "forbidden": 403, "bad_input": 400}[error.kind],
                            detail=str(error))


@router.post("/{token}/request-review")
def request_review(token: str, payload: dict = Body(...), conn: sqlite3.Connection = Depends(get_db)) -> dict:
    """Ask for a human review or an accommodation. Input: {"kind": "human_review"|"accommodation", "note"?: text}."""
    try:
        return candidate_portal.request_review(conn, token, str(payload.get("kind", "")), str(payload.get("note", "")))
    except candidate_portal.PortalError as error:
        raise_http(error)
