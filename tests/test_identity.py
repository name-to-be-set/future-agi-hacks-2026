# test_identity.py
# Tests that identity data (name, contact, original resume) lives in its own table and never reaches the scorer.
# It exists to protect the blind-scoring rule: the scorer sees only redacted text and quotes.

import json
import sqlite3

import pytest

from backend import identity, scoring
from backend.redaction import save_candidate_text
from backend.scoring import CheckResult, ScoreItem, ScoreResult
from db.database import get_connection, insert_row, list_rows
from tests.test_scoring import cid, conn, ids  # noqa: F401  (fixtures: a candidate with transcript and evidence)

# Unusual name on purpose: only the "known name" rule can remove it, no pattern would guess it.
NAME = "Zorro Quillfeather"
EMAIL = "zorro.q@example.com"
PHONE = "+91 98765 43210"
COLLEGE = "Sunrise Institute of Technology"
IDENTITY_STRINGS = [NAME, "Zorro", "Quillfeather", EMAIL, PHONE, COLLEGE, "Sunrise"]


def test_identity_is_saved_and_read_back(conn):
    candidate = insert_row(conn, "candidates", {"role_id": insert_role(conn)})
    identity.save_identity(conn, candidate, NAME, EMAIL, "my resume")
    assert identity.get_identity(conn, candidate) == {"display_name": NAME, "contact": EMAIL, "original_text": "my resume"}


def test_saving_one_field_keeps_the_others(conn):
    candidate = insert_row(conn, "candidates", {"role_id": insert_role(conn)})
    identity.save_identity(conn, candidate, NAME, EMAIL)
    identity.save_identity(conn, candidate, original_text="resume")
    assert identity.get_identity(conn, candidate)["display_name"] == NAME


def test_candidate_without_identity_returns_empty_values(conn):
    assert identity.get_identity(conn, 999) == {"display_name": None, "contact": None, "original_text": None}
    assert identity.known_names(conn, 999) == []


def test_identity_for_missing_candidate_is_refused(conn):
    with pytest.raises(sqlite3.IntegrityError):
        identity.save_identity(conn, 999, NAME)


def test_candidates_table_holds_no_identity_columns(conn):
    columns = {r["name"] for r in conn.execute("PRAGMA table_info(candidates)")}
    assert not {"display_name", "contact", "original_text"} & columns


def test_identity_is_deleted_with_the_candidate(conn):
    candidate = insert_row(conn, "candidates", {"role_id": insert_role(conn)})
    identity.save_identity(conn, candidate, NAME)
    conn.execute("DELETE FROM candidates WHERE id = ?", (candidate,))
    assert list_rows(conn, "candidate_identity") == []


def test_old_file_with_identity_columns_is_moved_and_columns_dropped(tmp_path):
    """An older database kept the name inside candidates. Opening it must copy the data, then drop the columns."""
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.executescript("""
        CREATE TABLE roles (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL);
        CREATE TABLE candidates (id INTEGER PRIMARY KEY AUTOINCREMENT, role_id INTEGER NOT NULL,
            redacted_text TEXT, original_text TEXT, display_name TEXT, contact TEXT);
        INSERT INTO roles (title) VALUES ('Old');
        INSERT INTO candidates (role_id, redacted_text, original_text, display_name, contact)
            VALUES (1, 'clean', 'Zorro original', 'Zorro', 'z@example.com');
    """)
    old.commit()
    old.close()
    upgraded = get_connection(path)
    assert identity.get_identity(upgraded, 1) == {"display_name": "Zorro", "contact": "z@example.com",
                                                  "original_text": "Zorro original"}
    columns = {r["name"] for r in upgraded.execute("PRAGMA table_info(candidates)")}
    assert not {"display_name", "contact", "original_text"} & columns
    assert list_rows(upgraded, "candidates")[0]["redacted_text"] == "clean"
    get_connection(path).close()  # opening a second time must not fail
    upgraded.close()


def test_save_candidate_text_puts_original_in_identity_and_redacted_with_candidate(conn):
    candidate = insert_row(conn, "candidates", {"role_id": insert_role(conn)})
    save_candidate_text(conn, candidate, f"{NAME}\nI studied at {COLLEGE}. Mail {EMAIL} or call {PHONE}.")
    stored = list_rows(conn, "candidates")[0]["redacted_text"]
    assert not any(secret in stored for secret in IDENTITY_STRINGS)
    assert NAME in identity.get_identity(conn, candidate)["original_text"]


def test_identity_text_never_reaches_the_scorer_or_checker(conn, cid, monkeypatch):  # noqa: F811
    """Everything sent to the scorer and checker is captured and searched for identity text."""
    # The candidate says their name, college, email and phone in the interview. Only the name is "known".
    identity.save_identity(conn, cid, NAME, EMAIL)
    leaky = f"My name is {NAME}, I studied at {COLLEGE}, email {EMAIL}, phone {PHONE}. I posted daily"
    insert_row(conn, "interview_turns", {"candidate_id": cid, "state": "SKILL_TASK", "speaker": "candidate",
                                         "text": leaky, "turn_no": 6})
    # One quote copies the identity words (it must be dropped); one is clean.
    insert_row(conn, "evidence", {"candidate_id": cid, "quality": "skill", "turn_no": 6,
                                  "quote": f"My name is {NAME}, I studied at {COLLEGE}", "strength": "strong"})
    insert_row(conn, "evidence", {"candidate_id": cid, "quality": "skill", "turn_no": 6,
                                  "quote": "I posted daily", "strength": "medium"})

    sent = []

    def spy(system, messages, schema, **kw):
        sent.append(system + json.dumps(messages, ensure_ascii=False))
        if schema is ScoreResult:
            return ScoreResult(scores=[ScoreItem(quality="skill", score="INSUFFICIENT EVIDENCE", reason="thin")])
        return CheckResult(checks=[])

    monkeypatch.setattr(scoring, "call_llm_json", spy)
    scoring.score_candidate(conn, cid)

    everything = "\n".join(sent)
    assert sent, "the scorer was never called, so the test proves nothing"
    assert "I posted daily" in everything  # the clean quote did get through
    assert not any(secret in everything for secret in IDENTITY_STRINGS)


def insert_role(conn) -> int:
    """A minimal role to attach candidates to."""
    return insert_row(conn, "roles", {"title": "Intern"})
