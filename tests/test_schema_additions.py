# test_schema_additions.py
# Checks the Phase 1 database additions: new tables, new columns, and upgrade of an old database file.
# It exists so later phases can trust the stage, slot, template and audit columns.

import sqlite3

import pytest

from db.database import CANDIDATE_STAGES, create_role, get_connection, insert_row, list_rows


@pytest.fixture
def conn():
    """A fresh in-memory database for each test."""
    connection = get_connection(":memory:")
    yield connection
    connection.close()


def columns(conn, table):
    """Return the column names of a table."""
    return [r["name"] for r in conn.execute(f"PRAGMA table_info({table})")]


def test_new_tables_exist(conn):
    names = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert {"calibration_runs", "interview_slots", "interview_bookings", "message_templates"} <= names


def test_new_columns_exist(conn):
    assert "stage" in columns(conn, "candidates")
    assert {"entity_type", "entity_id", "detail_json"} <= set(columns(conn, "audit_log"))
    assert {"approved_by", "sent_at"} <= set(columns(conn, "messages"))
    assert "retention_days" in columns(conn, "roles")


def test_new_candidate_starts_at_interviewed(conn):
    cid = insert_row(conn, "candidates", {"role_id": create_role(conn, "Intern")})
    assert list_rows(conn, "candidates", id=cid)[0]["stage"] == "interviewed"


def test_every_stage_value_is_accepted_and_others_refused(conn):
    cid = insert_row(conn, "candidates", {"role_id": create_role(conn, "Intern")})
    for stage in CANDIDATE_STAGES:
        conn.execute("UPDATE candidates SET stage = ? WHERE id = ?", (stage, cid))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE candidates SET stage = 'hired_by_robot' WHERE id = ?", (cid,))


def test_slot_cannot_be_overbooked(conn):
    role = create_role(conn, "Intern")
    slot = insert_row(conn, "interview_slots", {"role_id": role, "start_time": "2027-01-05T10:00",
                                                "end_time": "2027-01-05T10:30", "capacity": 1})
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE interview_slots SET booked_count = 2 WHERE id = ?", (slot,))
    with pytest.raises(sqlite3.IntegrityError):
        insert_row(conn, "interview_slots", {"role_id": role, "start_time": "a", "end_time": "b", "capacity": 0})


def test_booking_is_deleted_with_candidate(conn):
    role = create_role(conn, "Intern")
    cid = insert_row(conn, "candidates", {"role_id": role})
    slot = insert_row(conn, "interview_slots", {"role_id": role, "start_time": "a", "end_time": "b"})
    insert_row(conn, "interview_bookings", {"slot_id": slot, "candidate_id": cid})
    conn.execute("DELETE FROM candidates WHERE id = ?", (cid,))
    assert list_rows(conn, "interview_bookings") == []


def test_template_type_is_checked_and_calibration_run_is_stored(conn):
    role = create_role(conn, "Intern")
    insert_row(conn, "message_templates", {"role_id": role, "type": "reminder", "body": "Hi {name}"})
    with pytest.raises(sqlite3.IntegrityError):
        insert_row(conn, "message_templates", {"role_id": role, "type": "spam", "body": "x"})
    insert_row(conn, "calibration_runs", {"role_id": role, "results_json": "{}"})
    assert len(list_rows(conn, "calibration_runs")) == 1


def test_old_database_file_is_upgraded_and_keeps_its_rows(tmp_path):
    """An older file without the new columns gets them, and its rows survive."""
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.executescript("""
        CREATE TABLE roles (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL);
        CREATE TABLE candidates (id INTEGER PRIMARY KEY AUTOINCREMENT, role_id INTEGER NOT NULL);
        INSERT INTO roles (title) VALUES ('Old role');
        INSERT INTO candidates (role_id) VALUES (1);
    """)
    old.commit()
    old.close()
    upgraded = get_connection(path)
    row = list_rows(upgraded, "candidates")[0]
    assert row["stage"] == "interviewed" and "retention_days" in columns(upgraded, "roles")
    upgraded.close()


def test_audit_log_stays_append_only_with_new_columns(conn):
    conn.execute("INSERT INTO audit_log (actor, action, output_json, entity_type, entity_id, detail_json) "
                 "VALUES ('human', 'x', '{}', 'candidate', 1, '{}')")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE audit_log SET detail_json = 'changed'")
