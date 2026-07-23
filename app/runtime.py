from __future__ import annotations

import threading
import time
from typing import Any

from app.core.bot import ChatBot
from app.core.config import Settings, load_settings
from app.core.llm import create_llm_client
from app.core.memory import SQLiteConversationStore
from app.core.media import MediaService
from app.core.models import BotReply, IncomingMessage


class AppRuntime:
    """Owns the live bot objects so configuration can be reloaded in-place."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.started_at = time.time()
        self.message_count = 0
        self.last_message_at: float | None = None
        self.settings: Settings
        self.bot: ChatBot
        self.reload()

    def reload(self) -> Settings:
        settings = load_settings(refresh=True)
        store = SQLiteConversationStore(settings.database_path)
        llm = create_llm_client(
            protocol=settings.llm_protocol,
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url,
            model=settings.llm_model,
            temperature=settings.llm_temperature,
            timeout_seconds=settings.llm_timeout_seconds,
            reasoning_effort=settings.llm_reasoning_effort,
        )
        bot = ChatBot(
            llm=llm,
            store=store,
            system_prompt=settings.system_prompt,
            max_history_messages=settings.max_history_messages,
            media=MediaService.from_settings(settings),
        )
        with self._lock:
            self.settings = settings
            self.bot = bot
        return settings

    def handle(self, incoming: IncomingMessage) -> BotReply:
        with self._lock:
            bot = self.bot
        reply = bot.handle(incoming)
        with self._lock:
            self.message_count += 1
            self.last_message_at = time.time()
        return reply

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "running": True,
                "uptime_seconds": max(0, int(time.time() - self.started_at)),
                "message_count": self.message_count,
                "last_message_at": self.last_message_at,
                "provider": self.settings.llm_provider,
                "model": self.settings.llm_model,
                "image_enabled": self.settings.image_generation_enabled,
                "tts_enabled": self.settings.tts_enabled,
            }


runtime = AppRuntime()
