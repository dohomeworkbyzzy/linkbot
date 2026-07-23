from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

from app.core.models import ChatMessage


class ConversationStore:
    def get_recent_messages(
        self, platform: str, conversation_id: str, limit: int
    ) -> list[ChatMessage]:
        raise NotImplementedError

    def append_message(
        self, platform: str, conversation_id: str, message: ChatMessage
    ) -> None:
        raise NotImplementedError


class SQLiteConversationStore(ConversationStore):
    def __init__(self, database_path: str) -> None:
        self.database_path = database_path
        self._lock = threading.Lock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.database_path)

    def _init_db(self) -> None:
        parent = Path(self.database_path).parent
        if str(parent) not in ("", "."):
            parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS conversation_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    platform TEXT NOT NULL,
                    conversation_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_conversation_messages_lookup
                ON conversation_messages(platform, conversation_id, id)
                """
            )

    def get_recent_messages(
        self, platform: str, conversation_id: str, limit: int
    ) -> list[ChatMessage]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT role, content
                FROM conversation_messages
                WHERE platform = ? AND conversation_id = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (platform, conversation_id, limit),
            ).fetchall()
        return [ChatMessage(role=row[0], content=row[1]) for row in reversed(rows)]

    def append_message(
        self, platform: str, conversation_id: str, message: ChatMessage
    ) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO conversation_messages(platform, conversation_id, role, content)
                VALUES (?, ?, ?, ?)
                """,
                (platform, conversation_id, message.role, message.content),
            )


class InMemoryConversationStore(ConversationStore):
    def __init__(self) -> None:
        self._messages: dict[tuple[str, str], list[ChatMessage]] = {}

    def get_recent_messages(
        self, platform: str, conversation_id: str, limit: int
    ) -> list[ChatMessage]:
        return self._messages.get((platform, conversation_id), [])[-limit:]

    def append_message(
        self, platform: str, conversation_id: str, message: ChatMessage
    ) -> None:
        self._messages.setdefault((platform, conversation_id), []).append(message)
