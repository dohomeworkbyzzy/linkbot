from __future__ import annotations

from typing import Any

from app.core.models import BotReply, IncomingMessage


class TelegramAdapter:
    platform = "telegram"

    def parse(self, payload: dict[str, Any]) -> IncomingMessage | None:
        message = payload.get("message") or payload.get("edited_message")
        if not isinstance(message, dict):
            return None

        text = message.get("text") or message.get("caption") or ""
        chat = message.get("chat") or {}
        sender = message.get("from") or {}
        chat_id = chat.get("id")
        sender_id = sender.get("id", chat_id)
        if chat_id is None:
            return None

        return IncomingMessage(
            platform=self.platform,
            conversation_id=str(chat_id),
            sender_id=str(sender_id),
            text=str(text),
            message_id=str(message.get("message_id", "")) or None,
            raw=payload,
        )

    def build_response(self, incoming: IncomingMessage, reply: BotReply) -> dict[str, Any]:
        media = reply.metadata.get("media")
        if isinstance(media, dict) and media.get("public_url"):
            if media.get("type") == "image":
                return {
                    "method": "sendPhoto",
                    "chat_id": incoming.conversation_id,
                    "photo": media["public_url"],
                    "caption": reply.text,
                }
            if media.get("type") == "audio":
                return {
                    "method": "sendVoice",
                    "chat_id": incoming.conversation_id,
                    "voice": media["public_url"],
                    "caption": reply.text[:1024],
                }
        return {
            "method": "sendMessage",
            "chat_id": incoming.conversation_id,
            "text": reply.text,
        }
