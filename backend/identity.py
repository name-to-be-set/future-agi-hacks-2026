# identity.py
# The only place that reads or writes who a candidate is (name, contact, original resume).
# It exists so identity data stays in its own table, away from the redacted text the scorer reads.

import sqlite3


def save_identity(conn: sqlite3.Connection, candidate_id: int, display_name: str | None = None,
                  contact: str | None = None, original_text: str | None = None) -> None:
    """Create or update the identity row of one candidate.

    Input: candidate id and any of name, contact, original resume text. A value of None keeps the old value.
    Output: nothing. Errors: sqlite3.IntegrityError if the candidate does not exist.
    """
    conn.execute(
        "INSERT INTO candidate_identity (candidate_id, display_name, contact, original_text) VALUES (?, ?, ?, ?) "
        "ON CONFLICT(candidate_id) DO UPDATE SET "
        "display_name = COALESCE(excluded.display_name, display_name), "
        "contact = COALESCE(excluded.contact, contact), "
        "original_text = COALESCE(excluded.original_text, original_text)",
        (candidate_id, display_name, contact, original_text))
    conn.commit()


def get_identity(conn: sqlite3.Connection, candidate_id: int) -> dict:
    """Read the identity of one candidate.

    Output: {"display_name", "contact", "original_text"}. All three are None if nothing was saved.
    Only employer-facing code may call this. Scoring code must not.
    """
    row = conn.execute("SELECT display_name, contact, original_text FROM candidate_identity "
                       "WHERE candidate_id = ?", (candidate_id,)).fetchone()
    return dict(row) if row else {"display_name": None, "contact": None, "original_text": None}


def known_names(conn: sqlite3.Connection, candidate_id: int) -> list[str]:
    """Return the candidate's own name as a list (empty if none), to hide it in text sent to an LLM."""
    name = get_identity(conn, candidate_id)["display_name"]
    return [name] if name else []
