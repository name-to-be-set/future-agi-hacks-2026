# test_soft_skills_report.py
# Tests that the candidate report shows honesty, mindset and calm as evidence summaries and flags as "ask about this".
# It exists so the employer page never shows a number for a soft quality.

import json

from backend.qualities import NUMERIC_QUALITIES
from db.database import insert_row
from tests.test_report import add_candidate, client, conn, role_id  # noqa: F401


def test_candidate_page_has_soft_skills_without_numbers_and_ask_about(conn, client, role_id):
    candidate = add_candidate(conn, role_id, skill=4, name="Asha Rao")
    insert_row(conn, "evidence", {"candidate_id": candidate, "quality": "honesty", "turn_no": 2,
                                  "quote": "I posted daily", "strength": "strong"})
    insert_row(conn, "flags", {"candidate_id": candidate, "type": "date_mismatch", "note": json.dumps({"note": "dates differ"})})
    body = client.get(f"/report/{role_id}/{candidate}").json()
    honesty = next(s for s in body["soft_skills"] if s["quality"] == "honesty")
    assert honesty["level"] == "partial" and honesty["evidence"][0]["turn_no"] == 2
    assert all("score" not in s for s in body["soft_skills"])
    assert {q["quality"] for q in body["qualities"]} <= set(NUMERIC_QUALITIES)
    assert body["ask_about"] and body["ask_about"][0]["type"] == "date_mismatch"
    assert "coverage" in body


def test_old_numeric_soft_rows_are_not_shown_as_scores(conn, client, role_id):
    candidate = add_candidate(conn, role_id, skill=4)
    insert_row(conn, "scores", {"candidate_id": candidate, "quality": "calm", "score": 3.0, "confidence": "high",
                                "reason": "old", "checker_status": "approved", "evidence_ids": "[]"})
    body = client.get(f"/report/{role_id}/{candidate}").json()
    assert "calm" not in {q["quality"] for q in body["qualities"]}


def test_pipeline_leaves_coverage_in_the_ranked_list(conn, client, role_id):
    add_candidate(conn, role_id, skill=4)
    first = client.get(f"/report/{role_id}").json()["candidates"][0]
    assert 0 < first["coverage"] <= 1 and first["final"] == 4.0

