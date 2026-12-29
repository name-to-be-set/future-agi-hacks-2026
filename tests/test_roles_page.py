# test_roles_page.py
# Tests the employer "My roles" page data (GET /employer/roles) and that the employer pages carry the navigation bar
# while candidate pages do not. It exists so the employer can reach every role and its pages without typing ids.

from pathlib import Path

import pytest

from backend import slots
from db.database import insert_row
from tests.test_report import add_candidate, client, conn, role_id  # noqa: F401

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"


def test_roles_are_listed_newest_first_with_status_and_counts(client, conn, role_id):
    older = role_id
    newer = insert_row(conn, "roles", {"title": "Second role"})
    add_candidate(conn, older, skill=4.0)
    add_candidate(conn, older, skill=3.0)
    insert_row(conn, "candidates", {"role_id": older, "status": "in_progress"})   # unfinished: not counted
    conn.execute("UPDATE candidates SET stage = 'shortlisted' WHERE id = 2")
    insert_row(conn, "links", {"token": "abc", "role_id": older, "max_uses": 3})
    slots.create_slot(conn, older, "2099-01-05T10:00", "2099-01-05T10:30", "Room", 1)
    body = client.get("/employer/roles").json()
    assert [r["id"] for r in body["roles"]] == [newer, older]
    mine = body["roles"][1]
    assert mine["approved"] is True and mine["candidates"] == 2 and mine["slots"] == 1 and mine["links"] == 1
    assert mine["counts"]["interviewed"] == 1 and mine["counts"]["shortlisted"] == 1
    assert body["roles"][0]["approved"] is False and body["roles"][0]["candidates"] == 0
    assert set(body["stage_labels"]) == set(mine["counts"])


def test_the_roles_list_has_no_candidate_names(client, conn, role_id):
    add_candidate(conn, role_id, skill=4.0, name="Asha Rao")
    assert "Asha" not in client.get("/employer/roles").text


def test_no_roles_gives_an_empty_list(client):
    assert client.get("/employer/roles").json()["roles"] == []


def test_the_roles_list_needs_the_employer_token(client, monkeypatch):
    monkeypatch.setenv("EMPLOYER_TOKEN", "secret")
    assert client.get("/employer/roles").status_code == 401
    assert client.get("/employer/roles", headers={"X-Employer-Token": "secret"}).status_code == 200


def test_the_interview_link_button_uses_an_existing_route_and_is_off_until_approved(client, role_id):
    source = (FRONTEND / "roles.html").read_text(encoding="utf-8")
    assert "/employer/link/${role.id}" in source and "make.disabled = !role.approved" in source
    assert client.post(f"/employer/link/{role_id}", json={}).status_code == 200      # the role fixture is approved


@pytest.mark.parametrize("page", ["brief.html", "dashboard.html", "candidate.html", "calibration.html", "reviews.html",
                                  "outcomes.html", "audit.html", "fairness.html", "slots.html", "roles.html"])
def test_employer_pages_have_the_navigation_bar(page):
    source = (FRONTEND / page).read_text(encoding="utf-8")
    assert "employerNav(" in source and '<script src="/app/common.js"></script>' in source
    assert source.index('src="/app/common.js"') < source.index("employerNav(")      # the helper is loaded first


@pytest.mark.parametrize("page", ["interview.html", "candidate_status.html", "policy.html", "index.html"])
def test_candidate_and_public_pages_never_show_the_employer_navigation(page):
    assert "employerNav(" not in (FRONTEND / page).read_text(encoding="utf-8")


def test_slots_page_shows_the_employer_nav_only_in_employer_mode():
    source = (FRONTEND / "slots.html").read_text(encoding="utf-8")
    assert "if (roleId) employerNav(roleId)" in source


def test_the_home_page_links_to_my_roles():
    assert "/app/roles.html" in (FRONTEND / "index.html").read_text(encoding="utf-8")


def test_the_nav_helper_links_the_role_pages():
    source = (FRONTEND / "common.js").read_text(encoding="utf-8")
    for target in ("roles.html", "intake.html", "brief.html", "dashboard.html", "slots.html", "calibration.html"):
        assert target in source
