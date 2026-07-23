from __future__ import annotations

from app.core.llm import LLMClient
from app.core.media import (
    MediaGenerationError,
    MediaService,
    media_capability_question,
    parse_media_command,
)
from app.core.memory import ConversationStore
from app.core.models import BotReply, ChatMessage, IncomingMessage


class ChatBot:
    def __init__(
        self,
        llm: LLMClient,
        store: ConversationStore,
        system_prompt: str,
        max_history_messages: int = 12,
        media: MediaService | None = None,
    ) -> None:
        self.llm = llm
        self.store = store
        self.system_prompt = system_prompt
        self.max_history_messages = max_history_messages
        self.media = media

    def handle(self, incoming: IncomingMessage) -> BotReply:
        text = incoming.text.strip()
        if not text:
            return BotReply("我收到了消息，但暂时只能处理文字内容。")

        command = parse_media_command(text)
        if command is not None:
            if self.media is None:
                return BotReply("媒体功能尚未配置。")
            if command.kind == "image":
                return self._handle_image(command.prompt)
            return self._handle_voice(incoming, command.prompt)

        capability = media_capability_question(text)
        if capability == "image" and self.media and self.media.image_enabled:
            return BotReply("可以。直接发送“帮我生成一张小猫咪图片”，或使用 /image 加图片描述。")
        if capability == "audio" and self.media and self.media.tts_enabled:
            return BotReply("可以。使用 /voice 加问题，我会把回答转换成语音发送。")

        return self._answer_text(incoming, text)

    def _answer_text(self, incoming: IncomingMessage, text: str) -> BotReply:

        history = self.store.get_recent_messages(
            incoming.platform,
            incoming.conversation_id,
            self.max_history_messages,
        )
        messages = [
            ChatMessage("system", self.system_prompt),
            *history,
            ChatMessage("user", text),
        ]
        answer = self.llm.complete(messages)

        self.store.append_message(
            incoming.platform,
            incoming.conversation_id,
            ChatMessage("user", text),
        )
        self.store.append_message(
            incoming.platform,
            incoming.conversation_id,
            ChatMessage("assistant", answer),
        )
        return BotReply(answer)

    def _handle_image(self, prompt: str) -> BotReply:
        try:
            generated = self.media.generate_image(prompt) if self.media else None
        except MediaGenerationError as exc:
            return BotReply(f"图片生成失败：{exc}")
        if generated is None:
            return BotReply("图片生成失败：媒体服务不可用")
        return BotReply(
            "图片已生成。",
            metadata={"media": generated.metadata(), "prompt": prompt},
        )

    def _handle_voice(self, incoming: IncomingMessage, prompt: str) -> BotReply:
        if not prompt:
            return BotReply("请在 /voice 后面填写想让我回答的问题。")
        answer = self._answer_text(incoming, prompt)
        try:
            generated = self.media.synthesize_speech(answer.text) if self.media else None
        except MediaGenerationError as exc:
            return BotReply(f"{answer.text}\n\n语音生成失败：{exc}")
        if generated is None:
            return BotReply(f"{answer.text}\n\n语音生成失败：媒体服务不可用")
        return BotReply(answer.text, metadata={"media": generated.metadata()})
