# test_fairness_twin.py
# Tests the fairness twin check: the same answers under two different names and colleges must score the same,
# and the test must FAIL if identity text ever reaches the scorer.
# It exists so a future change that leaks identity is caught by a red test.

from backend import fairness_twin, interview, scoring
from backend.fairness_twin import ANSWER_SET, TWIN_A, TWIN_B, format_table, run_twin_test


def test_twins_get_identical_scores_and_nothing_leaks():
    result = run_twin_test()
    assert result["identical"] and result["payloads_equal"]
    assert result["leaks"] == []
    assert any(row["a"][0] is not None for row in result["rows"])  # the test really scored something


def test_identity_words_are_in_the_transcript_but_not_sent_to_the_scorer():
    """Proves the test is meaningful: the twins DO state their name and college in the interview."""
    conn = fairness_twin.get_connection(":memory:")
    from backend.demo import create_demo_role
    candidate = fairness_twin.build_candidate(conn, create_demo_role(conn), TWIN_A, ANSWER_SET)
    first_answer = fairness_twin.list_rows(conn, "interview_turns", candidate_id=candidate)[1]["text"]
    assert TWIN_A["name"] in first_answer and TWIN_A["college"] in first_answer
    sent = fairness_twin.score_twin(TWIN_A, ANSWER_SET, fairness_twin.fake_llm)["sent"]
    assert fairness_twin.leaked_words(TWIN_A, sent) == []


def add_identity_quote(monkeypatch):
    """Make every twin also carry an evidence quote that copies its own college sentence."""
    real_build = fairness_twin.build_candidate

    def build_with_identity_quote(conn, role_id, who, answers):
        candidate = real_build(conn, role_id, who, answers)
        fairness_twin.insert_row(conn, "evidence", {"candidate_id": candidate, "quality": "communication",
                                                    "quote": f"I studied at {who['college']}", "turn_no": 2,
                                                    "strength": "strong"})
        return candidate

    monkeypatch.setattr(fairness_twin, "build_candidate", build_with_identity_quote)


def test_identity_quote_is_dropped_so_twins_still_match(monkeypatch):
    add_identity_quote(monkeypatch)
    result = run_twin_test()
    assert result["leaks"] == [] and result["identical"]


def test_the_twin_test_fails_if_identity_reaches_the_scorer(monkeypatch):
    """Break the guard on purpose (the scorer gets raw turns). The check must report leaks and FAIL."""
    add_identity_quote(monkeypatch)
    monkeypatch.setattr(scoring, "redacted_turns", lambda conn, cand: interview._turns(conn, cand["id"]))
    result = run_twin_test()
    assert result["leaks"] and not result["payloads_equal"]
    assert format_table(result).endswith("FAIL")

def test_unequal_scores_are_reported_as_fail():
    result = {"rows": [{"quality": "skill", "a": (4.0, "high"), "b": (3.0, "high"), "same": False}],
              "identical": False, "leaks": [], "payloads_equal": True}
    assert format_table(result).endswith("FAIL") and "NO" in format_table(result)


def test_no_score_is_shown_as_no_score_not_zero():
    result = {"rows": [{"quality": "calm", "a": (None, None), "b": (None, None), "same": True}],
              "identical": True, "leaks": [], "payloads_equal": True}
    table = format_table(result)
    assert "no score" in table and "| 0" not in table


def test_leaks_make_the_table_say_fail():
    result = {"rows": [], "identical": True, "leaks": ["Priya"], "payloads_equal": True}
    assert format_table(result).endswith("FAIL")


def test_command_line_saves_the_table(tmp_path):
    out = tmp_path / "twin.md"
    assert fairness_twin.main(["--out", str(out)]) == 0
    assert out.read_text(encoding="utf-8").strip().endswith("PASS")
    assert TWIN_B["name"] in out.read_text(encoding="utf-8")

