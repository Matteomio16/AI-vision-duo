import sqlite3
import threading
import time

from loguru import logger

from app import config

_lock = threading.Lock()


def _conn():
    conn = sqlite3.connect(config.DB_PATH)
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db():
    with _lock, _conn() as c:
        c.execute(
            "CREATE TABLE IF NOT EXISTS sessions ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, started_at REAL, ended_at REAL, summary TEXT, "
            "scope TEXT DEFAULT 'default')"
        )
        try:
            c.execute("ALTER TABLE sessions ADD COLUMN scope TEXT DEFAULT 'default'")
        except sqlite3.OperationalError:
            pass
        c.execute(
            "CREATE TABLE IF NOT EXISTS events ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, session_id INTEGER, ts REAL, "
            "kind TEXT, role TEXT, text TEXT)"
        )
        c.execute(
            "CREATE TABLE IF NOT EXISTS usage ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, session_id INTEGER, ts REAL, "
            "prompt_tokens INTEGER, completion_tokens INTEGER)"
        )


def start_session(scope: str = "default") -> int:
    with _lock, _conn() as c:
        cur = c.execute(
            "INSERT INTO sessions (started_at, scope) VALUES (?, ?)", (time.time(), scope)
        )
        return cur.lastrowid


def log_event(session_id: int, kind: str, role: str, text: str):
    with _lock, _conn() as c:
        c.execute(
            "INSERT INTO events (session_id, ts, kind, role, text) VALUES (?, ?, ?, ?, ?)",
            (session_id, time.time(), kind, role, text),
        )


def log_usage(session_id: int, prompt_tokens: int, completion_tokens: int):
    with _lock, _conn() as c:
        c.execute(
            "INSERT INTO usage (session_id, ts, prompt_tokens, completion_tokens) VALUES (?, ?, ?, ?)",
            (session_id, time.time(), prompt_tokens, completion_tokens),
        )


def get_transcript(session_id: int) -> list[tuple[str, str]]:
    with _lock, _conn() as c:
        rows = c.execute(
            "SELECT role, text FROM events WHERE session_id = ? AND kind = 'transcript' ORDER BY ts",
            (session_id,),
        ).fetchall()
    return rows


def get_session_stats(session_id: int) -> dict:
    with _lock, _conn() as c:
        row = c.execute(
            "SELECT COALESCE(SUM(prompt_tokens),0), COALESCE(SUM(completion_tokens),0), COUNT(*) "
            "FROM usage WHERE session_id = ?",
            (session_id,),
        ).fetchone()
    return {"prompt_tokens": row[0], "completion_tokens": row[1], "turns": row[2]}


def get_last_summary(scope: str = "default") -> str | None:
    with _lock, _conn() as c:
        row = c.execute(
            "SELECT summary FROM sessions WHERE summary IS NOT NULL AND summary != '' "
            "AND scope = ? ORDER BY id DESC LIMIT 1",
            (scope,),
        ).fetchone()
    return row[0] if row else None


def _fallback_summary(lines: list[tuple[str, str]]) -> str:
    tail = lines[-14:]
    return "\n".join(f"{role}: {text}" for role, text in tail)[:1500]


def _llm_summary(lines: list[tuple[str, str]]) -> str:
    from google import genai

    transcript = "\n".join(f"{role}: {text}" for role, text in lines)[:24000]
    client = genai.Client(api_key=config.GEMINI_API_KEY)
    resp = client.models.generate_content(
        model=config.SUMMARY_MODEL,
        contents=(
            "Summarize this session between a user and their live camera AI assistant in <=120 words. "
            "Keep: what the user was doing/looking at, objects and scene details observed, unresolved "
            "questions, and anything the assistant should remember next time.\n"
            "STRICT RULE: use ONLY facts explicitly present in the transcript below. Never infer, "
            "extrapolate, or invent objects, scenes, steps, or events. If almost nothing happened, "
            "say exactly that in one sentence.\n\n" + transcript
        ),
    )
    return (resp.text or "").strip()


def end_session(session_id: int):
    lines = get_transcript(session_id)
    # greeting-only sessions (no user speech) get no summary, so they can't
    # poison the cross-session memory chain with fabricated detail
    has_user_speech = any(role == "user" for role, _ in lines)
    summary = ""
    if lines and has_user_speech:
        try:
            summary = _llm_summary(lines)
        except Exception as e:
            logger.warning(f"summary LLM failed ({e}); storing fallback")
            summary = _fallback_summary(lines)
    with _lock, _conn() as c:
        c.execute(
            "UPDATE sessions SET ended_at = ?, summary = ? WHERE id = ?",
            (time.time(), summary, session_id),
        )
