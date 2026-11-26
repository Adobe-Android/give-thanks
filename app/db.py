from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from app.config import get_db_path


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def normalize_name(name: str) -> str:
    return " ".join(name.strip().lower().split())


class DuplicateNameError(ValueError):
    """Raised when a guest tries to submit with an already-taken name."""


class Database:
    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or get_db_path()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_schema()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init_schema(self) -> None:
        with self.connect() as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS submissions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    name_normalized TEXT NOT NULL UNIQUE,
                    answer TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS game_state (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    phase TEXT NOT NULL DEFAULT 'lobby',
                    round_order_json TEXT NOT NULL DEFAULT '[]',
                    current_round_index INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS votes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    round_index INTEGER NOT NULL,
                    submission_id INTEGER NOT NULL,
                    voter_submission_id INTEGER NOT NULL,
                    guessed_submission_id INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE(round_index, voter_submission_id),
                    FOREIGN KEY (submission_id) REFERENCES submissions(id) ON DELETE CASCADE,
                    FOREIGN KEY (voter_submission_id) REFERENCES submissions(id) ON DELETE CASCADE,
                    FOREIGN KEY (guessed_submission_id) REFERENCES submissions(id) ON DELETE CASCADE
                );
                """
            )
            row = conn.execute("SELECT id FROM game_state WHERE id = 1").fetchone()
            if row is None:
                conn.execute(
                    """
                    INSERT INTO game_state (id, phase, round_order_json, current_round_index, updated_at)
                    VALUES (1, 'lobby', '[]', 0, ?)
                    """,
                    (utc_now_iso(),),
                )

    # --- Submissions ---

    def create_submission(self, name: str, answer: str) -> dict[str, Any]:
        clean_name = " ".join(name.strip().split())
        norm_name = normalize_name(clean_name)
        clean_answer = answer.strip()
        now = utc_now_iso()
        with self.connect() as conn:
            try:
                cur = conn.execute(
                    """
                    INSERT INTO submissions (name, name_normalized, answer, created_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (clean_name, norm_name, clean_answer, now),
                )
            except sqlite3.IntegrityError as exc:
                raise DuplicateNameError(f"'{clean_name}' has already submitted an answer.") from exc
            row = conn.execute("SELECT * FROM submissions WHERE id = ?", (cur.lastrowid,)).fetchone()
            return dict(row)

    def list_submissions(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT id, name, name_normalized, answer, created_at FROM submissions ORDER BY id ASC"
            ).fetchall()
            return [dict(r) for r in rows]

    def get_submission(self, submission_id: int) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT id, name, name_normalized, answer, created_at FROM submissions WHERE id = ?",
                (submission_id,),
            ).fetchone()
            return dict(row) if row else None

    def delete_submission(self, submission_id: int) -> bool:
        with self.connect() as conn:
            cur = conn.execute("DELETE FROM submissions WHERE id = ?", (submission_id,))
            return cur.rowcount > 0

    def clear_all_data(self) -> None:
        with self.connect() as conn:
            conn.execute("DELETE FROM votes")
            conn.execute("DELETE FROM submissions")
            conn.execute(
                """
                UPDATE game_state
                SET phase = 'lobby', round_order_json = '[]', current_round_index = 0, updated_at = ?
                WHERE id = 1
                """,
                (utc_now_iso(),),
            )

    # --- Game State ---

    def get_game_state(self) -> dict[str, Any]:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT phase, round_order_json, current_round_index, updated_at FROM game_state WHERE id = 1"
            ).fetchone()
            assert row is not None
            return {
                "phase": row["phase"],
                "round_order": json.loads(row["round_order_json"]),
                "current_round_index": row["current_round_index"],
                "updated_at": row["updated_at"],
            }

    def update_game_state(
        self,
        *,
        phase: str,
        round_order: list[int],
        current_round_index: int,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE game_state
                SET phase = ?, round_order_json = ?, current_round_index = ?, updated_at = ?
                WHERE id = 1
                """,
                (phase, json.dumps(round_order), current_round_index, now),
            )
        return {
            "phase": phase,
            "round_order": round_order,
            "current_round_index": current_round_index,
            "updated_at": now,
        }

    # --- Votes ---

    def clear_votes(self) -> None:
        with self.connect() as conn:
            conn.execute("DELETE FROM votes")

    def upsert_vote(
        self,
        *,
        round_index: int,
        submission_id: int,
        voter_submission_id: int,
        guessed_submission_id: int,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO votes (round_index, submission_id, voter_submission_id, guessed_submission_id, created_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(round_index, voter_submission_id) DO UPDATE SET
                    guessed_submission_id = excluded.guessed_submission_id,
                    created_at = excluded.created_at
                """,
                (round_index, submission_id, voter_submission_id, guessed_submission_id, now),
            )
            row = conn.execute(
                """
                SELECT id, round_index, submission_id, voter_submission_id, guessed_submission_id, created_at
                FROM votes
                WHERE round_index = ? AND voter_submission_id = ?
                """,
                (round_index, voter_submission_id),
            ).fetchone()
            return dict(row)

    def get_votes_for_round(self, round_index: int) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT id, round_index, submission_id, voter_submission_id, guessed_submission_id, created_at
                FROM votes
                WHERE round_index = ?
                ORDER BY id ASC
                """,
                (round_index,),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_all_votes(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT id, round_index, submission_id, voter_submission_id, guessed_submission_id, created_at
                FROM votes
                ORDER BY round_index ASC, id ASC
                """
            ).fetchall()
            return [dict(r) for r in rows]
