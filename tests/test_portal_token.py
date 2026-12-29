# test_portal_token.py
# Tests that starting an interview gives the candidate a private status token that opens their status page.
# It exists to connect the interview (consent) to the status portal end to end.

from db.database import list_rows
from tests.test_consent import client, conn, token  # noqa: F401


def test_consent_returns_a_status_token_that_opens_the_status_page(client, conn, token):
    first = client.post(f"/interview/{token}/consent", json={"agree": True}).json()
    assert first["status_token"] and first["status_token"] != first["session_key"]
    status = client.get(f"/candidate/{first['status_token']}/status")
    assert status.status_code == 200 and status.json()["submitted"] is False


def test_each_candidate_gets_their_own_token(client, conn, token):
    one = client.post(f"/interview/{token}/consent", json={"agree": True}).json()["status_token"]
    two = client.post(f"/interview/{token}/consent", json={"agree": True}).json()["status_token"]
    assert one != two and len({r["status_token"] for r in list_rows(conn, "candidates")}) == 2


def test_consent_is_required_before_a_candidate_or_token_exists(client, conn, token):
    assert client.post(f"/interview/{token}/consent", json={"agree": False}).status_code == 400
    assert list_rows(conn, "candidates") == []


def test_consent_time_and_version_are_recorded(client, conn, token):
    client.post(f"/interview/{token}/consent", json={"agree": True})
    row = list_rows(conn, "candidates")[0]
    assert row["consent"] == 1 and row["consent_at"] and row["consent_version"]
