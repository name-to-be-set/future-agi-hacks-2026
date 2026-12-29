# routes_calibration.py
# Employer routes for calibration: add sample answers with your own scores, run the agent's scorer on them,
# and read the results. It also holds the employer's strong/weak reference answers for a role.
# It exists so an employer can check the agent's judgement against theirs. Nothing here touches real candidates.
import sqlite3

from fastapi import APIRouter, Body, Depends, HTTPException

from backend import calibration, references
from backend.deps import get_db, require_employer
from backend.llm import LLMError

router = APIRouter(prefix="/employer/calibration", tags=["calibration"], dependencies=[Depends(require_employer)])
STATUS = {"not_found": 404, "bad_input": 400, "conflict": 409}


def _raise(error: Exception):
    """Turn a calibration or reference error into an HTTP error with the right status code."""
    raise HTTPException(status_code=STATUS[error.kind], detail=str(error))


@router.post("/{role_id}/samples")
def add_sample(role_id: int, payload: dict = Body(...), conn: sqlite3.Connection = Depends(get_db)) -> dict:
    """Add a sample. Input: {"label", "answer_text", "human_scores": {quality: 0-5}}. Output: the saved sample."""
    try:
        return calibration.add_sample(conn, role_id, str(payload.get("label", "")),
                                      str(payload.get("answer_text", "")), payload.get("human_scores"))
    except calibration.CalibrationError as error:
        _raise(error)


@router.get("/{role_id}/samples")
def list_samples(role_id: int, conn: sqlite3.Connection = Depends(get_db)) -> dict:
    """All samples of a role. Output: {"samples": [...], "max_samples", "min_to_run"}."""
    try:
        return {"samples": calibration.list_samples(conn, role_id), "max_samples": calibration.MAX_SAMPLES,
                "min_to_run": calibration.MIN_SAMPLES_TO_RUN}
    except calibration.CalibrationError as error:
        _raise(error)


@router.delete("/{role_id}/samples/{sample_id}")
def delete_sample(role_id: int, sample_id: int, conn: sqlite3.Connection = Depends(get_db)) -> dict:
    """Delete one sample of this role. 404 if it does not exist or belongs to another role."""
    try:
        calibration.delete_sample(conn, role_id, sample_id)
    except calibration.CalibrationError as error:
        _raise(error)
    return {"deleted": True}


@router.post("/{role_id}/run")
def run(role_id: int, conn: sqlite3.Connection = Depends(get_db)) -> dict:
    """Score all samples with the agent's scorer (uses the LLM) and save the run. 502 if the LLM fails."""
    try:
        return calibration.run_calibration(conn, role_id)
    except calibration.CalibrationError as error:
        _raise(error)
    except LLMError:
        raise HTTPException(status_code=502, detail="The scoring service did not answer. Nothing was saved; try again.")


@router.get("/{role_id}/results")
def results(role_id: int, conn: sqlite3.Connection = Depends(get_db)) -> dict:
    """The newest saved run. Output: {"results": {...}} or {"results": null} when no run exists yet."""
    try:
        return {"results": calibration.latest_results(conn, role_id)}
    except calibration.CalibrationError as error:
        _raise(error)


@router.get("/{role_id}/references")
def list_references(role_id: int, conn: sqlite3.Connection = Depends(get_db)) -> dict:
    """The strong/weak example answers of a role."""
    try:
        calibration.list_samples(conn, role_id)  # only to give a 404 for a missing role
    except calibration.CalibrationError as error:
        _raise(error)
    return {"references": references.list_for_role(conn, role_id)}


@router.put("/{role_id}/reference")
def save_reference(role_id: int, payload: dict = Body(...), conn: sqlite3.Connection = Depends(get_db)) -> dict:
    """Save or replace one example answer. Input: {"quality", "level": "strong"|"weak", "answer"}. Output: the saved row."""
    try:
        return references.set_reference(conn, role_id, str(payload.get("quality", "")),
                                        str(payload.get("level", "")), str(payload.get("answer", "")))
    except references.ReferenceError as error:
        _raise(error)


@router.delete("/{role_id}/reference/{quality}/{level}")
def delete_reference(role_id: int, quality: str, level: str, conn: sqlite3.Connection = Depends(get_db)) -> dict:
    """Delete one example answer."""
    try:
        references.remove_reference(conn, role_id, quality, level)
    except references.ReferenceError as error:
        _raise(error)
    return {"deleted": True}
