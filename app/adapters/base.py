from __future__ import annotations

from typing import Any, Protocol

from app.core.models import BotReply, IncomingMessage


class PlatformAdapter(Protocol):
    platform: str

    def parse(self, payload: dict[str, Any]) -> IncomingMessage | None:
        raise NotImplementedError

    def build_response(self, incoming: IncomingMessage, reply: BotReply) -> dict[str, Any]:
        raise NotImplementedError
