# slots.py
# Physical interview slots: the employer publishes times, shortlisted candidates pick one.
# It exists so scheduling is fair and safe: a slot can never be over-booked, only shortlisted candidates can book,
# and booking changes no stage and sends nothing (messages are drafts that a person must approve).

import sqlite3
from datetime import datetime

from backend import audit, messages
from db.database import get_row, insert_row, list_rows

MAX_CAPACITY = 50
MAX_LOCATION_CHARS = 200
MAX_SLOTS_PER_ROLE = 200
BOOKABLE_STAGES = ("shortlisted", "physical_interview")  # who may pick a slot


class SlotError(Exception):
    """A slot request that cannot be done. kind: not_found, bad_input, conflict, forbidden."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


def _parse(value, field: str) -> datetime:
    """Read an ISO date and time such as 2027-03-05T10:00. Raises SlotError for anything else."""
    try:
        parsed = datetime.fromisoformat(str(value).strip())
    except ValueError:
        raise SlotError("bad_input", f"{field} must be a date and time like 2027-03-05T10:00.")
    return parsed.replace(tzinfo=None)  # times are the employer's local clock; no time zone is stored


def create_slot(conn: sqlite3.Connection, role_id: int, start_time, end_time, location: str = "", capacity=1,
                now: datetime | None = None) -> dict:
    """Publish one interview slot.

    Input: role id, start and end (ISO text), where it is held, and how many candidates fit (1 to 50).
    Output: the saved slot. Errors: SlotError (not_found: role; bad_input: dates in the wrong order or in the
    past, bad capacity, long location; conflict: too many slots).
    """
    if get_row(conn, "roles", role_id) is None:
        raise SlotError("not_found", "Role not found.")
    start, end = _parse(start_time, "Start time"), _parse(end_time, "End time")
    if end <= start:
        raise SlotError("bad_input", "The end time must be after the start time.")
    if start <= (now or datetime.now()):
        raise SlotError("bad_input", "The start time is in the past. Please check the date.")
    if isinstance(capacity, bool) or not isinstance(capacity, int) or not 1 <= capacity <= MAX_CAPACITY:
        raise SlotError("bad_input", f"Capacity must be a whole number from 1 to {MAX_CAPACITY}.")
    location = (location or "").strip()
    if len(location) > MAX_LOCATION_CHARS:
        raise SlotError("bad_input", f"The location must be under {MAX_LOCATION_CHARS} characters.")
    if len(list_rows(conn, "interview_slots", role_id=role_id)) >= MAX_SLOTS_PER_ROLE:
        raise SlotError("conflict", "This role already has the maximum number of slots.")
    slot_id = insert_row(conn, "interview_slots", {
        "role_id": role_id, "start_time": start.isoformat(timespec="minutes"),
        "end_time": end.isoformat(timespec="minutes"), "location": location or None, "capacity": capacity})
    audit.record(conn, actor="human", actor_label="employer", action="slot_published", role_id=role_id,
                 entity_type="slot", entity_id=slot_id, output={"capacity": capacity})
    return get_row(conn, "interview_slots", slot_id)


def list_slots(conn: sqlite3.Connection, role_id: int) -> list[dict]:
    """All slots of a role, earliest first, each with its bookings as blind labels ("Candidate #id").
    Errors: SlotError not_found if the role is missing."""
    if get_row(conn, "roles", role_id) is None:
        raise SlotError("not_found", "Role not found.")
    slots = sorted(list_rows(conn, "interview_slots", role_id=role_id), key=lambda s: s["start_time"])
    for slot in slots:
        booked = [b for b in list_rows(conn, "interview_bookings", slot_id=slot["id"]) if b["status"] == "booked"]
        slot["bookings"] = [{"booking_id": b["id"], "candidate_id": b["candidate_id"],
                             "label": f"Candidate #{b['candidate_id']}"} for b in booked]
        slot["free"] = slot["capacity"] - slot["booked_count"]
    return slots


def _candidate_booking(conn: sqlite3.Connection, candidate_id: int) -> dict | None:
    """The candidate's active booking, or None."""
    rows = [b for b in list_rows(conn, "interview_bookings", candidate_id=candidate_id) if b["status"] == "booked"]
    return rows[-1] if rows else None


def slots_for_candidate(conn: sqlite3.Connection, candidate: dict, now: datetime | None = None) -> dict:
    """What a candidate may see: only free future slots of their own role, and their own booking.
    Output: {"can_book", "reason", "slots": [{id, start_time, end_time, location}], "booking": {...} or None}.
    Nothing about other candidates is included, not even how many are booked."""
    booking = _candidate_booking(conn, candidate["id"])
    mine = None
    if booking:
        slot = get_row(conn, "interview_slots", booking["slot_id"])
        mine = {"slot_id": slot["id"], "start_time": slot["start_time"], "end_time": slot["end_time"], "location": slot["location"]}
    eligible = candidate["stage"] in BOOKABLE_STAGES
    reason = "" if eligible else "Interview times are offered after the hiring team shortlists you."
    if eligible and mine:
        reason = "You already booked a time."
    current = (now or datetime.now()).isoformat(timespec="minutes")
    free = [{"id": s["id"], "start_time": s["start_time"], "end_time": s["end_time"], "location": s["location"]}
            for s in sorted(list_rows(conn, "interview_slots", role_id=candidate["role_id"]), key=lambda s: s["start_time"])
            if s["booked_count"] < s["capacity"] and s["start_time"] > current] if eligible and not mine else []
    return {"can_book": eligible and not mine, "reason": reason, "slots": free, "booking": mine}


def book(conn: sqlite3.Connection, candidate: dict, slot_id: int, now: datetime | None = None) -> dict:
    """Book one slot for a shortlisted candidate. The seat is taken in a single SQL statement, so two people
    can never take the last seat.

    Output: {"booking_id", "slot_id", "start_time", "end_time", "location", "status"}.
    Errors: SlotError (forbidden: not shortlisted; not_found: slot of another role or unknown;
    conflict: already booked, slot full, or slot already started).
    """
    if candidate["stage"] not in BOOKABLE_STAGES:
        raise SlotError("forbidden", "Interview times are offered after the hiring team shortlists you.")
    slot = get_row(conn, "interview_slots", slot_id)
    if slot is None or slot["role_id"] != candidate["role_id"]:
        raise SlotError("not_found", "That time does not exist.")
    if _candidate_booking(conn, candidate["id"]):
        raise SlotError("conflict", "You already booked a time.")
    if slot["start_time"] <= (now or datetime.now()).isoformat(timespec="minutes"):
        raise SlotError("conflict", "That time has already started. Please pick another.")
    taken = conn.execute("UPDATE interview_slots SET booked_count = booked_count + 1 WHERE id = ? AND booked_count < capacity",
                         (slot_id,)).rowcount
    if taken == 0:
        raise SlotError("conflict", "That time is full. Please pick another.")
    booking_id = insert_row(conn, "interview_bookings", {"slot_id": slot_id, "candidate_id": candidate["id"]})
    audit.record(conn, actor="human", actor_label="candidate", action="slot_booked", role_id=candidate["role_id"],
                 candidate_id=candidate["id"], entity_type="booking", entity_id=booking_id, output={"slot_id": slot_id})
    # A confirmation DRAFT is prepared for the employer. It is not sent until a person approves and sends it.
    try:
        draft_id = messages.draft_message(conn, candidate["id"], "schedule")["id"]
    except messages.MessageError:
        draft_id = None  # the booking stands; the employer can draft the confirmation by hand
    return {"booking_id": booking_id, "slot_id": slot_id, "start_time": slot["start_time"], "end_time": slot["end_time"],
            "location": slot["location"], "status": "booked", "confirmation_draft_id": draft_id}
