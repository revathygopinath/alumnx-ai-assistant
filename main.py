"""The web server: connects the chat page, the agent and the database."""
import re
import time
from pathlib import Path

from fastapi import Cookie, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

import database
import jobs
import resume
from agent import reply_to

app = FastAPI()
PAGE = Path(__file__).parent / "static" / "index.html"
database.create_tables()


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    chat_id: str | None = None  # empty means "start a new chat"


def check_user(user_id, chat_id):
    """People can only use their own chats."""
    if not user_id:
        raise HTTPException(status_code=400, detail="Please refresh the page and try again.")
    if chat_id and not database.owns_chat(user_id, chat_id):
        raise HTTPException(status_code=404, detail="Chat not found.")


def ai_failed(error):
    print("Gemini error:", error)  # shows the reason in the terminal
    return HTTPException(status_code=502, detail="The AI could not reply. Please try again.")


def view(chat_id):
    return {"chat_id": chat_id, "messages": database.get_messages(chat_id)}


@app.get("/")
def home(user_id: str = Cookie("")):
    page = FileResponse(PAGE)
    if not re.fullmatch("[0-9a-f]{32}", user_id):
        # A cookie is a small note the browser keeps. It lets us recognise the same person later.
        page.set_cookie("user_id", database.new_id(), max_age=365 * 24 * 3600, httponly=True, samesite="lax")
    return page


@app.get("/chats")
def chats(user_id: str = Cookie("")):
    return database.list_chats(user_id)


@app.get("/chats/{chat_id}")
def open_chat(chat_id: str, user_id: str = Cookie("")):
    check_user(user_id, chat_id)
    return view(chat_id)


@app.post("/chat")
def chat(request: ChatRequest, user_id: str = Cookie("")):
    """Someone sent a message."""
    check_user(user_id, request.chat_id)
    past_messages = database.get_messages(request.chat_id) if request.chat_id else []
    start = time.time()
    try:
        reply, found_jobs, usage = reply_to(request.message, past_messages, database.get_profile(user_id))
    except Exception as error:
        raise ai_failed(error)
    print(f"Replied in {time.time() - start:.1f} seconds")
    return view(database.save_turn(user_id, request.chat_id, request.message, reply, found_jobs, usage))


@app.post("/resume")
def upload_resume(file: UploadFile = File(), chat_id: str | None = Form(None), user_id: str = Cookie("")):
    """Someone uploaded a resume."""
    check_user(user_id, chat_id)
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
    print(f"Resume answered in {time.time() - start:.1f} seconds")

    reply = (f"Thanks! Here is what I found in your resume:\n- Skills: {', '.join(profile['skills'])}\n"
             f"- Years of work experience: {profile['years']:g}\n"
             f"- Qualifications: {', '.join(profile['qualifications']) or 'none listed'}\n\n{message}")
    question = f"📄 {(file.filename or 'resume')[:80]}"
    return view(database.save_turn(user_id, chat_id, question, reply, found_jobs, [resume_usage] + job_usage))
