# test_demo_mode_extras.py
# Tests that demo mode upgrades the copied demo database: status tokens for the candidates and future slots,
# without overwriting existing data. It exists so the live demo can show the candidate status page and booking.

from datetime import datetime

from backend import demo_mode
from db.database import get_connection, list_rows


def test_demo_copy_gets_status_tokens_and_future_slots(tmp_path, monkeypatch):
    target = tmp_path / "hiring.db"
    monkeypatch.setenv("DEMO_MODE", "1")
    monkeypatch.setenv("HIRING_DB_PATH", str(target))
    assert demo_mode.prepare_demo_database() is True
    conn = get_connection(target)
    candidates = list_rows(conn, "candidates")
    assert candidates and all(c["status_token"] == f"demo-{c['id']}" for c in candidates)
    slots = list_rows(conn, "interview_slots")
    assert len(slots) == 3 * len(list_rows(conn, "roles"))
    assert all(datetime.fromisoformat(s["start_time"]) > datetime.now() for s in slots)
    assert all(c["stage"] in ("interviewed", "in_review", "shortlisted", "physical_interview", "offer", "closed") for c in candidates)
    conn.close()


def test_an_existing_database_is_never_touched(tmp_path, monkeypatch):
    target = tmp_path / "hiring.db"
    get_connection(target).close()
    monkeypatch.setenv("DEMO_MODE", "1")
    monkeypatch.setenv("HIRING_DB_PATH", str(target))
    assert demo_mode.prepare_demo_database() is False


def test_extras_do_not_replace_tokens_or_double_the_slots(tmp_path, monkeypatch):
    target = tmp_path / "hiring.db"
    monkeypatch.setenv("DEMO_MODE", "1")
    monkeypatch.setenv("HIRING_DB_PATH", str(target))
    demo_mode.prepare_demo_database()
    conn = get_connection(target)
    before = ([c["status_token"] for c in list_rows(conn, "candidates")], len(list_rows(conn, "interview_slots")))
    demo_mode.add_demo_extras(conn)
    assert ([c["status_token"] for c in list_rows(conn, "candidates")], len(list_rows(conn, "interview_slots"))) == before
    conn.close()


def test_demo_data_shows_soft_qualities_as_evidence_not_numbers(tmp_path, monkeypatch):
    from backend import scoring
    target = tmp_path / "hiring.db"
    monkeypatch.setenv("DEMO_MODE", "1")
    monkeypatch.setenv("HIRING_DB_PATH", str(target))
    demo_mode.prepare_demo_database()
    conn = get_connection(target)
    first = list_rows(conn, "candidates")[0]["id"]
    assert {s["level"] for s in scoring.soft_summaries(conn, first)} <= {"sufficient", "partial", "insufficient"}
    conn.close()
