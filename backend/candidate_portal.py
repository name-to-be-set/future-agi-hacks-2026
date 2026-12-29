# candidate_portal.py
# What a candidate may see about their own application: a confirmation, a status timeline, what happens next,
# their own evidence summary after a human decision, and a way to ask for a person to review or for an accommodation.
# It exists so candidates are never left waiting in silence, while other candidates, rankings, scores,
# flags and private employer notes stay hidden.

import json
import sqlite3

from backend import audit, messages, scoring
from backend.qualities import NUMERIC_QUALITIES, QUALITIES
from db.database import get_row, insert_row, list_rows

# The timeline the candidate sees, in order. "not_selected" and "closed" are end points.
TIMELINE = [("under_review", "Under review"), ("shortlisted", "Shortlisted"),
            ("physical_interview", "Physical interview"), ("not_selected", "Not selected"), ("closed", "Closed")]
NEXT_STEPS = {
    "in_progress": "Your interview is not finished yet. Go back to your interview link to continue.",
    "under_review": "A person on the hiring team is reading your interview. Nobody is rejected by the AI alone.",
    "shortlisted": "You are shortlisted. The employer will contact you to arrange the next step.",
    "physical_interview": "The employer is arranging or holding an in-person interview. Check your email or this page for details.",
    "not_selected": "The employer decided not to move forward this time. You can read your own evidence summary below.",
    "closed": "This application is closed.",
}
REQUEST_KINDS = ("human_review", "accommodation")
MAX_NOTE_CHARS = 500
UNDECIDED_STAGES = ("interviewed", "in_review")


class PortalError(Exception):
    """A portal request that cannot be done. kind: not_found, bad_input, conflict."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


def candidate_by_token(conn: sqlite3.Connection, token: str) -> dict:
    """Find the candidate that owns this private status token.
    Errors: PortalError("not_found") for an unknown token (the same message for every wrong token)."""
    row = conn.execute("SELECT id FROM candidates WHERE status_token = ? AND ? <> ''", (token, token or "")).fetchone()
    if row is None:
        raise PortalError("not_found", "This status link is not valid.")
    return get_row(conn, "candidates", row["id"])


def _latest_decision(conn: sqlite3.Connection, candidate_id: int) -> dict | None:
    decisions = list_rows(conn, "decisions", candidate_id=candidate_id)
    return decisions[-1] if decisions else None


def timeline_step(conn: sqlite3.Connection, candidate: dict) -> str:
    """Which timeline step the candidate is on. Only a person's decision or stage change moves it."""
    if candidate["status"] == "in_progress":
        return "in_progress"
    decision = _latest_decision(conn, candidate["id"])
    stage = candidate["stage"]
    # A person's "reject" decision shows as "Not selected". The employer's reason is never shown.
    if decision and decision["decision"] == "reject":
        return "not_selected"
    if stage in ("physical_interview", "offer"):
        return "physical_interview"
    if stage == "closed":
        return "closed"
    if stage == "shortlisted" or (decision and decision["decision"] == "shortlist"):
        return "shortlisted"
    return "under_review"


def is_decided(conn: sqlite3.Connection, candidate: dict) -> bool:
    """True once a person has decided (a decision exists, or the stage moved past review)."""
    return bool(_latest_decision(conn, candidate["id"])) or candidate["stage"] not in UNDECIDED_STAGES


def status(conn: sqlite3.Connection, token: str) -> dict:
    """The candidate's own status page data.

    Output: {submitted, current, current_label, steps, next_step, review_days, summary_available, requests}.
    Never includes scores, ranks, other candidates, flags or employer notes.
    """
    candidate = candidate_by_token(conn, token)
    current = timeline_step(conn, candidate)
    labels = dict(TIMELINE)
    reached = [key for key, _ in TIMELINE].index(current) if current in labels else -1
    steps = []
    for index, (key, label) in enumerate(TIMELINE):
        state = "current" if key == current else ("done" if index < reached and key in ("under_review", "shortlisted", "physical_interview") else "upcoming")
        steps.append({"key": key, "label": label, "state": state})
    return {
        "submitted": candidate["status"] != "in_progress",
        "current": current, "current_label": labels.get(current, "Interview in progress"), "steps": steps,
        "next_step": NEXT_STEPS[current], "review_days": messages.timeline_days(),
        "estimated_review": f"We aim to answer every candidate within {messages.timeline_days()} days of the interview.",
        "summary_available": is_decided(conn, candidate) and candidate["status"] != "in_progress",
        "requests": [{"kind": r["kind"], "status": r["status"], "created_at": r["created_at"]}
                     for r in list_rows(conn, "review_requests", candidate_id=candidate["id"])],
        # Only messages a person approved AND sent. Drafts are never visible to the candidate.
        "messages": [{"kind": m["kind"], "body": m["body"], "sent_at": m["sent_at"]}
                     for m in list_rows(conn, "messages", candidate_id=candidate["id"]) if m["status"] == "sent"],
    }


def summary(conn: sqlite3.Connection, token: str) -> dict:
    """The candidate's own evidence summary, only after a human decision.

    Output: {"strengths": [{quality, quotes: [{quote, turn_no}]}], "soft": [{quality, level, reason}],
    "less_evidence": [quality names]}. No scores, ranks, flags or notes.
    Errors: PortalError("conflict") before a decision; PortalError("not_found") for a bad token.
    """
    candidate = candidate_by_token(conn, token)
    if candidate["status"] == "in_progress" or not is_decided(conn, candidate):
        raise PortalError("conflict", "Your summary is shown after the hiring team has made a decision.")
    evidence = scoring.valid_evidence(conn, candidate)
    strengths = [{"quality": QUALITIES[q].split(" (")[0],
                  "quotes": [{"quote": e["quote"], "turn_no": e["turn_no"]} for e in sorted(evidence[q], key=lambda e: e["turn_no"])]}
                 for q in NUMERIC_QUALITIES if evidence[q]]
    soft = [{"quality": s["name"], "level": s["level"], "reason": s["reason"]} for s in scoring.soft_summaries(conn, candidate["id"])]
    less = [QUALITIES[q].split(" (")[0] for q in NUMERIC_QUALITIES if not evidence[q]]
    return {"strengths": strengths, "soft": soft, "less_evidence": less,
            "note": "This is what the interview showed, in your own words. It is not a score or a ranking."}


def request_review(conn: sqlite3.Connection, token: str, kind: str, note: str = "") -> dict:
    """Record a request for a person to review the result, or for an accommodation.

    Input: the status token, kind ("human_review" or "accommodation"), and an optional note (max 500 characters).
    Output: {"kind", "status"}. Errors: PortalError (bad_input: kind or note; conflict: this kind is already open;
    not_found: bad token). The employer sees the request on the candidate page. Nothing changes automatically.
    """
    candidate = candidate_by_token(conn, token)
    if kind not in REQUEST_KINDS:
        raise PortalError("bad_input", "Choose human review or accommodation.")
    note = (note or "").strip()
    if len(note) > MAX_NOTE_CHARS:
        raise PortalError("bad_input", f"Please keep the note under {MAX_NOTE_CHARS} characters.")
    if candidate["status"] == "in_progress":
        raise PortalError("conflict", "Please finish the interview first.")
    if any(r["kind"] == kind and r["status"] == "open" for r in list_rows(conn, "review_requests", candidate_id=candidate["id"])):
        raise PortalError("conflict", "You already sent this request. The hiring team will answer it.")
    insert_row(conn, "review_requests", {"candidate_id": candidate["id"], "kind": kind, "note": note or None})
    audit.record(conn, actor="human", actor_label="candidate", action="candidate_request", role_id=candidate["role_id"],
                 candidate_id=candidate["id"], output={"kind": kind, "has_note": bool(note)})
    return {"kind": kind, "status": "open"}
