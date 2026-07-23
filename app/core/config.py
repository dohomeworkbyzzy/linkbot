from __future__ import annotations

import os
from dataclasses import dataclass

from app.core.envfile import load_env_file


def _get_float(name: str, default: float) -> float:
    value = os.getenv(name)
    if value is None or value == "":
        return default
    return float(value)


def _get_int(name: str, default: int) -> int:
    value = os.getenv(name)
    if value is None or value == "":
        return default
    return int(value)


def _get_bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    app_name: str
    app_env: str
    database_path: str
    host: str
    port: int
    enabled_platforms: tuple[str, ...]
    public_base_url: str

    llm_provider: str
    llm_protocol: str
    llm_api_key: str
    llm_base_url: str
    llm_model: str
    llm_temperature: float
    llm_timeout_seconds: float
    llm_reasoning_effort: str
    system_prompt: str
    max_history_messages: int

    media_dir: str
    image_generation_enabled: bool
    image_api_base: str
    image_api_key: str
    image_model: str
    image_size: str
    image_quality: str
    tts_enabled: bool
    tts_api_base: str
    tts_api_key: str
    tts_model: str
    tts_voice: str
    tts_response_format: str
    tts_instructions: str

    telegram_bot_token: str
    dingtalk_signing_secret: str
    onebot_access_token: str
    onebot_api_base: str
    onebot_group_reply_mode: str
    qq_login_command: str
    napcat_dir: str
    napcat_version: str
    napcat_webui_url: str


def load_settings(refresh: bool = False) -> Settings:
    load_env_file(".env", override=refresh)
    return Settings(
        app_name=os.getenv("APP_NAME", "multi-platform-llm-bot"),
        app_env=os.getenv("APP_ENV", "local"),
        database_path=os.getenv("DATABASE_PATH", "bot.sqlite3"),
        host=os.getenv("HOST", "127.0.0.1"),
        port=_get_int("PORT", 8000),
        enabled_platforms=tuple(
            item.strip()
            for item in os.getenv("ENABLED_PLATFORMS", "onebot").split(",")
            if item.strip()
        ),
        public_base_url=os.getenv("PUBLIC_BASE_URL", ""),
        llm_provider=os.getenv("LLM_PROVIDER", "deepseek"),
        llm_protocol=os.getenv("LLM_PROTOCOL", "openai-compatible"),
        llm_api_key=os.getenv("LLM_API_KEY", ""),
        llm_base_url=os.getenv("LLM_BASE_URL", "https://api.openai.com/v1"),
        llm_model=os.getenv("LLM_MODEL", "gpt-4.1-mini"),
        llm_temperature=_get_float("LLM_TEMPERATURE", 0.7),
        llm_timeout_seconds=_get_float("LLM_TIMEOUT_SECONDS", 45),
        llm_reasoning_effort=os.getenv("LLM_REASONING_EFFORT", ""),
        system_prompt=os.getenv(
            "SYSTEM_PROMPT",
            "你是一个接入社交平台的中文 AI 助手。回答要自然、简洁、有帮助。",
        ),
        max_history_messages=_get_int("MAX_HISTORY_MESSAGES", 12),
        media_dir=os.getenv("MEDIA_DIR", "media/generated"),
        image_generation_enabled=_get_bool("IMAGE_GENERATION_ENABLED"),
        image_api_base=os.getenv("IMAGE_API_BASE", ""),
        image_api_key=os.getenv("IMAGE_API_KEY", ""),
        image_model=os.getenv("IMAGE_MODEL", "gpt-image-1"),
        image_size=os.getenv("IMAGE_SIZE", "1024x1024"),
        image_quality=os.getenv("IMAGE_QUALITY", ""),
        tts_enabled=_get_bool("TTS_ENABLED"),
        tts_api_base=os.getenv("TTS_API_BASE", ""),
        tts_api_key=os.getenv("TTS_API_KEY", ""),
        tts_model=os.getenv("TTS_MODEL", "gpt-4o-mini-tts"),
        tts_voice=os.getenv("TTS_VOICE", "alloy"),
        tts_response_format=os.getenv("TTS_RESPONSE_FORMAT", "mp3"),
        tts_instructions=os.getenv("TTS_INSTRUCTIONS", ""),
        telegram_bot_token=os.getenv("TELEGRAM_BOT_TOKEN", ""),
        dingtalk_signing_secret=os.getenv("DINGTALK_SIGNING_SECRET", ""),
        onebot_access_token=os.getenv("ONEBOT_ACCESS_TOKEN", ""),
        onebot_api_base=os.getenv("ONEBOT_API_BASE", "http://127.0.0.1:5700"),
        onebot_group_reply_mode=os.getenv("ONEBOT_GROUP_REPLY_MODE", "mention"),
        qq_login_command=os.getenv("QQ_LOGIN_COMMAND", ""),
        napcat_dir=os.getenv("NAPCAT_DIR", "vendor/napcat"),
        napcat_version=os.getenv("NAPCAT_VERSION", ""),
        napcat_webui_url=os.getenv(
            "NAPCAT_WEBUI_URL",
            "http://127.0.0.1:6099/webui/",
        ),
    )
