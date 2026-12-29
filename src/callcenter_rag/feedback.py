"""SQLite-backed Human-in-the-Loop (HITL) feedback store and rerank signal aggregator."""

from __future__ import annotations

import contextlib
import json
import sqlite3
import threading
from pathlib import Path
from typing import Any

from .guardrails import redact_pii
from .observability import utc_now_iso
from .schemas import FeedbackEvent

VALID_REASON_TAGS = {
    "helpful",
    "outdated",
    "wrong_section",
    "ambiguous",
    "hallucination",
    "missing_context",
    "other",
}


class FeedbackStore:
    """Thread-safe SQLite feedback store supporting curator triage and chunk boosts."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._lock, contextlib.closing(self._connect()) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS feedback_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    trace_id TEXT NOT NULL,
                    rating INTEGER NOT NULL CHECK(rating IN (-1, 1)),
                    agent_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    reason_tag TEXT NOT NULL,
                    corrected_answer TEXT NOT NULL,
                    chunk_ids_json TEXT NOT NULL,
                    note TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS chunk_signals (
                    chunk_id TEXT PRIMARY KEY,
                    net_score INTEGER NOT NULL DEFAULT 0,
                    pos_count INTEGER NOT NULL DEFAULT 0,
                    neg_count INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def record(self, event: FeedbackEvent) -> int:
        reason = event.reason_tag if event.reason_tag in VALID_REASON_TAGS else "other"
        safe_correction = redact_pii(event.corrected_answer).text
        safe_note = redact_pii(event.note).text
        ts = event.timestamp or utc_now_iso()
        rating = 1 if event.rating >= 0 else -1

        with self._lock, contextlib.closing(self._connect()) as conn:
            cur = conn.execute(
                """
                INSERT INTO feedback_events
                (trace_id, rating, agent_id, role, reason_tag, corrected_answer, chunk_ids_json, note, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event.trace_id,
                    rating,
                    event.agent_id,
                    event.role,
                    reason,
                    safe_correction,
                    json.dumps(event.chunk_ids),
                    safe_note,
                    ts,
                ),
            )
            pos_inc = 1 if rating > 0 else 0
            neg_inc = 1 if rating < 0 else 0
            for chunk_id in event.chunk_ids:
                conn.execute(
                    """
                    INSERT INTO chunk_signals (chunk_id, net_score, pos_count, neg_count, updated_at)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(chunk_id) DO UPDATE SET
                        net_score = net_score + excluded.net_score,
                        pos_count = pos_count + excluded.pos_count,
                        neg_count = neg_count + excluded.neg_count,
                        updated_at = excluded.updated_at
                    """,
                    (chunk_id, rating, pos_inc, neg_inc, ts),
                )
            conn.commit()
            return int(cur.lastrowid)

    def get_chunk_scores(self) -> dict[str, int]:
        with self._lock, contextlib.closing(self._connect()) as conn:
            rows = conn.execute("SELECT chunk_id, net_score FROM chunk_signals").fetchall()
            return {row["chunk_id"]: int(row["net_score"]) for row in rows}

    def stats(self) -> dict[str, Any]:
        with self._lock, contextlib.closing(self._connect()) as conn:
            total = conn.execute("SELECT COUNT(*) FROM feedback_events").fetchone()[0]
            pos = conn.execute("SELECT COUNT(*) FROM feedback_events WHERE rating = 1").fetchone()[0]
            neg = conn.execute("SELECT COUNT(*) FROM feedback_events WHERE rating = -1").fetchone()[0]
            reasons = conn.execute(
                "SELECT reason_tag, COUNT(*) AS cnt FROM feedback_events GROUP BY reason_tag ORDER BY cnt DESC"
            ).fetchall()
            return {
                "total_events": int(total),
                "positive": int(pos),
                "negative": int(neg),
                "acceptance_rate": round(pos / total, 3) if total else 0.0,
                "reason_breakdown": {row["reason_tag"]: int(row["cnt"]) for row in reasons},
            }

    def list_recent(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock, contextlib.closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT * FROM feedback_events ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
            return [
                {
                    "id": row["id"],
                    "trace_id": row["trace_id"],
                    "rating": row["rating"],
                    "agent_id": row["agent_id"],
                    "role": row["role"],
                    "reason_tag": row["reason_tag"],
                    "corrected_answer": row["corrected_answer"],
                    "chunk_ids": json.loads(row["chunk_ids_json"]),
                    "note": row["note"],
                    "created_at": row["created_at"],
                }
                for row in rows
            ]
