from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from typing import Any

from app.core.models import BotReply, IncomingMessage, OutboundResult


def onebot_message_for_reply(reply: BotReply) -> str | list[dict[str, Any]]:
    media = reply.metadata.get("media")
    if not isinstance(media, dict):
        return reply.text
    file_value = str(media.get("file_uri") or media.get("public_url") or "")
    if not file_value:
        return reply.text
    media_type = media.get("type")
    if media_type == "image":
        return [
            {
                "type": "image",
                "data": {"file": file_value, "summary": reply.text[:80]},
            }
        ]
    if media_type == "audio":
        return [{"type": "record", "data": {"file": file_value}}]
    return reply.text


def onebot_group_mention_and_text(payload: dict[str, Any]) -> tuple[bool, str]:
    self_id = str(payload.get("self_id", ""))
    message = payload.get("message")
    mentioned = False
    if isinstance(message, list):
        text_parts: list[str] = []
        for segment in message:
            if not isinstance(segment, dict):
                continue
            segment_type = segment.get("type")
            data = segment.get("data", {})
            if not isinstance(data, dict):
                continue
            if segment_type == "at" and self_id and str(data.get("qq", "")) == self_id:
                mentioned = True
            elif segment_type == "text":
                text_parts.append(str(data.get("text", "")))
        return mentioned, "".join(text_parts).strip()

    raw_text = str(payload.get("raw_message") or message or "")
    if self_id:
        mention_pattern = re.compile(
            rf"\[CQ:at,qq={re.escape(self_id)}(?:,[^\]]*)?\]",
            flags=re.IGNORECASE,
        )
        mentioned = bool(mention_pattern.search(raw_text))
        raw_text = mention_pattern.sub(" ", raw_text)
    return mentioned, raw_text.strip()


class OneBotAdapter:
    platform = "qq_onebot"

    def __init__(
        self,
        api_base: str = "",
        access_token: str = "",
        group_reply_mode: str = "all",
    ) -> None:
        self.api_base = api_base.rstrip("/")
        self.access_token = access_token
        self.group_reply_mode = group_reply_mode

    def parse(self, payload: dict[str, Any]) -> IncomingMessage | None:
        if payload.get("post_type") != "message":
            return None

        message_type = str(payload.get("message_type", "private"))
        group_id = payload.get("group_id")
        user_id = payload.get("user_id", "unknown")
        conversation_id = f"group:{group_id}" if message_type == "group" else f"private:{user_id}"
        mentioned, clean_text = onebot_group_mention_and_text(payload)
        if message_type == "group":
            if self.group_reply_mode == "off":
                return None
            if self.group_reply_mode == "mention" and not mentioned:
                return None
        text = clean_text

        return IncomingMessage(
            platform=self.platform,
            conversation_id=conversation_id,
            sender_id=str(user_id),
            text=str(text or "").strip(),
            message_id=str(payload.get("message_id", "")) or None,
            raw=payload,
        )

    def send_reply(self, incoming: IncomingMessage, reply: BotReply) -> OutboundResult:
        if not self.api_base:
            return OutboundResult(False, "ONEBOT_API_BASE is empty")

        message_type = str(incoming.raw.get("message_type", "private"))
        message = onebot_message_for_reply(reply)
        if message_type == "group":
            endpoint = "send_group_msg"
            payload = {
                "group_id": incoming.raw.get("group_id"),
                "message": message,
                "auto_escape": False,
            }
        else:
            endpoint = "send_private_msg"
            payload = {
                "user_id": incoming.raw.get("user_id"),
                "message": message,
                "auto_escape": False,
            }

        if not payload.get("group_id") and not payload.get("user_id"):
            return OutboundResult(False, "missing target id", payload)

        request = urllib.request.Request(
            url=f"{self.api_base}/{endpoint}",
            data=json.dumps(payload).encode("utf-8"),
            headers=self._headers(),
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                body = response.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            return OutboundResult(False, f"HTTP {exc.code}: {detail[:200]}", payload)
        except urllib.error.URLError as exc:
            return OutboundResult(False, f"{exc.reason}", payload)
        except TimeoutError:
            return OutboundResult(False, "timeout", payload)

        return OutboundResult(True, body[:200], payload)

    def build_response(
        self,
        incoming: IncomingMessage,
        reply: BotReply,
        active_send: OutboundResult | None = None,
    ) -> dict[str, Any]:
        if active_send and active_send.ok:
            return {
                "ok": True,
                "active_send": active_send.detail,
            }

        # Fallback for gateways that support quick operation replies.
        return {
            "reply": onebot_message_for_reply(reply),
            "auto_escape": False,
            "active_send": active_send.detail if active_send else "",
        }

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.access_token:
            headers["Authorization"] = f"Bearer {self.access_token}"
        return headers
