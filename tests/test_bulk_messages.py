# test_bulk_messages.py
# Tests bulk messaging: the exact list the employer selects, a preview with merge fields filled in, the recipient
# count confirmation, and that rejected candidates are left out unless the employer explicitly overrides.
# It exists because a bulk send cannot be undone, so every step before it must be checked.

from datetime import datetime

import pytest

from backend import bulk_messages, messages, slots
from backend.identity import save_identity
from db.database import get_row, insert_row, list_rows
from tests.test_report import client, conn, role_id  # noqa: F401

NOW = datetime(2027, 3, 1, 9, 0)


def person(conn, role_id, name, decision="shortlist", stage="shortlisted"):
    cid = insert_row(conn, "candidates", {"role_id": role_id, "status": "scored", "stage": stage})
    save_identity(conn, cid, name)
    if decision:
        insert_row(conn, "decisions", {"candidate_id": cid, "decision": decision, "by_human": "Ravi"})
    return cid


def with_booking(conn, role_id, cid):
    slot = slots.create_slot(conn, role_id, "2027-03-05T10:00", "2027-03-05T10:30", "Room 4", 50, now=NOW)
    slots.book(conn, get_row(conn, "candidates", cid), slot["id"], now=NOW)


def sent_count(conn):
    return len([m for m in list_rows(conn, "messages") if m["status"] == "sent"])


# ---- preview ----
def test_preview_fills_merge_fields_for_each_chosen_candidate(conn, role_id):
    a, b = person(conn, role_id, "Asha Rao"), person(conn, role_id, "Meera Iyer")
    shown = bulk_messages.preview(conn, role_id, [a, b], "shortlist")
    assert shown["recipient_count"] == 2 and shown["excluded"] == []
    assert [r["label"] for r in shown["recipients"]] == [f"Candidate #{a}", f"Candidate #{b}"]
    assert "Hello Asha Rao" in shown["recipients"][0]["body"] and "Hello Meera Iyer" in shown["recipients"][1]["body"]
    assert "{" not in shown["recipients"][0]["body"]  # no unfilled merge field is left behind
    assert shown["recipients"][0]["subject"] and shown["preview_hash"]


def test_preview_saves_and_sends_nothing(conn, role_id):
    a = person(conn, role_id, "Asha Rao")
    bulk_messages.preview(conn, role_id, [a], "shortlist")
    assert list_rows(conn, "messages") == []


def test_the_scheduling_preview_fills_in_the_booked_time(conn, role_id):
    a = person(conn, role_id, "Asha Rao")
    with_booking(conn, role_id, a)  # the booking also makes a confirmation draft; the preview does not depend on it
    shown = bulk_messages.preview(conn, role_id, [a], "reminder")
    assert "Friday 05 March 2027, 10:00 to 10:30, at Room 4" in shown["recipients"][0]["body"]


# ---- exclusions ----
def test_rejected_candidates_are_excluded_by_default(conn, role_id):
    kept = person(conn, role_id, "Asha Rao")
    rejected = person(conn, role_id, "Meera Iyer", decision="reject", stage="closed")
    with_booking(conn, role_id, kept)
    shown = bulk_messages.preview(conn, role_id, [kept, rejected], "reminder")
    assert [r["candidate_id"] for r in shown["recipients"]] == [kept]
    assert shown["excluded"] == [{"candidate_id": rejected, "label": f"Candidate #{rejected}",
                                  "reason": "Rejected candidates are excluded by default."}]


def test_rejected_candidates_can_be_included_only_by_an_explicit_override(conn, role_id):
    rejected = person(conn, role_id, "Meera Iyer", decision="reject", stage="closed")
    with_booking_row = slots.create_slot(conn, role_id, "2027-03-05T10:00", "2027-03-05T10:30", "Room 4", 5, now=NOW)
    conn.execute("UPDATE candidates SET stage = 'shortlisted' WHERE id = ?", (rejected,))   # booked while shortlisted
    slots.book(conn, get_row(conn, "candidates", rejected), with_booking_row["id"], now=NOW)
    conn.execute("UPDATE candidates SET stage = 'closed' WHERE id = ?", (rejected,))        # rejected afterwards
    assert bulk_messages.preview(conn, role_id, [rejected], "reminder")["recipient_count"] == 0
    assert bulk_messages.preview(conn, role_id, [rejected], "reminder", include_rejected=True)["recipient_count"] == 1


def test_a_closed_stage_counts_as_rejected_even_without_a_decision(conn, role_id):
    closed = person(conn, role_id, "Meera Iyer", decision=None, stage="closed")
    assert bulk_messages.is_rejected(conn, get_row(conn, "candidates", closed)) is True


def test_not_selected_goes_only_to_candidates_a_person_rejected(conn, role_id):
    rejected = person(conn, role_id, "Meera Iyer", decision="reject", stage="closed")
    shortlisted = person(conn, role_id, "Asha Rao")
    shown = bulk_messages.preview(conn, role_id, [rejected, shortlisted], "not_selected")
    assert [r["candidate_id"] for r in shown["recipients"]] == [rejected]
    assert "reject" in shown["excluded"][0]["reason"]


def test_candidates_without_the_matching_decision_or_booking_are_excluded_with_a_reason(conn, role_id):
    undecided = person(conn, role_id, "Asha Rao", decision=None, stage="interviewed")
    shown = bulk_messages.preview(conn, role_id, [undecided], "shortlist")
    assert shown["recipient_count"] == 0 and "decision" in shown["excluded"][0]["reason"]
    assert "not booked" in bulk_messages.preview(conn, role_id, [undecided], "reminder")["excluded"][0]["reason"]


def test_candidates_of_another_role_and_unknown_ids_are_excluded(conn, role_id):
    other_role = insert_row(conn, "roles", {"title": "Other"})
    stranger = person(conn, other_role, "Stranger")
    shown = bulk_messages.preview(conn, role_id, [stranger, 9999], "shortlist")
    assert shown["recipient_count"] == 0 and len(shown["excluded"]) == 2


def test_duplicates_in_the_list_are_counted_once(conn, role_id):
    a = person(conn, role_id, "Asha Rao")
    assert bulk_messages.preview(conn, role_id, [a, a, a], "shortlist")["recipient_count"] == 1


@pytest.mark.parametrize("ids,kind", [([], "shortlist"), (None, "shortlist"), ("1", "shortlist"), ([1], "thank_you"),
                                      ([1.5], "shortlist"), ([True], "shortlist"), (list(range(1, 202)), "shortlist")])
def test_bad_requests_are_refused(conn, role_id, ids, kind):
    with pytest.raises(messages.MessageError) as error:
        bulk_messages.preview(conn, role_id, ids, kind)
    assert error.value.kind == "bad_input"


# ---- sending ----
def test_send_needs_the_right_count_and_an_unchanged_preview(conn, role_id):
    a, b = person(conn, role_id, "Asha Rao"), person(conn, role_id, "Meera Iyer")
    shown = bulk_messages.preview(conn, role_id, [a, b], "shortlist")
    for wrong in (0, 1, 3, "2", None, True):
        with pytest.raises(messages.MessageError) as error:
            bulk_messages.send(conn, role_id, [a, b], "shortlist", wrong, shown["preview_hash"], "Ravi")
        assert error.value.kind == "bad_input"
    with pytest.raises(messages.MessageError) as error:
        bulk_messages.send(conn, role_id, [a, b], "shortlist", 2, "0000000000000000", "Ravi")
    assert error.value.kind == "state" and sent_count(conn) == 0


def test_send_after_a_change_since_the_preview_is_refused(conn, role_id):
    a, b = person(conn, role_id, "Asha Rao"), person(conn, role_id, "Meera Iyer")
    shown = bulk_messages.preview(conn, role_id, [a, b], "shortlist")
    insert_row(conn, "decisions", {"candidate_id": b, "decision": "reject", "by_human": "Ravi"})   # a person changed their mind
    with pytest.raises(messages.MessageError):
        bulk_messages.send(conn, role_id, [a, b], "shortlist", shown["recipient_count"], shown["preview_hash"], "Ravi")
    assert sent_count(conn) == 0


def test_a_confirmed_bulk_send_approves_sends_and_audits_every_message(conn, role_id):
    a, b = person(conn, role_id, "Asha Rao"), person(conn, role_id, "Meera Iyer")
    shown = bulk_messages.preview(conn, role_id, [a, b], "shortlist")
    result = bulk_messages.send(conn, role_id, [a, b], "shortlist", 2, shown["preview_hash"], "Ravi")
    assert result["count"] == 2 and sent_count(conn) == 2
    assert all(m["approved_by"] == "Ravi" and m["sent_at"] for m in list_rows(conn, "messages"))
    log = [r["action"] for r in list_rows(conn, "audit_log")]
    assert log.count("message_approved") == 2 and log.count("message_sent") == 2 and log.count("bulk_send") == 1
    bulk = [r for r in list_rows(conn, "audit_log") if r["action"] == "bulk_send"][0]
    assert bulk["entity_type"] == "role" and bulk["actor_label"] == "Ravi" and '"count": 2' in bulk["detail_json"]


def test_a_second_bulk_send_skips_people_who_already_got_the_message(conn, role_id):
    a, b = person(conn, role_id, "Asha Rao"), person(conn, role_id, "Meera Iyer")
    first = bulk_messages.preview(conn, role_id, [a], "shortlist")
    bulk_messages.send(conn, role_id, [a], "shortlist", 1, first["preview_hash"], "Ravi")
    again = bulk_messages.preview(conn, role_id, [a, b], "shortlist")
    assert [r["candidate_id"] for r in again["recipients"]] == [b]
    assert again["excluded"][0]["reason"] == "Already received this message."


def test_sending_to_nobody_is_refused(conn, role_id):
    rejected = person(conn, role_id, "Meera Iyer", decision="reject", stage="closed")
    shown = bulk_messages.preview(conn, role_id, [rejected], "shortlist")
    with pytest.raises(messages.MessageError):
        bulk_messages.send(conn, role_id, [rejected], "shortlist", 0, shown["preview_hash"], "Ravi")


def test_rejected_candidates_get_nothing_in_a_shortlist_bulk_send(conn, role_id):
    ok = person(conn, role_id, "Asha Rao")
    rejected = person(conn, role_id, "Meera Iyer", decision="reject", stage="closed")
    shown = bulk_messages.preview(conn, role_id, [ok, rejected], "shortlist")
    bulk_messages.send(conn, role_id, [ok, rejected], "shortlist", shown["recipient_count"], shown["preview_hash"], "Ravi")
    assert [m["candidate_id"] for m in list_rows(conn, "messages")] == [ok]


# ---- routes ----
def test_bulk_routes_preview_and_send_with_confirmation(client, conn, role_id):
    a, b = person(conn, role_id, "Asha Rao"), person(conn, role_id, "Meera Iyer")
    request = {"role_id": role_id, "candidate_ids": [a, b], "kind": "shortlist"}
    shown = client.post("/message/bulk/preview", json=request)
    assert shown.status_code == 200 and shown.json()["recipient_count"] == 2
    bad = client.post("/message/bulk/send", json={**request, "confirm_count": 1, "preview_hash": shown.json()["preview_hash"]})
    assert bad.status_code == 400 and sent_count(conn) == 0
    stale = client.post("/message/bulk/send", json={**request, "confirm_count": 2, "preview_hash": "x"})
    assert stale.status_code == 409
    good = client.post("/message/bulk/send", json={**request, "confirm_count": 2, "preview_hash": shown.json()["preview_hash"], "by_human": "Ravi"})
    assert good.status_code == 200 and good.json()["count"] == 2 and sent_count(conn) == 2


def test_bulk_route_error_codes(client, conn, role_id):
    assert client.post("/message/bulk/preview", json={"role_id": 999, "candidate_ids": [1], "kind": "shortlist"}).status_code == 404
    assert client.post("/message/bulk/preview", json={"role_id": role_id, "candidate_ids": [], "kind": "shortlist"}).status_code == 400
    assert client.post("/message/bulk/preview", json={"role_id": role_id, "candidate_ids": [1], "kind": "nope"}).status_code == 400
