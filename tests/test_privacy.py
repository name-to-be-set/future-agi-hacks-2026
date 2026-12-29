# test_privacy.py
# Tests the retention setting, the clean-up of candidates past it, deletion on request, the audit of scorecard views,
# and that consent is recorded before an interview starts.
# It exists because deleting data is hard to undo, so it must need an exact confirmation and leave a trace.

import json
from datetime import datetime, timedelta, timezone

import pytest

from backend import consent, privacy
from db.database import insert_row, list_rows
from tests.test_report import add_candidate, client, conn, role_id  # noqa: F401

NOW = datetime(2027, 6, 1, tzinfo=timezone.utc)


def aged(conn, role_id, days_ago, status="scored"):
    """A candidate whose interview started `days_ago` days before NOW."""
    cid = add_candidate(conn, role_id, skill=4.0, status=status)
    conn.execute("UPDATE candidates SET started_at = ? WHERE id = ?", ((NOW - timedelta(days=days_ago)).isoformat(), cid))
    conn.commit()
    return cid


# ---- the setting ----
def test_retention_defaults_to_keep_until_deleted(conn, role_id):
    assert privacy.status(conn, role_id, NOW) == {"role_id": role_id, "retention_days": None, "expired_count": 0, "total": 0}


def test_setting_retention_is_saved_and_audited(conn, role_id):
    assert privacy.set_retention(conn, role_id, 90, "Ravi") == {"role_id": role_id, "retention_days": 90}
    entry = [r for r in list_rows(conn, "audit_log") if r["action"] == "retention_set"][0]
    assert entry["actor_label"] == "Ravi" and json.loads(entry["detail_json"]) == {"days": 90}
    privacy.set_retention(conn, role_id, None)
    assert privacy.status(conn, role_id, NOW)["retention_days"] is None


@pytest.mark.parametrize("days", [0, -5, 3651, 1.5, "30", True])
def test_bad_retention_values_are_refused(conn, role_id, days):
    with pytest.raises(privacy.PrivacyError) as error:
        privacy.set_retention(conn, role_id, days)
    assert error.value.kind == "bad_input"


def test_unknown_role_is_refused(conn):
    with pytest.raises(privacy.PrivacyError) as error:
        privacy.set_retention(conn, 999, 30)
    assert error.value.kind == "not_found"


# ---- finding and deleting expired data ----
def test_only_candidates_older_than_the_limit_are_expired(conn, role_id):
    old, edge, fresh = aged(conn, role_id, 100), aged(conn, role_id, 91), aged(conn, role_id, 10)
    privacy.set_retention(conn, role_id, 90)
    assert sorted(privacy.expired_candidates(conn, role_id, NOW)) == sorted([old, edge])
    assert fresh not in privacy.expired_candidates(conn, role_id, NOW)


def test_no_limit_means_nothing_is_ever_expired(conn, role_id):
    aged(conn, role_id, 5000)
    assert privacy.expired_candidates(conn, role_id, NOW) == []


def test_purge_needs_the_exact_count_and_a_limit(conn, role_id):
    aged(conn, role_id, 100)
    with pytest.raises(privacy.PrivacyError) as error:
        privacy.purge_expired(conn, role_id, 1, "Ravi", NOW)
    assert error.value.kind == "conflict"           # no retention period set yet
    privacy.set_retention(conn, role_id, 90)
    for wrong in (0, 2, None, "1", True):
        with pytest.raises(privacy.PrivacyError) as error:
            privacy.purge_expired(conn, role_id, wrong, "Ravi", NOW)
        assert error.value.kind == "bad_input"
    assert len(list_rows(conn, "candidates")) == 1


def test_purge_deletes_candidates_with_all_their_data_and_keeps_the_log(conn, role_id):
    old, fresh = aged(conn, role_id, 100), aged(conn, role_id, 10)
    privacy.set_retention(conn, role_id, 90)
    assert privacy.purge_expired(conn, role_id, 1, "Ravi", NOW) == {"deleted": 1}
    assert [c["id"] for c in list_rows(conn, "candidates")] == [fresh]
    assert list_rows(conn, "evidence", candidate_id=old) == [] and list_rows(conn, "candidate_identity", candidate_id=old) == []
    deleted = [r for r in list_rows(conn, "audit_log") if r["action"] == "data_deleted"]
    assert len(deleted) == 1 and deleted[0]["candidate_id"] == old and deleted[0]["actor_label"] == "Ravi"
    assert "Asha" not in deleted[0]["output_json"] + deleted[0]["detail_json"]


def test_candidates_without_a_start_time_are_never_purged(conn, role_id):
    cid = add_candidate(conn, role_id, skill=4.0)
    privacy.set_retention(conn, role_id, 1)
    assert cid not in privacy.expired_candidates(conn, role_id, NOW)


# ---- delete on request ----
def test_employer_can_delete_one_candidate_and_it_is_logged(client, conn, role_id):
    cid = add_candidate(conn, role_id, skill=4.0, name="Asha Rao")
    assert client.post(f"/report/{role_id}/{cid}/delete").json() == {"deleted": True}
    assert list_rows(conn, "candidates") == [] and list_rows(conn, "candidate_identity") == []
    assert "data_deleted" in [r["action"] for r in list_rows(conn, "audit_log")]


# ---- scorecard views are logged ----
def test_opening_a_scorecard_is_audited_without_content(client, conn, role_id):
    cid = add_candidate(conn, role_id, skill=4.0, name="Asha Rao")
    client.get(f"/report/{role_id}/{cid}")
    client.get(f"/report/{role_id}/{cid}")
    views = [r for r in list_rows(conn, "audit_log") if r["action"] == "scorecard_view"]
    assert len(views) == 2 and views[0]["candidate_id"] == cid and views[0]["entity_type"] == "candidate"
    assert "Asha" not in views[0]["output_json"] and views[0]["actor"] == "human"


def test_the_ranked_list_is_not_logged_as_a_scorecard_view(client, conn, role_id):
    add_candidate(conn, role_id, skill=4.0)
    client.get(f"/report/{role_id}")
    assert [r for r in list_rows(conn, "audit_log") if r["action"] == "scorecard_view"] == []


# ---- routes ----
def test_privacy_routes(client, conn, role_id):
    assert client.get(f"/employer/privacy/{role_id}").json()["retention_days"] is None
    assert client.put(f"/employer/privacy/{role_id}/retention", json={"days": 0}).status_code == 400
    assert client.put(f"/employer/privacy/{role_id}/retention", json={"days": 30, "by_human": "Ravi"}).json()["retention_days"] == 30
    assert client.post(f"/employer/privacy/{role_id}/purge", json={"confirm_count": 5}).status_code == 400
    assert client.post(f"/employer/privacy/{role_id}/purge", json={"confirm_count": 0}).json() == {"deleted": 0}
    assert client.get("/employer/privacy/999").status_code == 404


def test_privacy_routes_need_the_employer_token(client, role_id, monkeypatch):
    monkeypatch.setenv("EMPLOYER_TOKEN", "secret")
    assert client.get(f"/employer/privacy/{role_id}").status_code == 401
    assert client.post(f"/employer/privacy/{role_id}/purge", json={"confirm_count": 0}).status_code == 401


# ---- consent ----
def test_the_notice_tells_candidates_about_retention_and_has_a_new_version():
    notice = consent.get_notice()
    text = next(p["text"] for p in notice["points"] if p["heading"] == "How long it is kept")
    assert "retention period" in text and "never deletes anything on its own" in text
    assert notice["version"] == "2026-01-v3"
