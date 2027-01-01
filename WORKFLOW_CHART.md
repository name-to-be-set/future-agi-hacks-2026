# AI Hiring Agent — Workflow Chart

## 0. roles.html — "My roles"
- Lists every role: brief status, approval status, candidate count, interview-link status
- Button: "Create a role" → intake.html
- Per role: Brief, Dashboard, Interview times, Calibration, Review queue, Audit log, Fairness report (if enabled)

## 1. intake.html — Employer intake
- Job details, success measures, uploaded notes/PDFs
- Employer sets how much each **scored quality** matters (5 qualities, weights must sum to 100%)
- Employer sets evidence-only checks (honesty, mindset, calmness — no weights, just evidence)
- Start date is validated in the browser and on the server
- Submit → creates role in DB with approved=0
- Shows: **"Next: create and approve the role brief"** → /app/brief.html?role=<id>

---
## 2. brief.html?role=<id> — Brief and scorecard
- Shows the brief and the scorecard
- Scorecard starts as **"not generated"**
- Button: **"Generate"** or **"Regenerate"** → POST /employer/generate
  - LLM writes brief + scorecard
  - Saves generated version, sets approved=0
- Button: **"Save my edits"** → PUT /employer/brief
- Shows: **5 scored qualities with weights** (each weight %, must total 100%)
- Shows: **3 evidence-only checks with no weights** (sufficient/partial/insufficient evidence)
- Warns if scored weights do not total 100%
- Button: **"Approve"** → POST /employer/approve
  - Blocked if there are unsaved edits
  - Blocked if scored weights do not total 100%
  - On success: role.approved=1

---
## 3. Create interview link
- Available from roles.html or the approved brief page
- Creates a long random token
- Sets expiry time and maximum uses
- Shows: "Copy interview link"
- Link status is visible: not created / active / expired / used

---
## 4. Candidate interview — candidate.html?token=<token>
- Consent notice: AI is used, what is recorded, retention, human review, accommodation, and data deletion
- Candidate gives consent
- State machine asks the planned questions
- Candidate can pause, resume, and delete data
- After every answer: evidence quotes are saved with turn numbers
- After the last answer: status link is shown
  → candidate_status.html?token=<token>

---
## 5. Candidate status page — candidate_status.html?token=<token>
- Shows: **"Submitted"** and the review timeline
- Shows: what happens next
- Button: **"Ask for a human review"**
- Button: **"Ask for an accommodation"**
- If shortlisted: link to slots.html?token=<token>
- After a person decided: candidate sees only their own evidence summary

---
## 6. dashboard.html?role=<id> — Employer dashboard
- Guard: role must be approved; otherwise redirect to brief
- Loads: GET /report/{roleId} → ranked, name-hidden list
- Counts by stage: Interviewed, In review, Shortlisted, Physical interview, Offer, Closed
- **"Waiting for a reply"** panel: decided but no approved message
- Filters keep their selected state after reload
- Empty state: **"No candidates yet. Create an interview link."**
- Each candidate row: score, coverage, confidence, flags, stage
- Link: candidate.html?role=<id>&candidate=<id>

---
## 7. candidate.html?role=<id>&candidate=<id> — One candidate
- Scores, reasons, and quotes with turn numbers
- Evidence-only checks: sufficient / partial / insufficient
- Flags shown as **"ask about this"**, never as proof of lying
- Full transcript
- Buttons: Shortlist, Ask more, Reject
  - Decision requires confirmation and a reason
- Message draft: employer edits and approves before sending

---
## 8. reviews.html?role=<id> — Human review queue
- Guard: role must be approved
- Shows candidates who need a person to look at the evidence
- Reasons for review: low score, no scored quality, low confidence, or checker rejection
- Each item: reasons, evidence trail, decision required
- After a decision: candidate moves to a new stage, audit log entry

---
## 9. slots.html?role=<id> — Interview times
- Employer publishes interview slots (date, time, capacity)
- Shortlisted candidates pick one slot
- A slot cannot be over-booked
- Booking prepares a confirmation **draft** (not sent)
- Shows booked slots and available slots

---
## 10. calibration.html?role=<id> — Fairness report (optional, ENABLE_FAIRNESS=1)
- Enter 3–5 anonymous samples with your own 0–5 scores
- Run the agent, see human vs agent, gap, mean absolute gap, share within one point
- "No score" is shown for insufficient evidence, never 0
- Save snapshot → stores stats for future comparison

---
## 11. audit.html?role=<id> — Audit log
- Record of important actions (who, what, when)
- Triggers block UPDATE and DELETE
- Rows hold only ids, scores, and hashes
- Answers and quotes never enter the log
- Candidate deletion does not delete the audit log

---
## Key Flow Summary

```
roles.html
  │
  ▼
intake.html  ── submit ──► role created (approved=0)
  │
  ▼
brief.html?role=<id>  ── generate ──► brief + scorecard saved (approved=0)
  │                         │
  │                         └─ approve ──► role.approved=1
  │                                    │
  │                                    ▼
  │                              create interview link
  │                                    │
  │                                    ▼
  │                          candidate.html?token=<token>
  │                                    │
  │                                    ▼
  │                      candidate_status.html?token=<token>
  │                                    │
  │                                    ▼
  │                              (interview complete)
  │                                    │
  ▼                                   ▼
dashboard.html?role=<id>         reviews.html?role=<id>
  │                                       │
  │                       candidate moves to new stage
  │                                       │
  ▼                                       ▼
candidate.html?role&candidate   slots.html?role=<id>
                              │
                              ▼
               calibration.html?role=<id> (optional)