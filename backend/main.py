# main.py
# Entry point of the FastAPI backend for the AI Hiring Agent.
# It exists so the whole app starts from one place; routers and pages are attached here.

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from backend.demo_mode import prepare_demo_database

from backend.llm import load_env_file
from backend.routes_assistant import router as assistant_router
from backend.routes_calibration import router as calibration_router
from backend.routes_candidate import router as candidate_router
from backend.routes_employer import router as employer_router
from backend.routes_interview import router as interview_router
from backend.routes_messages import router as messages_router
from backend.routes_privacy import router as privacy_router
from backend.routes_report import router as report_router
from backend.routes_slots import router as slots_router
from backend.tracing import setup_tracing, shutdown_tracing

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Start tracing when the server starts (only if Future AGI keys are set) and flush it on exit."""
    load_env_file()  # makes EMPLOYER_TOKEN and other settings from .env visible to the app
    if prepare_demo_database():
        logger.info("Demo mode: started from demo/demo.db.")
    setup_tracing()
    yield
    shutdown_tracing()


app = FastAPI(title="AI Hiring Agent", lifespan=lifespan)
app.include_router(employer_router)
app.include_router(interview_router)
app.include_router(report_router)
app.include_router(messages_router)
app.include_router(calibration_router)
app.include_router(candidate_router)
app.include_router(slots_router)
app.include_router(assistant_router)
app.include_router(privacy_router)


@app.exception_handler(Exception)
async def unhandled_error(request: Request, error: Exception) -> JSONResponse:
    """Last safety net: log the real error, but show only a friendly message (no stack trace or details)."""
    logger.exception("Unhandled error on %s", request.url.path)
    return JSONResponse({"detail": "Something went wrong on our side. Anything you already sent is saved. "
                                  "Please try again in a moment."}, status_code=500)


@app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
def home(request: Request) -> Response:
    """Send the bare server address to the home page, so the public link does not show "Not Found".

    Input: none.
    Output: a redirect to /design/home/Home.html for GET. A HEAD request (used by uptime monitors) gets a plain 200 with no body,
    because some monitors treat a redirect as a failure.
    """
    if request.method == "HEAD":
        return Response(status_code=200)
    return RedirectResponse("/design/home/Home.html")


@app.api_route("/health", methods=["GET", "HEAD"])
def health() -> dict:
    """Report that the server is running.

    Input: none.
    Output: {"status": "ok"}, used to check the app started correctly. HEAD is allowed too, for uptime monitors.
    """
    return {"status": "ok"}


# Simple HTML/JS pages, e.g. http://127.0.0.1:8000/app/intake.html.
# Mounted last so it never hides an API route.
app.mount("/app", StaticFiles(directory=Path(__file__).resolve().parent.parent / "frontend", html=True),
          name="frontend")

# The redesigned pages from Stitch, served next to the old ones so both can be compared.
# e.g. http://127.0.0.1:8000/design/my-roles/MyRoles.html
_design = Path(__file__).resolve().parent.parent / "screens"
if _design.is_dir():
    app.mount("/design", StaticFiles(directory=_design, html=True), name="design")
