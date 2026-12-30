"""Checks that we can reach the Alumnx Jobs portal, and shows what it sends back.

Run it with:  python check_jobs.py
It only searches. It never uses post_job, and it never prints your private link.
"""
import asyncio
import json
import os
import sys

from dotenv import load_dotenv
from mcp import Client

load_dotenv()  # reads the private link from .env
LINK = os.getenv("ALUMNX_MCP_URL", "").strip()

# Made-up details, not a real person
SAMPLE_RESUME = "Python developer with 1 year of experience. Skills: Python, SQL, FastAPI, LangChain. B.Tech graduate."
SEARCHES = {"search_jobs_by_keyword": "Python", "search_jobs_by_resume": SAMPLE_RESUME}


def show(text, limit=2500):
    print(str(text).replace(LINK, "[private link]")[:limit])


def find_errors(error):
    """The real problem is sometimes wrapped inside other errors."""
    if isinstance(error, BaseExceptionGroup):
        return [inner for part in error.exceptions for inner in find_errors(part)]
    return [error]


async def main():
    async with Client(LINK, read_timeout_seconds=60) as portal:
        tools = {tool.name: tool for tool in (await portal.list_tools()).tools}
        print("CONNECTED. Tools on the portal:", ", ".join(tools))

        for name, text in SEARCHES.items():
            print(f"\n===== {name} =====")
            if name not in tools:
                print("Not found on the portal.")
                continue
            rules = tools[name].input_schema
            show("What it needs: " + json.dumps(rules))

            # Put our text into the tool's first text box, whatever it is called.
            boxes = [box for box, rule in rules.get("properties", {}).items() if rule.get("type") == "string"]
            boxes.sort(key=lambda box: box not in rules.get("required", []))
            if not boxes:
                print("It has no simple text box, so I did not run it.")
                continue
            result = await portal.call_tool(name, {boxes[0]: text})
            print("Worked:", not result.is_error)
            show("What it sent back: " + "\n".join(getattr(part, "text", "") for part in result.content))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if not LINK:
        raise SystemExit("ALUMNX_MCP_URL is missing. Add it to your .env file.")
    try:
        asyncio.run(main())
    except Exception as error:
        for problem in find_errors(error):
            show(f"PROBLEM: {type(problem).__name__}: {problem}", 500)
