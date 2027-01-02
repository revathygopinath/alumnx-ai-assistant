"""The web server: connects the chat page, the agent and the database."""
import hmac
import os
import re
import time
from pathlib import Path
from typing import Literal

from fastapi import BackgroundTasks, Cookie, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

import database
import jobs
import resume
from agent import reply_to
from analytics import build_report
from review import review_reply

app = FastAPI()
PAGES = Path(__file__).parent / "static"
DASHBOARD_PASSWORD = os.getenv("DASHBOARD_PASSWORD", "")
ONLINE = bool(os.getenv("VERCEL"))  # Vercel, the website host, sets this by itself
# Limits that protect the Gemini credit, because anyone with the link can use the app.
DAILY_LIMIT_PER_PERSON = 40
DAILY_LIMIT_FOR_EVERYONE = 200
SETTINGS = ["GEMINI_FDE_TALENT_HUNT_KEY", "ALUMNX_MCP_URL", "DASHBOARD_PASSWORD", "DATABASE_URL"]
try:
    database.create_tables()
except Exception as error:  # let the website start anyway, so /health can show the problem
    print("Database problem:", type(error).__name__)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    chat_id: str | None = None  # empty means "start a new chat"


class Feedback(BaseModel):
    feedback: Literal["happy", "neutral", "not_happy"]


def check_user(user_id, chat_id):
    """People can only use their own chats."""
    if not user_id:
        raise HTTPException(status_code=400, detail="Please refresh the page and try again.")
    if chat_id and not database.owns_chat(user_id, chat_id):
        raise HTTPException(status_code=404, detail="Chat not found.")


def check_limit(user_id):
    if (database.count_today(user_id) >= DAILY_LIMIT_PER_PERSON
            or database.count_today() >= DAILY_LIMIT_FOR_EVERYONE):
        raise HTTPException(status_code=429, detail="Today's message limit is reached. Please come back tomorrow.")


def ai_failed(error):
    print("Gemini error:", error)  # shows the reason in the terminal
    database.save_error("Gemini", f"{type(error).__name__} {getattr(error, 'code', '')}".strip())
    return HTTPException(status_code=502, detail="The AI could not reply. Please try again.")


def save_and_show(user_id, chat_id, question, reply, start, background):
    """Save the turn, review it after the reply is sent, and return the chat to the page."""
    seconds = time.time() - start
    print(f"Replied in {seconds:.1f} seconds")
    chat_id, reply_id = database.save_turn(user_id, chat_id, question, reply, seconds)
    background.add_task(review_reply, chat_id, reply_id)
    return view(chat_id)


def view(chat_id):
    return {"chat_id": chat_id, "messages": database.get_messages(chat_id)}


@app.get("/")
def home(user_id: str = Cookie("")):
    page = FileResponse(PAGES / "index.html")
    if not re.fullmatch("[0-9a-f]{32}", user_id):
        # A cookie is a small note the browser keeps. It lets us recognise the same person later.
        page.set_cookie("user_id", database.new_id(), max_age=365 * 24 * 3600, httponly=True,
                        samesite="lax", secure=ONLINE)
    return page


@app.get("/health")
def health():
    """Shows if the website is set up correctly. It never shows the secret values, only if each one is there."""
    return {"settings": {name: "ok" if os.getenv(name, "").strip() else "MISSING" for name in SETTINGS},
            "saving_in": "online database" if database.ONLINE else "a file on this computer",
            "address_looks_right": database.DATABASE_URL.startswith(("postgresql://", "postgres://")),
            "saving_problem": database.problem()}


@app.get("/chats")
def chats(user_id: str = Cookie("")):
    return database.list_chats(user_id)


@app.get("/chats/{chat_id}")
def open_chat(chat_id: str, user_id: str = Cookie("")):
    check_user(user_id, chat_id)
    return view(chat_id)


@app.post("/chat")
def chat(request: ChatRequest, background: BackgroundTasks, user_id: str = Cookie("")):
    """Someone sent a message."""
    check_user(user_id, request.chat_id)
    check_limit(user_id)
    past_messages = database.get_messages(request.chat_id) if request.chat_id else []
    start = time.time()
    try:
        reply = reply_to(request.message, past_messages, database.get_profile(user_id))
    except Exception as error:
        raise ai_failed(error)
    return save_and_show(user_id, request.chat_id, request.message, reply, start, background)


@app.post("/resume")
def upload_resume(background: BackgroundTasks, file: UploadFile = File(), chat_id: str | None = Form(None),
                  user_id: str = Cookie("")):
    """Someone uploaded a resume."""
    check_user(user_id, chat_id)
    check_limit(user_id)
    start = time.time()
    try:
        text = resume.read_file(file.filename or "", file.file.read(resume.MAX_SIZE + 1))
        profile, resume_usage = resume.understand(text)
        database.save_profile(user_id, profile)
        message, found_jobs, job_usage = jobs.for_resume(profile)
    except resume.ResumeError as problem:
        raise HTTPException(status_code=422, detail=str(problem))
    except Exception as error:
        raise ai_failed(error)

    text = (f"Thanks! Here is what I found in your resume:\n- Skills: {', '.join(profile['skills'])}\n"
            f"- Years of work experience: {profile['years']:g}\n"
            f"- Qualifications: {', '.join(profile['qualifications']) or 'none listed'}\n\n{message}")
    trace = [{"tool": "read_resume", "input": "the uploaded file", "found": f"{len(profile['skills'])} skills"},
             {"tool": "search_jobs_by_resume", "input": "the uploaded resume", "found": message}]
    reply = {"text": text, "jobs": found_jobs, "usage": [resume_usage] + job_usage, "trace": trace}
    return save_and_show(user_id, chat_id, f"📄 {(file.filename or 'resume')[:80]}", reply, start, background)


@app.post("/feedback/{message_id}")
def give_feedback(message_id: str, body: Feedback, user_id: str = Cookie("")):
    """Someone tapped Happy, Neutral or Not happy."""
    if not database.save_feedback(user_id, message_id, body.feedback):
        raise HTTPException(status_code=404, detail="Message not found.")
    return {"saved": True}


@app.get("/dashboard")
def dashboard():
    return FileResponse(PAGES / "dashboard.html")


@app.get("/report")
def report(password: str = Header("", alias="X-Password")):
    """The numbers behind the dashboard. Chats are private, so this needs a password."""
    if not DASHBOARD_PASSWORD:
        raise HTTPException(status_code=503, detail="Add DASHBOARD_PASSWORD to the .env file first.")
    if not hmac.compare_digest(password.encode(), DASHBOARD_PASSWORD.encode()):
        raise HTTPException(status_code=401, detail="That password is not correct.")
    return build_report()
