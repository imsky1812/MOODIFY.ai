"""
MOODIFY.ai — SQLite Persistent Database Layer

Provides thread-safe SQLite connections, table initialization, and CRUD
operations for users, chat history, meditation sessions, and community posts.
"""

import json
import sqlite3
import os
import threading
from datetime import datetime, timedelta
import random

# ================= DATABASE PATH =================

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.getenv("DATABASE_PATH", os.path.join(BASE_DIR, "..", "moodify.db"))

# Thread-local storage for SQLite connections (one per thread)
_local = threading.local()


# ================= CONNECTION =================

def get_connection() -> sqlite3.Connection:
    """Return a thread-local SQLite connection with WAL mode for concurrency."""
    if not hasattr(_local, "conn") or _local.conn is None:
        _local.conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        _local.conn.row_factory = sqlite3.Row
        _local.conn.execute("PRAGMA journal_mode=WAL;")
        _local.conn.execute("PRAGMA foreign_keys=ON;")
    return _local.conn


# ================= ANONYMOUS ALIAS GENERATION =================

_ADJECTIVES = [
    "Serene", "Calm", "Gentle", "Quiet", "Peaceful", "Radiant", "Bright",
    "Steady", "Warm", "Misty", "Crystal", "Silent", "Golden", "Lunar",
    "Cosmic", "Velvet", "Amber", "Ivory", "Azure", "Ember",
]

_NOUNS = [
    "Wave", "Forest", "River", "Cloud", "Star", "Breeze", "Meadow",
    "Mountain", "Ocean", "Flame", "Petal", "Horizon", "Echo", "Phoenix",
    "Aurora", "Glacier", "Storm", "Whisper", "Dream", "Tide",
]


def _generate_unique_anonymous_name(conn) -> str:
    """Generate a unique anonymous alias across all users, fallback to numbered suffix on collision."""
    for _ in range(10):
        alias = f"{random.choice(_ADJECTIVES)} {random.choice(_NOUNS)}"
        exists = conn.execute("SELECT 1 FROM users WHERE anonymous_name = ?", (alias,)).fetchone()
        if not exists:
            return alias
    # Fallback to appending a random number to avoid collision
    while True:
        alias = f"{random.choice(_ADJECTIVES)} {random.choice(_NOUNS)} {random.randint(100, 9999)}"
        exists = conn.execute("SELECT 1 FROM users WHERE anonymous_name = ?", (alias,)).fetchone()
        if not exists:
            return alias


# ================= SCHEMA INIT =================

def init_db():
    """Create all tables if they don't exist."""
    conn = get_connection()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            email TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            picture TEXT,
            anonymous_name TEXT UNIQUE,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS chat_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_email TEXT NOT NULL,
            role TEXT NOT NULL,
            text TEXT NOT NULL,
            wellbeing_score INTEGER,
            detected_emotion TEXT,
            risk_level TEXT,
            timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(user_email) REFERENCES users(email)
        );

        CREATE TABLE IF NOT EXISTS sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_email TEXT NOT NULL,
            session_type TEXT NOT NULL,
            duration_seconds INTEGER NOT NULL,
            wellbeing_before INTEGER,
            wellbeing_after INTEGER,
            timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(user_email) REFERENCES users(email)
        );

        CREATE TABLE IF NOT EXISTS community_posts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_email TEXT NOT NULL,
            alias TEXT NOT NULL,
            content TEXT NOT NULL,
            mood_tag TEXT,
            timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(user_email) REFERENCES users(email)
        );

        CREATE TABLE IF NOT EXISTS spotify_tokens (
            user_email TEXT PRIMARY KEY,
            token_json TEXT NOT NULL,
            FOREIGN KEY(user_email) REFERENCES users(email)
        );

        CREATE INDEX IF NOT EXISTS idx_chat_history_user ON chat_history(user_email, id);
    """)
    
    # Migration for existing databases
    try:
        conn.execute("ALTER TABLE users ADD COLUMN anonymous_name TEXT;")
        conn.commit()
    except sqlite3.OperationalError:
        pass

    try:
        conn.execute("ALTER TABLE chat_history ADD COLUMN risk_level TEXT;")
        conn.commit()
    except sqlite3.OperationalError:
        pass

    try:
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_users_anonymous_name ON users(anonymous_name);")
        conn.commit()
    except sqlite3.OperationalError:
        pass

    conn.commit()
    print("[DB] SQLite database initialized at", DB_PATH)


# ================= USERS =================

def upsert_user(email: str, name: str, picture: str = ""):
    """Insert or update user profile on login and assign a unique permanent anonymous name."""
    conn = get_connection()
    
    # Check if user already exists and has an anonymous name
    row = conn.execute("SELECT anonymous_name FROM users WHERE email = ?", (email,)).fetchone()
    if row and row["anonymous_name"]:
        anon_name = row["anonymous_name"]
    else:
        anon_name = _generate_unique_anonymous_name(conn)

    conn.execute(
        """INSERT INTO users (email, name, picture, anonymous_name) VALUES (?, ?, ?, ?)
           ON CONFLICT(email) DO UPDATE SET name=excluded.name, picture=excluded.picture,
               anonymous_name=COALESCE(users.anonymous_name, excluded.anonymous_name)""",
        (email, name, picture, anon_name),
    )
    conn.commit()


def ensure_user(email: str, name: str, picture: str = ""):
    """Create the user row if it is missing. Other tables reference it."""
    if not get_connection().execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
        upsert_user(email, name, picture)


def delete_user_data(email: str):
    """Permanently remove everything stored about one user."""
    with get_connection() as conn:  # one transaction: all or nothing
        for table in ("community_posts", "chat_history", "sessions", "spotify_tokens"):
            conn.execute(f"DELETE FROM {table} WHERE user_email = ?", (email,))
        conn.execute("DELETE FROM users WHERE email = ?", (email,))


# ================= SPOTIFY TOKENS =================

def get_spotify_token(email: str):
    row = get_connection().execute(
        "SELECT token_json FROM spotify_tokens WHERE user_email = ?", (email,)
    ).fetchone()
    return json.loads(row["token_json"]) if row else None


def save_spotify_token(email: str, token: dict):
    with get_connection() as conn:
        conn.execute(
            """INSERT INTO spotify_tokens (user_email, token_json) VALUES (?, ?)
               ON CONFLICT(user_email) DO UPDATE SET token_json=excluded.token_json""",
            (email, json.dumps(token)),
        )


def delete_spotify_token(email: str):
    with get_connection() as conn:
        conn.execute("DELETE FROM spotify_tokens WHERE user_email = ?", (email,))


# ================= CHAT HISTORY =================

def save_chat_message(
    user_email: str,
    role: str,
    text: str,
    wellbeing_score: int = None,
    detected_emotion: str = None,
    risk_level: str = None,
):
    """Persist a single chat message to the database."""
    conn = get_connection()
    conn.execute(
        """INSERT INTO chat_history (user_email, role, text, wellbeing_score, detected_emotion, risk_level)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (user_email, role, text, wellbeing_score, detected_emotion, risk_level),
    )
    conn.commit()


def get_chat_history(user_email: str, limit: int = 200):
    """Retrieve the last `limit` chat messages for a user."""
    conn = get_connection()
    rows = conn.execute(
        """SELECT role, text, wellbeing_score, detected_emotion, timestamp
           FROM chat_history WHERE user_email = ? ORDER BY id DESC LIMIT ?""",
        (user_email, limit),
    ).fetchall()
    # Return oldest-first
    return [dict(r) for r in reversed(rows)]


def get_recent_risks(user_email: str, hours: int):
    """(risk_level, text) of what the user said lately. Older rows have no risk level."""
    rows = get_connection().execute(
        """SELECT risk_level, text FROM chat_history
           WHERE user_email = ? AND role = 'user' AND timestamp >= datetime('now', ?)""",
        (user_email, f"-{hours} hours"),
    ).fetchall()
    return [(r["risk_level"], r["text"]) for r in rows]


def get_latest_wellbeing_score(user_email: str):
    """The user's most recent score, or None if they have none yet."""
    row = get_connection().execute(
        """SELECT wellbeing_score FROM chat_history
           WHERE user_email = ? AND wellbeing_score IS NOT NULL ORDER BY id DESC LIMIT 1""",
        (user_email,),
    ).fetchone()
    return row["wellbeing_score"] if row else None


def get_mood_logs(user_email: str, limit: int = 100):
    """Retrieve user messages with wellbeing scores and emotions for the Mood Log view."""
    conn = get_connection()
    rows = conn.execute(
        """SELECT text, wellbeing_score, detected_emotion, timestamp
           FROM chat_history
           WHERE user_email = ? AND role = 'user'
           ORDER BY id DESC LIMIT ?""",
        (user_email, limit),
    ).fetchall()
    return [dict(r) for r in reversed(rows)]


def get_analytics_data(user_email: str, days: int = 30):
    """Aggregate wellbeing scores by day for the analytics chart."""
    conn = get_connection()
    since = (datetime.utcnow() - timedelta(days=days)).strftime("%Y-%m-%d 00:00:00")
    rows = conn.execute(
        """SELECT DATE(timestamp) as day, ROUND(AVG(wellbeing_score)) as avg_score,
                  COUNT(*) as msg_count
           FROM chat_history
           WHERE user_email = ? AND wellbeing_score IS NOT NULL AND timestamp >= ?
           GROUP BY DATE(timestamp)
           ORDER BY day ASC""",
        (user_email, since),
    ).fetchall()
    return [dict(r) for r in rows]


# ================= SESSIONS =================

def log_session(
    user_email: str,
    session_type: str,
    duration_seconds: int,
    wellbeing_before: int = None,
    wellbeing_after: int = None,
):
    """Record a completed meditation/breathing session."""
    conn = get_connection()
    conn.execute(
        """INSERT INTO sessions (user_email, session_type, duration_seconds, wellbeing_before, wellbeing_after)
           VALUES (?, ?, ?, ?, ?)""",
        (user_email, session_type, duration_seconds, wellbeing_before, wellbeing_after),
    )
    conn.commit()


def get_user_sessions(user_email: str, limit: int = 50):
    """Retrieve past meditation sessions for a user."""
    conn = get_connection()
    rows = conn.execute(
        """SELECT session_type, duration_seconds, wellbeing_before, wellbeing_after, timestamp
           FROM sessions WHERE user_email = ? ORDER BY id DESC LIMIT ?""",
        (user_email, limit),
    ).fetchall()
    return [dict(r) for r in reversed(rows)]


# ================= COMMUNITY =================

def create_community_post(user_email: str, content: str, mood_tag: str = None):
    """Create a new anonymous community post using pre-assigned user alias and cleaning up old posts."""
    conn = get_connection()
    
    # 1. Clean up community posts older than 15 minutes
    conn.execute("DELETE FROM community_posts WHERE timestamp < datetime('now', '-15 minutes')")
    conn.commit()
    
    # 2. Retrieve user's unique permanent anonymous name
    row = conn.execute("SELECT anonymous_name FROM users WHERE email = ?", (user_email,)).fetchone()
    alias = row["anonymous_name"] if (row and row["anonymous_name"]) else "Anonymous"
    
    conn.execute(
        """INSERT INTO community_posts (user_email, alias, content, mood_tag)
           VALUES (?, ?, ?, ?)""",
        (user_email, alias, content, mood_tag),
    )
    conn.commit()
    return alias


def get_community_posts(limit: int = 50):
    """Retrieve the latest community posts (public, anonymous, auto-cleaned up to last 15 minutes)."""
    conn = get_connection()
    
    # Clean up community posts older than 15 minutes
    conn.execute("DELETE FROM community_posts WHERE timestamp < datetime('now', '-15 minutes')")
    conn.commit()
    
    rows = conn.execute(
        """SELECT alias, content, mood_tag, timestamp
           FROM community_posts ORDER BY id DESC LIMIT ?""",
        (limit,),
    ).fetchall()
    return [dict(r) for r in reversed(rows)]


def clear_chat_history(user_email: str):
    """Delete all chat history records for a specific user."""
    conn = get_connection()
    conn.execute("DELETE FROM chat_history WHERE user_email = ?", (user_email,))
    conn.commit()

