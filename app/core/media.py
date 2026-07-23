from __future__ import annotations

import base64
import json
import mimetypes
import re
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from app.core.config import Settings

MediaKind = Literal["image", "audio"]


class MediaGenerationError(RuntimeError):
    pass


@dataclass(frozen=True)
class GeneratedMedia:
    kind: MediaKind
    path: Path
    mime_type: str
    public_url: str = ""

    def metadata(self) -> dict[str, str]:
        return {
            "type": self.kind,
            "path": str(self.path.resolve()),
            "file_uri": self.path.resolve().as_uri(),
            "browser_url": f"/media/{self.path.name}",
            "public_url": self.public_url,
            "mime_type": self.mime_type,
            "filename": self.path.name,
        }


@dataclass(frozen=True)
class MediaCommand:
    kind: MediaKind
    prompt: str


def parse_media_command(text: str) -> MediaCommand | None:
    value = text.strip()
    lowered = value.lower()
    image_prefixes = ("/image", "/img", "/画图", "画图", "生成图片")
    voice_prefixes = ("/voice", "/语音", "语音回答", "用语音回答")
    for kind, prefixes in (("image", image_prefixes), ("audio", voice_prefixes)):
        for prefix in prefixes:
            comparable = prefix.lower()
            if not lowered.startswith(comparable):
                continue
            remainder = value[len(prefix) :]
            if remainder and remainder[0] not in " :：,，\t\n":
                continue
            prompt = remainder.lstrip(" :：,，\t\n").strip()
            return MediaCommand(kind=kind, prompt=prompt)

    courtesy = r"(?:请帮我|可以帮我|能不能帮我|麻烦你|请你|帮我|给我|麻烦|请)?"
    natural_image_patterns = (
        rf"^{courtesy}\s*(?:生成|制作|创建)(?:一张|一幅|一个)?(?:图片|图像|插画|海报|照片)\s*[：:，,]?\s*(.+)$",
        rf"^{courtesy}\s*(?:生成|制作|创建)(?:一张|一幅|一个)?\s*(.+?)(?:的)?(?:图片|图像|插画|海报|照片)$",
        rf"^{courtesy}\s*(?:画|绘制)(?:一张|一幅|一个)?\s*[：:，,]?\s*(.+)$",
    )
    for pattern in natural_image_patterns:
        match = re.match(pattern, value, flags=re.IGNORECASE)
        if match and match.group(1).strip():
            return MediaCommand(kind="image", prompt=match.group(1).strip(" ：:，,"))
    return None


def media_capability_question(text: str) -> MediaKind | None:
    value = text.strip().lower()
    if not any(marker in value for marker in ("吗", "么", "能不能", "可以", "会不会", "是否")):
        return None
    if any(word in value for word in ("图片", "图像", "画图", "绘画")) and any(
        word in value for word in ("生成", "画", "制作", "创建")
    ):
        return "image"
    if any(word in value for word in ("语音", "声音", "朗读")) and any(
        word in value for word in ("生成", "回复", "回答", "发送", "说话")
    ):
        return "audio"
    return None


def openai_media_url(base_url: str, endpoint: str) -> str:
    return f"{base_url.rstrip('/')}/{endpoint.lstrip('/')}"


def image_bytes_from_response(body: dict[str, Any]) -> tuple[bytes, str, str] | None:
    data = body.get("data")
    if not isinstance(data, list) or not data or not isinstance(data[0], dict):
        return None
    encoded = data[0].get("b64_json") or data[0].get("b64")
    if not isinstance(encoded, str) or not encoded:
        return None
    try:
        content = base64.b64decode(encoded)
    except (ValueError, TypeError) as exc:
        raise MediaGenerationError("图片接口返回了无效的 Base64 数据") from exc
    extension, mime_type = detect_image_type(content, str(body.get("output_format", "")))
    return content, extension, mime_type


def detect_image_type(content: bytes, output_format: str = "") -> tuple[str, str]:
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png", "image/png"
    if content.startswith(b"\xff\xd8\xff"):
        return ".jpg", "image/jpeg"
    if content.startswith((b"RIFF",)) and content[8:12] == b"WEBP":
        return ".webp", "image/webp"
    normalized = output_format.lower().lstrip(".")
    if normalized in {"jpg", "jpeg"}:
        return ".jpg", "image/jpeg"
    if normalized == "webp":
        return ".webp", "image/webp"
    return ".png", "image/png"


class MediaService:
    def __init__(
        self,
        *,
        media_dir: Path,
        image_enabled: bool,
        image_api_base: str,
        image_api_key: str,
        image_model: str,
        image_size: str,
        image_quality: str,
        tts_enabled: bool,
        tts_api_base: str,
        tts_api_key: str,
        tts_model: str,
        tts_voice: str,
        tts_response_format: str,
        tts_instructions: str,
        public_base_url: str = "",
        timeout_seconds: float = 120,
        max_files: int = 100,
    ) -> None:
        self.media_dir = media_dir
        self.image_enabled = image_enabled
        self.image_api_base = image_api_base
        self.image_api_key = image_api_key
        self.image_model = image_model
        self.image_size = image_size
        self.image_quality = image_quality
        self.tts_enabled = tts_enabled
        self.tts_api_base = tts_api_base
        self.tts_api_key = tts_api_key
        self.tts_model = tts_model
        self.tts_voice = tts_voice
        self.tts_response_format = tts_response_format
        self.tts_instructions = tts_instructions
        self.public_base_url = public_base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.max_files = max_files

    @classmethod
    def from_settings(cls, settings: Settings) -> "MediaService":
        return cls(
            media_dir=Path(settings.media_dir),
            image_enabled=settings.image_generation_enabled,
            image_api_base=settings.image_api_base or settings.llm_base_url,
            image_api_key=settings.image_api_key or settings.llm_api_key,
            image_model=settings.image_model,
            image_size=settings.image_size,
            image_quality=settings.image_quality,
            tts_enabled=settings.tts_enabled,
            tts_api_base=settings.tts_api_base or settings.llm_base_url,
            tts_api_key=settings.tts_api_key or settings.llm_api_key,
            tts_model=settings.tts_model,
            tts_voice=settings.tts_voice,
            tts_response_format=settings.tts_response_format,
            tts_instructions=settings.tts_instructions,
            public_base_url=settings.public_base_url,
            timeout_seconds=max(settings.llm_timeout_seconds, 120),
        )

    def generate_image(self, prompt: str) -> GeneratedMedia:
        if not self.image_enabled:
            raise MediaGenerationError("图片生成功能尚未在控制台启用")
        if not prompt:
            raise MediaGenerationError("请在 /image 后面填写图片描述")
        if not self.image_api_key:
            raise MediaGenerationError("图片 API Key 为空")
        if not self.image_api_base or not self.image_model:
            raise MediaGenerationError("图片 API 地址或模型名称为空")

        payload: dict[str, object] = {
            "model": self.image_model,
            "prompt": prompt[:8000],
            "size": self.image_size,
        }
        if self.image_quality:
            payload["quality"] = self.image_quality
        body = self._post_json(
            openai_media_url(self.image_api_base, "/images/generations"),
            payload,
            self.image_api_key,
        )
        decoded = image_bytes_from_response(body)
        if decoded is not None:
            content, extension, mime_type = decoded
        else:
            image_url = self._image_url_from_response(body)
            content, _ = self._download(image_url)
            extension, detected_mime = detect_image_type(content)
            mime_type = detected_mime
        path = self._save("image", extension, content)
        return self._result("image", path, mime_type)

    def synthesize_speech(self, text: str) -> GeneratedMedia:
        if not self.tts_enabled:
            raise MediaGenerationError("语音合成功能尚未在控制台启用")
        if not text:
            raise MediaGenerationError("没有可转换成语音的文字")
        if not self.tts_api_key:
            raise MediaGenerationError("语音 API Key 为空")
        if not self.tts_api_base or not self.tts_model:
            raise MediaGenerationError("语音 API 地址或模型名称为空")

        response_format = self.tts_response_format.lower() or "mp3"
        payload: dict[str, object] = {
            "model": self.tts_model,
            "input": text[:4096],
            "voice": self.tts_voice,
            "response_format": response_format,
        }
        if self.tts_instructions:
            payload["instructions"] = self.tts_instructions[:4096]
        content, response_type = self._post_bytes(
            openai_media_url(self.tts_api_base, "/audio/speech"),
            payload,
            self.tts_api_key,
        )
        extension = audio_extension(response_format, response_type)
        mime_type = response_type if response_type.startswith("audio/") else audio_mime_type(extension)
        path = self._save("voice", extension, content)
        return self._result("audio", path, mime_type)

    def _post_json(self, url: str, payload: dict[str, object], api_key: str) -> dict[str, Any]:
        content, _ = self._request(url, payload, api_key)
        try:
            body = json.loads(content.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise MediaGenerationError("媒体接口没有返回有效的 JSON") from exc
        if not isinstance(body, dict):
            raise MediaGenerationError("媒体接口返回格式异常")
        return body

    def _post_bytes(
        self, url: str, payload: dict[str, object], api_key: str
    ) -> tuple[bytes, str]:
        return self._request(url, payload, api_key)

    def _request(
        self, url: str, payload: dict[str, object], api_key: str
    ) -> tuple[bytes, str]:
        request_id = uuid.uuid4().hex
        encoded_payload = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        for attempt in range(2):
            request = urllib.request.Request(
                url=url,
                data=encoded_payload,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                    "Accept": "application/json, image/*, audio/*",
                    "Idempotency-Key": request_id,
                },
                method="POST",
            )
            try:
                with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                    return response.read(), response.headers.get_content_type()
            except urllib.error.HTTPError as exc:
                if attempt == 0 and exc.code >= 500:
                    time.sleep(0.8)
                    continue
                detail = exc.read().decode("utf-8", errors="replace")
                raise MediaGenerationError(f"媒体 API 返回 HTTP {exc.code}：{detail[:300]}") from exc
            except urllib.error.URLError as exc:
                if attempt == 0:
                    time.sleep(0.8)
                    continue
                raise MediaGenerationError(f"无法连接媒体 API：{exc.reason}") from exc
            except TimeoutError as exc:
                if attempt == 0:
                    time.sleep(0.8)
                    continue
                raise MediaGenerationError("媒体 API 请求超时") from exc
        raise MediaGenerationError("媒体 API 请求失败")

    def _download(self, url: str) -> tuple[bytes, str]:
        for attempt in range(3):
            request = urllib.request.Request(url, headers={"User-Agent": "LinkBot/1.0"})
            try:
                with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                    return response.read(), response.headers.get_content_type()
            except (urllib.error.URLError, TimeoutError) as exc:
                if attempt < 2:
                    time.sleep(0.5 * (attempt + 1))
                    continue
                raise MediaGenerationError(f"下载生成图片失败：{exc}") from exc
        raise MediaGenerationError("下载生成图片失败")

    @staticmethod
    def _image_url_from_response(body: dict[str, Any]) -> str:
        data = body.get("data")
        if isinstance(data, list) and data and isinstance(data[0], dict):
            url = data[0].get("url")
            if isinstance(url, str) and url:
                return url
        raise MediaGenerationError("图片接口没有返回 b64_json 或 url")

    def _save(self, prefix: str, extension: str, content: bytes) -> Path:
        if not content:
            raise MediaGenerationError("媒体接口返回了空文件")
        self.media_dir.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        path = self.media_dir / f"{prefix}-{timestamp}-{uuid.uuid4().hex[:8]}{extension}"
        path.write_bytes(content)
        self._trim_old_files()
        return path

    def _trim_old_files(self) -> None:
        files = sorted(
            (path for path in self.media_dir.iterdir() if path.is_file()),
            key=lambda path: path.stat().st_mtime,
            reverse=True,
        )
        for path in files[self.max_files :]:
            try:
                path.unlink()
            except OSError:
                continue

    def _result(self, kind: MediaKind, path: Path, mime_type: str) -> GeneratedMedia:
        public_url = f"{self.public_base_url}/media/{path.name}" if self.public_base_url else ""
        return GeneratedMedia(kind=kind, path=path, mime_type=mime_type, public_url=public_url)


def audio_extension(response_format: str, content_type: str) -> str:
    formats = {"mp3": ".mp3", "opus": ".opus", "aac": ".aac", "flac": ".flac", "wav": ".wav", "pcm": ".pcm"}
    if response_format in formats:
        return formats[response_format]
    guessed = mimetypes.guess_extension(content_type)
    return guessed or ".mp3"


def audio_mime_type(extension: str) -> str:
    return {
        ".mp3": "audio/mpeg",
        ".opus": "audio/ogg",
        ".aac": "audio/aac",
        ".flac": "audio/flac",
        ".wav": "audio/wav",
        ".pcm": "application/octet-stream",
    }.get(extension, "audio/mpeg")
