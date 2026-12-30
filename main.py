import os
import time
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from google import genai
from pydantic import BaseModel

load_dotenv()  # reads the secret key from .env

MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
INSTRUCTIONS = """You are the Alumnx AI Assistant, a friendly helper for Alumnx AI Labs.
Keep replies short and simple.
You do not have facts about Alumnx AI Labs yet. If someone asks about it,
say you don't have that information yet. Never make up an answer."""

api_key = os.getenv("GEMINI_API_KEY")
if not api_key:
    raise SystemExit("GEMINI_API_KEY is missing. Add it to your .env file.")

client = genai.Client(api_key=api_key)  # our connection to Gemini
app = FastAPI()
PAGE = Path(__file__).parent / "static" / "index.html"


class ChatRequest(BaseModel):
    message: str


@app.get("/")
def home():
    return FileResponse(PAGE)


@app.post("/chat")
def chat(request: ChatRequest):
    start = time.time()
    try:
        answer = client.interactions.create(
            model=MODEL,
            system_instruction=INSTRUCTIONS,
            input=request.message,
            store=False,
            generation_config={"thinking_level": "low"},  # think less, reply faster
            timeout=30,  # stop waiting after 30 seconds
        )
    except Exception as error:
        print("Gemini error:", error)  # shows the reason in the terminal
        raise HTTPException(status_code=502, detail="The AI could not reply.")

    print(f"Gemini replied in {time.time() - start:.1f} seconds")
    return {"reply": answer.output_text or "Sorry, I couldn't answer that."}
