# test_calibration.py
# Tests employer calibration: saving samples, exact gap numbers, "no score" handling, stored runs, routes, failures.
# It exists because this feature tells an employer whether to trust the agent's scores; a wrong gap would mislead.
# The scorer is replaced by a fake LLM, so no key or network is needed.
import json

import pytest

from backend import calibration
from backend.llm import LLMError
from backend.scoring import ScoreItem
from db.database import create_role, get_connection, insert_row, list_rows
from tests.test_report import client, conn, role_id  # noqa: F401


def fake_scorer(scores):
    """A scorer that returns the given scores in order (None = insufficient evidence)."""
    queue = list(scores)

    def run(plan, title, evidence):
        quality = next(iter(evidence))
        value = queue.pop(0)
        return [ScoreItem(quality=quality, score=value, confidence="medium", reason="Because [#1].", evidence_ids=[1])]
    return run


def add(conn, role_id, scores=None, label="Sample", answer="I posted daily and fixed the bug."):
    return calibration.add_sample(conn, role_id, label, answer, scores or {"skill": 3})


def add_three(conn, role_id, scores=None):
    return [add(conn, role_id, scores, label=f"S{n}") for n in range(3)]


# ---- adding samples ----
def test_add_sample_saves_scores_and_redacts(conn, role_id):
    row = add(conn, role_id, {"skill": 3.5, "communication": 4}, answer="Email me at ravi@example.com. I posted daily.")
    assert row["human_scores"] == {"skill": 3.5, "communication": 4.0}
    assert "ravi@example.com" not in row["answer_text"] and row["label"] == "Sample"


@pytest.mark.parametrize("label,answer,scores", [
    ("", "text", {"skill": 3}), ("x" * 61, "text", {"skill": 3}), ("L", "   ", {"skill": 3}),
    ("L", "x" * 3001, {"skill": 3}), ("L", "text", {}), ("L", "text", None), ("L", "text", {"nonsense": 3}),
    ("L", "text", {"honesty": 3}), ("L", "text", {"skill": 6}), ("L", "text", {"skill": -1}),
    ("L", "text", {"skill": 2.3}), ("L", "text", {"skill": "abc"}), ("L", "text", {"skill": None}),
    ("L", "text", {"skill": True})])
def test_bad_input_is_refused(conn, role_id, label, answer, scores):
    with pytest.raises(calibration.CalibrationError) as error:
        calibration.add_sample(conn, role_id, label, answer, scores)
    assert error.value.kind == "bad_input"


def test_unknown_role_and_sample_limit(conn, role_id):
    with pytest.raises(calibration.CalibrationError) as error:
        calibration.add_sample(conn, 999, "L", "text", {"skill": 3})
    assert error.value.kind == "not_found"
    for _ in range(calibration.MAX_SAMPLES):
        add(conn, role_id)
    with pytest.raises(calibration.CalibrationError) as error:
        add(conn, role_id)
    assert error.value.kind == "conflict"


def test_delete_sample_only_in_its_own_role(conn, role_id):
    sample = add(conn, role_id)
    other = create_role(conn, "Other")
    with pytest.raises(calibration.CalibrationError):
        calibration.delete_sample(conn, other, sample["id"])
    calibration.delete_sample(conn, role_id, sample["id"])
    assert list_rows(conn, "calibration_samples") == []
    with pytest.raises(calibration.CalibrationError):
        calibration.delete_sample(conn, role_id, sample["id"])


def test_samples_and_runs_are_deleted_with_the_role(conn, role_id, monkeypatch):
    add_three(conn, role_id)
    monkeypatch.setattr(calibration, "run_scorer", fake_scorer([3, 3, 3]))
    calibration.run_calibration(conn, role_id)
    conn.execute("DELETE FROM roles WHERE id = ?", (role_id,))
    assert list_rows(conn, "calibration_samples") == [] and list_rows(conn, "calibration_runs") == []


# ---- exact gap numbers ----
def test_gaps_are_exact_with_a_fake_llm(conn, role_id, monkeypatch):
    for label, human in (("A", 3), ("B", 4), ("C", 2)):
        add(conn, role_id, {"skill": human}, label=label)
    monkeypatch.setattr(calibration, "run_scorer", fake_scorer([3.5, 4, 3.5]))
    result = calibration.run_calibration(conn, role_id)
    assert [r["gap"] for r in result["rows"]] == [0.5, 0.0, 1.5]
    assert result["mean_abs_gap"] == 0.67 and result["mean_signed_gap"] == 0.67
    assert result["share_within_one"] == 0.67 and result["n_compared"] == 3 and result["verdict"] == "some_gap"


def test_gap_is_agent_minus_human_so_a_low_agent_gives_a_negative_gap(conn, role_id, monkeypatch):
    add_three(conn, role_id, {"skill": 4})
    monkeypatch.setattr(calibration, "run_scorer", fake_scorer([2, 2, 2]))
    result = calibration.run_calibration(conn, role_id)
    assert result["mean_signed_gap"] == -2.0 and result["mean_abs_gap"] == 2.0
    assert result["share_within_one"] == 0.0 and result["verdict"] == "far"


def test_one_sample_can_hold_several_qualities(conn, role_id, monkeypatch):
    add(conn, role_id, {"skill": 3, "communication": 4}, label="A")
    add(conn, role_id, {"skill": 2}, label="B")
    add(conn, role_id, {"experience": 5}, label="C")
    monkeypatch.setattr(calibration, "run_scorer", fake_scorer([3, 4, 2, 5]))
    result = calibration.run_calibration(conn, role_id)
    assert result["n_compared"] == 4 and result["mean_abs_gap"] == 0 and result["verdict"] == "close"


def test_close_agreement_is_close(conn, role_id, monkeypatch):
    for label, human in (("A", 3), ("B", 4), ("C", 2)):
        add(conn, role_id, {"skill": human}, label=label)
    monkeypatch.setattr(calibration, "run_scorer", fake_scorer([3.5, 4, 2]))
    result = calibration.run_calibration(conn, role_id)
    assert result["mean_abs_gap"] == 0.17 and result["verdict"] == "close" and result["share_within_one"] == 1.0


# ---- insufficient evidence is "no score", never zero ----
def test_insufficient_evidence_is_no_score_and_left_out_of_the_numbers(conn, role_id, monkeypatch):
    add_three(conn, role_id, {"skill": 3})
    add(conn, role_id, {"skill": 3}, label="S4")
    monkeypatch.setattr(calibration, "run_scorer", fake_scorer([3, None, 3, 3]))
    result = calibration.run_calibration(conn, role_id)
    no_score = result["rows"][1]
    assert no_score["agent"] is None and no_score["gap"] is None
    assert result["n_compared"] == 3 and result["n_no_score"] == 1 and result["mean_abs_gap"] == 0


def test_all_no_score_gives_no_numbers_and_too_few(conn, role_id, monkeypatch):
    add_three(conn, role_id)
    monkeypatch.setattr(calibration, "run_scorer", fake_scorer([None, None, None]))
    result = calibration.run_calibration(conn, role_id)
    assert result["mean_abs_gap"] is None and result["share_within_one"] is None
    assert result["verdict"] == "too_few" and result["n_no_score"] == 3


def test_scorer_returning_nothing_is_no_score(conn, role_id, monkeypatch):
    add_three(conn, role_id)
    monkeypatch.setattr(calibration, "run_scorer", lambda plan, title, evidence: [])
    result = calibration.run_calibration(conn, role_id)
    assert all(r["agent"] is None for r in result["rows"])


def test_compute_results_never_treats_none_as_zero():
    result = calibration.compute_results([{"quality": "skill", "human": 4, "agent": None},
                                          {"quality": "skill", "human": 4, "agent": 4}])
    assert result["mean_abs_gap"] == 0 and result["n_compared"] == 1 and result["rows"][0]["gap"] is None


# ---- running rules ----
def test_run_needs_three_samples_and_a_scorecard(conn, role_id):
    add(conn, role_id)
    add(conn, role_id)
    with pytest.raises(calibration.CalibrationError) as error:
        calibration.run_calibration(conn, role_id)
    assert error.value.kind == "conflict"
    bare = create_role(conn, "No scorecard")
    for n in range(3):
        add(conn, bare, label=f"S{n}")
    with pytest.raises(calibration.CalibrationError) as error:
        calibration.run_calibration(conn, bare)
    assert "scorecard" in str(error.value)


def test_llm_failure_saves_no_run(conn, role_id, monkeypatch):
    add_three(conn, role_id)

    def down(plan, title, evidence):
        raise LLMError("down")
    monkeypatch.setattr(calibration, "run_scorer", down)
    with pytest.raises(LLMError):
        calibration.run_calibration(conn, role_id)
    assert list_rows(conn, "calibration_runs") == []


def test_run_is_stored_and_latest_results_read_it_back(conn, role_id, monkeypatch):
    assert calibration.latest_results(conn, role_id) is None
    add_three(conn, role_id)
    monkeypatch.setattr(calibration, "run_scorer", fake_scorer([3, 3, 3]))
    ran = calibration.run_calibration(conn, role_id)
    stored = json.loads(list_rows(conn, "calibration_runs")[0]["results_json"])
    assert stored["mean_abs_gap"] == 0 and calibration.latest_results(conn, role_id)["run_id"] == ran["run_id"]


def test_run_writes_an_audit_row_without_free_text(conn, role_id, monkeypatch):
    add_three(conn, role_id)
    monkeypatch.setattr(calibration, "run_scorer", fake_scorer([3, 3, 3]))
    calibration.run_calibration(conn, role_id)
    assert [r["action"] for r in list_rows(conn, "audit_log")] == ["calibration_run"]


def test_calibration_never_changes_real_candidates(conn, role_id, monkeypatch):
    real = insert_row(conn, "candidates", {"role_id": role_id})
    insert_row(conn, "scores", {"candidate_id": real, "quality": "skill", "score": 4.0})
    add_three(conn, role_id)
    monkeypatch.setattr(calibration, "run_scorer", fake_scorer([1, 1, 1]))
    calibration.run_calibration(conn, role_id)
    assert [(r["quality"], r["score"]) for r in list_rows(conn, "scores")] == [("skill", 4.0)]


# ---- old database files ----
def test_old_single_quality_rows_are_converted(tmp_path):
    path = tmp_path / "old.db"
    import sqlite3
    old = sqlite3.connect(path)
    old.executescript("""
        CREATE TABLE roles (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL);
        INSERT INTO roles (title) VALUES ('Old');
        CREATE TABLE calibration_samples (id INTEGER PRIMARY KEY AUTOINCREMENT, role_id INTEGER NOT NULL,
            quality TEXT NOT NULL, answer_text TEXT NOT NULL, human_score REAL NOT NULL, agent_score REAL,
            agent_reason TEXT, scored INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        INSERT INTO calibration_samples (role_id, quality, answer_text, human_score) VALUES (1, 'skill', 'I fixed it', 3.5);
    """)
    old.commit()
    old.close()
    upgraded = get_connection(path)
    assert calibration.list_samples(upgraded, 1)[0]["human_scores"] == {"skill": 3.5}
    get_connection(path).close()  # a second open must not fail
    upgraded.close()


# ---- routes ----
BASE = "/employer/calibration"


def test_routes_add_list_run_results_delete(client, role_id, monkeypatch):
    for n in range(3):
        body = {"label": f"S{n}", "answer_text": "I fixed it.", "human_scores": {"skill": 4}}
        sample = client.post(f"{BASE}/{role_id}/samples", json=body).json()
    assert sample["human_scores"] == {"skill": 4.0}
    listed = client.get(f"{BASE}/{role_id}/samples").json()
    assert len(listed["samples"]) == 3 and listed["max_samples"] == 5
    assert client.get(f"{BASE}/{role_id}/results").json() == {"results": None}
    monkeypatch.setattr(calibration, "run_scorer", fake_scorer([4, None, 3]))
    ran = client.post(f"{BASE}/{role_id}/run").json()
    assert ran["n_compared"] == 2 and ran["n_no_score"] == 1 and ran["mean_abs_gap"] == 0.5
    assert client.get(f"{BASE}/{role_id}/results").json()["results"]["run_id"] == ran["run_id"]
    assert client.delete(f"{BASE}/{role_id}/samples/{sample['id']}").json() == {"deleted": True}
    assert len(client.get(f"{BASE}/{role_id}/samples").json()["samples"]) == 2


def test_routes_error_codes(client, role_id, monkeypatch):
    assert client.get(f"{BASE}/999/samples").status_code == 404
    assert client.get(f"{BASE}/999/results").status_code == 404
    bad = {"label": "L", "answer_text": "", "human_scores": {"skill": 3}}
    assert client.post(f"{BASE}/{role_id}/samples", json=bad).status_code == 400
    assert client.post(f"{BASE}/{role_id}/run").status_code == 409
    assert client.delete(f"{BASE}/{role_id}/samples/999").status_code == 404
    for n in range(3):
        client.post(f"{BASE}/{role_id}/samples", json={"label": f"S{n}", "answer_text": "x", "human_scores": {"skill": 3}})

    def down(plan, title, evidence):
        raise LLMError("down")
    monkeypatch.setattr(calibration, "run_scorer", down)
    response = client.post(f"{BASE}/{role_id}/run")
    assert response.status_code == 502 and "down" not in response.text


def test_routes_need_the_employer_token(client, role_id, monkeypatch):
    monkeypatch.setenv("EMPLOYER_TOKEN", "secret")
    assert client.get(f"{BASE}/{role_id}/samples").status_code == 401
    assert client.get(f"{BASE}/{role_id}/samples", headers={"X-Employer-Token": "secret"}).status_code == 200


# ---- the page ----
def test_page_asks_for_a_scorecard_before_the_run_button_works():
    """Without a scorecard the run answers 409 on the click, so the page must say so before it happens."""
    from pathlib import Path
    source = (Path(__file__).resolve().parent.parent / "frontend" / "calibration.html").read_text(encoding="utf-8")
    assert "/employer/brief/" in source   # the page asks the server whether this role has a scorecard
    assert 'id="run-note"' in source      # and explains the missing piece next to the button
    assert "updateRunState" in source
