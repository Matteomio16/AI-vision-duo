import sqlite3
import threading
import time
from pathlib import Path

from loguru import logger

DEFAULT_SUMMARY_MODEL = "gemini-flash-latest"

SUMMARY_PROMPT = (
    "Summarize this session between a user and their live camera AI assistant in <=120 words. "
    "Keep: what the user was doing/looking at, objects and scene details observed, unresolved "
    "questions, and anything the assistant should remember next time.\n"
    "STRICT RULE: use ONLY facts explicitly present in the transcript below. Never infer, "
    "extrapolate, or invent objects, scenes, steps, or events. If almost nothing happened, "
    "say exactly that in one sentence.\n\n"
)


class SessionStore:
    """Cross-session memory: transcripts, token usage, and a summary per session.

    Sessions are partitioned by `scope`. Two different assistants sharing one
    database must use different scopes, or each will start up believing it
    remembers the other one's conversation.
    """

    def __init__(
        self,
        db_path: str | Path,
        *,
        summary_model: str = DEFAULT_SUMMARY_MODEL,
        summary_api_key: str | None = None,
    ):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._summary_model = summary_model
        self._summary_api_key = summary_api_key
        self._lock = threading.Lock()
        self.init_db()

    def _conn(self):
        conn = sqlite3.connect(self.db_path)
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def init_db(self):
        with self._lock, self._conn() as c:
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

    def start_session(self, scope: str = "default") -> int:
        with self._lock, self._conn() as c:
            cur = c.execute(
                "INSERT INTO sessions (started_at, scope) VALUES (?, ?)", (time.time(), scope)
            )
            return cur.lastrowid

    def log_event(self, session_id: int, kind: str, role: str, text: str):
        with self._lock, self._conn() as c:
            c.execute(
                "INSERT INTO events (session_id, ts, kind, role, text) VALUES (?, ?, ?, ?, ?)",
                (session_id, time.time(), kind, role, text),
            )

    def log_usage(self, session_id: int, prompt_tokens: int, completion_tokens: int):
        with self._lock, self._conn() as c:
            c.execute(
                "INSERT INTO usage (session_id, ts, prompt_tokens, completion_tokens) "
                "VALUES (?, ?, ?, ?)",
                (session_id, time.time(), prompt_tokens, completion_tokens),
            )

    def get_transcript(self, session_id: int) -> list[tuple[str, str]]:
        with self._lock, self._conn() as c:
            return c.execute(
                "SELECT role, text FROM events WHERE session_id = ? AND kind = 'transcript' "
                "ORDER BY ts",
                (session_id,),
            ).fetchall()

    def get_session_stats(self, session_id: int) -> dict:
        with self._lock, self._conn() as c:
            row = c.execute(
                "SELECT COALESCE(SUM(prompt_tokens),0), COALESCE(SUM(completion_tokens),0), "
                "COUNT(*) FROM usage WHERE session_id = ?",
                (session_id,),
            ).fetchone()
        return {"prompt_tokens": row[0], "completion_tokens": row[1], "turns": row[2]}

    def get_last_summary(self, scope: str = "default") -> str | None:
        with self._lock, self._conn() as c:
            row = c.execute(
                "SELECT summary FROM sessions WHERE summary IS NOT NULL AND summary != '' "
                "AND scope = ? ORDER BY id DESC LIMIT 1",
                (scope,),
            ).fetchone()
        return row[0] if row else None

    @staticmethod
    def _fallback_summary(lines: list[tuple[str, str]]) -> str:
        tail = lines[-14:]
        return "\n".join(f"{role}: {text}" for role, text in tail)[:1500]

    def _llm_summary(self, lines: list[tuple[str, str]]) -> str:
        from google import genai

        transcript = "\n".join(f"{role}: {text}" for role, text in lines)[:24000]
        client = genai.Client(api_key=self._summary_api_key)
        resp = client.models.generate_content(
            model=self._summary_model, contents=SUMMARY_PROMPT + transcript
        )
        return (resp.text or "").strip()

    def end_session(self, session_id: int):
        lines = self.get_transcript(session_id)
        # A session where the assistant greeted but the user never spoke gets no
        # summary. Otherwise the summarizer invents plausible detail from a bare
        # greeting, that fiction is stored, and the next session opens believing
        # it — memory poisoning that compounds across sessions.
        has_user_speech = any(role == "user" for role, _ in lines)
        summary = ""
        if lines and has_user_speech:
            if self._summary_api_key:
                try:
                    summary = self._llm_summary(lines)
                except Exception as e:
                    logger.warning(f"summary LLM failed ({e}); storing fallback")
                    summary = self._fallback_summary(lines)
            else:
                summary = self._fallback_summary(lines)
        with self._lock, self._conn() as c:
            c.execute(
                "UPDATE sessions SET ended_at = ?, summary = ? WHERE id = ?",
                (time.time(), summary, session_id),
            )

    def list_sessions(self, limit: int = 50) -> list[dict]:
        with self._lock, self._conn() as c:
            rows = c.execute(
                "SELECT id, started_at, ended_at, summary FROM sessions ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [{"id": r[0], "started_at": r[1], "ended_at": r[2], "summary": r[3]} for r in rows]

    def get_events(self, session_id: int) -> list[dict]:
        with self._lock, self._conn() as c:
            rows = c.execute(
                "SELECT ts, kind, role, text FROM events WHERE session_id = ? ORDER BY ts",
                (session_id,),
            ).fetchall()
        return [{"ts": r[0], "kind": r[1], "role": r[2], "text": r[3]} for r in rows]
