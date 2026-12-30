"""Our connection to Gemini. Every file that needs the AI uses this one."""
import os

from dotenv import load_dotenv
from google import genai
from google.genai import types

load_dotenv()  # reads the secret key from .env

MODEL = "gemini-3.1-flash-lite"  # the low-cost model the Alumnx team prefers
BASE_URL = "https://fde-talent-hunt-geminikeys.onrender.com"  # the Alumnx key only works here

# Google's price in US dollars for 1 million tokens of this model (checked December 2026)
INPUT_PRICE = 0.25
OUTPUT_PRICE = 1.50

api_key = os.getenv("GEMINI_FDE_TALENT_HUNT_KEY")
if not api_key:
    raise SystemExit("GEMINI_FDE_TALENT_HUNT_KEY is missing. Add it to your .env file.")

# The timeout is in milliseconds, so this waits up to 60 seconds.
client = genai.Client(api_key=api_key, http_options=types.HttpOptions(base_url=BASE_URL, timeout=60_000))


def count_usage(step, response):
    """How many tokens one Gemini call used, and what it cost."""
    counts = response.usage_metadata
    input_tokens = (counts and counts.prompt_token_count) or 0
    # Tokens spent on thinking are charged as output too.
    output_tokens = ((counts and counts.candidates_token_count) or 0) + ((counts and counts.thoughts_token_count) or 0)
    cost = (input_tokens * INPUT_PRICE + output_tokens * OUTPUT_PRICE) / 1_000_000
    return {"step": step, "model": MODEL, "input_tokens": input_tokens, "output_tokens": output_tokens, "cost": cost}


def fill_form(step, instructions, text, form_name, fields):
    """Ask Gemini to read some text and fill in a form, so we get neat data instead of sentences.

    Returns the filled form (a dict) and the tokens used.
    """
    form = types.FunctionDeclaration(name=form_name, description="Save the result.", parameters_json_schema={
        "type": "object", "properties": fields, "required": list(fields)})
    response = client.models.generate_content(
        model=MODEL,
        contents=text,
        config=types.GenerateContentConfig(
            system_instruction=instructions,
            tools=[types.Tool(function_declarations=[form])],
            tool_config=types.ToolConfig(function_calling_config=types.FunctionCallingConfig(mode="ANY")),
        ),
    )
    calls = response.function_calls
    if not calls or any(field not in (calls[0].args or {}) for field in fields):
        raise ValueError(f"Gemini did not complete the form: {form_name}")
    return calls[0].args, count_usage(step, response)
