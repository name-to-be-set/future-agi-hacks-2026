# bulk_messages.py
# Bulk sending of template messages (shortlist, not selected, scheduling, reminder) to a chosen list of candidates.
# It exists so an employer can message many people at once without surprises: they pick the exact list, see every
# message with its merge fields filled in, and confirm the recipient count. Rejected candidates are left out by default.

import sqlite3

from backend import audit, messages
from db.database import get_row, insert_row, list_rows

MAX_BULK = 200
BULK_KINDS = ("shortlist", "not_selected", "schedule", "reminder")


def _label(candidate_id: int) -> str:
    return f"Candidate #{candidate_id}"


def is_rejected(conn: sqlite3.Connection, candidate: dict) -> bool:
    """True if a person rejected the candidate (latest decision is reject) or moved them to Closed."""
    decisions = list_rows(conn, "decisions", candidate_id=candidate["id"])
    return candidate["stage"] == "closed" or bool(decisions and decisions[-1]["decision"] == "reject")


def _check_input(conn: sqlite3.Connection, role_id: int, candidate_ids, kind: str) -> list[int]:
    """Validate the request and return the unique candidate ids in the order given.
    Errors: MessageError (not_found: role; bad_input: kind, list empty, too long, or not whole numbers)."""
    if get_row(conn, "roles", role_id) is None:
        raise messages.MessageError("not_found", "Role not found.")
    if kind not in BULK_KINDS:
        raise messages.MessageError("bad_input", "kind must be one of: " + ", ".join(BULK_KINDS) + ".")
    if not isinstance(candidate_ids, list) or not candidate_ids:
        raise messages.MessageError("bad_input", "Select the exact candidates to message.")
    if len(candidate_ids) > MAX_BULK:
        raise messages.MessageError("bad_input", f"You can message at most {MAX_BULK} candidates at once.")
    if not all(isinstance(i, int) and not isinstance(i, bool) for i in candidate_ids):
        raise messages.MessageError("bad_input", "Candidate ids must be whole numbers.")
    return list(dict.fromkeys(candidate_ids))


def preview(conn: sqlite3.Connection, role_id: int, candidate_ids, kind: str, include_rejected: bool = False) -> dict:
    """Show exactly what would be sent, and to whom. Nothing is saved or sent.

    Output: {"kind", "recipients": [{candidate_id, label, subject, body}], "excluded": [{candidate_id, label, reason}],
    "recipient_count", "preview_hash", "include_rejected"}. The hash changes if any recipient or any word changes.
    Excluded: candidates of another role, rejected candidates (unless include_rejected is true; a not_selected
    message is the one kind that needs the reject decision), anyone whose message cannot be written (for example
    no matching decision, or no booked slot), and anyone who already got a message of this kind.
    """
    ids = _check_input(conn, role_id, candidate_ids, kind)
    template = messages.get_template(conn, role_id, messages.TEMPLATE_TYPE[kind])
    recipients, excluded = [], []
    for candidate_id in ids:
        candidate = get_row(conn, "candidates", candidate_id)
        if candidate is None or candidate["role_id"] != role_id:
            excluded.append({"candidate_id": candidate_id, "label": _label(candidate_id), "reason": "Not a candidate of this role."})
            continue
        if kind != "not_selected" and not include_rejected and is_rejected(conn, candidate):
            excluded.append({"candidate_id": candidate_id, "label": _label(candidate_id), "reason": "Rejected candidates are excluded by default."})
            continue
        if any(m["kind"] == kind and m["status"] == "sent" for m in list_rows(conn, "messages", candidate_id=candidate_id)):
            excluded.append({"candidate_id": candidate_id, "label": _label(candidate_id), "reason": "Already received this message."})
            continue
        try:
            body = messages.compose_body(conn, candidate_id, kind)
        except messages.MessageError as error:
            excluded.append({"candidate_id": candidate_id, "label": _label(candidate_id), "reason": str(error)})
            continue
        recipients.append({"candidate_id": candidate_id, "label": _label(candidate_id), "subject": template["subject"], "body": body})
    digest = audit.hash_value({"kind": kind, "recipients": [[r["candidate_id"], r["body"]] for r in recipients]})
    return {"role_id": role_id, "kind": kind, "recipients": recipients, "excluded": excluded,
            "recipient_count": len(recipients), "preview_hash": digest, "include_rejected": include_rejected}


def send(conn: sqlite3.Connection, role_id: int, candidate_ids, kind: str, confirm_count, preview_hash: str,
         by_human: str = "employer", include_rejected: bool = False) -> dict:
    """Send the previewed messages. A person must confirm the exact recipient count and the preview must be unchanged.

    Output: {"sent": [message ids], "count"}.
    Errors: MessageError (bad_input: the count does not match, or nothing to send; state: the preview changed since
    it was shown, so look at it again). Each message is approved by the named person, sent, and written to the audit log.
    """
    shown = preview(conn, role_id, candidate_ids, kind, include_rejected)
    if shown["recipient_count"] == 0:
        raise messages.MessageError("bad_input", "There is nobody to send to. Check the excluded list in the preview.")
    if isinstance(confirm_count, bool) or confirm_count != shown["recipient_count"]:
        raise messages.MessageError("bad_input", f"Type the recipient count to confirm: this will send to {shown['recipient_count']} people.")
    if preview_hash != shown["preview_hash"]:
        raise messages.MessageError("state", "The messages or recipients changed since you previewed them. Preview again.")
    label = (by_human or "employer").strip()[:100] or "employer"
    sent = []
    for recipient in shown["recipients"]:
        message_id = insert_row(conn, "messages", {"candidate_id": recipient["candidate_id"], "kind": kind, "body": recipient["body"]})
        messages.approve_message(conn, message_id, label)
        messages.send_message(conn, message_id, label)
        sent.append(message_id)
    audit.record(conn, actor="human", actor_label=label, action="bulk_send", role_id=role_id, entity_type="role",
                 entity_id=role_id, detail={"kind": kind, "count": len(sent), "include_rejected": include_rejected,
                                            "excluded": len(shown["excluded"])},
                 output={"sent": len(sent)})
    return {"sent": sent, "count": len(sent)}
