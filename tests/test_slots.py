# test_slots.py
# Tests physical interview slots: publishing with date checks, capacity that can never be exceeded,
# only shortlisted candidates booking, candidates seeing only their own data, and audit rows.
# It exists because scheduling mistakes (past dates, double booking, wrong people booking) are easy to make.

from datetime import datetime, timedelta

import pytest

from backend import slots
from db.database import get_row, insert_row, list_rows
from tests.test_report import client, conn, role_id  # noqa: F401

NOW = datetime(2027, 3, 1, 9, 0)
FUTURE = "2027-03-05T10:00"
FUTURE_END = "2027-03-05T10:30"


def slot(conn, role_id, start=FUTURE, end=FUTURE_END, capacity=1, location="Room 4"):
    return slots.create_slot(conn, role_id, start, end, location, capacity, now=NOW)


def person(conn, role_id, token, stage="shortlisted"):
    cid = insert_row(conn, "candidates", {"role_id": role_id, "status": "scored", "stage": stage, "status_token": token})
    return get_row(conn, "candidates", cid)


# ---- publishing and date checks ----
def test_publish_saves_a_slot_and_audits_it(conn, role_id):
    row = slot(conn, role_id, capacity=3)
    assert row["capacity"] == 3 and row["booked_count"] == 0 and row["start_time"] == FUTURE and row["location"] == "Room 4"
    assert [r["action"] for r in list_rows(conn, "audit_log")] == ["slot_published"]


@pytest.mark.parametrize("start,end", [
    ("2027-03-05T11:00", "2027-03-05T10:00"),   # ends before it starts
    ("2027-03-05T10:00", "2027-03-05T10:00"),   # zero length
    ("2027-02-28T10:00", "2027-02-28T10:30"),   # in the past
    ("2027-03-01T08:59", "2027-03-01T10:00"),   # just before "now"
    ("not a date", "2027-03-05T10:00"), ("2027-03-05T10:00", ""), (None, None)])
def test_wrong_dates_are_refused(conn, role_id, start, end):
    with pytest.raises(slots.SlotError) as error:
        slots.create_slot(conn, role_id, start, end, "x", 1, now=NOW)
    assert error.value.kind == "bad_input"
    assert list_rows(conn, "interview_slots") == []


@pytest.mark.parametrize("capacity", [0, -1, 51, 1.5, "3", True, None])
def test_bad_capacity_is_refused(conn, role_id, capacity):
    with pytest.raises(slots.SlotError):
        slots.create_slot(conn, role_id, FUTURE, FUTURE_END, "x", capacity, now=NOW)


def test_long_location_and_missing_role_are_refused(conn, role_id):
    with pytest.raises(slots.SlotError):
        slots.create_slot(conn, role_id, FUTURE, FUTURE_END, "x" * 201, 1, now=NOW)
    with pytest.raises(slots.SlotError) as error:
        slots.create_slot(conn, 999, FUTURE, FUTURE_END, "x", 1, now=NOW)
    assert error.value.kind == "not_found"


# ---- booking rules ----
def test_a_shortlisted_candidate_can_book_and_the_count_goes_up(conn, role_id):
    row = slot(conn, role_id, capacity=2)
    booking = slots.book(conn, person(conn, role_id, "a"), row["id"], now=NOW)
    assert booking["status"] == "booked" and booking["start_time"] == FUTURE
    assert list_rows(conn, "interview_slots")[0]["booked_count"] == 1
    assert "slot_booked" in [r["action"] for r in list_rows(conn, "audit_log")]


@pytest.mark.parametrize("stage", ["interviewed", "in_review", "offer", "closed"])
def test_candidates_who_are_not_shortlisted_cannot_book(conn, role_id, stage):
    row = slot(conn, role_id)
    with pytest.raises(slots.SlotError) as error:
        slots.book(conn, person(conn, role_id, "a", stage), row["id"], now=NOW)
    assert error.value.kind == "forbidden" and list_rows(conn, "interview_bookings") == []


def test_a_slot_can_never_be_over_booked(conn, role_id):
    row = slot(conn, role_id, capacity=2)
    for token in ("a", "b"):
        slots.book(conn, person(conn, role_id, token), row["id"], now=NOW)
    with pytest.raises(slots.SlotError) as error:
        slots.book(conn, person(conn, role_id, "c"), row["id"], now=NOW)
    assert error.value.kind == "conflict" and "full" in str(error.value)
    assert list_rows(conn, "interview_slots")[0]["booked_count"] == 2 and len(list_rows(conn, "interview_bookings")) == 2


def test_the_database_blocks_over_booking_even_if_the_code_were_skipped(conn, role_id):
    row = slot(conn, role_id, capacity=1)
    import sqlite3
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE interview_slots SET booked_count = 2 WHERE id = ?", (row["id"],))


def test_one_booking_per_candidate(conn, role_id):
    first, second = slot(conn, role_id), slot(conn, role_id, "2027-03-06T10:00", "2027-03-06T10:30")
    me = person(conn, role_id, "a")
    slots.book(conn, me, first["id"], now=NOW)
    with pytest.raises(slots.SlotError) as error:
        slots.book(conn, me, second["id"], now=NOW)
    assert error.value.kind == "conflict" and list_rows(conn, "interview_slots")[1]["booked_count"] == 0


def test_a_slot_that_already_started_or_belongs_to_another_role_cannot_be_booked(conn, role_id):
    started = slot(conn, role_id)
    with pytest.raises(slots.SlotError):
        slots.book(conn, person(conn, role_id, "a"), started["id"], now=datetime(2027, 3, 5, 10, 0))
    other_role = insert_row(conn, "roles", {"title": "Other"})
    foreign = slots.create_slot(conn, other_role, FUTURE, FUTURE_END, "x", 1, now=NOW)
    with pytest.raises(slots.SlotError) as error:
        slots.book(conn, person(conn, role_id, "b"), foreign["id"], now=NOW)
    assert error.value.kind == "not_found"
    with pytest.raises(slots.SlotError):
        slots.book(conn, person(conn, role_id, "c"), 999, now=NOW)


def test_booking_changes_no_stage_and_sends_nothing(conn, role_id):
    row = slot(conn, role_id)
    me = person(conn, role_id, "a")
    slots.book(conn, me, row["id"], now=NOW)
    assert list_rows(conn, "candidates")[0]["stage"] == "shortlisted"
    assert [r for r in list_rows(conn, "messages") if r.get("status") == "approved"] == []


def test_bookings_are_deleted_with_the_candidate(conn, role_id):
    row = slot(conn, role_id)
    me = person(conn, role_id, "a")
    slots.book(conn, me, row["id"], now=NOW)
    conn.execute("DELETE FROM candidates WHERE id = ?", (me["id"],))
    assert list_rows(conn, "interview_bookings") == []


# ---- what a candidate sees ----
def test_candidate_sees_only_free_future_slots_and_no_other_candidates(conn, role_id):
    full = slot(conn, role_id, capacity=1)
    open_slot = slot(conn, role_id, "2027-03-06T10:00", "2027-03-06T10:30", capacity=2)
    slots.create_slot(conn, role_id, "2027-02-20T10:00", "2027-02-20T10:30", "", 1, now=datetime(2027, 2, 1))  # now in the past
    slots.book(conn, person(conn, role_id, "other"), full["id"], now=NOW)
    view = slots.slots_for_candidate(conn, person(conn, role_id, "me"), now=NOW)
    assert view["can_book"] is True and [s["id"] for s in view["slots"]] == [open_slot["id"]]
    assert "booked_count" not in view["slots"][0] and "bookings" not in str(view)


def test_unshortlisted_candidate_sees_a_reason_and_no_slots(conn, role_id):
    slot(conn, role_id)
    view = slots.slots_for_candidate(conn, person(conn, role_id, "me", "interviewed"), now=NOW)
    assert view["can_book"] is False and view["slots"] == [] and "shortlists you" in view["reason"]


def test_after_booking_the_candidate_sees_their_own_booking_only(conn, role_id):
    row = slot(conn, role_id)
    me = person(conn, role_id, "me")
    slots.book(conn, me, row["id"], now=NOW)
    view = slots.slots_for_candidate(conn, me, now=NOW)
    assert view["booking"]["slot_id"] == row["id"] and view["can_book"] is False and view["slots"] == []


# ---- routes ----
def future(days=30, hour=10):
    day = (datetime.now() + timedelta(days=days)).replace(hour=hour, minute=0, second=0, microsecond=0)
    return day.isoformat(timespec="minutes"), (day + timedelta(minutes=30)).isoformat(timespec="minutes")


def test_employer_routes_publish_and_list_with_blind_booking_labels(client, conn, role_id):
    start, end = future()
    posted = client.post(f"/employer/slots/{role_id}", json={"start_time": start, "end_time": end, "location": "Room 4", "capacity": 2})
    assert posted.status_code == 200
    cid = insert_row(conn, "candidates", {"role_id": role_id, "status": "scored", "stage": "shortlisted", "status_token": "tok"})
    assert client.post(f"/candidate/tok/book/{posted.json()['id']}").status_code == 200
    body = client.get(f"/employer/slots/{role_id}").json()
    assert body["slots"][0]["booked_count"] == 1 and body["slots"][0]["bookings"][0]["label"] == f"Candidate #{cid}"
    assert body["slots"][0]["free"] == 1


def test_employer_routes_reject_bad_input_and_need_the_token(client, role_id, monkeypatch):
    assert client.post(f"/employer/slots/{role_id}", json={"start_time": "2020-01-01T10:00", "end_time": "2020-01-01T11:00"}).status_code == 400
    assert client.post("/employer/slots/999", json={"start_time": future()[0], "end_time": future()[1]}).status_code == 404
    assert client.get("/employer/slots/999").status_code == 404
    monkeypatch.setenv("EMPLOYER_TOKEN", "secret")
    assert client.get(f"/employer/slots/{role_id}").status_code == 401


def test_candidate_routes_book_list_and_refuse(client, conn, role_id):
    start, end = future()
    sid = client.post(f"/employer/slots/{role_id}", json={"start_time": start, "end_time": end, "capacity": 1}).json()["id"]
    insert_row(conn, "candidates", {"role_id": role_id, "status": "scored", "stage": "interviewed", "status_token": "early"})
    insert_row(conn, "candidates", {"role_id": role_id, "status": "scored", "stage": "shortlisted", "status_token": "one"})
    insert_row(conn, "candidates", {"role_id": role_id, "status": "scored", "stage": "shortlisted", "status_token": "two"})
    assert client.get("/candidate/early/slots").json()["slots"] == []
    assert client.post(f"/candidate/early/book/{sid}").status_code == 403
    assert [s["id"] for s in client.get("/candidate/one/slots").json()["slots"]] == [sid]
    assert client.post(f"/candidate/one/book/{sid}").status_code == 200
    assert client.post(f"/candidate/two/book/{sid}").status_code == 409   # full
    assert client.post(f"/candidate/one/book/{sid}").status_code == 409   # already booked
    assert client.post("/candidate/one/book/999").status_code in (404, 409)
    assert client.get("/candidate/nobody/slots").status_code == 404
    assert client.post(f"/candidate/nobody/book/{sid}").status_code == 404
