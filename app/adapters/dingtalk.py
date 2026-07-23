from __future__ import annotations

import base64
import hashlib
import hmac
import time
from typing import Any
from urllib.parse import quote_plus

from app.core.models import BotReply, IncomingMessage


def build_dingtalk_signature(timestamp_ms: str, secret: str) -> str:
    string_to_sign = f"{timestamp_ms}\n{secret}".encode("utf-8")
    digest = hmac.new(secret.encode("utf-8"), string_to_sign, hashlib.sha256).digest()
    return quote_plus(base64.b64encode(digest).decode("utf-8"))


def verify_dingtalk_signature(
    timestamp_ms: str | None, sign: str | None, secret: str, max_age_seconds: int = 300
) -> bool:
    if not secret:
        return True
    if not timestamp_ms or not sign:
        return False
    try:
        timestamp = int(timestamp_ms) / 1000
    except ValueError:
        return False
    if abs(time.time() - timestamp) > max_age_seconds:
        return False
    expected = build_dingtalk_signature(timestamp_ms, secret)
    return hmac.compare_digest(expected, sign)


class DingTalkAdapter:
    platform = "dingtalk"

    def parse(self, payload: dict[str, Any]) -> IncomingMessage | None:
        text_payload = payload.get("text") or {}
        text = text_payload.get("content") if isinstance(text_payload, dict) else ""
        conversation_id = (
            payload.get("conversationId")
            or payload.get("conversation_id")
            or payload.get("sessionWebhook")
            or payload.get("senderId")
        )
        sender_id = payload.get("senderStaffId") or payload.get("senderId") or "unknown"
        if conversation_id is None:
            return None

        return IncomingMessage(
            platform=self.platform,
            conversation_id=str(conversation_id),
            sender_id=str(sender_id),
            text=str(text or "").strip(),
            message_id=str(payload.get("msgId", "")) or None,
            raw=payload,
        )

    def build_response(self, incoming: IncomingMessage, reply: BotReply) -> dict[str, Any]:
        media = reply.metadata.get("media")
        content = reply.text
        if isinstance(media, dict) and media.get("public_url"):
            content = f"{content}\n{media['public_url']}"
        return {
            "msgtype": "text",
            "text": {
                "content": content,
            },
        }
