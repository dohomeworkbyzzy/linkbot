import json

from app.admin import public_config
from app.control import is_qqbot_onebot_configured, napcat_qrcode_path
from app.core.config import Settings


def test_public_config_never_returns_secrets() -> None:
    config = public_config(
        {
            "LLM_API_KEY": "top-secret",
            "ONEBOT_ACCESS_TOKEN": "onebot-secret",
            "IMAGE_API_KEY": "image-secret",
            "TTS_API_KEY": "tts-secret",
            "ENABLED_PLATFORMS": "onebot,telegram",
        }
    )

    assert config["LLM_API_KEY"] == ""
    assert config["LLM_API_KEY_SET"] is True
    assert config["ONEBOT_ACCESS_TOKEN"] == ""
    assert config["ONEBOT_ACCESS_TOKEN_SET"] is True
    assert config["IMAGE_API_KEY"] == ""
    assert config["IMAGE_API_KEY_SET"] is True
    assert config["TTS_API_KEY"] == ""
    assert config["TTS_API_KEY_SET"] is True
    assert config["ENABLED_PLATFORMS"] == ["onebot", "telegram"]


def test_detects_qqbot_onebot_network_entries(tmp_path) -> None:
    config_path = tmp_path / "onebot11_123.json"
    config_path.write_text(
        json.dumps(
            {
                "network": {
                    "httpServers": [
                        {"name": "qqbot-api", "enable": True},
                    ],
                    "httpClients": [
                        {"name": "qqbot-webhook", "enable": True},
                    ],
                }
            }
        ),
        encoding="utf-8",
    )

    assert is_qqbot_onebot_configured(config_path) is True


def test_rejects_unconfigured_onebot_file(tmp_path) -> None:
    config_path = tmp_path / "onebot11_123.json"
    config_path.write_text('{"network": {}}', encoding="utf-8")

    assert is_qqbot_onebot_configured(config_path) is False


def test_finds_saved_napcat_qrcode(tmp_path) -> None:
    qrcode = tmp_path / "napcat" / "cache" / "qrcode.png"
    qrcode.parent.mkdir(parents=True)
    qrcode.write_bytes(b"png")
    settings = object.__new__(Settings)
    object.__setattr__(settings, "napcat_dir", str(tmp_path))

    assert napcat_qrcode_path(settings) == qrcode.resolve()
