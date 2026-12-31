# test_design_pages.py
# Checks that the redesigned (Stitch) pages are served and call only API routes that exist.
# It exists because screens/ is a second front end next to frontend/, and a typo in a route would
# only otherwise show up in the browser. Mirrors tests/test_pages.py.

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.main import app

SCREENS = Path(__file__).resolve().parent.parent / "screens"

PAGES = [
    "home/Home.html",
    "employer-intake/EmployerIntake.html",
    "role-brief-scorecard/RoleBriefScorecard.html",
    "my-roles/MyRoles.html",
    "candidates/Candidates.html",
    "interview-times/InterviewTimes.html",
    "calibration/Calibration.html",
    "review-queue/ReviewQueue.html",
    "audit-log/AuditLog.html",
    "candidate-interview/CandidateInterview.html",
    "candidate-interview-session/CandidateInterviewSession.html",
]

SCRIPTS = [
    "common.js",
    "my-roles/my-roles.js",
    "role-brief-scorecard/brief.js",
    "candidates/candidates.js",
    "candidate-interview/candidate-interview.js",
    "candidate-interview-session/candidate-interview-session.js",
]


def route_paths() -> list[re.Pattern]:
    """Every route of the app as a regex, with {param} turned into a wildcard."""
    return [re.compile("^" + re.sub(r"\{[^}]+\}", "[^/]+", path) + "$") for path in app.openapi()["paths"]]


def api_calls(source: str) -> set[str]:
    """Every API path a page or script asks for, with ${...} pieces left in place."""
    return set(re.findall(r"[`\"'](/(?:employer|interview|report|decision|message|calibration|candidate)/[^`\"'?\s]*)", source))


# Pages already wired to the API. Add a page here as soon as its JavaScript is written, so the
# shared helper is always present where it is needed.
WIRED_PAGES = [
    "employer-intake/EmployerIntake.html",
    "my-roles/MyRoles.html",
    "role-brief-scorecard/RoleBriefScorecard.html",
    "candidates/Candidates.html",
]

# The candidate pages are wired too, but with plain fetch: a candidate has no employer token and
# must never be prompted for one.
CANDIDATE_PAGES = [
    "candidate-interview/CandidateInterview.html",
    "candidate-interview-session/CandidateInterviewSession.html",
]


@pytest.mark.parametrize("name", PAGES + SCRIPTS)
def test_design_resource_is_served(name):
    response = TestClient(app).get(f"/design/{name}")
    assert response.status_code == 200 and len(response.text) > 100


@pytest.mark.parametrize("name", WIRED_PAGES)
def test_a_wired_page_loads_the_shared_helper(name):
    """Without common.js the page would send no employer token and every call would fail as 401."""
    source = (SCREENS / name).read_text(encoding="utf-8")
    assert '<script src="../common.js"></script>' in source, name


@pytest.mark.parametrize("name", CANDIDATE_PAGES)
def test_a_candidate_page_never_sends_the_employer_token(name):
    """A candidate opens the link in their own browser; asking them for an employer token would
    break the interview, and sending one would leak it to whoever holds the link."""
    html = (SCREENS / name).read_text(encoding="utf-8")
    folder = name.rsplit("/", 1)[0]
    # Every candidate page keeps its script next to it, named after its folder.
    script = SCREENS / folder / (folder.rsplit("/", 1)[-1] + ".js")
    assert '<script src="../common.js"></script>' in html, name
    source = html + "\n" + script.read_text(encoding="utf-8")
    for forbidden in ("employerFetch", "employerPost", "employer_token", "X-Employer-Token"):
        assert forbidden not in source, f"{name} must not touch the employer token ({forbidden})"


@pytest.mark.parametrize("name", PAGES + SCRIPTS)
def test_design_pages_call_only_existing_api_routes(name):
    source = (SCREENS / name).read_text(encoding="utf-8")
    patterns = route_paths()
    for call in sorted(api_calls(source)):
        # JavaScript template pieces such as ${roleId} stand for ids.
        concrete = re.sub(r"\$\{[^}]+\}", "1", call).rstrip("/")
        assert any(p.match(concrete) for p in patterns), f"{name} calls {call} but no such route exists"


# Which script belongs to which page. common.js is left out because it creates its own status element.
PAGE_SCRIPTS = {
    "employer-intake/EmployerIntake.html": [],
    "my-roles/MyRoles.html": ["my-roles/my-roles.js"],
    "role-brief-scorecard/RoleBriefScorecard.html": ["role-brief-scorecard/brief.js"],
    "candidates/Candidates.html": ["candidates/candidates.js"],
    "candidate-interview/CandidateInterview.html": ["candidate-interview/candidate-interview.js"],
    "candidate-interview-session/CandidateInterviewSession.html": [
        "candidate-interview-session/candidate-interview-session.js"
    ],
}


@pytest.mark.parametrize("name", list(PAGE_SCRIPTS))
def test_every_element_id_the_script_reads_exists_in_the_page(name):
    """A typo'd id would silently give null and the page would just do nothing."""
    html = (SCREENS / name).read_text(encoding="utf-8")
    source = html + "\n" + "\n".join((SCREENS / script).read_text(encoding="utf-8") for script in PAGE_SCRIPTS[name])
    wanted = set(re.findall(r"getElementById\(\s*[\"']([^\"']+)[\"']\s*\)", source))
    assert wanted, f"{name}: no getElementById found, the check is not testing anything"
    have = set(re.findall(r"\bid=\"([^\"]+)\"", html))
    missing = sorted(wanted - have)
    assert not missing, f"{name} reads ids that are not on the page: {missing}"


def test_the_dom_helper_attaches_handlers_as_properties():
    """setAttribute would stringify an onclick into an inline handler body that never runs.

    Every button the redesign builds dynamically (stage pills, decisions, copy link, confirm) goes
    through el(), so a regression here would make the whole front end look right and do nothing.
    """
    source = (SCREENS / "common.js").read_text(encoding="utf-8")
    assert 'name.startsWith("on") && typeof value === "function"' in source, \
        "el() must assign function attributes as properties, not setAttribute"


@pytest.mark.parametrize("name", PAGES + SCRIPTS)
def test_design_pages_never_build_html_from_data(name):
    """Untrusted text (titles, reasons, quotes, message bodies) must be shown with textContent."""
    source = (SCREENS / name).read_text(encoding="utf-8")
    for line in source.splitlines():
        if "innerHTML" not in line:
            continue
        assert "${" not in line, f"{name}: innerHTML with an interpolation: {line.strip()}"


@pytest.mark.parametrize("name", PAGES)
def test_design_pages_have_no_unfilled_sample_data(name):
    """The mockups shipped with fake role and candidate names; the wired pages must not keep them."""
    source = (SCREENS / name).read_text(encoding="utf-8")
    for fake in ("afafv", "JUNIOr eng"):
        assert fake not in source, f"{name} still shows the sample data '{fake}'"
