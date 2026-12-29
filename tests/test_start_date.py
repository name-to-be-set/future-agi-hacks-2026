# test_start_date.py
# Tests the job start date check at intake: past dates, typos in the year, unreadable text, flexible words,
# and that a wrong date stops the intake before anything is saved. Also checks the intake page runs the same check.
# It exists because an employer can easily type a wrong date, and every candidate question about the start date uses it.

from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import intake
from backend.deps import get_db
from backend.main import app
from db.database import get_connection, list_rows

TODAY = date(2027, 3, 1)
PAGE = Path(__file__).resolve().parent.parent / "frontend" / "intake.html"


def clean(raw):
    return intake.clean_start_date(raw, TODAY)


# ---- the rule ----
@pytest.mark.parametrize("raw,expected", [
    ("", ""), ("   ", ""), (None, ""),
    ("2027-03-01", "2027-03-01"),            # today is fine
    ("2027-03-02", "2027-03-02"), ("2029-02-28", "2029-02-28"),   # exactly 730 days ahead is the limit
    ("2027-06-15", "2027-06-15"), (" 2027-06-15 ", "2027-06-15"),
    ("15/06/2027", "2027-06-15"), ("15-06-2027", "2027-06-15"), ("15 June 2027", "2027-06-15"),
    ("15 Jun 2027", "2027-06-15"), ("June 15 2027", "2027-06-15"), ("Jun 15, 2027", "2027-06-15"),
    ("Immediately", "immediately"), ("ASAP", "asap"), ("Flexible", "flexible"), ("tbd", "tbd")])
def test_good_dates_and_flexible_words_are_accepted(raw, expected):
    assert clean(raw) == expected


@pytest.mark.parametrize("raw", ["2027-02-28", "2026-03-01", "2020-01-01", "01/03/2026"])
def test_dates_in_the_past_are_refused(raw):
    with pytest.raises(intake.IntakeError) as error:
        clean(raw)
    assert "in the past" in str(error.value)


@pytest.mark.parametrize("raw", ["2029-03-02", "2062-05-01", "01/01/2099"])
def test_dates_too_far_ahead_are_refused_as_a_likely_year_typo(raw):
    with pytest.raises(intake.IntakeError) as error:
        clean(raw)
    assert "more than two years" in str(error.value)


@pytest.mark.parametrize("raw", ["1 March", "March", "next week", "2027-02-30", "2027-13-01", "31/02/2027", "soon", "12345", "<script>"])
def test_unreadable_or_impossible_dates_are_refused(raw):
    with pytest.raises(intake.IntakeError) as error:
        clean(raw)
    assert "could not read" in str(error.value)


def test_the_message_says_what_to_type():
    with pytest.raises(intake.IntakeError) as error:
        clean("1 March")
    assert "2027-03-01" in str(error.value) and "immediately" in str(error.value)


# ---- the intake route ----
@pytest.fixture
def conn():
    connection = get_connection(":memory:")
    yield connection
    connection.close()


@pytest.fixture
def client(conn):
    app.dependency_overrides[get_db] = lambda: conn
    yield TestClient(app)
    app.dependency_overrides.clear()


FORM = {"title": "Club helper", "work_description": "Posts", "hours": "10", "location": "Pune", "pay_range": "200",
        "must_haves": "Canva", "deal_breakers": "none", "success_measures": "4 posts a week",
        "weights": '{"skill": 40, "experience": 10, "honesty": 10, "mindset": 10, "multitasking": 10, "calm": 10, "communication": 5, "collaboration": 5}'}


def post(client, start_date):
    return client.post("/employer/intake", data={**FORM, "start_date": start_date})


@pytest.mark.parametrize("bad", ["2020-01-01", "2062-05-01", "1 March", "2027-02-30"])
def test_a_wrong_start_date_stops_the_intake_and_saves_nothing(client, conn, bad):
    response = post(client, bad)
    assert response.status_code == 400 and response.json()["detail"]
    assert list_rows(conn, "roles") == []


def test_a_good_start_date_is_saved_in_a_clear_form(client, conn):
    from datetime import timedelta
    future = (date.today() + timedelta(days=30)).strftime("%d/%m/%Y")
    response = post(client, future)
    assert response.status_code == 200 and response.json()["status"] == "ok"
    saved = list_rows(conn, "roles")[0]["conditions_json"]
    assert (date.today() + timedelta(days=30)).isoformat() in saved


def test_flexible_and_empty_start_dates_still_work(client, conn):
    assert post(client, "flexible").json()["status"] == "ok"
    assert post(client, "").status_code == 200


# ---- the page ----
def test_the_intake_page_checks_the_date_before_sending():
    source = PAGE.read_text(encoding="utf-8")
    assert 'type="date" name="start_date"' in source and "startInput.min" in source and "startInput.max" in source
    assert "startDateProblem()" in source and "in the past" in source and "more than two years" in source
    assert 'data.set("start_date", "flexible")' in source
