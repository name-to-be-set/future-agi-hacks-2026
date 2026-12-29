# privacy.py
# Retention and deletion for a role: the employer sets how many days candidate data may be kept, sees how many
# candidates are past that limit, and deletes them on request. It exists so data is not kept forever by accident.
# Nothing here runs by itself: deleting is hard to undo, so it only happens when the employer asks and confirms.

import sqlite3
from datetime import datetime, timedelta

from backend import audit
from db.database import delete_row, get_row, list_rows, update_row

MIN_DAYS, MAX_DAYS = 1, 3650


class PrivacyError(Exception):
    """A privacy request that cannot be done. kind: not_found, bad_input, conflict."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


def set_retention(conn: sqlite3.Connection, role_id: int, days, by_human: str = "employer") -> dict:
    """Set how many days candidate data is kept for a role. days=None means "keep until deleted by hand".
    Output: {"role_id", "retention_days"}. Errors: PrivacyError (not_found: role; bad_input: days not a whole number 1 to 3650)."""
    if get_row(conn, "roles", role_id) is None:
        raise PrivacyError("not_found", "Role not found.")
    if days is not None and (isinstance(days, bool) or not isinstance(days, int) or not MIN_DAYS <= days <= MAX_DAYS):
        raise PrivacyError("bad_input", f"Retention must be a whole number of days from {MIN_DAYS} to {MAX_DAYS}, or empty to keep data until you delete it.")
    update_row(conn, "roles", role_id, {"retention_days": days})
    audit.record(conn, actor="human", actor_label=(by_human or "employer").strip()[:100] or "employer", action="retention_set",
                 role_id=role_id, entity_type="role", entity_id=role_id, detail={"days": days if days is not None else 0})
    return {"role_id": role_id, "retention_days": days}


def expired_candidates(conn: sqlite3.Connection, role_id: int, now: datetime | None = None) -> list[int]:
    """Ids of candidates whose interview started more than retention_days ago. Empty when no limit is set.
    Candidates who have not started (no start time) are never listed."""
    role = get_row(conn, "roles", role_id)
    if role is None:
        raise PrivacyError("not_found", "Role not found.")
    if role["retention_days"] is None:
        return []
    limit = (now or datetime.now()).astimezone() - timedelta(days=role["retention_days"])
    found = []
    for candidate in list_rows(conn, "candidates", role_id=role_id):
        if candidate["started_at"]:
            started = datetime.fromisoformat(candidate["started_at"])
            if started.tzinfo is None:
                started = started.astimezone()
            if started < limit:
                found.append(candidate["id"])
    return found


def status(conn: sqlite3.Connection, role_id: int, now: datetime | None = None) -> dict:
    """What the employer needs before cleaning up: the setting, and how many candidates are past it."""
    expired = expired_candidates(conn, role_id, now)
    return {"role_id": role_id, "retention_days": get_row(conn, "roles", role_id)["retention_days"],
            "expired_count": len(expired), "total": len(list_rows(conn, "candidates", role_id=role_id))}


def purge_expired(conn: sqlite3.Connection, role_id: int, confirm_count, by_human: str = "employer",
                  now: datetime | None = None) -> dict:
    """Delete every candidate past the retention limit, with all their data. The employer must type the exact count.
    Output: {"deleted": n}. Errors: PrivacyError (conflict: no limit set; bad_input: the count is wrong).
    The audit log keeps the ids and the fact of deletion, never the candidate's data."""
    expired = expired_candidates(conn, role_id, now)
    if get_row(conn, "roles", role_id)["retention_days"] is None:
        raise PrivacyError("conflict", "Set a retention period first.")
    if isinstance(confirm_count, bool) or confirm_count != len(expired):
        raise PrivacyError("bad_input", f"Type the number of candidates to delete to confirm: {len(expired)}.")
    label = (by_human or "employer").strip()[:100] or "employer"
    for candidate_id in expired:
        delete_row(conn, "candidates", candidate_id)
        audit.record(conn, actor="human", actor_label=label, action="data_deleted", role_id=role_id, candidate_id=candidate_id,
                     entity_type="candidate", entity_id=candidate_id, detail={"reason_retention": True}, output={"deleted": True})
    return {"deleted": len(expired)}
