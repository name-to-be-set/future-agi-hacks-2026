# AI Hiring Agent

**Future AGI Hacks 2026, Track 03: Hiring and people.**

Small teams and clubs hire by reading resumes and guessing. A resume shows what a person *claims*, not what they can *do*.
This agent learns what the employer needs, interviews every candidate through one private link, collects **evidence**
for each quality, and explains every score. **A person makes every final decision.**

## What it does

1. **Employer intake.** The employer types the job details and success measures, uploads pictures of job notes
   (read by a vision model), PDFs or text, and says how much each quality matters. If something important is missing,
   the agent asks questions instead of guessing.

2. **Brief and scorecard.** The agent writes a plain-language role brief (listing what it could not find as "unknowns")
   and a **scorecard** containing two independent sections:
   - **Scored qualities** (5): skill, experience, multitasking, communication, collaboration.
     Each gets a 0–5 score, confidence, and a reason citing evidence. Employer-set weights (must sum to 100%)
     determine how each quality contributes to the final score.
   - **Evidence-only checks** (3): honesty, mindset, calmness.
     Each shows *sufficient*, *partial*, or *insufficient* evidence with quotes and turn numbers.
     These have **no numeric score** and **no weight**. They must never enter the final score, ranking, or
     pass/fail calculation.

   The employer generates the brief and scorecard, edits if needed, and **approves** it. Nothing continues until approved.

3. **Private interview link.** Long random token, expiry time, maximum uses.

4. **Interview.** The candidate gives consent, then a state machine asks the same questions of everyone
   (background, a job-like task, consistency, situations, a multitasking task). Weak answers get at most 2 follow-ups.
   Candidates can pause and resume, and can delete their data.
   Before starting they see an AI badge and a notice (AI is used, what is recorded, how long it is kept, how to ask for a
   human review, how to delete). The notice text and version live in `backend/consent.py`; each consent stores the version and time.

5. **Evidence ledger.** After every answer the agent saves exact quotes (with turn numbers) for each quality.

6. **Consistency and integrity signals.** Resume, task and interview answers are compared. A mismatch becomes a flag that quotes both sides
   and says "please ask about this". Flags never change a score and never accuse anyone. This check is described as
   "integrity signals," not lie detection.

7. **Scoring and checking.** A scorer gives each of the **5 scored qualities** a 0–5 score with confidence and a reason that cites its evidence.
   A separate checker rejects or fixes scores the evidence does not support. Missing evidence gives **INSUFFICIENT EVIDENCE**, never 0.
   The final score is computed only from the 5 scored qualities, weighted by the employer's input.
   **Honesty, mindset and calmness get no number.** Each shows *sufficient*, *partial* or *insufficient* evidence with its
   quotes and turn numbers. The final score uses only the numeric qualities, and **score coverage** shows how much of the
   5 scored qualities had evidence. Flags appear as "ask about this" and are never proof of lying.

8. **Report and decision.** A ranked, name-hidden list; one page per candidate with scores, reasons, quotes, flags and the
   full transcript; buttons for Shortlist, Ask more and Reject; drafted candidate messages that the employer approves.

## Hiring-people features (this build)

| Feature | Where | What it does |
|---|---|---|
| Identity kept apart | `backend/identity.py`, table `candidate_identity` | Name, contact and the original resume live in their own table. The scorer reads only the redacted text. `tests/test_identity.py` fails if identity text reaches the scorer. |
| Fairness twin test (internal) | `python -m backend.fairness_twin` | Scores the same answers under two different names and colleges and compares. Writes a table to `evals/results/fairness_twin.md`. `--real` uses the real model. |
| Calibration | `calibration.html?role=ID`, `/employer/calibration/{role}/...` | Enter 3–5 anonymous samples with your own 0–5 scores, run the agent, see human vs agent, gap, mean absolute gap and the share within one point. "No score" is shown for insufficient evidence, never 0. Stored apart from real candidates. |
| Candidate status portal | `candidate_status.html?token=...`, `/candidate/{token}/status`, `/summary`, `/request-review` | After the interview the candidate sees "Submitted", the review time, what happens next, a timeline, a button to ask for a human review or an accommodation, and (after a person decides) their own evidence summary. Never other candidates, rankings, scores, flags or private notes. |
| Stages and audit | dashboard filters, `POST /employer/candidate/{id}/stage` | Interviewed, In review, Shortlisted, Physical interview, Offer, Closed / not selected. Only a person moves a candidate (button or decision). Every move is in `audit_log`. |
| Interview slots | `slots.html`, `/employer/slots/{role}`, `/candidate/{token}/slots`, `/book/{slot}` | The employer publishes times (past dates are refused). Shortlisted candidates pick one. A slot cannot be over-booked. Booking prepares a confirmation **draft**. |
| Messaging | `/message/...`, dashboard bulk panel | Templates for shortlist, not selected, scheduling and reminder (editable per role, with merge fields). A person approves, then sends. "Send" puts the message in the candidate's status-page inbox; no email is sent. Bulk send: pick the exact list, preview every message, type the recipient count. Rejected candidates are excluded unless you tick the override. |
| Employer assistant | dashboard panel, `/employer/assistant/...` | Reads candidates, scorecards, flags and stages. It can propose message drafts and interview times, and only a confirmation by you runs them. It cannot reject, shortlist, hire, move stages, approve or send. The model never sees candidate text, so text a candidate writes cannot instruct it. |
| Privacy | `/employer/privacy/{role}` | Set a retention period in days, see how many candidates are past it, and delete them with an exact-count confirmation. Scorecard views, stage changes, message approvals and sends, bulk sends and assistant actions are all audited. Candidate consent is recorded before the interview starts. |
| Start date check | `intake.html`, `backend/intake.py` | The job start date must be a real date, not in the past, and within two years (or "immediately" / "flexible"). The page checks it at once and the server checks it again. |

## Audit log

Every scoring run, consistency check, human decision, message approval and data deletion adds one row to `audit_log`
(who acted, model, a hash of the prompt files, a hash of the inputs, and a summary). Triggers block UPDATE and DELETE, and the
table has no foreign keys, so a candidate who deletes their data does not delete the log. Rows hold only ids, scores
and hashes: `audit.record` refuses free text, so answers and quotes never enter the log. View it at
`audit.html?role=ID`. **Durability:** on the Render free tier the disk is wiped on restart, so the log is not durable
there without a persistent disk.

## Human review queue

After scoring, a candidate is queued for a person when the final score is under `REVIEW_SCORE_THRESHOLD` (default 2.5 out of 5),
no quality got a score, a score has low confidence, or the checker rejected a score. `reviews.html?role=ID` shows the evidence
trail. An item closes only when a person records a decision through the existing decision buttons and writes a reason. Nothing is
rejected automatically.

## Rejection and feedback

`shortlist` and `not_selected` messages come from fixed templates in `templates/`, not from the LLM. They name a real strength (in the
candidate's own words), the qualities where there was little evidence, and a timeline line (`RESPONSE_TIMELINE_DAYS`, default 7). Feedback uses
scores and their quotes only, never flags. The dashboard marks candidates who have a decision but no approved reply, so nobody is left waiting.
`policy.html` states the rules in plain language.

## GitHub verification (optional, `ENABLE_VERIFICATION=1`)

A candidate may add a GitHub link. After the interview the app reads the **public** GitHub API (languages, commits in the last 90 days,
tests folders, README for up to 3 recent own repositories; `GITHUB_TOKEN` is optional and raises the rate limit). Skills claimed in the
redacted resume are found by an LLM call and each needs a word-for-word quote. Labels: **verified** (a public repo uses that language),
**unverified** (not seen there, which does not mean false) and **claimed** (GitHub was not read). The result is shown to the employer only
on the candidate page. It is never given to the scorer, so blind scoring stays intact, and it never rejects anyone or lowers a score.
Degree and certificate pictures and background checks are separate, optional features (see below).

## Voice (dictation and read-aloud)

The employer can pick the channel "typing, plus dictation and read-aloud" on the intake page. The candidate page then shows a
microphone button, a microphone test and a "read questions aloud" switch. They use the browser's own speech recognition and speech
synthesis, so the server stays text-only and never receives audio. The consent notice says the browser vendor may process the audio.
Any error falls back to typing. Speech recognition works in Chrome and Edge; support varies in other browsers.

## Adaptive follow-ups (optional, `ENABLE_ADAPTIVE=1`)

The planned core questions are the same for every candidate and never change. Only the follow-up that comes after a thin answer adapts:
it is taken from `data/question_bank.json` (2 easier and 2 harder questions per quality). If the best quote in the candidate's last answer was
medium or strong, the next follow-up is harder (specifics, trade-offs); otherwise it is an easier, more concrete prompt. A question is never asked twice,
the choice is logged by id in the audit log, and the bank is checked for protected-topic wording when it loads. If the bank has nothing unused, the
normal LLM follow-up is used. The 10-candidate evals have not been re-run with this flag.

## Fairness report (optional, `ENABLE_FAIRNESS=1`)

`fairness.html?role=ID` shows, for scored candidates of one role, the average score, coverage and pass rate (3 out of 5 or more) per quality,
and flags drift when a quality sits more than 0.75 points from the other qualities, or moved since the last saved snapshot (average over 0.5 points, coverage or pass rate over
20 points). Nothing is shown below 5 candidates, and a quality with fewer than 5 scores is hidden. The pass score and the drift limits are my assumptions
(constants in `backend/fairness.py`). The first part checks that a quality's questions and scoring behave steadily.

## Optional details: age band, gender, height and weight

After the interview a candidate may add an **age band** and a **gender** (both optional, each with "prefer not to say"). If the employer wrote a
**physical requirement** on the intake page (only for jobs that truly need it), the candidate may also share height and weight. None of this is
scored, used in a decision, or given to any LLM. Age band and gender are never shown on any employer candidate view. They are only counted in the fairness
report: a group appears from 10 scored candidates, and it is flagged when its average is over 0.5 points from the other groups or its pass rate is under
80% of the best group (the "four-fifths rule"). Groups below 10 are hidden and never enter a comparison. Height and weight appear on the candidate page only
for a role that asks for them, labelled as not scored. **Legal note:** collecting these details and using physical requirements can be regulated in your
country. Check with a lawyer before real use; this is not legal advice.

## Degree and certificate pictures (optional, `ENABLE_DOCUMENTS=1`)

After the interview a candidate may upload a picture (PNG, JPG, GIF, WEBP, up to 5 MB, up to 3). The vision model reads the credential, issuer and year. The
picture is read in memory and **never stored**; only those three details are kept, for the employer. The app compares the credential with the resume
using plain word matching in code and shows "mentioned in the resume", "not in the resume" or "could not be compared". It does not say whether a document
is genuine, never scores anything, and never gives the details to the scorer. The model reads the picture, so its name and numbers reach your LLM
provider: the consent notice says so. Not verified with a real photo of a certificate.

## Scorecard design — how the scoring works (updated)

The scorecard contains two independent sections. This design removes the contradictions that appeared in earlier versions:

**Scored qualities (5):** skill, experience, multitasking, communication, collaboration.
- Each receives a 0–5 score from the scorer.
- Each score must cite a quote that appears word-for-word in the candidate's answer.
- Each quality has an employer-set weight. Weights are numbers the employer assigns to reflect how much each quality matters.
- Weights **must sum to 100%** across these 5 qualities alone.
- The **final score** is the weighted average of the 5 scored quality scores.
- **Score coverage** = the weighted share of the 5 scored qualities that have valid evidence.
  100% coverage means every scored quality has valid evidence.
  The 3 evidence-only checks are NOT included in score coverage.

**Evidence-only checks (3):** honesty, mindset, calmness.
- These are not scored, not rated 0–5, and not weighted.
- Each shows *sufficient*, *partial*, or *insufficient* evidence with supporting quotes and turn numbers.
- They provide context for the employer but **do not affect the numeric score**, ranking, or hire/no-hire decision.
- A flag on an evidence-only check means "ask about this," never "the candidate lied."
- These checks must never receive a numeric score or a weight in the UI, API, or database.

**Key definitions (used everywhere in the codebase):**

- **"Every numeric score must cite quotes."** — applies only to the 5 scored qualities.
- **"A score with no valid citation becomes INSUFFICIENT EVIDENCE."** — applies only to scored qualities.
- **Coverage** = weighted share of scored qualities with valid evidence. Does NOT include evidence-only checks.
- **Evidence completeness** = how many of the 3 evidence-only checks have cited evidence (shown separately for employer awareness).
- **INSUFFICIENT EVIDENCE** = a technical label in employer-facing views; in candidate-facing text, use "not enough evidence."
- **Employer approval** = a required workflow step that lets the scorecard go to the interview stage. It is **not** a quality and does not appear in the score.

## How coverage is calculated

Score coverage = (sum of weights for scored qualities that have valid evidence) / (total sum of all 5 scored quality weights) × 100.

Since the weights always sum to 100% by construction, coverage simplifies to: **the number of scored qualities with valid evidence divided by 5, expressed as a percentage**.

For example:
- If 3 of 5 scored qualities have valid evidence → coverage = 60%.
- If all 5 have valid evidence → coverage = 100%.
- The 3 evidence-only checks are tracked separately as "evidence completeness" but never appear in the coverage percentage.

## Audit log

Every scoring run, consistency check, human decision, message approval and data deletion adds one row to `audit_log`
(who acted, model, a hash of the prompt files, a hash of the inputs, and a summary). Triggers block UPDATE and DELETE, and the
table has no foreign keys, so a candidate who deletes their data does not delete the log. Rows hold only ids, scores
and hashes: `audit.record` refuses free text, so answers and quotes never enter the log. View it at
`audit.html?role=ID`. **Durability:** on the Render free tier the disk is wiped on restart, so the log is not durable
there without a persistent disk.

## Human review queue

After scoring, a candidate is queued for a person when the final score is under `REVIEW_SCORE_THRESHOLD` (default 2.5 out of 5),
no quality got a score, a score has low confidence, or the checker rejected a score. `reviews.html?role=ID` shows the evidence
trail. An item closes only when a person records a decision through the existing decision buttons and writes a reason. Nothing is
rejected automatically.

## Rejection and feedback

`shortlist` and `not_selected` messages come from fixed templates in `templates/`, not from the LLM. They name a real strength (in the
candidate's own words), the qualities where there was little evidence, and a timeline line (`RESPONSE_TIMELINE_DAYS`, default 7). Feedback uses
scores and their quotes only, never flags. The dashboard marks candidates who have a decision but no approved reply, so nobody is left waiting.
`policy.html` states the rules in plain language.

## GitHub verification (optional, `ENABLE_VERIFICATION=1`)

A candidate may add a GitHub link. After the interview the app reads the **public** GitHub API (languages, commits in the last 90 days,
tests folders, README for up to 3 recent own repositories; `GITHUB_TOKEN` is optional and raises the rate limit). Skills claimed in the
redacted resume are found by an LLM call and each needs a word-for-word quote. Labels: **verified** (a public repo uses that language),
**unverified** (not seen there, which does not mean false) and **claimed** (GitHub was not read). The result is shown to the employer only
on the candidate page. It is never given to the scorer, so blind scoring stays intact, and it never rejects anyone or lowers a score.
Degree and certificate pictures and background checks are separate, optional features (see below).

## Voice (dictation and read-aloud)

The employer can pick the channel "typing, plus dictation and read-aloud" on the intake page. The candidate page then shows a
microphone button, a microphone test and a "read questions aloud" switch. They use the browser's own speech recognition and speech
synthesis, so the server stays text-only and never receives audio. The consent notice says the browser vendor may process the audio.
Any error falls back to typing. Speech recognition works in Chrome and Edge; support varies in other browsers.

## Adaptive follow-ups (optional, `ENABLE_ADAPTIVE=1`)

The planned core questions are the same for every candidate and never change. Only the follow-up that comes after a thin answer adapts:
it is taken from `data/question_bank.json` (2 easier and 2 harder questions per quality). If the best quote in the candidate's last answer was
medium or strong, the next follow-up is harder (specifics, trade-offs); otherwise it is an easier, more concrete prompt. A question is never asked twice,
the choice is logged by id in the audit log, and the bank is checked for protected-topic wording when it loads. If the bank has nothing unused, the
normal LLM follow-up is used. The 10-candidate evals have not been re-run with this flag.

## Fairness report (optional, `ENABLE_FAIRNESS=1`)

`fairness.html?role=ID` shows, for scored candidates of one role, the average score, coverage and pass rate (3 out of 5 or more) per quality,
and flags drift when a quality sits more than 0.75 points from the other qualities, or moved since the last saved snapshot (average over 0.5 points, coverage or pass rate over
20 points). Nothing is shown below 5 candidates, and a quality with fewer than 5 scores is hidden. The pass score and the drift limits are my assumptions
(constants in `backend/fairness.py`). The first part checks that a quality's questions and scoring behave steadily.

## Optional details: age band, gender, height and weight

After the interview a candidate may add an **age band** and a **gender** (both optional, each with "prefer not to say"). If the employer wrote a
**physical requirement** on the intake page (only for jobs that truly need it), the candidate may also share height and weight. None of this is
scored, used in a decision, or given to any LLM. Age band and gender are never shown on any employer candidate view. They are only counted in the fairness
report: a group appears from 10 scored candidates, and it is flagged when its average is over 0.5 points from the other groups or its pass rate is under
80% of the best group (the "four-fifths rule"). Groups below 10 are hidden and never enter a comparison. Height and weight appear on the candidate page only
for a role that asks for them, labelled as not scored. **Legal note:** collecting these details and using physical requirements can be regulated in your
country. Check with a lawyer before real use; this is not legal advice.

## Degree and certificate pictures (optional, `ENABLE_DOCUMENTS=1`)

After the interview a candidate may upload a picture (PNG, JPG, GIF, WEBP, up to 5 MB, up to 3). The vision model reads the credential, issuer and year. The
picture is read in memory and **never stored**; only those three details are kept, for the employer. The app compares the credential with the resume
using plain word matching in code and shows "mentioned in the resume", "not in the resume" or "could not be compared". It does not say whether a document
is genuine, never scores anything, and never gives the details to the scorer. The model reads the picture, so its name and numbers reach your LLM
provider: the consent notice says so. Not verified with a real photo of a certificate.

## Scorecard design — how the scoring works (updated)

The scorecard contains two independent sections. This design removes the contradictions that appeared in earlier versions:

**Scored qualities (5):** skill, experience, multitasking, communication, collaboration.
- Each receives a 0–5 score from the scorer.
- Each score must cite a quote that appears word-for-word in the candidate's answer.
- Each quality has an employer-set weight. Weights are numbers the employer assigns to reflect how much each quality matters.
- Weights **must sum to 100%** across these 5 qualities alone.
- The **final score** is the weighted average of the 5 scored quality scores.
- **Score coverage** = the weighted share of the 5 scored qualities that have valid evidence.
  100% coverage means every scored quality has valid evidence.
  The 3 evidence-only checks are NOT included in score coverage.

**Evidence-only checks (3):** honesty, mindset, calmness.
- These are not scored, not rated 0–5, and not weighted.
- Each shows *sufficient*, *partial*, or *insufficient* evidence with supporting quotes and turn numbers.
- They provide context for the employer but **do not affect the numeric score**, ranking, or hire/no-hire decision.
- A flag on an evidence-only check means "ask about this," never "the candidate lied."
- These checks must never receive a numeric score or a weight in the UI, API, or database.

**Key definitions (used everywhere in the codebase):**

- **"Every numeric score must cite quotes."** — applies only to the 5 scored qualities.
- **"A score with no valid citation becomes INSUFFICIENT EVIDENCE."** — applies only to scored qualities.
- **Coverage** = weighted share of scored qualities with valid evidence. Does NOT include evidence-only checks.
- **Evidence completeness** = how many of the 3 evidence-only checks have cited evidence (shown separately for employer awareness).
- **INSUFFICIENT EVIDENCE** = a technical label in employer-facing views; in candidate-facing text, use "not enough evidence."
- **Employer approval** = a required workflow step that lets the scorecard go to the interview stage. It is **not** a quality and does not appear in the score.

## How coverage is calculated

Score coverage = (sum of weights for scored qualities that have valid evidence) / (total sum of all 5 scored quality weights) × 100.

Since the weights always sum to 100% by construction, coverage simplifies to: **the number of scored qualities with valid evidence divided by 5, expressed as a percentage**.

For example:
- If 3 of 5 scored qualities have valid evidence → coverage = 60%.
- If all 5 have valid evidence → coverage = 100%.
- The 3 evidence-only checks are tracked separately as "evidence completeness" but never appear in the coverage percentage.

---

## Setup

```
python -m venv .venv
.venv\Scripts\Activate.ps1          # Windows PowerShell (on Mac/Linux: source .venv/bin/activate)
pip install -r requirements.txt
copy .env.example .env              # then edit .env
```

Settings in `.env` (names only here, never commit real values):

| Name | Needed | What it is |
|---|---|---|
| `LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL` | yes | Any provider with an OpenAI-style `/chat/completions` API. The model must accept images if you upload pictures. |
| `EMPLOYER_TOKEN` | for any non-local use | Password for employer pages and APIs. Without it, only requests from this machine are allowed. |
| `FI_API_KEY`, `FI_SECRET_KEY` | optional | Future AGI tracing. Tracing turns on only when both are set. |
| `FI_PROJECT_NAME`, `FI_TRACING=off` | optional | Name the trace project, or force tracing off. |
| `DEMO_MODE=1` | optional | Start from the seeded demo database (see below). |
| `HIRING_DB_PATH` | optional | Database file (default `db/hiring.db`). |
| `REVIEW_SCORE_THRESHOLD` | optional | Final score (0-5, default 2.5) under which a candidate enters the human review queue. |
| `ENABLE_VERIFICATION`, `GITHUB_TOKEN` | optional | Turn on GitHub verification; the token only raises the GitHub rate limit. |
| `ENABLE_ADAPTIVE=1` | optional | Follow-ups come from `data/question_bank.json` (easier or harder). |
| `ENABLE_FAIRNESS=1` | optional | Turn on the aggregate fairness report. |
| `ENABLE_DOCUMENTS=1` | optional | Candidates may upload degree/certificate pictures; AI reads credential/issuer/year. |
| `ENABLE_BACKGROUND_CHECK=1`, `BACKGROUND_PROVIDER=mock` | optional | Employers may request a background check for shortlisted candidates. Only `mock` exists. |

## Run

```
uvicorn backend.main:app --reload
```

Open <http://127.0.0.1:8000/app/index.html>. The employer home page is `roles.html` ("My roles"): it lists every role and links
to its brief and approval, a button that creates an interview link, the candidate list with stages and scorecards, interview
times and calibration. Every employer page has a navigation bar. Employer pages: `intake.html`, `brief.html?role=ID`, `calibration.html?role=ID`,
`dashboard.html?role=ID` (filters, bulk messages, assistant), `candidate.html?role=ID&candidate=ID`, `slots.html?role=ID`.

## Test

```
python -m pytest
```

All tests use fake LLM replies, so they need no key. See `workflow.txt` for the file map, the API list and the data flow.

## Evals

```
python -m evals.run_evals --db evals\results\new_run.db
```

- Runs the full pipeline on 10 scripted candidates through interview, consistency check, scorer, and checker.
- About 15 minutes; uses your LLM key.
- `--only strong_all_1 --messy` for a quick run (6 interviews).
- `--messy` adds typos, nervous verbosity, mixed Hindi/English, terse answers.
- `--only strong_all_1` for a clean single-candidate run.
- Outputs `evals/results/eval_results.md` and `.json`.

**After running evals**, verify:
- Every numeric score cites real evidence (no name, college, or email in scorer text).
- Fairness pair: unknown-college candidate with strong evidence ranks above famous-college candidate with vague answers.
- Planted mismatch is flagged (resume vs interview date/follower conflict).

## Demo mode

```
set DEMO_MODE=1
```

On first run with no existing database, the app copies `demo/demo.db` into place so the dashboard always has data. The live interview still runs for real. Demo candidates get status links (`demo-<id>`) and three future interview slots per role.

**Render deployment:** `render.yaml` describes a free Render web service. Secrets are entered in the Render dashboard; Render generates `EMPLOYER_TOKEN`. Free hosts use temporary disks — the audit log is **not durable** on restart without a paid disk.

---

## Page flow chart — which switch redirects where

```
┌─────────────────────────────────────────────────────────────────────┐
│ 1. intake.html                                                      │
│   └─ Submit form → creates role in DB (approved=0)                  │
│   └─ After submit: shows "Next: create and approve the role brief"  │
│        → links to /app/brief.html?role=<id>                         │
└─────────────────────────────────────────────────────────────────────┘
                                                    │
                                                    ▼
┌─────────────────────────────────────────────────────────────────────┐
│ 2. brief.html?role=<id>                                              │
│   ├─ Shows: brief + scorecard (initially null)                    │
│   ├─ Button: "Generate (or regenerate)" → POST /employer/generate  │
│   │     → LLM writes brief + scorecard, saves, sets approved=0       │
│   ├─ Button: "Save my edits" → PUT /employer/brief                 │
│   └─ Button: "Approve" → POST /employer/approve                     │
│        │                                                                 │
│        ▼                                                                 │
│   After Approve: role.approved=1                                    │
│   │                                                                 │
│   ▼                                                                 │
│   Now all these links work:                                         │
│   • /app/dashboard.html?role=<id>  (Candidates + scorecards)        │
│   • /app/slots.html?role=<id>        (Interview times)              │
│   • /app/calibration.html?role=<id>  (Fairness report)             │
│   • /app/reviews.html?role=<id>      (Review queue)                │
│   • /app/audit.html?role=<id>        (Audit log)                   │
└─────────────────────────────────────────────────────────────────────┘
                                                    │
                                                    ▼
┌─────────────────────────────────────────────────────────────────────┐
│ 3. dashboard.html?role=<id> (after approval)                        │
│   ├─ Loads: GET /report/{roleId} → ranked candidate list           │
│   ├─ Each candidate row:                                            │
│   │   • Name hidden (blind)                                         │
│   │   • Score, coverage, confidence, flags                        │
│   │   • Stage pill + decision buttons (shortlist/ask_more/reject)   │
│   │   • Link: → candidate.html?role=<id>&candidate=<id>             │
│   └─ Top nav: "My roles", "Brief and scorecard", "Interview times", │
│       "Calibration", "Review queue", "Audit log"                    │
│        │                                                            │
│        ▼                                                            │
│   candidate.html?role=<id>&candidate=<id> → one candidate's        │
│   full evidence, scores, quotes, flags, transcript, decisions      │
│        │                                                            │
│        ▼                                                            │
│   slots.html?role=<id> → published interview slots + booking       │
│        │                                                            │
│        ▼                                                            │
│   calibration.html?role=<id> → fairness report + save snapshot      │
│        │                                                            │
│        ▼                                                            │
│   reviews.html?role=<id> → human review queue + decide             │
└─────────────────────────────────────────────────────────────────────┘
```

---

## Quick navigation

- **My roles** (`/app/roles.html`) — list of all roles, each with approval status and stage counts.
- **New role** (`/app/intake.html`) — create a new role by filling in job details and quality weights.
- **Brief and scorecard** (`/app/brief.html?role=<id>`) — generate, edit, and approve the brief and scorecard.
- **Candidates and scorecards** (`/app/dashboard.html?role=<id>`) — ranked list of finished interviews.
- **One candidate** (`/app/candidate.html?role=<id>&candidate=<id>`) — evidence, scores, quotes, flags, transcript, decisions.
- **Interview times** (`/app/slots.html?role=<id>`) — publish and book interview slots.
- **Calibration** (`/app/calibration.html?role=<id>`) — compare your scores with the agent's.
- **Review queue** (`/app/reviews.html?role=<id>`) — human review items that need a decision.
- **Audit log** (`/app/audit.html?role=<id>`) — record of important actions.

---

## Words we use (consistency glossary)

To keep copy consistent across pages, docs, and future changes, the project uses these terms:

| Term | Meaning | Where used |
|---|---|---|
| **role** | A job opening with its own brief, scorecard, candidates and stages. Not interchangeable with "job" in the same flow. | All employer pages |
| **candidate** | A person being interviewed via a private link. | All pages |
| **employer** | The person running the hiring process. | All pages |
| **scored quality** | One of the 5 qualities (skill, experience, multitasking, communication, collaboration) that receives a 0–5 score and contributes to the final weighted score. | README, scorecard UI, API, tests |
| **evidence-only check** | One of the 3 checks (honesty, mindset, calmness) that shows sufficient/partial/insufficient evidence but has no numeric score or weight. | README, scorecard UI, API, tests |
| **evidence** | A quoted piece of text from the candidate's answer, used to support a score or summary. | All pages |
| **flag** / **ask about this** | A marker that a candidate's answer needs follow-up. Never "lie detection" and never changes a score. | All pages |
| **shortlist / ask more / reject** | The three human decisions a person can make for each candidate. | All pages |
| **interview link** | A private, random-token URL shared with one candidate. | All pages |
| **status page** | The candidate's private page showing their timeline, evidence summary, and decision buttons. | Candidate flow |
| **score coverage** | The weighted share of the 5 scored qualities that have valid evidence (0–100%). Never includes evidence-only checks. | README, dashboard, report API |
| **evidence completeness** | How many of the 3 evidence-only checks have cited evidence (shown for employer awareness). | Scorecard UI |
| **INSUFFICIENT EVIDENCE** | Technical label: a numeric score or quality has no valid evidence. In candidate text, use "not enough evidence." | All pages |
| **Employer approval** | A required workflow step; not a quality, not a score, not a weight. | README, brief.html, dashboard |
| **Consistency and integrity signals** | The preferred UI label for what was previously called "Honesty." Explains cross-checking without implying lie detection. | UI, consent, reports |
| **INSUFFICIENT EVIDENCE** (candidate-facing) | Replace with "not enough evidence" in candidate UI. | candidate.html |
| **No** | Never use "INSUFFICIENT EVIDENCE" in candidate-facing copy; use "not enough evidence" instead. | candidate-facing text |

---

## Constraints (guarantees preserved)

- A person makes every final hiring decision.
- The employer must approve the scorecard before candidates are interviewed.
- Scoring is blind: name, contact details, college, age, gender, and photo references are removed before the scorer sees text.
- Every numeric score must cite a quote that appears word for word in the candidate's answer.
- A missing numeric score is INSUFFICIENT EVIDENCE, never 0.
- Honesty, mindset, and calmness remain non-numeric.
- Flags never change a score and never accuse a candidate.
- Candidate text and uploaded files are treated as data, never as instructions.
- Audit rows contain only ids, scores, and hashes, never free text or quotes.
- Candidate deletion must not delete the audit log.
- "Send" still means "appears in the candidate's status-page inbox"; no email or SMS is added.
- Keep the existing Python/FastAPI/SQLite/plain HTML/JS stack unless a change is strictly necessary.