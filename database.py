"""Saves chats, messages and token counts in one file, so nothing is lost on a refresh."""
import json
import sqlite3
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

FILE = Path(__file__).parent / "db.sqlite3"

TABLES = """
CREATE TABLE IF NOT EXISTS chats (
    id TEXT PRIMARY KEY, user_id TEXT, title TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY, chat_id TEXT, role TEXT, text TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS usage (
    id TEXT PRIMARY KEY, chat_id TEXT, message_id TEXT, step TEXT, model TEXT,
    input_tokens INTEGER, output_tokens INTEGER, cost REAL, created_at TEXT);
CREATE TABLE IF NOT EXISTS profiles (
    user_id TEXT PRIMARY KEY, profile TEXT);
"""


def new_id():
    return uuid.uuid4().hex


def now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def connect():
    connection = sqlite3.connect(FILE)
    connection.row_factory = sqlite3.Row  # lets us read columns by name
    return connection


def read(sql, values=()):
    with closing(connect()) as connection:
        return [dict(row) for row in connection.execute(sql, values)]


def create_tables():
    with closing(connect()) as connection:
        connection.executescript(TABLES)
        columns = [row["name"] for row in connection.execute("PRAGMA table_info(messages)")]
        if "jobs" not in columns:  # your file from Step 6 doesn't have this column yet
            connection.execute("ALTER TABLE messages ADD COLUMN jobs TEXT DEFAULT '[]'")


def list_chats(user_id):
    return read("SELECT id, title FROM chats WHERE user_id = ? ORDER BY updated_at DESC", (user_id,))


def owns_chat(user_id, chat_id):
    return bool(read("SELECT id FROM chats WHERE id = ? AND user_id = ?", (chat_id, user_id)))


def get_messages(chat_id):
    """All messages of one chat, oldest first, each with the tokens it used."""
    messages = read("SELECT id, role, text, jobs, created_at FROM messages WHERE chat_id = ? ORDER BY created_at", (chat_id,))
    usage = read("SELECT message_id, step, input_tokens, output_tokens, cost FROM usage "
                 "WHERE chat_id = ? ORDER BY created_at", (chat_id,))
    for message in messages:
        message["jobs"] = json.loads(message["jobs"])
        message["usage"] = [row for row in usage if row["message_id"] == message["id"]]
    return messages


def save_turn(user_id, chat_id, question, reply, jobs, usage):
    """Save the question, the reply and its tokens together. Starts a new chat if needed."""
    reply_id = new_id()
    with closing(connect()) as connection, connection:  # all of it is saved, or none of it
        if chat_id is None:
            chat_id = new_id()
            connection.execute("INSERT INTO chats VALUES (?, ?, ?, ?)", (chat_id, user_id, question[:50], now()))
        connection.execute("INSERT INTO messages (id, chat_id, role, text, created_at) VALUES (?, ?, ?, ?, ?)",
                           (new_id(), chat_id, "user", question, now()))
        connection.execute("INSERT INTO messages (id, chat_id, role, text, jobs, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                           (reply_id, chat_id, "bot", reply, json.dumps(jobs), now()))
        for row in usage:
            connection.execute("INSERT INTO usage VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                               (new_id(), chat_id, reply_id, row["step"], row["model"],
                                row["input_tokens"], row["output_tokens"], row["cost"], now()))
        connection.execute("UPDATE chats SET updated_at = ? WHERE id = ?", (now(), chat_id))
    return chat_id


def save_profile(user_id, profile):
    """Keep the skills and experience from a resume. The file and contact details are not saved."""
    with closing(connect()) as connection, connection:
        connection.execute("INSERT INTO profiles VALUES (?, ?) ON CONFLICT (user_id) DO UPDATE SET profile = excluded.profile",
                           (user_id, json.dumps(profile)))


def get_profile(user_id):
    rows = read("SELECT profile FROM profiles WHERE user_id = ?", (user_id,))
    return json.loads(rows[0]["profile"]) if rows else None
