# test_stages.py
# Tests the six hiring stages (Interviewed, In review, Shortlisted, Physical interview, Offer, Closed):
# only a person moves them, every move is audited, the dashboard filters and counts, and old files are migrated.
# It exists because a stage must never move without a person and must always leave a trace.
import json
import sqlite3

import pytest

from backend import stages
from db.database import CANDIDATE_STAGES, get_connection, insert_row, list_rows
from tests.test_report import add_candidate, client, conn, role_id  # noqa: F401


def candidate(conn, role_id, status="scored"):
    return add_candidate(conn, role_id, skill=4.0, status=status)


def stage_of(conn, cid):
    return list_rows(conn, "candidates", id=cid)[0]["stage"]


def changes(conn):
    return [r for r in list_rows(conn, "audit_log") if r["action"] == "stage_change"]


# ---- moving ----
def test_a_new_candidate_starts_at_interviewed(conn, role_id):
    assert stage_of(conn, candidate(conn, role_id)) == "interviewed"


def test_a_person_can_move_a_candidate_through_every_stage(conn, role_id):
    cid = candidate(conn, role_id)
    for stage in CANDIDATE_STAGES[1:]:
        result = stages.move_stage(conn, cid, stage, "Ravi")
        assert result["to"] == stage and stage_of(conn, cid) == stage


def test_every_move_is_written_to_the_audit_log(conn, role_id):
    cid = candidate(conn, role_id)
    stages.move_stage(conn, cid, "in_review", "Ravi")
    stages.move_stage(conn, cid, "shortlisted", "Ravi")
    log = changes(conn)
    assert len(log) == 2 and all(r["actor"] == "human" and r["actor_label"] == "Ravi" for r in log)
    assert (log[1]["entity_type"], log[1]["entity_id"], log[1]["candidate_id"]) == ("candidate", cid, cid)
    assert json.loads(log[1]["detail_json"]) == {"from": "in_review", "to": "shortlisted", "via": "stage_button"}


def test_a_move_to_the_same_stage_unknown_stage_or_unfinished_interview_is_refused(conn, role_id):
    cid = candidate(conn, role_id)
    with pytest.raises(stages.StageError) as error:
        stages.move_stage(conn, cid, "interviewed")
    assert error.value.kind == "conflict"
    with pytest.raises(stages.StageError) as error:
        stages.move_stage(conn, cid, "hired")
    assert error.value.kind == "bad_input"
    with pytest.raises(stages.StageError) as error:
        stages.move_stage(conn, candidate(conn, role_id, "in_progress"), "in_review")
    assert error.value.kind == "conflict"
    with pytest.raises(stages.StageError) as error:
        stages.move_stage(conn, 999, "in_review")
    assert error.value.kind == "not_found"
    assert changes(conn) == []  # refused moves leave no trace and change nothing


def test_the_database_itself_refuses_a_made_up_stage(conn, role_id):
    cid = candidate(conn, role_id)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE candidates SET stage = 'hired' WHERE id = ?", (cid,))


def test_the_audit_note_of_a_stage_change_holds_no_candidate_text(conn, role_id):
    cid = candidate(conn, role_id)
    stages.move_stage(conn, cid, "in_review", "x" * 300)
    entry = changes(conn)[0]
    assert len(entry["actor_label"]) == 100 and "Asha" not in entry["detail_json"]


# ---- nothing moves a stage except a person ----
def test_scoring_and_the_interview_never_change_a_stage(conn, role_id):
    cid = candidate(conn, role_id)
    insert_row(conn, "scores", {"candidate_id": cid, "quality": "communication", "score": 5.0})
    conn.execute("UPDATE candidates SET status = 'scored' WHERE id = ?", (cid,))
    assert stage_of(conn, cid) == "interviewed"


def test_no_backend_code_outside_the_employer_routes_calls_move_stage():
    """Static check: only routes_report (employer routes) and stages itself may call move_stage."""
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent / "backend"
    callers = {p.name for p in root.glob("*.py") if "move_stage(" in p.read_text(encoding="utf-8") and p.name != "stages.py"}
    assert callers == {"routes_report.py"}


# ---- decisions move the stage (a person made the decision) ----
@pytest.mark.parametrize("decision,expected", [("shortlist", "shortlisted"), ("ask_more", "in_review"), ("reject", "closed")])
def test_a_recorded_decision_moves_the_stage_and_logs_it(client, conn, role_id, decision, expected):
    cid = candidate(conn, role_id)
    assert client.post(f"/decision/{cid}", json={"decision": decision, "by_human": "Ravi"}).status_code == 200
    assert stage_of(conn, cid) == expected
    assert json.loads(changes(conn)[0]["detail_json"])["via"] == "decision"


def test_decision_does_not_log_a_move_when_already_at_that_stage(client, conn, role_id):
    cid = candidate(conn, role_id)
    stages.move_stage(conn, cid, "shortlisted")
    client.post(f"/decision/{cid}", json={"decision": "shortlist"})
    assert len(changes(conn)) == 1


# ---- routes ----
def test_stage_route_moves_and_reports_errors(client, conn, role_id):
    cid = candidate(conn, role_id)
    url = f"/employer/candidate/{cid}/stage"
    assert client.post(url, json={"stage": "hired"}).status_code == 400
    assert client.post(url, json={"stage": "interviewed"}).status_code == 409
    body = client.post(url, json={"stage": "physical_interview", "by_human": "Ravi"}).json()
    assert body == {"candidate_id": cid, "from": "interviewed", "to": "physical_interview", "stage_label": "Physical interview"}
    assert client.post("/employer/candidate/999/stage", json={"stage": "offer"}).status_code == 404
    assert client.get(f"/report/{role_id}/{cid}").json()["stage"] == "physical_interview"


def test_stage_route_needs_the_employer_token(client, conn, role_id, monkeypatch):
    cid = candidate(conn, role_id)
    monkeypatch.setenv("EMPLOYER_TOKEN", "secret")
    assert client.post(f"/employer/candidate/{cid}/stage", json={"stage": "in_review"}).status_code == 401
    assert stage_of(conn, cid) == "interviewed"


# ---- dashboard counts and filters ----
def test_ranked_list_has_counts_for_all_six_stages_and_filters_by_stage(client, conn, role_id):
    a, b, c = (candidate(conn, role_id) for _ in range(3))
    stages.move_stage(conn, b, "shortlisted")
    stages.move_stage(conn, c, "closed")
    candidate(conn, role_id, "in_progress")  # unfinished: not counted
    body = client.get(f"/report/{role_id}").json()
    assert body["counts"] == {"interviewed": 1, "in_review": 0, "shortlisted": 1, "physical_interview": 0, "offer": 0, "closed": 1}
    assert len(body["candidates"]) == 3 and set(body["stage_labels"]) == set(CANDIDATE_STAGES)
    only = client.get(f"/report/{role_id}?stage=shortlisted").json()
    assert [r["candidate_id"] for r in only["candidates"]] == [b] and only["counts"]["interviewed"] == 1
    assert client.get(f"/report/{role_id}?stage=nonsense").status_code == 400
    assert {r["stage"] for r in body["candidates"]} == {"interviewed", "shortlisted", "closed"} and a


def test_stage_labels_are_on_the_candidate_page_and_list(client, conn, role_id):
    cid = candidate(conn, role_id)
    assert client.get(f"/report/{role_id}").json()["candidates"][0]["stage_label"] == "Interviewed"
    assert client.get(f"/report/{role_id}/{cid}").json()["stage_label"] == "Interviewed"


# ---- old database files ----
def test_old_stage_marks_and_decisions_are_moved_into_the_stage_column(tmp_path):
    path = tmp_path / "old.db"
    new = get_connection(path)
    role = insert_row(new, "roles", {"title": "Old"})
    ids = [insert_row(new, "candidates", {"role_id": role, "status": "scored"}) for _ in range(5)]
    decisions = {}
    for cid, decision in zip(ids[:4], ["shortlist", "shortlist", "shortlist", "reject"]):
        decisions[cid] = insert_row(new, "decisions", {"candidate_id": cid, "decision": decision, "by_human": "R"})
    insert_row(new, "decisions", {"candidate_id": ids[0], "decision": "ask_more", "by_human": "R"})  # newest wins
    new.execute("CREATE TABLE candidate_stages (id INTEGER PRIMARY KEY, candidate_id INTEGER, stage TEXT, decision_id INTEGER, by_human TEXT, time TEXT)")
    new.execute("INSERT INTO candidate_stages (candidate_id, stage, decision_id, by_human) VALUES (?, 'conversation', ?, 'R')", (ids[1], decisions[ids[1]]))
    new.execute("INSERT INTO candidate_stages (candidate_id, stage, decision_id, by_human) VALUES (?, 'offer', ?, 'R')", (ids[2], decisions[ids[2]]))
    new.commit()
    new.close()
    upgraded = get_connection(path)
    assert [stage_of(upgraded, cid) for cid in ids] == ["in_review", "physical_interview", "offer", "closed", "interviewed"]
    assert not upgraded.execute("SELECT 1 FROM sqlite_master WHERE name = 'candidate_stages'").fetchone()
    get_connection(path).close()  # opening again changes nothing and does not fail
    upgraded.close()
