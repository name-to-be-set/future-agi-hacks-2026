# test_evals_new_checks.py
# Tests the two checks added to the eval runner: soft qualities have no numeric score, and the fairness twin
# sent identical text for both identities. Also that the new LLM steps are traced.
# It exists so the eval report can be trusted when it says PASS or FAIL for these rules.

from backend import assistant, calibration, fairness_twin
from backend.qualities import SOFT_QUALITIES
from db.database import create_role, get_connection, insert_row
from evals import checks, run_evals


def candidate_with(conn, scores):
    cid = insert_row(conn, "candidates", {"role_id": create_role(conn, "Intern")})
    for quality, value in scores.items():
        insert_row(conn, "scores", {"candidate_id": cid, "quality": quality, "score": value})
    return cid


def test_soft_check_passes_when_soft_qualities_have_no_number_or_only_none():
    conn = get_connection(":memory:")
    assert checks.check_soft_not_numeric(conn, candidate_with(conn, {"skill": 4.0, "honesty": None, "calm": None})) == []


def test_soft_check_fails_for_a_numeric_soft_score():
    conn = get_connection(":memory:")
    problems = checks.check_soft_not_numeric(conn, candidate_with(conn, {"skill": 4.0, "mindset": 3.0}))
    assert problems == ["mindset has a numeric score"] and "mindset" in SOFT_QUALITIES


def test_twin_ok_needs_equal_text_and_no_leaks():
    assert checks.twin_ok(None) is None
    assert checks.twin_ok({"payloads_equal": True, "leaks": []}) is True
    assert checks.twin_ok({"payloads_equal": False, "leaks": []}) is False
    assert checks.twin_ok({"payloads_equal": True, "leaks": ["Priya"]}) is False


def test_overall_reports_the_new_checks_and_marks_the_twin_as_not_run_by_default():
    conn = get_connection(":memory:")
    cid = candidate_with(conn, {"skill": 4.0})
    summary = run_evals.overall([], conn, [cid])
    assert summary["(d) honesty, mindset and calm have no numeric score"] == "PASS"
    assert summary["(e) fairness twin: same answers, different identity, same text to the scorer"] == "not run (use --twin)"


def test_overall_shows_pass_and_fail_for_the_twin():
    conn = get_connection(":memory:")
    key = "(e) fairness twin: same answers, different identity, same text to the scorer"
    assert run_evals.overall([], conn, [], fairness_twin.run_twin_test())[key] == "PASS"
    assert run_evals.overall([], conn, [], {"payloads_equal": False, "leaks": []})[key] == "FAIL"


def test_overall_fails_when_a_soft_quality_has_a_number():
    conn = get_connection(":memory:")
    cid = candidate_with(conn, {"honesty": 5.0})
    assert run_evals.overall([], conn, [cid])["(d) honesty, mindset and calm have no numeric score"] == "FAIL"


def test_the_new_llm_steps_are_traced():
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    assert 'traced_step("assistant_chat")' in (root / "backend" / "assistant.py").read_text(encoding="utf-8")
    assert 'traced_step("calibration_run"' in (root / "backend" / "calibration.py").read_text(encoding="utf-8")
    assert assistant.traced_step is calibration.traced_step
