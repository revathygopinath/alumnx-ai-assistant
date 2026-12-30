"""The web server: connects the chat page, the agent and the database."""
import re
import time
from pathlib import Path

from fastapi import Cookie, FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

import database
from agent import reply_to

app = FastAPI()
PAGE = Path(__file__).parent / "static" / "index.html"
database.create_tables()


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    chat_id: str | None = None  # empty means "start a new chat"


def check_owner(user_id, chat_id):
    """People can only open their own chats."""
    if not user_id or not database.owns_chat(user_id, chat_id):
        raise HTTPException(status_code=404, detail="Chat not found.")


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
    check_owner(user_id, chat_id)
    return {"chat_id": chat_id, "messages": database.get_messages(chat_id)}


@app.post("/chat")
def chat(request: ChatRequest, user_id: str = Cookie("")):
    if not user_id:
        raise HTTPException(status_code=400, detail="Please refresh the page and try again.")
    past_messages = []
    if request.chat_id:
        check_owner(user_id, request.chat_id)
        past_messages = database.get_messages(request.chat_id)

    start = time.time()
    try:
        reply, usage = reply_to(request.message, past_messages)
    except Exception as error:
        print("Gemini error:", error)  # shows the reason in the terminal
        raise HTTPException(status_code=502, detail="The AI could not reply. Please try again.")
    print(f"Replied in {time.time() - start:.1f} seconds")

    chat_id = database.save_turn(user_id, request.chat_id, request.message, reply, usage)
    return {"chat_id": chat_id, "messages": database.get_messages(chat_id)}
