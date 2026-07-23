from pathlib import Path

from app.cli import (
    command_working_directory,
    check_settings,
    normalize_shell_command,
    parse_api_base,
    quick_values,
    upsert_named_config,
)
from app.core.providers import load_provider_catalog
from app.core.config import Settings
from app.core.envfile import parse_env_file, write_env_file


def test_quick_values_enable_onebot_by_default() -> None:
    values = quick_values()

    assert values["ENABLED_PLATFORMS"] == "onebot"
    assert values["LLM_PROVIDER"] == "deepseek"
    assert values["LLM_PROTOCOL"] == "openai-compatible"
    assert values["HOST"] == "127.0.0.1"
    assert values["PORT"] == "8000"


def test_env_file_roundtrip(tmp_path) -> None:
    env_path = tmp_path / ".env"

    write_env_file(
        env_path,
        {
            "PLAIN": "value",
            "WITH_SPACE": "hello world",
            "EMPTY": "",
        },
    )

    values = parse_env_file(env_path)
    assert values == {
        "PLAIN": "value",
        "WITH_SPACE": "hello world",
        "EMPTY": "",
    }


def test_check_settings_accepts_manual_qq_adapter_start() -> None:
    settings = Settings(
        app_name="test",
        app_env="local",
        database_path=":memory:",
        host="127.0.0.1",
        port=8000,
        enabled_platforms=("onebot",),
        public_base_url="",
        llm_provider="custom-openai",
        llm_protocol="openai-compatible",
        llm_api_key="key",
        llm_base_url="https://api.example.com/v1",
        llm_model="model",
        llm_temperature=0.7,
        llm_timeout_seconds=45,
        llm_reasoning_effort="",
        system_prompt="prompt",
        max_history_messages=12,
        media_dir="media/generated",
        image_generation_enabled=False,
        image_api_base="",
        image_api_key="",
        image_model="gpt-image-1",
        image_size="1024x1024",
        image_quality="",
        tts_enabled=False,
        tts_api_base="",
        tts_api_key="",
        tts_model="gpt-4o-mini-tts",
        tts_voice="alloy",
        tts_response_format="mp3",
        tts_instructions="",
        telegram_bot_token="",
        dingtalk_signing_secret="",
        onebot_access_token="",
        onebot_api_base="http://127.0.0.1:5700",
        onebot_group_reply_mode="mention",
        qq_login_command="",
        napcat_dir="vendor/napcat",
        napcat_version="",
        napcat_webui_url="http://127.0.0.1:6099/webui/",
    )

    assert check_settings(settings, {}) == []


def test_provider_catalog_has_custom_and_relay_options() -> None:
    provider_ids = {provider.id for provider in load_provider_catalog()}

    assert "custom-openai" in provider_ids
    assert "custom-anthropic" in provider_ids
    assert "openrouter" in provider_ids
    assert "302ai" in provider_ids
    assert "one-api-local" in provider_ids


def test_quick_values_include_napcat_defaults() -> None:
    values = quick_values()

    assert Path(values["NAPCAT_DIR"]) == Path("vendor/napcat")
    assert "NAPCAT_VERSION" in values
    assert values["NAPCAT_WEBUI_URL"] == "http://127.0.0.1:6099/webui/"


def test_normalize_shell_command_repairs_overescaped_windows_command() -> None:
    command = '\\\\\\\"C:\\\\\\\\tmp\\\\\\\\napcat\\\\\\\\napcat.bat\\\\\\\"'

    assert normalize_shell_command(command) == '"C:\\tmp\\napcat\\napcat.bat"'


def test_command_working_directory_for_existing_file(tmp_path) -> None:
    script = tmp_path / "run.bat"
    script.write_text("node.exe ./index.js", encoding="utf-8")

    assert command_working_directory(f'"{script}"') == tmp_path


def test_parse_api_base() -> None:
    assert parse_api_base("http://127.0.0.1:5700") == ("127.0.0.1", 5700)
    assert parse_api_base("http://localhost") == ("localhost", 5700)


def test_upsert_named_config() -> None:
    items = [{"name": "old", "enable": False}]

    upsert_named_config(items, "old", {"name": "old", "enable": True})
    upsert_named_config(items, "new", {"name": "new", "enable": True})

    assert items == [
        {"name": "old", "enable": True},
        {"name": "new", "enable": True},
    ]
