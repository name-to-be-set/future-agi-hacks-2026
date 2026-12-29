# calibration.py
# Employer calibration: the employer enters 3-5 anonymous sample answers and their own 0-5 score per quality,
# the agent scores the same answers, and the gap between the two is shown.
# It exists so an employer can check the agent's judgement before real candidates arrive.
# Calibration data is stored in its own tables and never touches any real candidate's score.

import json
import sqlite3

from backend import audit, references, scorecard
from backend.qualities import NUMERIC_QUALITIES
from backend.redaction import redact
from backend.scoring import run_scorer
from backend.tracing import traced_step
from db.database import delete_row, get_row, insert_row, list_rows

MAX_SAMPLES = 5           # per role (3-5 samples keep the number of LLM calls small)
MIN_SAMPLES_TO_RUN = 3    # fewer samples than this is too little to compare
MIN_FOR_VERDICT = 3       # fewer compared scores than this is too little to judge
MAX_ANSWER_CHARS = 3000
MAX_LABEL_CHARS = 60
WITHIN = 1.0              # "close" means the agent is within one point of the employer
CLOSE_GAP = 0.5           # mean absolute gap that counts as "close"
FAR_GAP = 1.0             # mean absolute gap above this counts as "far"

NOTE = ("This compares the agent with one person's scores on a few samples. It does not show whether that "
        "person's scoring is fair. The checker step is not part of this comparison. 'No score' means the agent "
        "found insufficient evidence; it is not a zero and is left out of the gap numbers.")


class CalibrationError(Exception):
    """A calibration request that cannot be done. kind: not_found, bad_input, conflict."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


def _check_score(value) -> float:
    """Validate one human score: a number from 0 to 5 in steps of 0.5. Raises CalibrationError otherwise."""
    if isinstance(value, bool):
        raise CalibrationError("bad_input", "Each score must be a number from 0 to 5.")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise CalibrationError("bad_input", "Each score must be a number from 0 to 5.")
    if not 0 <= number <= 5 or (number * 2) % 1 != 0:
        raise CalibrationError("bad_input", "Each score must be from 0 to 5, in steps of 0.5.")
    return number


def _sample_view(row: dict) -> dict:
    """Turn a stored row into the shape the API returns (scores as a dict)."""
    return {"id": row["id"], "role_id": row["role_id"], "label": row["label"], "answer_text": row["answer_text"],
            "human_scores": json.loads(row["human_scores_json"]), "created_at": row["created_at"]}


def add_sample(conn: sqlite3.Connection, role_id: int, label: str, answer_text: str, human_scores: dict) -> dict:
    """Save one sample answer with the employer's own score per quality.

    Input: role id, a short label, the answer text (redacted before saving), and {quality: score 0-5}.
    Output: the saved sample. Errors: CalibrationError (not_found: role; bad_input: label, text, qualities,
    scores; conflict: already MAX_SAMPLES samples).
    """
    if get_row(conn, "roles", role_id) is None:
        raise CalibrationError("not_found", "Role not found.")
    label = (label or "").strip()
    if not label or len(label) > MAX_LABEL_CHARS:
        raise CalibrationError("bad_input", f"Give the sample a label of 1 to {MAX_LABEL_CHARS} characters.")
    text = (answer_text or "").strip()
    if not text:
        raise CalibrationError("bad_input", "The sample answer is empty.")
    if len(text) > MAX_ANSWER_CHARS:
        raise CalibrationError("bad_input", f"The sample answer is too long (max {MAX_ANSWER_CHARS} characters).")
    if not isinstance(human_scores, dict) or not human_scores:
        raise CalibrationError("bad_input", "Give your score for at least one quality.")
    unknown = [q for q in human_scores if q not in NUMERIC_QUALITIES]
    if unknown:
        raise CalibrationError("bad_input", "Only numeric qualities can be calibrated: " + ", ".join(NUMERIC_QUALITIES) + ".")
    scores = {quality: _check_score(value) for quality, value in human_scores.items()}
    if len(list_rows(conn, "calibration_samples", role_id=role_id)) >= MAX_SAMPLES:
        raise CalibrationError("conflict", f"A role can have at most {MAX_SAMPLES} samples.")
    # Same blind rule as real candidates: the scorer only sees redacted text.
    cleaned = redact(text, first_line_name=False).text
    sample_id = insert_row(conn, "calibration_samples", {
        "role_id": role_id, "label": label, "answer_text": cleaned, "human_scores_json": json.dumps(scores)})
    return _sample_view(get_row(conn, "calibration_samples", sample_id))


def list_samples(conn: sqlite3.Connection, role_id: int) -> list[dict]:
    """All samples of a role, oldest first. Errors: CalibrationError not_found if the role is missing."""
    if get_row(conn, "roles", role_id) is None:
        raise CalibrationError("not_found", "Role not found.")
    return [_sample_view(r) for r in list_rows(conn, "calibration_samples", role_id=role_id)]


def delete_sample(conn: sqlite3.Connection, role_id: int, sample_id: int) -> None:
    """Delete one sample of this role. Errors: CalibrationError not_found (also when it belongs to another role)."""
    row = get_row(conn, "calibration_samples", sample_id)
    if row is None or row["role_id"] != role_id:
        raise CalibrationError("not_found", "Sample not found.")
    delete_row(conn, "calibration_samples", sample_id)


def compute_results(rows: list[dict]) -> dict:
    """Work out the gap numbers from comparison rows. Pure maths, so it can be tested exactly.

    Input: rows with "human" (0-5) and "agent" (0-5, or None for insufficient evidence), plus "quality".
    Output: rows with "gap" added (agent minus human, None when the agent gave no score) and the summary:
    n_compared, n_no_score, mean_abs_gap, mean_signed_gap, share_within_one (0-1), verdict.
    A "no score" row is never counted as zero: it is left out of every number.
    """
    out = []
    for row in rows:
        gap = None if row["agent"] is None else round(row["agent"] - row["human"], 2)
        out.append({**row, "gap": gap})
    compared = [r for r in out if r["gap"] is not None]
    mean_abs = round(sum(abs(r["gap"]) for r in compared) / len(compared), 2) if compared else None
    mean_signed = round(sum(r["gap"] for r in compared) / len(compared), 2) if compared else None
    share = round(sum(1 for r in compared if abs(r["gap"]) <= WITHIN) / len(compared), 2) if compared else None
    if len(compared) < MIN_FOR_VERDICT:
        verdict = "too_few"
    elif mean_abs <= CLOSE_GAP:
        verdict = "close"
    elif mean_abs <= FAR_GAP:
        verdict = "some_gap"
    else:
        verdict = "far"
    return {"rows": out, "n_compared": len(compared), "n_no_score": len(out) - len(compared),
            "mean_abs_gap": mean_abs, "mean_signed_gap": mean_signed, "share_within_one": share,
            "verdict": verdict, "note": NOTE}


def run_calibration(conn: sqlite3.Connection, role_id: int) -> dict:
    """Score every sample with the agent's scorer, compare with the human scores, and save the run.

    Output: the results dict (see compute_results) plus run_id and created_at. Samples are never changed.
    Errors: CalibrationError (not_found: role; conflict: fewer than MIN_SAMPLES_TO_RUN samples, or no scorecard);
    LLMError from the scorer is not caught here, and nothing is saved when it happens.
    """
    samples = list_samples(conn, role_id)
    if len(samples) < MIN_SAMPLES_TO_RUN:
        raise CalibrationError("conflict", f"Add at least {MIN_SAMPLES_TO_RUN} sample answers first.")
    plan = scorecard.load_plan(conn, role_id)
    if plan["scorecard"] is None:
        raise CalibrationError("conflict", "Generate the scorecard first; the scorer needs it.")
    plan["references"] = references.by_quality(conn, role_id)  # the same yardstick the real scoring uses
    rows = []
    with traced_step("calibration_run", samples=len(samples)):
        for sample in samples:
            for quality, human in sample["human_scores"].items():
                evidence_row = {"id": sample["id"], "quote": sample["answer_text"], "turn_no": 1, "strength": "medium"}
                items = run_scorer(plan, plan["title"], {quality: [evidence_row]})
                item = items[0] if items else None
                agent = item.score if item and item.score is not None else None
                rows.append({"sample_id": sample["id"], "label": sample["label"], "quality": quality, "human": human,
                             "agent": agent, "reason": (item.reason.strip() if item else "") or "Insufficient evidence"})
    results = compute_results(rows)
    run_id = insert_row(conn, "calibration_runs", {"role_id": role_id, "results_json": json.dumps(results)})
    audit.record(conn, actor="agent", action="calibration_run", role_id=role_id, prompts=("score",),
                 inputs=[[r["sample_id"], r["quality"], r["human"]] for r in rows],
                 output={"run_id": run_id, "compared": results["n_compared"], "no_score": results["n_no_score"],
                         "mean_abs_gap": results["mean_abs_gap"] or 0})
    return {**results, "run_id": run_id, "created_at": get_row(conn, "calibration_runs", run_id)["created_at"]}


def latest_results(conn: sqlite3.Connection, role_id: int) -> dict | None:
    """The newest saved run of a role, or None if none was run. Errors: CalibrationError not_found for a missing role."""
    if get_row(conn, "roles", role_id) is None:
        raise CalibrationError("not_found", "Role not found.")
    runs = list_rows(conn, "calibration_runs", role_id=role_id)
    if not runs:
        return None
    last = runs[-1]
    return {**json.loads(last["results_json"]), "run_id": last["id"], "created_at": last["created_at"]}
