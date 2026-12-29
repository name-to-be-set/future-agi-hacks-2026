# assistant.py
# The employer assistant: a chat helper that can READ candidates, scorecards, flags and stages, and can PROPOSE message
# drafts and interview slots. It exists to save the employer time while keeping every decision with a person.
# Safety design:
#  - The language model sees only what the employer typed, never candidate text, so text written by a candidate
#    cannot give it instructions. Tool results are shown by code, not retold by the model.
#  - There is no tool to reject, shortlist, hire, move a stage, approve or send. This file never imports those functions.
#  - A write tool only saves a "pending" proposal. It runs when the employer confirms it, and both steps are audited.

import json
import sqlite3
from datetime import datetime, timedelta
from typing import Literal

from pydantic import BaseModel

from backend import audit, messages, scorecard, scoring, slots, stages
from backend.llm import LLMError, call_llm_json, load_prompt
from backend.tracing import traced_step
from db.database import CANDIDATE_STAGES, get_row, insert_row, list_rows, update_row

READ_TOOLS = ("list_candidates", "get_candidate", "get_scorecard")
WRITE_TOOLS = ("draft_message", "propose_slots")
MAX_MESSAGE_CHARS = 1000
MAX_HISTORY = 6
DEFAULT_SLOT_COUNT = 3
MAX_SLOT_COUNT = 10
TEMPLATE_TO_KIND = {template: kind for kind, template in messages.TEMPLATE_TYPE.items()}


class AssistantError(Exception):
    """An assistant request that cannot be done. kind: not_found, bad_input, conflict."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


class Choice(BaseModel):
    """What the model decided from the employer's message: one tool (or none) and its inputs."""
    tool: Literal["list_candidates", "get_candidate", "get_scorecard", "draft_message", "propose_slots"] | None = None
    candidate_id: int | None = None
    stage: str | None = None
    template_type: str | None = None
    count: int | None = None
    reply: str = ""


# ---------- read tools (open) ----------

def _label(candidate_id: int) -> str:
    return f"Candidate #{candidate_id}"


def _weights(conn: sqlite3.Connection, role_id: int) -> dict:
    """The scorecard weights of a role (empty if there is no scorecard yet)."""
    plan = scorecard.load_plan(conn, role_id)
    return plan["scorecard"]["weights"] if plan and plan["scorecard"] else {}


def _own_candidate(conn: sqlite3.Connection, role_id: int, candidate_id) -> dict:
    """The candidate, if they belong to this role. Errors: AssistantError."""
    if isinstance(candidate_id, bool) or not isinstance(candidate_id, int):
        raise AssistantError("bad_input", "Tell me which candidate, for example 'Candidate #12'.")
    candidate = get_row(conn, "candidates", candidate_id)
    if candidate is None or candidate["role_id"] != role_id or candidate["status"] == "in_progress":
        raise AssistantError("not_found", f"I cannot find {_label(candidate_id)} among the finished interviews of this role.")
    return candidate


def list_candidates(conn: sqlite3.Connection, role_id: int, stage: str | None = None) -> dict:
    """Finished candidates of the role, best first, optionally only one stage. Names are never included.
    Output: {"stage", "candidates": [{candidate_id, label, stage, final_percent, coverage, decision}]}."""
    if stage is not None and stage not in CANDIDATE_STAGES:
        raise AssistantError("bad_input", "The stage must be one of: " + ", ".join(CANDIDATE_STAGES) + ".")
    weights, rows = _weights(conn, role_id), []
    for candidate in list_rows(conn, "candidates", role_id=role_id):
        if candidate["status"] == "in_progress" or (stage and candidate["stage"] != stage):
            continue
        _, summary = scoring.load_summary(conn, candidate["id"], weights)
        decisions = list_rows(conn, "decisions", candidate_id=candidate["id"])
        rows.append({"candidate_id": candidate["id"], "label": _label(candidate["id"]), "stage": candidate["stage"],
                     "final_percent": summary["final_percent"], "coverage": summary["coverage"],
                     "decision": decisions[-1]["decision"] if decisions else None})
    rows.sort(key=lambda r: (r["final_percent"] is None, -(r["final_percent"] or 0)))
    return {"stage": stage, "candidates": rows}


def get_candidate(conn: sqlite3.Connection, candidate_id: int) -> dict:
    """One candidate in short: stage, decision, final score and coverage, evidence level of the soft qualities,
    flag types ("ask about this"), and how many requests the candidate made. No name and no quotes."""
    candidate = get_row(conn, "candidates", candidate_id)
    scores, summary = scoring.load_summary(conn, candidate_id, _weights(conn, candidate["role_id"]))
    decisions = list_rows(conn, "decisions", candidate_id=candidate_id)
    return {"candidate_id": candidate_id, "label": _label(candidate_id), "stage": candidate["stage"],
            "stage_label": stages.STAGE_LABELS[candidate["stage"]], "status": candidate["status"],
            "decision": decisions[-1]["decision"] if decisions else None,
            "final_percent": summary["final_percent"], "coverage": summary["coverage"], "confidence": summary["confidence"],
            "soft_skills": {s["quality"]: s["level"] for s in scoring.soft_summaries(conn, candidate_id)},
            "ask_about": [f["type"] for f in list_rows(conn, "flags", candidate_id=candidate_id)],
            "open_requests": len([r for r in list_rows(conn, "review_requests", candidate_id=candidate_id) if r["status"] == "open"])}


def get_scorecard(conn: sqlite3.Connection, candidate_id: int) -> dict:
    """The evidence-backed scorecard of one candidate: each numeric quality with score or 'insufficient evidence',
    its quotes and turn numbers, and the soft qualities as evidence summaries."""
    candidate = get_row(conn, "candidates", candidate_id)
    scores, summary = scoring.load_summary(conn, candidate_id, _weights(conn, candidate["role_id"]))
    return {"candidate_id": candidate_id, "label": _label(candidate_id), "final_percent": summary["final_percent"],
            "coverage": summary["coverage"],
            "qualities": scoring.quality_rows(conn, candidate_id, scores, _weights(conn, candidate["role_id"])),
            "soft_skills": scoring.soft_summaries(conn, candidate_id)}


# ---------- write tools (proposals only) ----------

def _propose_draft(conn: sqlite3.Connection, role_id: int, candidate_id, template_type) -> dict:
    """Check that the draft can be written, and describe it. Nothing is saved yet. Errors: AssistantError."""
    candidate = _own_candidate(conn, role_id, candidate_id)
    if template_type not in TEMPLATE_TO_KIND:
        raise AssistantError("bad_input", "template_type must be one of: " + ", ".join(TEMPLATE_TO_KIND) + ".")
    try:
        messages.compose_body(conn, candidate["id"], TEMPLATE_TO_KIND[template_type])
    except messages.MessageError as error:
        raise AssistantError("conflict", str(error))
    return {"candidate_id": candidate["id"], "template_type": template_type}


def propose_times(count: int, now: datetime | None = None) -> list[tuple[str, str]]:
    """Suggest interview times: 10:00 to 10:30 on the next weekdays, starting tomorrow. Pure and deterministic."""
    day = ((now or datetime.now()) + timedelta(days=1)).replace(hour=10, minute=0, second=0, microsecond=0)
    times = []
    while len(times) < count:
        if day.weekday() < 5:
            times.append((day.isoformat(timespec="minutes"), (day + timedelta(minutes=30)).isoformat(timespec="minutes")))
        day += timedelta(days=1)
    return times


def _propose_slots(conn: sqlite3.Connection, role_id: int, count) -> dict:
    count = DEFAULT_SLOT_COUNT if count is None else count
    if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= MAX_SLOT_COUNT:
        raise AssistantError("bad_input", f"Ask for 1 to {MAX_SLOT_COUNT} times.")
    return {"count": count}


def describe(conn: sqlite3.Connection, action: dict) -> dict:
    """A readable description of a pending action, so the employer sees what they are confirming."""
    args = json.loads(action["args_json"])
    if action["tool"] == "draft_message":
        kind = TEMPLATE_TO_KIND[args["template_type"]]
        try:
            text = messages.compose_body(conn, args["candidate_id"], kind)
        except messages.MessageError as error:
            text = f"(cannot be written now: {error})"
        return {"summary": f"Create a DRAFT {args['template_type']} message for {_label(args['candidate_id'])}. "
                           "It is not approved and not sent.", "text": text}
    times = propose_times(args["count"])
    return {"summary": f"Publish {args['count']} interview time(s), 30 minutes each, capacity 1.",
            "times": [f"{start.replace('T', ' ')} to {end[11:]}" for start, end in times]}


def _record_proposal(conn: sqlite3.Connection, role_id: int, tool: str, args: dict) -> dict:
    action_id = insert_row(conn, "assistant_actions", {"role_id": role_id, "tool": tool, "args_json": json.dumps(args)})
    audit.record(conn, actor="agent", action="assistant_proposal", role_id=role_id, entity_type="assistant_action",
                 entity_id=action_id, detail={"tool": tool}, output={"pending": True})
    return {"id": action_id, "tool": tool, "status": "pending", **describe(conn, get_row(conn, "assistant_actions", action_id))}


# ---------- chat ----------

def chat(conn: sqlite3.Connection, role_id: int, message: str, history: list[str] | None = None) -> dict:
    """Answer one employer message.

    Input: role id, the message (1 to 1000 characters) and optionally the employer's earlier messages.
    Output: {"reply", "tool", "result", "pending_action"}. A read tool runs now. A write tool only returns a pending
    proposal. If the model answers without a tool, its short reply is returned. Errors: AssistantError (bad_input,
    not_found). If the model service fails, a plain "not available" reply is returned (the dashboard still works).
    """
    if get_row(conn, "roles", role_id) is None:
        raise AssistantError("not_found", "Role not found.")
    message = (message or "").strip()
    if not message or len(message) > MAX_MESSAGE_CHARS:
        raise AssistantError("bad_input", f"Write 1 to {MAX_MESSAGE_CHARS} characters.")
    earlier = [str(h).strip()[:MAX_MESSAGE_CHARS] for h in (history or [])[-MAX_HISTORY:] if str(h).strip()]
    prompt = ("Earlier messages from the employer:\n" + "\n".join(f"- {h}" for h in earlier) + "\n\n" if earlier else "") \
        + "New message from the employer:\n" + message
    try:
        with traced_step("assistant_chat"):
            choice = call_llm_json(load_prompt("assistant"), [{"role": "user", "content": prompt}], Choice, timeout=60)
    except LLMError:
        return {"reply": "The assistant is not available right now. You can still use the dashboard.", "tool": None,
                "result": None, "pending_action": None}
    if choice.tool is None:
        return {"reply": choice.reply.strip()[:500] or "I can list candidates, show a scorecard, or propose a draft message or interview times.",
                "tool": None, "result": None, "pending_action": None}
    try:
        outcome = _run_tool(conn, role_id, choice)
        worked = True
    except AssistantError as error:
        outcome = {"reply": str(error), "tool": choice.tool, "result": None, "pending_action": None}
        worked = False
    # Every tool call is logged, including the ones that were refused.
    audit.record(conn, actor="agent", action="assistant_tool", role_id=role_id, candidate_id=choice.candidate_id,
                 entity_type="assistant", entity_id=role_id, detail={"tool": choice.tool, "write": choice.tool in WRITE_TOOLS},
                 output={"ok": worked})
    return outcome


def _run_tool(conn: sqlite3.Connection, role_id: int, choice: Choice) -> dict:
    """Run a read tool now, or turn a write tool into a pending proposal."""
    if choice.tool == "list_candidates":
        result = list_candidates(conn, role_id, choice.stage)
        return {"reply": f"{len(result['candidates'])} candidate(s).", "tool": choice.tool, "result": result, "pending_action": None}
    if choice.tool in ("get_candidate", "get_scorecard"):
        candidate = _own_candidate(conn, role_id, choice.candidate_id)
        result = (get_candidate if choice.tool == "get_candidate" else get_scorecard)(conn, candidate["id"])
        return {"reply": f"Here is {_label(candidate['id'])}.", "tool": choice.tool, "result": result, "pending_action": None}
    if choice.tool == "draft_message":
        args = _propose_draft(conn, role_id, choice.candidate_id, choice.template_type)
    else:
        args = _propose_slots(conn, role_id, choice.count)
    proposal = _record_proposal(conn, role_id, choice.tool, args)
    return {"reply": "I prepared this for you. Nothing happens until you confirm it.", "tool": choice.tool,
            "result": None, "pending_action": proposal}


# ---------- the employer's confirmation ----------

def pending(conn: sqlite3.Connection, role_id: int) -> list[dict]:
    """The proposals of this role that still wait for the employer, each with its description."""
    return [{"id": a["id"], "tool": a["tool"], "status": a["status"], **describe(conn, a)}
            for a in list_rows(conn, "assistant_actions", role_id=role_id) if a["status"] == "pending"]


def _load_pending(conn: sqlite3.Connection, action_id: int) -> dict:
    action = get_row(conn, "assistant_actions", action_id)
    if action is None:
        raise AssistantError("not_found", "That proposal does not exist.")
    if action["status"] != "pending":
        raise AssistantError("conflict", f"That proposal was already {action['status']}.")
    return action


def confirm(conn: sqlite3.Connection, action_id: int, by_human: str) -> dict:
    """The employer confirms a proposal, and only then does it run.
    draft_message creates a DRAFT (not approved, not sent). propose_slots publishes the slots.
    Output: {"id", "status": "confirmed", "result"}. Errors: AssistantError (not_found, conflict when already decided
    or when the action can no longer be done, in which case it is marked 'failed')."""
    action = _load_pending(conn, action_id)
    label = (by_human or "").strip()[:100]
    if not label:
        raise AssistantError("bad_input", "Say who is confirming (your name).")
    args = json.loads(action["args_json"])
    try:
        if action["tool"] == "draft_message":
            draft = messages.draft_message(conn, args["candidate_id"], TEMPLATE_TO_KIND[args["template_type"]])
            result = {"message_id": draft["id"], "status": draft["status"]}
        else:
            made = [slots.create_slot(conn, action["role_id"], start, end, "", 1)["id"] for start, end in propose_times(args["count"])]
            result = {"slot_ids": made}
    except (messages.MessageError, slots.SlotError) as error:
        update_row(conn, "assistant_actions", action_id, {"status": "failed", "result_json": json.dumps({"error": str(error)}),
                                                          "decided_by": label, "decided_at": datetime.now().isoformat(timespec="seconds")})
        raise AssistantError("conflict", f"It could not be done: {error}")
    update_row(conn, "assistant_actions", action_id, {"status": "confirmed", "result_json": json.dumps(result),
                                                      "decided_by": label, "decided_at": datetime.now().isoformat(timespec="seconds")})
    audit.record(conn, actor="human", actor_label=label, action="assistant_confirmed", role_id=action["role_id"],
                 candidate_id=args.get("candidate_id"), entity_type="assistant_action", entity_id=action_id,
                 detail={"tool": action["tool"]}, output={"confirmed": True})
    return {"id": action_id, "status": "confirmed", "result": result}


def cancel(conn: sqlite3.Connection, action_id: int, by_human: str) -> dict:
    """The employer says no. Nothing is done. Errors: AssistantError (not_found, conflict if already decided)."""
    action = _load_pending(conn, action_id)
    label = (by_human or "employer").strip()[:100] or "employer"
    update_row(conn, "assistant_actions", action_id, {"status": "cancelled", "decided_by": label,
                                                      "decided_at": datetime.now().isoformat(timespec="seconds")})
    audit.record(conn, actor="human", actor_label=label, action="assistant_cancelled", role_id=action["role_id"],
                 entity_type="assistant_action", entity_id=action_id, detail={"tool": action["tool"]}, output={"cancelled": True})
    return {"id": action_id, "status": "cancelled"}
