# demo_mode.py
# Demo mode: when DEMO_MODE=1 and the database does not exist yet, start from demo/demo.db,
# a database produced by a real run of evals/run_evals.py (10 scripted candidates, real scores).
# It exists so a live demo always has data to show, while the live interview still works.

import os
import shutil
from pathlib import Path

from backend.assistant import propose_times
from backend.deps import db_path
from backend.slots import create_slot
from db.database import get_connection, list_rows, update_row

DEMO_DB = Path(__file__).resolve().parent.parent / "demo" / "demo.db"


def demo_enabled() -> bool:
    """True if DEMO_MODE is set to 1, true, yes or on."""
    return os.environ.get("DEMO_MODE", "").strip().lower() in ("1", "true", "yes", "on")


def prepare_demo_database() -> bool:
    """Copy the demo database into place if demo mode is on and no database exists yet.

    Output: True if the demo data was copied. Existing data is never overwritten, so real roles and
    candidates are safe, and a missing demo file simply means nothing is seeded.
    """
    if not demo_enabled() or not DEMO_DB.exists():
        return False
    target = db_path()
    if target.exists() and target.stat().st_size > 0:
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(DEMO_DB, target)
    conn = get_connection(target)   # opening upgrades the old file to the current tables
    try:
        add_demo_extras(conn)
    finally:
        conn.close()
    return True


def add_demo_extras(conn) -> None:
    """Give the copied demo data what the newer pages need: a status token for each candidate (so the candidate
    status page can be opened as demo-<id>) and three future interview slots for each role (so booking can be tried).
    Slots are made at start-up because their dates must be in the future. Nothing is sent or decided."""
    for candidate in list_rows(conn, "candidates"):
        if not candidate["status_token"]:
            update_row(conn, "candidates", candidate["id"], {"status_token": f"demo-{candidate['id']}"})
    for role in list_rows(conn, "roles"):
        if not list_rows(conn, "interview_slots", role_id=role["id"]):
            for start, end in propose_times(3):
                create_slot(conn, role["id"], start, end, "Demo room", 2)
