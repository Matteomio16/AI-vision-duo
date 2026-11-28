import sqlite3
import threading
import time
from pathlib import Path

from loguru import logger

DEFAULT_SUMMARY_MODEL = "gemini-2.5-flash"

SUMMARY_PROMPT = (
    "Summarize this site-visit session between a user and their live camera AI assistant in <=120 words. "
    "Keep: what areas/equipment were inspected, key visual observations, hazards or conflicts spotted, "
    "missing items still needed, and anything the next technician should remember.\n"
    "STRICT RULE: use ONLY facts explicitly present in the transcript below. Never infer, "
    "extrapolate, or invent objects, scenes, steps, or events. If almost nothing happened, "
    "say exactly that in one sentence.\n\n"
)


class SessionStore:
    """Cross-session memory & live inspection artifact store (SQLite).

    Stores:
    - `sessions`: scoped sessions + non-hallucinated summaries
    - `events`: transcripts and camera state changes
    - `usage`: prompt/completion token metrics
    - `artifacts`: captured evidence JPEGs + checklist slot + sharpness/blur score
    - `observations`: live checklist field observations logged by Gemini Live tools
    - `flags`: live hazards, conflicts, blurry shots, and missing-access alerts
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
            c.execute(
                "CREATE TABLE IF NOT EXISTS artifacts ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, session_id INTEGER, ts REAL, "
                "photo_id TEXT, slot_id TEXT, label TEXT, filename TEXT, path TEXT, "
                "sharpness REAL, is_blurry INTEGER, trigger TEXT, notes TEXT)"
            )
            c.execute(
                "CREATE TABLE IF NOT EXISTS observations ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, session_id INTEGER, ts REAL, "
                "item_id TEXT, value TEXT, evidence TEXT, confidence TEXT)"
            )
            c.execute(
                "CREATE TABLE IF NOT EXISTS flags ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, session_id INTEGER, ts REAL, "
                "kind TEXT, severity TEXT, title TEXT, details TEXT, photo_id TEXT)"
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

    def log_artifact(
        self,
        session_id: int,
        *,
        photo_id: str,
        slot_id: str,
        label: str,
        filename: str,
        path: str,
        sharpness: float,
        is_blurry: bool,
        trigger: str,
        notes: str = "",
    ):
        with self._lock, self._conn() as c:
            c.execute(
                "INSERT INTO artifacts "
                "(session_id, ts, photo_id, slot_id, label, filename, path, sharpness, is_blurry, trigger, notes) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    session_id,
                    time.time(),
                    photo_id,
                    slot_id,
                    label,
                    filename,
                    path,
                    sharpness,
                    1 if is_blurry else 0,
                    trigger,
                    notes,
                ),
            )

    def log_observation(
        self,
        session_id: int,
        *,
        item_id: str,
        value: str,
        evidence: str,
        confidence: str = "medium",
    ):
        with self._lock, self._conn() as c:
            c.execute(
                "INSERT INTO observations (session_id, ts, item_id, value, evidence, confidence) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (session_id, time.time(), item_id, value, evidence, confidence),
            )

    def log_flag(
        self,
        session_id: int,
        *,
        kind: str,
        severity: str,
        title: str,
        details: str,
        photo_id: str = "",
    ):
        with self._lock, self._conn() as c:
            c.execute(
                "INSERT INTO flags (session_id, ts, kind, severity, title, details, photo_id) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (session_id, time.time(), kind, severity, title, details, photo_id),
            )

    def get_transcript(self, session_id: int) -> list[tuple[str, str]]:
        with self._lock, self._conn() as c:
            return c.execute(
                "SELECT role, text FROM events WHERE session_id = ? AND kind = 'transcript' "
                "ORDER BY ts",
                (session_id,),
            ).fetchall()

    def get_artifacts(self, session_id: int) -> list[dict]:
        with self._lock, self._conn() as c:
            rows = c.execute(
                "SELECT ts, photo_id, slot_id, label, filename, path, sharpness, is_blurry, trigger, notes "
                "FROM artifacts WHERE session_id = ? ORDER BY ts",
                (session_id,),
            ).fetchall()
        return [
            {
                "ts": r[0],
                "photo_id": r[1],
                "slot_id": r[2],
                "label": r[3],
                "filename": r[4],
                "path": r[5],
                "sharpness": round(r[6], 2),
                "is_blurry": bool(r[7]),
                "trigger": r[8],
                "notes": r[9],
            }
            for r in rows
        ]

    def get_observations(self, session_id: int) -> list[dict]:
        with self._lock, self._conn() as c:
            rows = c.execute(
                "SELECT ts, item_id, value, evidence, confidence "
                "FROM observations WHERE session_id = ? ORDER BY ts",
                (session_id,),
            ).fetchall()
        return [
            {
                "ts": r[0],
                "item_id": r[1],
                "value": r[2],
                "evidence": r[3],
                "confidence": r[4],
            }
            for r in rows
        ]

    def get_flags(self, session_id: int) -> list[dict]:
        with self._lock, self._conn() as c:
            rows = c.execute(
                "SELECT ts, kind, severity, title, details, photo_id "
                "FROM flags WHERE session_id = ? ORDER BY ts",
                (session_id,),
            ).fetchall()
        return [
            {
                "ts": r[0],
                "kind": r[1],
                "severity": r[2],
                "title": r[3],
                "details": r[4],
                "photo_id": r[5],
            }
            for r in rows
        ]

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
                "SELECT id, started_at, ended_at, summary, scope FROM sessions ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [
            {
                "id": r[0],
                "started_at": r[1],
                "ended_at": r[2],
                "summary": r[3],
                "scope": r[4],
            }
            for r in rows
        ]

    def get_events(self, session_id: int) -> list[dict]:
        with self._lock, self._conn() as c:
            rows = c.execute(
                "SELECT ts, kind, role, text FROM events WHERE session_id = ? ORDER BY ts",
                (session_id,),
            ).fetchall()
        return [{"ts": r[0], "kind": r[1], "role": r[2], "text": r[3]} for r in rows]

    def get_visit_bundle(self, session_id: int) -> dict:
        """Return a complete, self-contained bundle ready for the Reonic pipeline."""
        with self._lock, self._conn() as c:
            row = c.execute(
                "SELECT id, started_at, ended_at, summary, scope FROM sessions WHERE id = ?",
                (session_id,),
            ).fetchone()
        session_meta = (
            {
                "id": row[0],
                "started_at": row[1],
                "ended_at": row[2],
                "summary": row[3],
                "scope": row[4],
            }
            if row
            else {"id": session_id}
        )
        transcript = [
            {"role": role, "text": text} for role, text in self.get_transcript(session_id)
        ]
        return {
            "session": session_meta,
            "transcript": transcript,
            "transcript_text": "\n".join(
                f"{m['role']}: {m['text']}" for m in transcript
            ),
            "photos": self.get_artifacts(session_id),
            "observations": self.get_observations(session_id),
            "flags": self.get_flags(session_id),
            "stats": self.get_session_stats(session_id),
        }
