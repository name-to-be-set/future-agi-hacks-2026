# test_soft_skills.py
# Tests that honesty, mindset and calm are shown as evidence summaries (sufficient / partial / insufficient)
# with quotes and turn numbers, never as 0-5 scores, and that coverage counts them while the final score does not.
# It exists because soft qualities must not be turned into numbers that look more precise than the evidence.

import json

import pytest

from backend import review, scoring
from backend.qualities import NUMERIC_QUALITIES, SOFT_QUALITIES
from backend.scoring import CheckResult, ScoreResult, soft_summary, summarize
from db.database import insert_row, list_rows
from tests.test_scoring import cid, conn  # noqa: F401


def row(quote, turn, strength="strong"):
    return {"quote": quote, "turn_no": turn, "strength": strength}


# ---- the three levels ----
def test_two_quotes_with_a_strong_one_is_sufficient():
    result = soft_summary("honesty", [row("I told them the truth", 8), row("I admitted the mistake", 4, "medium")])
    assert result["level"] == "sufficient" and "turn(s) 4, 8" in result["reason"]
    assert [e["turn_no"] for e in result["evidence"]] == [4, 8]  # sorted by turn, quotes attached


def test_one_quote_or_only_weak_quotes_is_partial():
    assert soft_summary("mindset", [row("I asked for feedback", 4)])["level"] == "partial"
    assert soft_summary("mindset", [row("a", 2, "weak"), row("b", 3, "medium")])["level"] == "partial"


def test_no_quotes_is_insufficient_and_has_no_number():
    result = soft_summary("calm", [])
    assert result["level"] == "insufficient" and result["evidence"] == []
    assert "score" not in result and "not a bad result" in result["reason"]


def test_every_summary_has_a_short_reason_quotes_and_turn_numbers():
    result = soft_summary("honesty", [row("I told them the truth", 8)])
    assert result["reason"] and result["evidence"][0] == {"quote": "I told them the truth", "turn_no": 8, "strength": "strong"}


# ---- the scorer never gets soft qualities ----
def test_the_scorer_is_never_asked_about_soft_qualities(conn, cid, monkeypatch):
    for quality in SOFT_QUALITIES:
        insert_row(conn, "evidence", {"candidate_id": cid, "quality": quality, "turn_no": 2,
                                              "quote": "posted four times every week", "strength": "strong"})
    asked = []

    def spy(system, messages, schema, **kwargs):
        if schema is ScoreResult:
            asked.extend(json.loads(messages[0]["content"])["qualities"])
        return ScoreResult(scores=[]) if schema is ScoreResult else CheckResult(checks=[])

    monkeypatch.setattr(scoring, "call_llm_json", spy)
    scoring.score_candidate(conn, cid)
    assert asked and not set(asked) & set(SOFT_QUALITIES)
    saved = {r["quality"] for r in list_rows(conn, "scores", candidate_id=cid)}
    assert saved == set(NUMERIC_QUALITIES)  # no score row (not even an empty one) for soft qualities


def test_soft_summaries_only_count_real_quotes(conn, cid):
    insert_row(conn, "evidence", {"candidate_id": cid, "quality": "mindset", "turn_no": 2,
                                          "quote": "I won the national award for leadership", "strength": "strong"})
    insert_row(conn, "evidence", {"candidate_id": cid, "quality": "calm", "turn_no": 4,
                                          "quote": "told the team early", "strength": "strong"})
    levels = scoring.soft_levels(conn, cid)
    assert levels == {"honesty": "insufficient", "mindset": "insufficient", "calm": "partial"}


# ---- final score and coverage ----
WEIGHTS = {"skill": 40, "experience": 20, "honesty": 20, "mindset": 10, "calm": 10}


def score(quality, value):
    return {"quality": quality, "score": value, "confidence": "high"}


def test_soft_qualities_never_change_the_final_score():
    scores = [score("skill", 4.0), score("experience", 2.0)]
    plain = summarize(scores, WEIGHTS)
    with_soft = summarize(scores, WEIGHTS, {"honesty": "sufficient", "mindset": "sufficient", "calm": "sufficient"})
    assert plain["final"] == with_soft["final"] == 3.33


def test_an_old_numeric_score_for_a_soft_quality_is_ignored_in_the_final():
    result = summarize([score("skill", 4.0), score("honesty", 1.0)], WEIGHTS)
    assert result["final"] == 4.0


def test_coverage_counts_numeric_scores_and_soft_evidence():
    scores = [score("skill", 4.0), score("experience", 2.0)]
    assert summarize(scores, WEIGHTS)["coverage"] == 0.6  # 60 of 100 points of the scorecard
    soft = {"honesty": "partial", "mindset": "insufficient", "calm": "sufficient"}
    assert summarize(scores, WEIGHTS, soft)["coverage"] == 0.9  # + honesty 20 + calm 10


def test_insufficient_soft_quality_adds_no_coverage_and_is_not_a_zero():
    scores = [score("skill", 4.0)]
    assert summarize(scores, WEIGHTS, {"honesty": "insufficient"})["coverage"] == 0.4


def test_only_soft_evidence_gives_coverage_but_no_final_score():
    result = summarize([], WEIGHTS, {"honesty": "sufficient"})
    assert result["final"] is None and result["coverage"] == 0.2


# ---- review queue ----
def test_soft_must_have_asks_a_person_only_when_there_is_no_evidence():
    summary = {"final": 4.0}
    scores = [{"quality": "skill", "score": 4.0, "confidence": "high", "checker_status": "approved"}]
    missing = review.review_reasons(scores, summary, 2.5, ["honesty"], 0, {"honesty": "insufficient"})
    assert missing == ["must_have_missing:honesty"]
    assert review.review_reasons(scores, summary, 2.5, ["honesty"], 0, {"honesty": "partial"}) == []
    assert review.review_reasons(scores, summary, 2.5, ["honesty"], 0, {"honesty": "sufficient"}) == []



