from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.responses import FileResponse
from pydantic import BaseModel

load_dotenv()  # reads secret keys from .env (we'll use this in Step 4)

app = FastAPI()
PAGE = Path(__file__).parent / "static" / "index.html"


class ChatRequest(BaseModel):
    message: str


@app.get("/")
def home():
    return FileResponse(PAGE)


@app.post("/chat")
def chat(request: ChatRequest):
    return {"reply": f"You said: {request.message}"}
