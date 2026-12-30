"""Adds up the saved data for the dashboard."""
import json
from collections import Counter, defaultdict

import database
from review import MOODS


def add_up(usage):
    return {"input_tokens": sum(row["input_tokens"] for row in usage),
            "output_tokens": sum(row["output_tokens"] for row in usage),
            "cost": sum(row["cost"] for row in usage)}


def count_moods(replies, column):
    counts = Counter(reply[column] for reply in replies)
    return {mood: counts[mood] for mood in MOODS}


def group_by(rows, column):
    groups = defaultdict(list)
    for row in rows:
        groups[row[column]].append(row)
    return groups


def build_report():
    chats = database.read("SELECT id, title, updated_at FROM chats ORDER BY updated_at DESC")
    messages = database.read("SELECT * FROM messages ORDER BY created_at")
    usage = database.read("SELECT * FROM usage ORDER BY created_at")
    errors = database.read("SELECT place, problem, created_at FROM errors ORDER BY created_at DESC LIMIT 10")

    messages_of, usage_of = group_by(messages, "chat_id"), group_by(usage, "message_id")
    chat_rows, replies = [], []
    for chat in chats:
        question, chat_replies = "", []
        for message in messages_of[chat["id"]]:
            if message["role"] == "user":
                question = message["text"]
                continue
            chat_replies.append(message | {"question": question, "trace": json.loads(message["trace"]),
                                           "usage": usage_of[message["id"]]})
        replies += chat_replies
        chat_rows.append(chat | {"replies": chat_replies} | add_up([row for reply in chat_replies for row in reply["usage"]]))

    times = [reply["seconds"] for reply in replies if reply["seconds"] is not None]
    steps = [{"step": step} | add_up(rows) for step, rows in group_by(usage, "step").items()]
    return {
        "chats": len(chats),
        "questions": len(replies),
        "average_seconds": sum(times) / len(times) if times else None,
        "total": add_up(usage),
        "question_types": Counter(reply["question_type"] for reply in replies if reply["question_type"]).most_common(),
        "human": count_moods(replies, "feedback"),
        # The AI's guess counts only where the user did not tap a button.
        "ai": count_moods([reply for reply in replies if not reply["feedback"]], "mood"),
        "steps": sorted(steps, key=lambda step: step["cost"], reverse=True),
        "unanswered": [reply["question"] for reply in reversed(replies) if reply["answered"] == 0][:10],
        "errors": errors,
        "chat_rows": chat_rows[:50],
    }
