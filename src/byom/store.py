"""Persistência SQLite local do Byom (`BYOM_HOME/app.db`).

Armazena conversas, mensagens, artefatos (imagens e áudios) e preferências
locais com modo WAL, chaves estrangeiras ativadas e permissão `0600`.
"""

from __future__ import annotations

import contextlib
import json
import os
import secrets
import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import config

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS conversations (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    brain_mode TEXT NOT NULL DEFAULT 'auto',
    workspace TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    thinking TEXT,
    brain_target TEXT,
    brain_model TEXT,
    tool_calls_json TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_messages_conv_created
    ON messages(conversation_id, created_at);

CREATE TABLE IF NOT EXISTS artifacts (
    id TEXT PRIMARY KEY,
    conversation_id TEXT REFERENCES conversations(id) ON DELETE SET NULL,
    kind TEXT NOT NULL,
    path TEXT NOT NULL,
    mime_type TEXT NOT NULL,
    prompt TEXT,
    metadata_json TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_artifacts_kind_created
    ON artifacts(kind, created_at DESC);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL
);
"""


def _now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


def _new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(8)}"


@dataclass(frozen=True)
class Conversation:
    id: str
    title: str
    brain_mode: str
    workspace: str | None
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class Message:
    id: str
    conversation_id: str
    role: str
    content: str
    thinking: str | None
    brain_target: str | None
    brain_model: str | None
    tool_calls: list[dict[str, Any]]
    created_at: str


@dataclass(frozen=True)
class Artifact:
    id: str
    conversation_id: str | None
    kind: str
    path: str
    mime_type: str
    prompt: str | None
    metadata: dict[str, Any]
    created_at: str


class AppStore:
    """Repositório SQLite síncrono/seguro para conversas, mensagens, artefatos e ajustes."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = (config.byom_home() / "app.db") if db_path is None else Path(db_path)
        with self._connect():
            pass

    def _tighten_permissions(self) -> None:
        if os.name == "posix" and self.db_path.exists():
            with contextlib.suppress(OSError):
                self.db_path.chmod(0o600)

    @contextlib.contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        schema_applied = False
        try:
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("PRAGMA journal_mode = WAL")
            has_schema = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='settings'"
            ).fetchone()
            if has_schema is None:
                conn.executescript(SCHEMA_SQL)
                schema_applied = True
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
            if schema_applied:
                self._tighten_permissions()

    # -- conversas -------------------------------------------------------
    @staticmethod
    def _row_to_conversation(row: sqlite3.Row) -> Conversation:
        return Conversation(
            id=row["id"],
            title=row["title"],
            brain_mode=row["brain_mode"],
            workspace=row["workspace"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def create_conversation(
        self,
        *,
        title: str = "Nova conversa",
        brain_mode: str = "auto",
        workspace: str | Path | None = None,
        conversation_id: str | None = None,
    ) -> Conversation:
        cid = conversation_id or _new_id("conv")
        now = _now_iso()
        ws = str(workspace) if workspace is not None else None
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO conversations (id, title, brain_mode, workspace, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (cid, title, brain_mode, ws, now, now),
            )
            row = conn.execute("SELECT * FROM conversations WHERE id = ?", (cid,)).fetchone()
        assert row is not None
        return self._row_to_conversation(row)

    def get_conversation(self, conversation_id: str) -> Conversation | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM conversations WHERE id = ?", (conversation_id,)
            ).fetchone()
        return None if row is None else self._row_to_conversation(row)

    def list_conversations(self, *, search: str = "") -> list[Conversation]:
        query = search.strip()
        with self._connect() as conn:
            if query:
                like = f"%{query}%"
                rows = conn.execute(
                    """
                    SELECT DISTINCT c.*
                    FROM conversations c
                    LEFT JOIN messages m ON m.conversation_id = c.id
                    WHERE c.title LIKE ? OR m.content LIKE ?
                    ORDER BY c.updated_at DESC
                    """,
                    (like, like),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM conversations ORDER BY updated_at DESC"
                ).fetchall()
        return [self._row_to_conversation(r) for r in rows]

    def update_conversation(
        self,
        conversation_id: str,
        *,
        title: str | None = None,
        brain_mode: str | None = None,
        workspace: str | Path | None = ...,  # type: ignore[assignment]
    ) -> Conversation | None:
        fields: list[str] = ["updated_at = ?"]
        params: list[Any] = [_now_iso()]
        if title is not None:
            fields.append("title = ?")
            params.append(title)
        if brain_mode is not None:
            fields.append("brain_mode = ?")
            params.append(brain_mode)
        if workspace is not ...:
            fields.append("workspace = ?")
            params.append(str(workspace) if workspace is not None else None)
        params.append(conversation_id)
        with self._connect() as conn:
            conn.execute(
                f"UPDATE conversations SET {', '.join(fields)} WHERE id = ?",
                params,
            )
            row = conn.execute(
                "SELECT * FROM conversations WHERE id = ?", (conversation_id,)
            ).fetchone()
        return None if row is None else self._row_to_conversation(row)

    def delete_conversation(self, conversation_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))
        return cur.rowcount > 0

    # -- mensagens -------------------------------------------------------
    @staticmethod
    def _row_to_message(row: sqlite3.Row) -> Message:
        raw_tc = row["tool_calls_json"]
        tool_calls = json.loads(raw_tc) if raw_tc else []
        return Message(
            id=row["id"],
            conversation_id=row["conversation_id"],
            role=row["role"],
            content=row["content"],
            thinking=row["thinking"],
            brain_target=row["brain_target"],
            brain_model=row["brain_model"],
            tool_calls=tool_calls if isinstance(tool_calls, list) else [],
            created_at=row["created_at"],
        )

    def add_message(
        self,
        conversation_id: str,
        *,
        role: str,
        content: str,
        thinking: str | None = None,
        brain_target: str | None = None,
        brain_model: str | None = None,
        tool_calls: list[dict[str, Any]] | None = None,
        message_id: str | None = None,
    ) -> Message:
        mid = message_id or _new_id("msg")
        now = _now_iso()
        tc_json = json.dumps(tool_calls) if tool_calls else None
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO messages
                    (id, conversation_id, role, content, thinking, brain_target, brain_model,
                     tool_calls_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    mid,
                    conversation_id,
                    role,
                    content,
                    thinking,
                    brain_target,
                    brain_model,
                    tc_json,
                    now,
                ),
            )
            conn.execute(
                "UPDATE conversations SET updated_at = ? WHERE id = ?",
                (now, conversation_id),
            )
            row = conn.execute("SELECT * FROM messages WHERE id = ?", (mid,)).fetchone()
        assert row is not None
        return self._row_to_message(row)

    def list_messages(self, conversation_id: str) -> list[Message]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM messages WHERE conversation_id = ? ORDER BY created_at ASC",
                (conversation_id,),
            ).fetchall()
        return [self._row_to_message(r) for r in rows]

    # -- artefatos -------------------------------------------------------
    @staticmethod
    def _row_to_artifact(row: sqlite3.Row) -> Artifact:
        raw_meta = row["metadata_json"]
        meta = json.loads(raw_meta) if raw_meta else {}
        return Artifact(
            id=row["id"],
            conversation_id=row["conversation_id"],
            kind=row["kind"],
            path=row["path"],
            mime_type=row["mime_type"],
            prompt=row["prompt"],
            metadata=meta if isinstance(meta, dict) else {},
            created_at=row["created_at"],
        )

    def add_artifact(
        self,
        *,
        kind: str,
        path: str | Path,
        mime_type: str,
        conversation_id: str | None = None,
        prompt: str | None = None,
        metadata: dict[str, Any] | None = None,
        artifact_id: str | None = None,
    ) -> Artifact:
        aid = artifact_id or _new_id("art")
        now = _now_iso()
        meta_json = json.dumps(metadata) if metadata else None
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO artifacts
                    (id, conversation_id, kind, path, mime_type, prompt, metadata_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (aid, conversation_id, kind, str(path), mime_type, prompt, meta_json, now),
            )
            row = conn.execute("SELECT * FROM artifacts WHERE id = ?", (aid,)).fetchone()
        assert row is not None
        return self._row_to_artifact(row)

    def get_artifact(self, artifact_id: str) -> Artifact | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM artifacts WHERE id = ?", (artifact_id,)
            ).fetchone()
        return None if row is None else self._row_to_artifact(row)

    def list_artifacts(
        self,
        *,
        kind: str | None = None,
        conversation_id: str | None = None,
    ) -> list[Artifact]:
        clauses: list[str] = []
        params: list[Any] = []
        if kind is not None:
            clauses.append("kind = ?")
            params.append(kind)
        if conversation_id is not None:
            clauses.append("conversation_id = ?")
            params.append(conversation_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM artifacts {where} ORDER BY created_at DESC", params
            ).fetchall()
        return [self._row_to_artifact(r) for r in rows]

    # -- settings --------------------------------------------------------
    def get_setting(self, key: str, default: Any = None) -> Any:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT value_json FROM settings WHERE key = ?", (key,)
            ).fetchone()
        if row is None:
            return default
        return json.loads(row["value_json"])

    def set_setting(self, key: str, value: Any) -> None:
        encoded = json.dumps(value)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO settings (key, value_json) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json
                """,
                (key, encoded),
            )

    def all_settings(self) -> dict[str, Any]:
        with self._connect() as conn:
            rows = conn.execute("SELECT key, value_json FROM settings ORDER BY key").fetchall()
        return {row["key"]: json.loads(row["value_json"]) for row in rows}
