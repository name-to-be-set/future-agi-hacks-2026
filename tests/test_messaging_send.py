# test_messaging_send.py
# Tests message templates, scheduling and reminder drafts, human approval before sending, the candidate inbox,
# and that approvals and sends appear in the audit log.
# It exists because nothing may reach a candidate unless a person approved it, and every send must leave a trace.

import json
from datetime import datetime

import pytest

from backend import messages, slots
from backend.identity import save_identity
from db.database import get_row, insert_row, list_rows
from tests.test_report import client, conn, role_id  # noqa: F401

NOW = datetime(2027, 3, 1, 9, 0)


def person(conn, role_id, token="tok", decision="shortlist", stage="shortlisted", name="Asha Rao"):
    """A finished candidate with a name, a human decision and a status token."""
    cid = insert_row(conn, "candidates", {"role_id": role_id, "status": "scored", "stage": stage, "status_token": token})
    save_identity(conn, cid, name)
    if decision:
        insert_row(conn, "decisions", {"candidate_id": cid, "decision": decision, "by_human": "Ravi"})
    return cid


def booked(conn, role_id, cid, location="Room 4"):
    slot = slots.create_slot(conn, role_id, "2027-03-05T10:00", "2027-03-05T10:30", location, 5, now=NOW)
    return slots.book(conn, get_row(conn, "candidates", cid), slot["id"], now=NOW)


def actions(conn):
    return [r["action"] for r in list_rows(conn, "audit_log")]


# ---- templates ----
def test_all_four_templates_exist_with_built_in_text(conn, role_id):
    types = {t: messages.get_template(conn, role_id, t) for t in ("shortlist", "not_selected", "scheduling", "reminder")}
    assert all(t["body"] and t["subject"] and t["custom"] is False for t in types.values())
    assert "{slot}" in types["scheduling"]["body"] and "{slot}" in types["reminder"]["body"]


def test_employer_template_is_saved_and_used_in_drafts(conn, role_id):
    cid = person(conn, role_id)
    messages.save_template(conn, role_id, "shortlist", "Good news", "Hi {name}, you are through for {role}. {timeline}")
    body = messages.draft_message(conn, cid, "shortlist")["body"]
    assert body.startswith("Hi Asha Rao, you are through for") and "within 7 days" in body
    assert messages.get_template(conn, role_id, "shortlist")["custom"] is True


@pytest.mark.parametrize("body", ["Hello {nickname}", "", "x" * 1501, "You scored 4 points", "Please tell us your religion"])
def test_bad_templates_are_refused(conn, role_id, body):
    with pytest.raises(messages.MessageError) as error:
        messages.save_template(conn, role_id, "shortlist", "s", body)
    assert error.value.kind == "bad_input"


def test_unknown_template_type_and_role_are_refused(conn, role_id):
    with pytest.raises(messages.MessageError):
        messages.save_template(conn, role_id, "spam", "s", "Hi {name}")
    with pytest.raises(messages.MessageError) as error:
        messages.save_template(conn, 999, "shortlist", "s", "Hi {name}")
    assert error.value.kind == "not_found"


def test_saving_a_template_twice_keeps_one_row(conn, role_id):
    messages.save_template(conn, role_id, "reminder", "s", "First {name}")
    messages.save_template(conn, role_id, "reminder", "s", "Second {name}")
    assert [r["body"] for r in list_rows(conn, "message_templates")] == ["Second {name}"]


# ---- scheduling and reminder drafts ----
def test_booking_creates_a_confirmation_draft_that_is_not_sent(conn, role_id):
    cid = person(conn, role_id)
    result = booked(conn, role_id, cid)
    draft = [m for m in list_rows(conn, "messages", candidate_id=cid)][0]
    assert result["confirmation_draft_id"] == draft["id"] and draft["status"] == "draft" and draft["sent_at"] is None
    assert "Friday 05 March 2027, 10:00 to 10:30, at Room 4" in draft["body"] and draft["kind"] == "schedule"


def test_reminder_needs_a_booked_slot_then_drafts_with_the_time(conn, role_id):
    cid = person(conn, role_id)
    with pytest.raises(messages.MessageError) as error:
        messages.draft_message(conn, cid, "reminder")
    assert error.value.kind == "state"
    booked(conn, role_id, cid)
    reminder = messages.draft_message(conn, cid, "reminder")
    assert reminder["status"] == "draft" and "reminder" in reminder["body"].lower() and "Room 4" in reminder["body"]


# ---- approval before sending ----
def test_a_draft_cannot_be_sent(conn, role_id):
    cid = person(conn, role_id)
    draft = messages.draft_message(conn, cid, "shortlist")
    with pytest.raises(messages.MessageError) as error:
        messages.send_message(conn, draft["id"], "Ravi")
    assert "approve" in str(error.value) and list_rows(conn, "messages")[0]["status"] == "draft"


def test_approve_records_who_then_send_marks_it_sent(conn, role_id):
    cid = person(conn, role_id)
    draft = messages.draft_message(conn, cid, "shortlist")
    approved = messages.approve_message(conn, draft["id"], "Ravi")
    assert approved["status"] == "approved" and approved["approved_by"] == "Ravi"
    sent = messages.send_message(conn, draft["id"], "Ravi")
    assert sent["status"] == "sent" and sent["sent_at"]
    with pytest.raises(messages.MessageError):
        messages.send_message(conn, draft["id"], "Ravi")       # no double send
    with pytest.raises(messages.MessageError):
        messages.edit_message(conn, draft["id"], "changed")    # a sent message is final


def test_editing_an_approved_message_needs_approval_again(conn, role_id):
    cid = person(conn, role_id)
    draft = messages.draft_message(conn, cid, "shortlist")
    messages.approve_message(conn, draft["id"], "Ravi")
    edited = messages.edit_message(conn, draft["id"], "Hello, a new text.")
    assert edited["status"] == "draft" and edited["approved_by"] is None
    with pytest.raises(messages.MessageError):
        messages.send_message(conn, draft["id"], "Ravi")


def test_send_checks_the_decision_again(conn, role_id):
    cid = person(conn, role_id)
    draft = messages.draft_message(conn, cid, "shortlist")
    messages.approve_message(conn, draft["id"], "Ravi")
    insert_row(conn, "decisions", {"candidate_id": cid, "decision": "reject", "by_human": "Ravi"})  # the person changed their mind
    with pytest.raises(messages.MessageError) as error:
        messages.send_message(conn, draft["id"], "Ravi")
    assert error.value.kind == "decision_needed" and list_rows(conn, "messages")[0]["status"] == "approved"


def test_not_selected_cannot_even_be_drafted_without_a_reject_decision(conn, role_id):
    cid = person(conn, role_id, decision="shortlist")
    with pytest.raises(messages.MessageError) as error:
        messages.draft_message(conn, cid, "not_selected")
    assert error.value.kind == "decision_needed"


def test_a_message_never_contains_scores_or_ranks(conn, role_id):
    cid = person(conn, role_id, decision="reject", stage="closed")
    insert_row(conn, "scores", {"candidate_id": cid, "quality": "skill", "score": 1.0, "confidence": "low"})
    body = messages.draft_message(conn, cid, "not_selected")["body"].lower()
    assert "1.0" not in body and "rank" not in body and "score" not in body


# ---- audit ----
def test_approval_and_send_appear_in_the_audit_log_without_the_text(conn, role_id):
    cid = person(conn, role_id)
    draft = messages.draft_message(conn, cid, "shortlist")
    messages.approve_message(conn, draft["id"], "Ravi")
    messages.send_message(conn, draft["id"], "Ravi")
    log = [r for r in list_rows(conn, "audit_log") if r["action"] in ("message_approved", "message_sent")]
    assert [r["action"] for r in log] == ["message_approved", "message_sent"]
    assert all(r["actor"] == "human" and r["actor_label"] == "Ravi" and r["entity_type"] == "message" for r in log)
    assert all("Asha" not in r["output_json"] and json.loads(r["output_json"])["body_hash"] for r in log)


# ---- candidate inbox ----
def test_candidate_sees_only_sent_messages(conn, client, role_id):
    cid = person(conn, role_id)
    first = messages.draft_message(conn, cid, "shortlist")
    assert client.get("/candidate/tok/status").json()["messages"] == []   # a draft is invisible
    messages.approve_message(conn, first["id"], "Ravi")
    assert client.get("/candidate/tok/status").json()["messages"] == []   # approved but not sent: still invisible
    messages.send_message(conn, first["id"], "Ravi")
    inbox = client.get("/candidate/tok/status").json()["messages"]
    assert len(inbox) == 1 and inbox[0]["kind"] == "shortlist" and "Asha Rao" in inbox[0]["body"]


# ---- routes ----
def test_routes_draft_approve_send(client, conn, role_id):
    cid = person(conn, role_id)
    message = client.post(f"/message/{cid}/draft", json={"type": "shortlist"}).json()
    assert message["status"] == "draft"
    assert client.post(f"/message/{cid}/send", json={"message_id": message["id"]}).status_code == 409
    assert client.post(f"/message/item/{message['id']}/approve", json={"by_human": "Ravi"}).json()["approved_by"] == "Ravi"
    assert client.post(f"/message/{cid}/send", json={"message_id": message["id"], "by_human": "Ravi"}).json()["status"] == "sent"
    assert client.post(f"/message/{cid}/send", json={"message_id": 999}).status_code == 404


def test_a_message_of_another_candidate_cannot_be_sent_through_this_route(client, conn, role_id):
    one, two = person(conn, role_id, "a"), person(conn, role_id, "b")
    message = messages.draft_message(conn, two, "shortlist")
    messages.approve_message(conn, message["id"], "Ravi")
    assert client.post(f"/message/{one}/send", json={"message_id": message["id"]}).status_code == 404
    assert list_rows(conn, "messages")[0]["status"] == "approved"


def test_template_routes_list_save_and_refuse(client, role_id):
    assert len(client.get(f"/message/templates/{role_id}").json()["templates"]) == 4
    ok = client.put(f"/message/templates/{role_id}/reminder", json={"subject": "Hi", "body": "See you, {name}. {slot}"})
    assert ok.status_code == 200 and ok.json()["custom"] is True
    assert client.put(f"/message/templates/{role_id}/reminder", json={"body": "{bad}"}).status_code == 400
    assert client.put(f"/message/templates/{role_id}/other", json={"body": "x"}).status_code == 400


def test_message_routes_need_the_employer_token(client, conn, role_id, monkeypatch):
    cid = person(conn, role_id)
    monkeypatch.setenv("EMPLOYER_TOKEN", "secret")
    assert client.post(f"/message/{cid}/send", json={"message_id": 1}).status_code == 401
    assert client.post("/message/bulk/preview", json={}).status_code == 401

