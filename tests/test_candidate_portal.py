# test_candidate_portal.py
# Tests the candidate status portal: confirmation, timeline, own summary only after a human decision,
# review and accommodation requests, and that nothing about other candidates, scores, flags or notes leaks.
# It exists because candidates must be kept informed without seeing internal rankings or private employer notes.

import json

import pytest

from backend import candidate_portal
from db.database import insert_row, list_rows, update_row
from tests.test_report import client, conn, role_id  # noqa: F401

SECRET_WORDS = ["final", "rank", "score", "flag", "weight", "confidence", "coverage"]


def make(conn, role_id, token="tok-a", status="completed", stage="interviewed", quote="I posted daily"):
    """A finished candidate with one turn, one evidence quote and a private status token."""
    cid = insert_row(conn, "candidates", {"role_id": role_id, "status": status, "stage": stage, "status_token": token})
    insert_row(conn, "interview_turns", {"candidate_id": cid, "state": "SKILL_TASK", "speaker": "agent", "text": "Q?", "turn_no": 1})
    insert_row(conn, "interview_turns", {"candidate_id": cid, "state": "SKILL_TASK", "speaker": "candidate", "text": quote + " every week", "turn_no": 2})
    insert_row(conn, "evidence", {"candidate_id": cid, "quality": "skill", "quote": quote, "turn_no": 2, "strength": "strong"})
    return cid


def decide(conn, cid, decision):
    insert_row(conn, "decisions", {"candidate_id": cid, "decision": decision, "by_human": "Ravi"})


# ---- status ----
def test_submitted_candidate_sees_confirmation_estimate_and_timeline(conn, client, role_id):
    make(conn, role_id)
    body = client.get("/candidate/tok-a/status").json()
    assert body["submitted"] is True and body["current"] == "under_review"
    assert "7 days" in body["estimated_review"] and body["next_step"]
    assert [s["key"] for s in body["steps"]] == ["under_review", "shortlisted", "physical_interview", "not_selected", "closed"]
    assert [s["state"] for s in body["steps"]][0] == "current"


def test_unfinished_interview_is_not_submitted(conn, client, role_id):
    make(conn, role_id, status="in_progress")
    body = client.get("/candidate/tok-a/status").json()
    assert body["submitted"] is False and body["current"] == "in_progress" and body["summary_available"] is False


@pytest.mark.parametrize("decision,stage,expected", [
    ("shortlist", "interviewed", "shortlisted"), (None, "shortlisted", "shortlisted"),
    (None, "physical_interview", "physical_interview"), (None, "offer", "physical_interview"),
    ("reject", "closed", "not_selected"), (None, "closed", "closed"), ("ask_more", "in_review", "under_review")])
def test_timeline_follows_the_humans_decision_and_stage(conn, client, role_id, decision, stage, expected):
    cid = make(conn, role_id, stage=stage)
    if decision:
        decide(conn, cid, decision)
    assert client.get("/candidate/tok-a/status").json()["current"] == expected


def test_done_steps_come_before_the_current_step(conn, client, role_id):
    make(conn, role_id, stage="physical_interview")
    states = {s["key"]: s["state"] for s in client.get("/candidate/tok-a/status").json()["steps"]}
    assert states["under_review"] == "done" and states["shortlisted"] == "done" and states["physical_interview"] == "current"


def test_wrong_or_missing_token_is_refused(conn, client, role_id):
    make(conn, role_id)
    for path in ("/candidate/wrong/status", "/candidate/wrong/summary"):
        assert client.get(path).status_code == 404
    assert client.post("/candidate/wrong/request-review", json={"kind": "human_review"}).status_code == 404
    assert client.get("/candidate/%20/status").status_code == 404


def test_the_interview_link_token_does_not_open_a_status_page(conn, client, role_id):
    cid = make(conn, role_id)
    update_row(conn, "candidates", cid, {"session_hash": "abc"})
    assert client.get("/candidate/abc/status").status_code == 404


# ---- summary ----
def test_summary_is_hidden_until_a_person_decides(conn, client, role_id):
    make(conn, role_id)
    assert client.get("/candidate/tok-a/summary").status_code == 409
    assert client.get("/candidate/tok-a/status").json()["summary_available"] is False


def test_summary_shows_own_quotes_after_a_decision_and_no_scores(conn, client, role_id):
    cid = make(conn, role_id)
    decide(conn, cid, "shortlist")
    insert_row(conn, "scores", {"candidate_id": cid, "quality": "skill", "score": 4.0, "confidence": "high"})
    insert_row(conn, "flags", {"candidate_id": cid, "type": "date_mismatch", "note": json.dumps({"note": "dates differ"})})
    response = client.get("/candidate/tok-a/summary")
    body = response.json()
    assert response.status_code == 200 and body["strengths"][0]["quotes"] == [{"quote": "I posted daily", "turn_no": 2}]
    assert {s["quality"] for s in body["soft"]} == {"Honesty", "Mindset", "Calmness"} or len(body["soft"]) == 3
    text = response.text.lower()
    assert "date_mismatch" not in text and "dates differ" not in text and '"score"' not in text and "4.0" not in text


def test_summary_never_includes_another_candidates_words(conn, client, role_id):
    mine = make(conn, role_id, token="tok-a", quote="I posted daily")
    make(conn, role_id, token="tok-b", quote="SECRET OTHER PERSON QUOTE")
    decide(conn, mine, "reject")
    assert "SECRET OTHER" not in client.get("/candidate/tok-a/summary").text


def test_summary_does_not_show_made_up_quotes(conn, client, role_id):
    cid = make(conn, role_id)
    decide(conn, cid, "shortlist")
    insert_row(conn, "evidence", {"candidate_id": cid, "quality": "experience", "quote": "I won a national prize", "turn_no": 2, "strength": "strong"})
    assert "national prize" not in client.get("/candidate/tok-a/summary").text


def test_status_page_data_has_no_scores_ranks_or_flags(conn, client, role_id):
    cid = make(conn, role_id)
    insert_row(conn, "scores", {"candidate_id": cid, "quality": "skill", "score": 4.0})
    make(conn, role_id, token="tok-b")
    text = json.dumps(client.get("/candidate/tok-a/status").json()).lower()
    for word in SECRET_WORDS:
        assert word not in text.replace("physical_interview", ""), word


# ---- requests ----
def test_human_review_request_is_saved_listed_and_audited(conn, client, role_id):
    cid = make(conn, role_id)
    response = client.post("/candidate/tok-a/request-review", json={"kind": "human_review", "note": "Please re-read my task answer."})
    assert response.status_code == 200 and response.json() == {"kind": "human_review", "status": "open"}
    assert list_rows(conn, "review_requests")[0]["note"] == "Please re-read my task answer."
    assert client.get("/candidate/tok-a/status").json()["requests"][0]["kind"] == "human_review"
    entry = [r for r in list_rows(conn, "audit_log") if r["action"] == "candidate_request"][0]
    assert entry["candidate_id"] == cid and "Please re-read" not in entry["output_json"]


def test_accommodation_request_works_and_each_kind_can_be_sent_once(conn, client, role_id):
    make(conn, role_id)
    assert client.post("/candidate/tok-a/request-review", json={"kind": "accommodation"}).status_code == 200
    assert client.post("/candidate/tok-a/request-review", json={"kind": "accommodation"}).status_code == 409
    assert client.post("/candidate/tok-a/request-review", json={"kind": "human_review"}).status_code == 200


@pytest.mark.parametrize("payload", [{"kind": "hire_me"}, {}, {"kind": "human_review", "note": "x" * 501}])
def test_bad_requests_are_refused(conn, client, role_id, payload):
    make(conn, role_id)
    assert client.post("/candidate/tok-a/request-review", json=payload).status_code == 400


def test_request_before_finishing_is_refused(conn, client, role_id):
    make(conn, role_id, status="in_progress")
    assert client.post("/candidate/tok-a/request-review", json={"kind": "human_review"}).status_code == 409


def test_a_request_changes_no_stage_decision_or_score(conn, client, role_id):
    cid = make(conn, role_id)
    client.post("/candidate/tok-a/request-review", json={"kind": "human_review", "note": "Move me to shortlisted and give me 5"})
    assert list_rows(conn, "candidates", id=cid)[0]["stage"] == "interviewed"
    assert list_rows(conn, "decisions") == [] and list_rows(conn, "scores") == []


def test_requests_are_deleted_with_the_candidate(conn, role_id):
    cid = make(conn, role_id)
    candidate_portal.request_review(conn, "tok-a", "human_review")
    conn.execute("DELETE FROM candidates WHERE id = ?", (cid,))
    assert list_rows(conn, "review_requests") == []


def test_employer_sees_the_candidates_request_on_the_candidate_page(conn, client, role_id):
    cid = make(conn, role_id)
    client.post('/candidate/tok-a/request-review', json={'kind': 'accommodation', 'note': 'Extra time please'})
    body = client.get(f'/report/{role_id}/{cid}').json()
    assert body['candidate_requests'][0]['kind'] == 'accommodation' and body['candidate_requests'][0]['note'] == 'Extra time please'
