import base64
import json
import ssl
import urllib.error

from app.core.bot import ChatBot
from app.core.llm import EchoLLM
from app.core.media import (
    GeneratedMedia,
    MediaService,
    image_bytes_from_response,
    openai_media_url,
    media_capability_question,
    parse_media_command,
)
from app.core.memory import InMemoryConversationStore
from app.core.models import IncomingMessage


class FakeHeaders:
    def __init__(self, content_type: str) -> None:
        self.content_type = content_type

    def get_content_type(self) -> str:
        return self.content_type


class FakeResponse:
    def __init__(self, content: bytes, content_type: str) -> None:
        self.content = content
        self.headers = FakeHeaders(content_type)

    def __enter__(self):
        return self

    def __exit__(self, *_args) -> None:
        return None

    def read(self) -> bytes:
        return self.content


def test_parse_media_commands() -> None:
    image = parse_media_command("/image 夜晚的上海天际线")
    voice = parse_media_command("用语音回答：为什么天空是蓝色的")

    assert image is not None
    assert image.kind == "image"
    assert image.prompt == "夜晚的上海天际线"
    assert voice is not None
    assert voice.kind == "audio"
    assert voice.prompt == "为什么天空是蓝色的"
    assert parse_media_command("普通聊天消息") is None


def test_parse_natural_chinese_image_commands() -> None:
    examples = {
        "帮我生成一张小猫咪图片": "小猫咪",
        "请生成一张图片：一只晒太阳的橘猫": "一只晒太阳的橘猫",
        "给我画一只穿宇航服的布偶猫": "一只穿宇航服的布偶猫",
        "绘制一幅赛博朋克风格的上海": "赛博朋克风格的上海",
    }

    for text, expected_prompt in examples.items():
        command = parse_media_command(text)
        assert command is not None
        assert command.kind == "image"
        assert command.prompt == expected_prompt

    assert parse_media_command("帮我生成一段关于猫的文字") is None


def test_detect_media_capability_questions_without_generating() -> None:
    assert media_capability_question("你能生成图片吗？") == "image"
    assert media_capability_question("可以用语音回答吗？") == "audio"
    assert media_capability_question("帮我生成一张小猫图片") is None


def test_extract_image_base64_response() -> None:
    png = b"\x89PNG\r\n\x1a\ncontent"
    result = image_bytes_from_response(
        {"data": [{"b64_json": base64.b64encode(png).decode("ascii")}]}
    )

    assert result == (png, ".png", "image/png")


def test_media_service_generates_image_and_speech(monkeypatch, tmp_path) -> None:
    png = b"\x89PNG\r\n\x1a\ncontent"
    requests = []

    def fake_urlopen(request, timeout):
        requests.append((request, timeout))
        if request.full_url.endswith("/images/generations"):
            body = json.dumps(
                {"data": [{"b64_json": base64.b64encode(png).decode("ascii")}]}
            ).encode("utf-8")
            return FakeResponse(body, "application/json")
        return FakeResponse(b"fake-mp3", "audio/mpeg")

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    service = MediaService(
        media_dir=tmp_path,
        image_enabled=True,
        image_api_base="https://api.example.com/v1",
        image_api_key="image-key",
        image_model="image-model",
        image_size="1024x1024",
        image_quality="",
        tts_enabled=True,
        tts_api_base="https://api.example.com/v1",
        tts_api_key="tts-key",
        tts_model="tts-model",
        tts_voice="alloy",
        tts_response_format="mp3",
        tts_instructions="",
    )

    image = service.generate_image("test image")
    audio = service.synthesize_speech("test speech")

    assert image.path.read_bytes() == png
    assert image.mime_type == "image/png"
    assert audio.path.read_bytes() == b"fake-mp3"
    assert audio.mime_type == "audio/mpeg"
    assert requests[0][0].full_url == "https://api.example.com/v1/images/generations"
    assert requests[1][0].full_url == "https://api.example.com/v1/audio/speech"
    image_payload = json.loads(requests[0][0].data.decode("utf-8"))
    assert "n" not in image_payload


def test_media_request_retries_ssl_eof_with_same_idempotency_key(monkeypatch, tmp_path) -> None:
    png = b"\x89PNG\r\n\x1a\ncontent"
    body = json.dumps(
        {"data": [{"b64_json": base64.b64encode(png).decode("ascii")}]}
    ).encode("utf-8")
    requests = []

    def fake_urlopen(request, timeout):
        requests.append(request)
        if len(requests) == 1:
            raise urllib.error.URLError(ssl.SSLError("UNEXPECTED_EOF_WHILE_READING"))
        return FakeResponse(body, "application/json")

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    monkeypatch.setattr("time.sleep", lambda _seconds: None)
    service = MediaService(
        media_dir=tmp_path,
        image_enabled=True,
        image_api_base="https://api.example.com/v1",
        image_api_key="image-key",
        image_model="image-model",
        image_size="1024x1024",
        image_quality="",
        tts_enabled=False,
        tts_api_base="",
        tts_api_key="",
        tts_model="",
        tts_voice="",
        tts_response_format="mp3",
        tts_instructions="",
    )

    result = service.generate_image("retry image")

    assert result.path.read_bytes() == png
    assert len(requests) == 2
    assert requests[0].get_header("Idempotency-key")
    assert requests[0].get_header("Idempotency-key") == requests[1].get_header("Idempotency-key")


class FakeMediaService:
    def __init__(self, media_file) -> None:
        self.media_file = media_file

    def generate_image(self, _prompt):
        return GeneratedMedia("image", self.media_file, "image/png")

    def synthesize_speech(self, _text):
        return GeneratedMedia("audio", self.media_file, "audio/mpeg")


def test_bot_routes_image_and_voice_commands(tmp_path) -> None:
    media_file = tmp_path / "generated.png"
    media_file.write_bytes(b"content")
    bot = ChatBot(
        llm=EchoLLM(),
        store=InMemoryConversationStore(),
        system_prompt="system",
        media=FakeMediaService(media_file),
    )
    incoming = IncomingMessage(
        platform="qq_onebot",
        conversation_id="private:1",
        sender_id="1",
        text="/image 一朵云",
    )

    image_reply = bot.handle(incoming)
    voice_reply = bot.handle(
        IncomingMessage(
            platform="qq_onebot",
            conversation_id="private:1",
            sender_id="1",
            text="/voice 你好",
        )
    )

    assert image_reply.metadata["media"]["type"] == "image"
    assert voice_reply.text == "收到：你好"
    assert voice_reply.metadata["media"]["type"] == "audio"


def test_openai_media_url_preserves_configured_v1_path() -> None:
    assert (
        openai_media_url("https://api.example.com/v1/", "/audio/speech")
        == "https://api.example.com/v1/audio/speech"
    )
