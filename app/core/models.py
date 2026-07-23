from __future__ import annotations

from dataclasses import dataclass, field
from time import time
from typing import Any, Literal

Role = Literal["system", "user", "assistant"]


@dataclass(frozen=True)
class ChatMessage:
    role: Role
    content: str


@dataclass(frozen=True)
class IncomingMessage:
    platform: str
    conversation_id: str
    sender_id: str
    text: str
    message_id: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)
    timestamp: float = field(default_factory=time)


@dataclass(frozen=True)
class BotReply:
    text: str
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class OutboundResult:
    ok: bool
    detail: str = ""
    payload: dict[str, Any] = field(default_factory=dict)
