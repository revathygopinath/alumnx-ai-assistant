"""Saves chats, tokens, feedback and errors.

On your laptop everything goes in one file, db.sqlite3.
Online, DATABASE_URL is set, so the same code saves in a Postgres database and nothing is lost on a restart.
"""
import json
import os
import sqlite3
import uuid
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()
FILE = Path(__file__).parent / "db.sqlite3"
DATABASE_URL = os.getenv("DATABASE_URL", "").strip().strip("'\"")
ONLINE = bool(DATABASE_URL)

if ONLINE:
    from psycopg.rows import dict_row
    from psycopg_pool import ConnectionPool

    # A few connections are kept open and shared, because opening a new one each time is slow.
    # Each one is checked before use, because the online database goes to sleep when nobody uses it.
    POOL = ConnectionPool(DATABASE_URL, min_size=1, max_size=5, timeout=15, open=True,
                          check=ConnectionPool.check_connection,
                          kwargs={"row_factory": dict_row, "prepare_threshold": None})

TABLES = """
CREATE TABLE IF NOT EXISTS chats (
    id TEXT PRIMARY KEY, user_id TEXT, title TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY, chat_id TEXT, role TEXT, text TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS usage (
    id TEXT PRIMARY KEY, chat_id TEXT, message_id TEXT, step TEXT, model TEXT,
    input_tokens INTEGER, output_tokens INTEGER, cost DOUBLE PRECISION, created_at TEXT);
CREATE TABLE IF NOT EXISTS profiles (
    user_id TEXT PRIMARY KEY, profile TEXT);
CREATE TABLE IF NOT EXISTS errors (
    id TEXT PRIMARY KEY, place TEXT, problem TEXT, created_at TEXT);
"""

# Columns added after Step 6. Older files get them automatically.
NEW_COLUMNS = {
    "jobs": "TEXT DEFAULT '[]'",   # job cards shown with the reply
    "trace": "TEXT DEFAULT '[]'",  # which tools the agent used, and what they found
    "seconds": "DOUBLE PRECISION",  # how long the reply took
    "feedback": "TEXT",            # Human Provided: the button the user tapped
    "mood": "TEXT",                # AI Evaluated: the mood Gemini estimated
    "mood_reason": "TEXT",
    "question_type": "TEXT",
    "answered": "INTEGER",         # 0 if the app had to say "I don't have that information"
}


def new_id():
    return uuid.uuid4().hex


def now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


@contextmanager
def connect():
    """Open the database. Everything inside one "with connect()" is saved together, or not at all."""
    if ONLINE:
        with POOL.connection() as connection:
            yield connection
    else:
        with closing(sqlite3.connect(FILE, timeout=15)) as connection, connection:
            connection.row_factory = sqlite3.Row  # lets us read columns by name
            yield connection


def run(connection, sql, values=()):
    """SQLite marks the blanks in a command with ?, and Postgres marks them with %s."""
    return connection.execute(sql.replace("?", "%s") if ONLINE else sql, values)


def read(sql, values=()):
    with connect() as connection:
        return [dict(row) for row in run(connection, sql, values)]


def write(sql, values=()):
    with connect() as connection:
        return run(connection, sql, values).rowcount  # how many rows changed


def create_tables():
    with connect() as connection:
        for table in TABLES.split(";"):
            if table.strip():
                run(connection, table)
        if ONLINE:
            for name, kind in NEW_COLUMNS.items():
                run(connection, f"ALTER TABLE messages ADD COLUMN IF NOT EXISTS {name} {kind}")
        else:
            existing = [row["name"] for row in run(connection, "PRAGMA table_info(messages)")]
            for name, kind in NEW_COLUMNS.items():
                if name not in existing:
                    run(connection, f"ALTER TABLE messages ADD COLUMN {name} {kind}")


def problem():
    """Try a harmless write. Returns None if saving works, or the name of the error."""
    try:
        write("DELETE FROM errors WHERE id = ''")
    except Exception as error:
        return type(error).__name__


# --- Chats ---

def list_chats(user_id):
    return read("SELECT id, title FROM chats WHERE user_id = ? ORDER BY updated_at DESC", (user_id,))


def owns_chat(user_id, chat_id):
    return bool(read("SELECT id FROM chats WHERE id = ? AND user_id = ?", (chat_id, user_id)))


def get_messages(chat_id):
    """All messages of one chat, oldest first, each with the tokens it used."""
    messages = read("SELECT id, role, text, jobs, feedback, created_at FROM messages "
                    "WHERE chat_id = ? ORDER BY created_at", (chat_id,))
    usage = read("SELECT message_id, step, input_tokens, output_tokens, cost FROM usage "
                 "WHERE chat_id = ? ORDER BY created_at", (chat_id,))
    for message in messages:
        message["jobs"] = json.loads(message["jobs"])
        message["usage"] = [row for row in usage if row["message_id"] == message["id"]]
    return messages


USAGE_SQL = "INSERT INTO usage VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)"


def usage_row(chat_id, message_id, row):
    return (new_id(), chat_id, message_id, row["step"], row["model"],
            row["input_tokens"], row["output_tokens"], row["cost"], now())


def save_turn(user_id, chat_id, question, reply, seconds):
    """Save the question and the reply together. Starts a new chat if needed."""
    reply_id = new_id()
    with connect() as connection:  # all of it is saved, or none of it
        if chat_id is None:
            chat_id = new_id()
            run(connection, "INSERT INTO chats VALUES (?, ?, ?, ?)", (chat_id, user_id, question[:50], now()))
        run(connection, "INSERT INTO messages (id, chat_id, role, text, created_at) VALUES (?, ?, ?, ?, ?)",
            (new_id(), chat_id, "user", question, now()))
        run(connection, "INSERT INTO messages (id, chat_id, role, text, jobs, trace, seconds, created_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (reply_id, chat_id, "bot", reply["text"], json.dumps(reply["jobs"]),
             json.dumps(reply["trace"]), seconds, now()))
        for row in reply["usage"]:
            run(connection, USAGE_SQL, usage_row(chat_id, reply_id, row))
        run(connection, "UPDATE chats SET updated_at = ? WHERE id = ?", (now(), chat_id))
    return chat_id, reply_id


def count_today(user_id=None):
    """How many questions were asked today (UTC), by one person or by everyone."""
    sql = ("SELECT COUNT(*) AS total FROM messages JOIN chats ON chats.id = messages.chat_id "
           "WHERE messages.role = 'user' AND messages.created_at >= ?")
    today = now()[:10]
    if user_id:
        return read(sql + " AND chats.user_id = ?", (today, user_id))[0]["total"]
    return read(sql, (today,))[0]["total"]


# --- Feedback and mood. They are kept in separate columns, so one never replaces the other ---

def save_feedback(user_id, message_id, feedback):
    """Returns False if this is not a reply in one of the user's own chats."""
    return write("UPDATE messages SET feedback = ? WHERE id = ? AND role = 'bot' "
                 "AND chat_id IN (SELECT id FROM chats WHERE user_id = ?)", (feedback, message_id, user_id)) == 1


def save_review(chat_id, message_id, review, usage):
    write("UPDATE messages SET mood = ?, mood_reason = ?, question_type = ?, answered = ? WHERE id = ?",
          (review["mood"], review["mood_reason"], review["question_type"], int(review["answered"]), message_id))
    write(USAGE_SQL, usage_row(chat_id, message_id, usage))


def save_error(place, problem):
    write("INSERT INTO errors VALUES (?, ?, ?, ?)", (new_id(), place, problem, now()))


# --- Resume profile ---

def save_profile(user_id, profile):
    """Keep the skills and experience from a resume. The file and contact details are not saved."""
    write("INSERT INTO profiles VALUES (?, ?) ON CONFLICT (user_id) DO UPDATE SET profile = excluded.profile",
          (user_id, json.dumps(profile)))


def get_profile(user_id):
    rows = read("SELECT profile FROM profiles WHERE user_id = ?", (user_id,))
    return json.loads(rows[0]["profile"]) if rows else None
