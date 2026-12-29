# messages.py
# Drafts messages to candidates (thank you, shortlist, not selected, schedule). Drafts stay drafts
# until the employer approves them; the app never sends anything.
# It exists so replies are fast and respectful, and a human stays in control of every word shared.

import json
import os
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from backend import audit, scorecard
from backend.identity import get_identity
from backend.llm import LLMError, call_llm, load_prompt
from backend.qualities import CANDIDATE_QUALITIES, QUALITIES
from backend.tracing import traced_step
from db.database import get_row, insert_row, list_rows, update_row

KINDS = ("thank_you", "shortlist", "not_selected", "schedule", "feedback", "reminder")
# These kinds use fixed text from templates/ and need no LLM, so the wording is always kind and checked.
# "schedule" uses a template too, but only when the candidate has booked a slot (otherwise the LLM drafts it).
TEMPLATE_KINDS = ("shortlist", "not_selected", "feedback", "reminder")
# The employer-facing template type for each message kind (message_templates.type), and its file in templates/.
TEMPLATE_TYPE = {"shortlist": "shortlist", "not_selected": "not_selected", "schedule": "scheduling", "reminder": "reminder"}
DEFAULT_SUBJECT = {"shortlist": "Next step for your application", "not_selected": "About your application",
                   "scheduling": "Your interview time", "reminder": "Reminder: your interview"}
MERGE_FIELDS = ("name", "role", "slot", "strengths", "gaps", "timeline")  # {name} etc. allowed in a template
TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"
DEFAULT_TIMELINE_DAYS = 7
STRENGTHS_HEADING = "\nWhat stood out to us in your answers:\n"
GAPS_HEADING = ("\nWhere this interview gave us less to go on (this is about the evidence we saw, "
                "not a judgment of you as a person):\n")
# Which approved message answers which decision, so nobody is left waiting without a reply.
ANSWERS_DECISION = {"shortlist": ("shortlist", "schedule"), "reject": ("not_selected",),
                    "ask_more": ("schedule", "thank_you")}
MAX_BODY_CHARS = 1500
MAX_DETAILS_CHARS = 500

# Decisions that must exist before these messages can be drafted (the human gate comes first).
REQUIRED_DECISION = {"shortlist": "shortlist", "not_selected": "reject"}

# Things that must never appear in a message: scores, ranks, comparisons to others.
LEAKS = re.compile(r"\b(scores?|scored|rank(?:ed|ing)?|points?|percent\w*|other candidates?|"
                   r"out of \d+|\d+\s*/\s*\d+)\b|\d\s*%", re.IGNORECASE)

FALLBACKS = {
    "thank_you": "Thank you for the time you spent on our interview. We are reviewing every interview, and a person "
                 "from our team will decide the next steps.",
    "shortlist": "Thank you for your interview. We were glad to see your work and would like to take you to the next "
                 "step. We will contact you soon.",
    "not_selected": "Thank you for the time you gave to our interview. After careful review we will not move forward "
                    "this time. We appreciated the effort you put in and wish you well.",
    "schedule": "Thank you for your interview. We would like to talk with you again. Please reply with a few times "
                "that suit you.",
    "feedback": "Thank you for completing the interview. A person on our team makes every decision.",
    "reminder": "This is a reminder about your interview with our team.",
}


class MessageError(Exception):
    """A message cannot be drafted or changed. kind: not_found, decision_needed, bad_input, state."""

    def __init__(self, kind: str, text: str):
        super().__init__(text)
        self.kind = kind


def _short(quality: str) -> str:
    """The quality name without its explanation in brackets, for example "Clear communication"."""
    return QUALITIES[quality].split(" (")[0]
def _strengths_and_gaps(conn: sqlite3.Connection, candidate_id: int) -> tuple[list[str], list[str]]:
    """Real quotes from the candidate's best qualities, and the qualities that lacked evidence."""
    scores = list_rows(conn, "scores", candidate_id=candidate_id)
    ledger = {e["id"]: e for e in list_rows(conn, "evidence", candidate_id=candidate_id)}
    strengths, gaps = [], []
    for score in sorted((s for s in scores if s["score"] is not None), key=lambda s: -s["score"])[:2]:
        for evidence_id in json.loads(score["evidence_ids"] or "[]")[:1]:
            if evidence_id in ledger:
                strengths.append(f"{_short(score['quality'])}: \"{ledger[evidence_id]['quote']}\"")
    for score in scores:
        if score["quality"] in CANDIDATE_QUALITIES and (score["score"] is None or score["score"] <= 2):
            gaps.append(_short(score["quality"]))
    return strengths, gaps[:3]


def _check_body(body: str) -> bool:
    """True if the text is usable: not empty, not too long, no scores or ranks, no protected topics."""
    return bool(body.strip()) and len(body) <= MAX_BODY_CHARS and not LEAKS.search(body) \
        and not scorecard.BANNED_TERMS.search(body)


def timeline_days() -> int:
    """Days the employer promises to answer in, from RESPONSE_TIMELINE_DAYS (1 to 60). Invalid gives the default."""
    try:
        days = int(os.environ.get("RESPONSE_TIMELINE_DAYS", DEFAULT_TIMELINE_DAYS))
    except ValueError:
        return DEFAULT_TIMELINE_DAYS
    return days if 1 <= days <= 60 else DEFAULT_TIMELINE_DAYS


def _timeline_line(kind: str) -> str:
    """The sentence that tells the candidate when to expect to hear back."""
    days = timeline_days()
    if kind == "feedback":
        return ""  # a note about what was seen; the timeline sentences belong to decision messages
    if kind == "shortlist":
        return f"What happens next: we will contact you within {days} days to arrange the next step."
    return (f"We aim to answer every candidate within {days} days of the interview, "
            "so that nobody is left waiting without a reply.")


def _bullets(heading: str, items: list[str]) -> str:
    return heading + "".join(f"- {item}\n" for item in items) if items else ""


def default_template_text(kind: str) -> str:
    """The built-in text of templates/<type>.txt for a message kind, without its # comment lines."""
    text = (TEMPLATES_DIR / f"{TEMPLATE_TYPE.get(kind, kind)}.txt").read_text(encoding="utf-8-sig")
    return "\n".join(line for line in text.splitlines() if not line.startswith("#")).lstrip("\n")


def _fill(kind: str, name: str, role: str, strengths: list[str], gaps: list[str],
          text: str | None = None, slot: str = "") -> str:
    """Fill a template: the employer's own text if given, else templates/<type>.txt.
    Plain replacement is used (not str.format) because quotes may contain braces."""
    text = default_template_text(kind) if text is None else text
    values = {"{name}": name, "{role}": role, "{strengths}": _bullets(STRENGTHS_HEADING, strengths),
              "{gaps}": _bullets(GAPS_HEADING, gaps), "{timeline}": _timeline_line(kind), "{slot}": slot}
    for key, value in values.items():
        text = text.replace(key, value)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def render_template(kind: str, name: str, role: str, strengths: list[str], gaps: list[str],
                    text: str | None = None, slot: str = "") -> str:
    """Build a shortlist, not_selected, reminder or scheduling message from a template and the scores' evidence.
    Input: kind, candidate name, role title, strengths ("Quality: "quote""), gaps (quality names), optionally
    the employer's own template text and the booked slot as words.
    Output: the message text. Only scores and their evidence are used, never flags.
    If the quotes make the text unsafe (for example the word "points" or a banned topic), the quotes are
    dropped and only the quality names are kept. Gaps are listed only in a rejection or a feedback note.
    """
    use_gaps = gaps if kind in ("not_selected", "feedback") else []
    body = _fill(kind, name, role, strengths, use_gaps, text, slot)
    if not _check_body(body):
        names_only = [s.split(":")[0] for s in strengths]
        body = _fill(kind, name, role, names_only, use_gaps, text, slot)
    if not _check_body(body):
        body = _fill(kind, name, role, [], [], text, slot)
    return body


# ---------- per-role templates (message_templates) ----------

def get_template(conn: sqlite3.Connection, role_id: int, template_type: str) -> dict:
    """The template of a role for a type (shortlist, not_selected, scheduling, reminder).
    Output: {"type", "subject", "body", "custom": True when the employer saved their own, else the built-in text}."""
    rows = [r for r in list_rows(conn, "message_templates", role_id=role_id) if r["type"] == template_type]
    if rows:
        return {"type": template_type, "subject": rows[-1]["subject"] or DEFAULT_SUBJECT[template_type],
                "body": rows[-1]["body"], "custom": True}
    kind = next(k for k, t in TEMPLATE_TYPE.items() if t == template_type)
    return {"type": template_type, "subject": DEFAULT_SUBJECT[template_type], "body": default_template_text(kind), "custom": False}


def save_template(conn: sqlite3.Connection, role_id: int, template_type: str, subject: str, body: str) -> dict:
    """Save the employer's own template. Only the merge fields {name} {role} {slot} {strengths} {gaps} {timeline} are allowed.
    Errors: MessageError (not_found: role; bad_input: unknown type, empty or long text, unknown merge field,
    or wording that is not allowed such as scores or protected topics)."""
    if get_row(conn, "roles", role_id) is None:
        raise MessageError("not_found", "Role not found.")
    if template_type not in DEFAULT_SUBJECT:
        raise MessageError("bad_input", "type must be one of: " + ", ".join(DEFAULT_SUBJECT) + ".")
    body, subject = (body or "").strip(), (subject or "").strip()[:150]
    if not body or len(body) > MAX_BODY_CHARS:
        raise MessageError("bad_input", f"The template must be 1 to {MAX_BODY_CHARS} characters.")
    unknown = sorted(set(re.findall(r"\{(\w+)\}", body)) - set(MERGE_FIELDS))
    if unknown:
        raise MessageError("bad_input", "Unknown merge field(s): " + ", ".join("{" + u + "}" for u in unknown)
                           + ". Allowed: " + ", ".join("{" + f + "}" for f in MERGE_FIELDS) + ".")
    if not _check_body(body):
        raise MessageError("bad_input", "The template must not mention scores, ranks, comparisons or protected topics.")
    for old in [r for r in list_rows(conn, "message_templates", role_id=role_id) if r["type"] == template_type]:
        conn.execute("DELETE FROM message_templates WHERE id = ?", (old["id"],))
    insert_row(conn, "message_templates", {"role_id": role_id, "type": template_type, "subject": subject or None, "body": body})
    return get_template(conn, role_id, template_type)


def booking_text(conn: sqlite3.Connection, candidate_id: int) -> str | None:
    """The candidate's booked interview in words ("Friday 05 March 2027, 10:00 to 10:30, at Room 4"), or None."""
    from datetime import datetime
    for booking in reversed(list_rows(conn, "interview_bookings", candidate_id=candidate_id)):
        if booking["status"] == "booked":
            slot = get_row(conn, "interview_slots", booking["slot_id"])
            start, end = datetime.fromisoformat(slot["start_time"]), datetime.fromisoformat(slot["end_time"])
            return (f"{start:%A %d %B %Y}, {start:%H:%M} to {end:%H:%M}" + (f", at {slot['location']}" if slot["location"] else ""))
    return None


def compose_body(conn: sqlite3.Connection, candidate_id: int, kind: str) -> str:
    """The exact text of a template-based message for one candidate, without saving anything (used by drafts and bulk previews).
    Kinds: shortlist, not_selected (need the matching human decision), schedule, reminder (need a booked slot).
    The employer's own role template is used when saved. Errors: MessageError."""
    candidate = get_row(conn, "candidates", candidate_id)
    if candidate is None:
        raise MessageError("not_found", "Candidate not found.")
    if kind not in TEMPLATE_TYPE:
        raise MessageError("bad_input", "kind must be one of: " + ", ".join(TEMPLATE_TYPE) + ".")
    needed = REQUIRED_DECISION.get(kind)
    decisions = list_rows(conn, "decisions", candidate_id=candidate_id)
    if needed and (not decisions or decisions[-1]["decision"] != needed):
        raise MessageError("decision_needed", f"Record your '{needed}' decision first, then draft this message.")
    slot = booking_text(conn, candidate_id) or ""
    if kind in ("schedule", "reminder") and not slot:
        raise MessageError("state", "This candidate has not booked an interview time yet.")
    strengths, gaps = _strengths_and_gaps(conn, candidate_id)
    name = (get_identity(conn, candidate_id)["display_name"] or "").strip() or "there"
    role_title = scorecard.load_plan(conn, candidate["role_id"])["title"]
    template = get_template(conn, candidate["role_id"], TEMPLATE_TYPE[kind])
    return render_template(kind, name, role_title, strengths, gaps, template["body"] if template["custom"] else None, slot)


def draft_message(conn: sqlite3.Connection, candidate_id: int, kind: str, details: str = "") -> dict:
    """Write a draft message and save it with status "draft".

    Input: candidate id, kind (thank_you, shortlist, not_selected, schedule, feedback), optional details
        (for scheduling: available times).
    Output: the saved message row.
    Errors: MessageError for unknown candidate or kind, over-long details, or when "shortlist"/"not_selected"
        is requested before the employer recorded the matching decision.
    If the LLM fails or writes something unsafe, a short fixed template is used instead.
    """
    candidate = get_row(conn, "candidates", candidate_id)
    if candidate is None:
        raise MessageError("not_found", "Candidate not found.")
    if kind not in KINDS:
        raise MessageError("bad_input", f"kind must be one of: {', '.join(KINDS)}.")
    if len(details) > MAX_DETAILS_CHARS:
        raise MessageError("bad_input", f"Details must be under {MAX_DETAILS_CHARS} characters.")
    if kind == "feedback" and candidate["status"] != "scored":
        raise MessageError("state", "The feedback note can be drafted once the interview is scored.")
    needed = REQUIRED_DECISION.get(kind)
    decisions = list_rows(conn, "decisions", candidate_id=candidate_id)
    if needed and (not decisions or decisions[-1]["decision"] != needed):
        raise MessageError("decision_needed", f"Record your '{needed}' decision first, then draft this message.")

    # Template messages (shortlist, not_selected, reminder, and schedule once a slot is booked) use compose_body,
    # which also honours the employer's own role template.
    if kind in TEMPLATE_TYPE and (kind != "schedule" or booking_text(conn, candidate_id)):
        message_id = insert_row(conn, "messages", {"candidate_id": candidate_id, "kind": kind,
                                                   "body": compose_body(conn, candidate_id, kind)})
        return get_row(conn, "messages", message_id)
    strengths, gaps = _strengths_and_gaps(conn, candidate_id)
    name = (get_identity(conn, candidate_id)["display_name"] or "").strip() or "there"
    if kind in TEMPLATE_KINDS:
        role_title = scorecard.load_plan(conn, candidate["role_id"])["title"]
        body = render_template(kind, name, role_title, strengths, gaps)
        message_id = insert_row(conn, "messages", {"candidate_id": candidate_id, "kind": kind, "body": body})
        return get_row(conn, "messages", message_id)
    payload = {"kind": kind, "role": scorecard.load_plan(conn, candidate["role_id"])["title"],
               "strengths": strengths, "gaps": gaps, "details": details.strip()}
    try:
        with traced_step("draft_message", kind=kind):
            body = call_llm(load_prompt("draft_message"),
                            [{"role": "user", "content": json.dumps(payload, ensure_ascii=False)}],
                            temperature=0.4, timeout=90).strip()
    except LLMError:
        body = ""
    # The name is added by code, so the LLM never sees it.
    body = body.replace("{name}", name) if _check_body(body) else \
        f"Hello {name},\n\n{FALLBACKS[kind]}\n\nBest wishes,\nthe hiring team"
    message_id = insert_row(conn, "messages", {"candidate_id": candidate_id, "kind": kind, "body": body})
    return get_row(conn, "messages", message_id)


def edit_message(conn: sqlite3.Connection, message_id: int, body: str) -> dict:
    """Replace a message's text. Editing always sets it back to draft, so it needs approval again."""
    message = get_row(conn, "messages", message_id)
    if message is None:
        raise MessageError("not_found", "Message not found.")
    if message["status"] == "sent":
        raise MessageError("state", "This message was already sent and cannot be changed.")
    body = (body or "").strip()
    if not body or len(body) > MAX_BODY_CHARS:
        raise MessageError("bad_input", f"The message must be 1 to {MAX_BODY_CHARS} characters.")
    update_row(conn, "messages", message_id, {"body": body, "status": "draft", "approved_by": None})
    return get_row(conn, "messages", message_id)


def approve_message(conn: sqlite3.Connection, message_id: int, by_human: str = "employer") -> dict:
    """Mark a draft approved by a person and record who approved it. Approval alone sends nothing: see send_message().
    Errors: MessageError not_found; state if the message was already sent."""
    message = get_row(conn, "messages", message_id)
    if message is None:
        raise MessageError("not_found", "Message not found.")
    if message["status"] == "sent":
        raise MessageError("state", "This message was already sent.")
    label = (by_human or "employer").strip()[:100] or "employer"
    update_row(conn, "messages", message_id, {"status": "approved", "approved_by": label})
    candidate = get_row(conn, "candidates", message["candidate_id"])
    audit.record(conn, actor="human", actor_label=label, action="message_approved",
                 role_id=candidate["role_id"] if candidate else None, candidate_id=message["candidate_id"],
                 entity_type="message", entity_id=message_id,
                 output={"message_id": message_id, "kind": message["kind"],
                         "body_hash": audit.hash_value(message["body"])})
    return get_row(conn, "messages", message_id)


def send_message(conn: sqlite3.Connection, message_id: int, by_human: str = "employer") -> dict:
    """Send an approved message: it appears in the candidate's inbox on their status page.
    Nothing is sent without a person's approval first, and the rules are checked again now: a shortlist message
    still needs a shortlist decision, a not_selected message a reject decision, a reminder a booked slot.
    Errors: MessageError not_found; state (not approved yet, already sent); decision_needed (the decision changed since the draft).
    """
    message = get_row(conn, "messages", message_id)
    if message is None:
        raise MessageError("not_found", "Message not found.")
    if message["status"] == "sent":
        raise MessageError("state", "This message was already sent.")
    if message["status"] != "approved" or not message["approved_by"]:
        raise MessageError("state", "A person must approve this message before it can be sent.")
    needed = REQUIRED_DECISION.get(message["kind"])
    decisions = list_rows(conn, "decisions", candidate_id=message["candidate_id"])
    if needed and (not decisions or decisions[-1]["decision"] != needed):
        raise MessageError("decision_needed", f"The '{needed}' decision is no longer the latest, so this message was not sent.")
    if message["kind"] == "reminder" and not booking_text(conn, message["candidate_id"]):
        raise MessageError("state", "The candidate has no booked interview, so this reminder was not sent.")
    label = (by_human or "employer").strip()[:100] or "employer"
    update_row(conn, "messages", message_id, {"status": "sent", "sent_at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    candidate = get_row(conn, "candidates", message["candidate_id"])
    audit.record(conn, actor="human", actor_label=label, action="message_sent", role_id=candidate["role_id"],
                 candidate_id=message["candidate_id"], entity_type="message", entity_id=message_id,
                 output={"message_id": message_id, "kind": message["kind"], "body_hash": audit.hash_value(message["body"])})
    return get_row(conn, "messages", message_id)


def awaiting_message(conn: sqlite3.Connection, candidate_id: int) -> bool:
    """True if the candidate has a decision but no approved message that answers it (so they may be left waiting).
    Input: candidate id.
    Output: False when there is no decision yet, or a matching approved message exists.
    """
    decisions = list_rows(conn, "decisions", candidate_id=candidate_id)
    if not decisions:
        return False
    answering = ANSWERS_DECISION[decisions[-1]["decision"]]
    return not any(m["status"] in ("approved", "sent") and m["kind"] in answering
                   for m in list_rows(conn, "messages", candidate_id=candidate_id))
