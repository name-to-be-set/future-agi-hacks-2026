# stages.py
# The hiring stages of each candidate (Interviewed, In review, Shortlisted, Physical interview, Offer, Closed)
# and the only code allowed to change them. A stage moves only when a person asks for it, either with the
# stage button or by recording a decision. Every move is written to the audit log.
# It exists so the dashboard can filter and count candidates, and so nothing ever moves a candidate on its own.
import sqlite3

from backend import audit
from db.database import CANDIDATE_STAGES, get_row, list_rows

STAGE_LABELS = {
    "interviewed": "Interviewed",
    "in_review": "In review",
    "shortlisted": "Shortlisted",
    "physical_interview": "Physical interview",
    "offer": "Offer",
    "closed": "Closed / not selected",
}
# A recorded decision moves the stage this way (a person made the decision, so this is still a human move).
DECISION_STAGE = {"shortlist": "shortlisted", "ask_more": "in_review", "reject": "closed"}


class StageError(Exception):
    """A stage change that cannot be done. kind: not_found, bad_input, conflict."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


def _label(by_human: str | None) -> str:
    """The person's name for the audit log (max 100 characters), or "employer"."""
    return (by_human or "employer").strip()[:100] or "employer"


def move_stage(conn: sqlite3.Connection, candidate_id: int, stage: str, by_human: str = "employer",
               via: str = "stage_button") -> dict:
    """Move one candidate to a stage and log it. Only employer routes call this; the assistant has no access.

    Input: candidate id, the new stage, the person's name, and how it was asked ("stage_button" or "decision").
    Output: {"candidate_id", "from", "to", "stage_label"}.
    Errors: StageError not_found (no candidate), bad_input (unknown stage), conflict (interview not finished,
    or the candidate is already at that stage).
    """
    candidate = get_row(conn, "candidates", candidate_id)
    if candidate is None:
        raise StageError("not_found", "Candidate not found.")
    if stage not in CANDIDATE_STAGES:
        raise StageError("bad_input", "stage must be one of: " + ", ".join(CANDIDATE_STAGES) + ".")
    if candidate["status"] == "in_progress":
        raise StageError("conflict", "The candidate has not finished the interview yet.")
    before = candidate["stage"]
    if before == stage:
        raise StageError("conflict", f"The candidate is already at '{STAGE_LABELS[stage]}'.")
    conn.execute("UPDATE candidates SET stage = ? WHERE id = ?", (stage, candidate_id))
    conn.commit()
    audit.record(conn, actor="human", actor_label=_label(by_human), action="stage_change",
                 role_id=candidate["role_id"], candidate_id=candidate_id, entity_type="candidate",
                 entity_id=candidate_id, detail={"from": before, "to": stage, "via": via},
                 output={"stage": stage})
    return {"candidate_id": candidate_id, "from": before, "to": stage, "stage_label": STAGE_LABELS[stage]}


def follow_decision(conn: sqlite3.Connection, candidate_id: int, decision: str, by_human: str) -> None:
    """After a person records a decision, move the stage to match (shortlist, ask_more, reject).
    Does nothing if the candidate is already there or the decision has no stage."""
    stage = DECISION_STAGE.get(decision)
    candidate = get_row(conn, "candidates", candidate_id)
    if stage and candidate and candidate["stage"] != stage and candidate["status"] != "in_progress":
        move_stage(conn, candidate_id, stage, by_human, via="decision")


def counts(conn: sqlite3.Connection, role_id: int) -> dict[str, int]:
    """How many finished candidates of a role are at each stage (all six keys, zero when empty)."""
    result = {stage: 0 for stage in CANDIDATE_STAGES}
    for candidate in list_rows(conn, "candidates", role_id=role_id):
        if candidate["status"] != "in_progress":
            result[candidate["stage"]] += 1
    return result
