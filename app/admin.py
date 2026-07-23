from __future__ import annotations

import asyncio
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse

from app.cli import check_settings, quick_values
from app.control import (
    activity_log,
    configure_napcat,
    install_napcat,
    napcat_process,
    napcat_qrcode_path,
    napcat_status,
    probe_onebot,
    start_napcat,
)
from app.core.config import load_settings
from app.core.envfile import parse_env_file, write_env_file
from app.core.llm import create_llm_client
from app.core.media import MediaGenerationError
from app.core.models import ChatMessage, IncomingMessage
from app.core.providers import find_provider, load_provider_catalog
from app.runtime import runtime

router = APIRouter(prefix="/api/admin", tags=["local-admin"])
ENV_PATH = Path(".env")
LOCAL_CLIENTS = {"127.0.0.1", "::1", "localhost", "testclient"}
ALLOWED_PROTOCOLS = {
    "openai-compatible",
    "openai-responses",
    "anthropic-compatible",
    "ollama",
}
ALLOWED_PLATFORMS = {"onebot", "dingtalk", "telegram"}
SECRET_KEYS = {
    "LLM_API_KEY",
    "IMAGE_API_KEY",
    "TTS_API_KEY",
    "ONEBOT_ACCESS_TOKEN",
    "DINGTALK_SIGNING_SECRET",
    "TELEGRAM_BOT_TOKEN",
}
EDITABLE_KEYS = {
    "APP_NAME",
    "APP_ENV",
    "HOST",
    "PORT",
    "DATABASE_PATH",
    "ENABLED_PLATFORMS",
    "PUBLIC_BASE_URL",
    "LLM_PROVIDER",
    "LLM_PROTOCOL",
    "LLM_API_KEY",
    "LLM_BASE_URL",
    "LLM_MODEL",
    "LLM_TEMPERATURE",
    "LLM_TIMEOUT_SECONDS",
    "LLM_REASONING_EFFORT",
    "SYSTEM_PROMPT",
    "MAX_HISTORY_MESSAGES",
    "MEDIA_DIR",
    "IMAGE_GENERATION_ENABLED",
    "IMAGE_API_BASE",
    "IMAGE_API_KEY",
    "IMAGE_MODEL",
    "IMAGE_SIZE",
    "IMAGE_QUALITY",
    "TTS_ENABLED",
    "TTS_API_BASE",
    "TTS_API_KEY",
    "TTS_MODEL",
    "TTS_VOICE",
    "TTS_RESPONSE_FORMAT",
    "TTS_INSTRUCTIONS",
    "ONEBOT_ACCESS_TOKEN",
    "ONEBOT_API_BASE",
    "ONEBOT_GROUP_REPLY_MODE",
    "QQ_LOGIN_COMMAND",
    "NAPCAT_DIR",
    "NAPCAT_VERSION",
    "NAPCAT_WEBUI_URL",
    "DINGTALK_SIGNING_SECRET",
    "TELEGRAM_BOT_TOKEN",
}


def require_local_request(request: Request) -> None:
    client_host = request.client.host if request.client else ""
    if client_host not in LOCAL_CLIENTS:
        raise HTTPException(status_code=403, detail="管理控制台仅允许从本机访问")


def current_values() -> dict[str, str]:
    values = quick_values()
    existing = parse_env_file(ENV_PATH)
    values.update(existing)
    if "IMAGE_MODEL" not in existing:
        provider_id = existing.get("LLM_PROVIDER", values.get("LLM_PROVIDER", ""))
        if provider_id == "zai":
            values["IMAGE_MODEL"] = "glm-image"
            values["IMAGE_SIZE"] = "1280x1280"
        elif provider_id == "openai":
            values["IMAGE_MODEL"] = "gpt-image-2"
            values["IMAGE_SIZE"] = "1024x1024"
    return values


def public_config(values: dict[str, str]) -> dict[str, Any]:
    result: dict[str, Any] = {key: values.get(key, "") for key in EDITABLE_KEYS}
    for key in SECRET_KEYS:
        result[key] = ""
        result[f"{key}_SET"] = bool(values.get(key))
    result["ENABLED_PLATFORMS"] = [
        item.strip()
        for item in values.get("ENABLED_PLATFORMS", "onebot").split(",")
        if item.strip()
    ]
    return result


def validate_values(values: dict[str, str]) -> None:
    protocol = values.get("LLM_PROTOCOL", "")
    if protocol not in ALLOWED_PROTOCOLS:
        raise HTTPException(status_code=422, detail="不支持的模型接口协议")

    provider = values.get("LLM_PROVIDER", "")
    if provider and find_provider(provider) is None:
        raise HTTPException(status_code=422, detail="请选择有效的模型服务商")

    platforms = {
        item.strip()
        for item in values.get("ENABLED_PLATFORMS", "").split(",")
        if item.strip()
    }
    if not platforms or not platforms.issubset(ALLOWED_PLATFORMS):
        raise HTTPException(status_code=422, detail="至少选择一个受支持的平台")
    if values.get("ONEBOT_GROUP_REPLY_MODE", "mention") not in {"mention", "all", "off"}:
        raise HTTPException(status_code=422, detail="不支持的 QQ 群聊回复模式")

    try:
        port = int(values.get("PORT", "8000"))
        temperature = float(values.get("LLM_TEMPERATURE", "0.7"))
        history = int(values.get("MAX_HISTORY_MESSAGES", "12"))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="端口、温度和历史条数必须是数字") from exc
    if not 1 <= port <= 65535:
        raise HTTPException(status_code=422, detail="端口必须在 1 到 65535 之间")
    if not 0 <= temperature <= 2:
        raise HTTPException(status_code=422, detail="模型温度必须在 0 到 2 之间")
    if not 0 <= history <= 100:
        raise HTTPException(status_code=422, detail="历史消息条数必须在 0 到 100 之间")

    if not values.get("LLM_MODEL", "").strip():
        raise HTTPException(status_code=422, detail="模型名称不能为空")
    base_url = values.get("LLM_BASE_URL", "").strip()
    parsed = urlparse(base_url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise HTTPException(status_code=422, detail="模型 API 地址必须是完整的 http(s) URL")

    image_enabled = values.get("IMAGE_GENERATION_ENABLED", "false").lower() in {"1", "true", "yes", "on"}
    if image_enabled:
        if not values.get("IMAGE_MODEL", "").strip():
            raise HTTPException(status_code=422, detail="图片模型名称不能为空")
        image_base = values.get("IMAGE_API_BASE", "").strip() or base_url
        image_parsed = urlparse(image_base)
        if image_parsed.scheme not in {"http", "https"} or not image_parsed.netloc:
            raise HTTPException(status_code=422, detail="图片 API 地址必须是完整的 http(s) URL")

    tts_enabled = values.get("TTS_ENABLED", "false").lower() in {"1", "true", "yes", "on"}
    if tts_enabled:
        if not values.get("TTS_MODEL", "").strip() or not values.get("TTS_VOICE", "").strip():
            raise HTTPException(status_code=422, detail="语音模型和音色不能为空")
        tts_base = values.get("TTS_API_BASE", "").strip() or base_url
        tts_parsed = urlparse(tts_base)
        if tts_parsed.scheme not in {"http", "https"} or not tts_parsed.netloc:
            raise HTTPException(status_code=422, detail="语音 API 地址必须是完整的 http(s) URL")
        if values.get("TTS_RESPONSE_FORMAT", "mp3") not in {"mp3", "opus", "aac", "flac", "wav", "pcm"}:
            raise HTTPException(status_code=422, detail="不支持的语音输出格式")


def build_status() -> dict[str, Any]:
    settings = runtime.settings
    values = current_values()
    problems = check_settings(settings, values)
    return {
        "app": runtime.status(),
        "napcat": napcat_status(settings),
        "problems": problems,
        "ready": not problems,
        "webhooks": {
            "onebot": f"http://127.0.0.1:{settings.port}/webhook/onebot",
            "dingtalk": f"http://127.0.0.1:{settings.port}/webhook/dingtalk",
            "telegram": f"http://127.0.0.1:{settings.port}/webhook/telegram",
        },
        "events": activity_log.recent(100),
        "server_time": time.time(),
    }


def public_media_metadata(metadata: dict[str, Any]) -> dict[str, str] | None:
    media = metadata.get("media")
    if not isinstance(media, dict):
        return None
    return {
        key: str(media.get(key, ""))
        for key in ("type", "browser_url", "public_url", "mime_type", "filename")
    }


@router.get("/bootstrap", dependencies=[Depends(require_local_request)])
def bootstrap() -> dict[str, Any]:
    providers = [asdict(provider) for provider in load_provider_catalog()]
    return {
        "config": public_config(current_values()),
        "providers": providers,
        "status": build_status(),
    }


@router.get("/status", dependencies=[Depends(require_local_request)])
def status() -> dict[str, Any]:
    return build_status()


@router.put("/config", dependencies=[Depends(require_local_request)])
def update_config(payload: dict[str, Any]) -> dict[str, Any]:
    values = current_values()
    old_host = values.get("HOST", "127.0.0.1")
    old_port = values.get("PORT", "8000")
    clear_secrets = payload.get("CLEAR_SECRETS", [])
    clear_set = set(clear_secrets) if isinstance(clear_secrets, list) else set()

    for key, raw_value in payload.items():
        if key not in EDITABLE_KEYS:
            continue
        if key in SECRET_KEYS and (raw_value is None or str(raw_value).strip() == ""):
            if key in clear_set:
                values[key] = ""
            continue
        if key == "ENABLED_PLATFORMS" and isinstance(raw_value, list):
            values[key] = ",".join(str(item) for item in raw_value)
        else:
            values[key] = str(raw_value).strip()

    for key in clear_set & SECRET_KEYS:
        values[key] = ""

    validate_values(values)
    write_env_file(ENV_PATH, values)
    settings = runtime.reload()
    activity_log.add("info", "控制台", "配置已保存并重新载入")
    restart_required = old_host != values.get("HOST") or old_port != values.get("PORT")
    return {
        "ok": True,
        "message": "配置已保存并立即生效",
        "restart_required": restart_required,
        "config": public_config(values),
        "status": build_status(),
        "model": settings.llm_model,
    }


@router.post("/test-llm", dependencies=[Depends(require_local_request)])
async def test_llm(payload: dict[str, Any]) -> dict[str, Any]:
    settings = runtime.settings
    if settings.llm_protocol != "ollama" and not settings.llm_api_key:
        raise HTTPException(status_code=422, detail="请先填写模型 API Key")
    prompt = str(payload.get("prompt", "请只回复：模型连接成功")).strip()[:2000]
    client = create_llm_client(
        protocol=settings.llm_protocol,
        api_key=settings.llm_api_key,
        base_url=settings.llm_base_url,
        model=settings.llm_model,
        temperature=settings.llm_temperature,
        timeout_seconds=settings.llm_timeout_seconds,
        reasoning_effort=settings.llm_reasoning_effort,
    )
    answer = await asyncio.to_thread(
        client.complete,
        [
            ChatMessage("system", "你是一个简洁的连接测试助手。"),
            ChatMessage("user", prompt),
        ],
    )
    failed = answer.startswith("调用") or "调用大模型失败" in answer
    activity_log.add("error" if failed else "success", "模型", "连接测试失败" if failed else "连接测试成功")
    return {"ok": not failed, "answer": answer}


@router.post("/chat", dependencies=[Depends(require_local_request)])
async def test_chat(payload: dict[str, Any]) -> dict[str, Any]:
    message = str(payload.get("message", "")).strip()
    if not message:
        raise HTTPException(status_code=422, detail="请输入测试消息")
    reply = await asyncio.to_thread(
        runtime.handle,
        IncomingMessage(
            platform="control_panel",
            conversation_id="local-preview",
            sender_id="local-user",
            text=message[:8000],
        ),
    )
    activity_log.add("success", "测试对话", "已生成一条测试回复")
    return {
        "ok": True,
        "reply": reply.text,
        "media": public_media_metadata(reply.metadata),
    }


@router.post("/test-image", dependencies=[Depends(require_local_request)])
async def test_image(payload: dict[str, Any]) -> dict[str, Any]:
    prompt = str(payload.get("prompt", "一只戴着耳机的白色机器人，简洁插画风格")).strip()
    media_service = runtime.bot.media
    if media_service is None:
        raise HTTPException(status_code=422, detail="媒体服务未初始化")
    try:
        generated = await asyncio.to_thread(media_service.generate_image, prompt[:8000])
    except MediaGenerationError as exc:
        activity_log.add("error", "图片", "图片生成测试失败")
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    activity_log.add("success", "图片", "图片生成测试成功")
    return {"ok": True, "message": "图片生成成功", "media": public_media_metadata({"media": generated.metadata()})}


@router.post("/test-tts", dependencies=[Depends(require_local_request)])
async def test_tts(payload: dict[str, Any]) -> dict[str, Any]:
    text = str(payload.get("text", "你好，LinkBot 语音连接测试成功。 ")).strip()
    media_service = runtime.bot.media
    if media_service is None:
        raise HTTPException(status_code=422, detail="媒体服务未初始化")
    try:
        generated = await asyncio.to_thread(media_service.synthesize_speech, text[:4096])
    except MediaGenerationError as exc:
        activity_log.add("error", "语音", "语音生成测试失败")
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    activity_log.add("success", "语音", "语音生成测试成功")
    return {"ok": True, "message": "语音生成成功", "media": public_media_metadata({"media": generated.metadata()})}


@router.post("/napcat/install", dependencies=[Depends(require_local_request)])
def install_napcat_endpoint(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    start_after = bool((payload or {}).get("start_after_install", False))
    started, message = install_napcat(start_after_install=start_after)
    return {"ok": started, "message": message, "status": build_status()}


@router.post("/napcat/start", dependencies=[Depends(require_local_request)])
def start_napcat_endpoint() -> dict[str, Any]:
    started, message = start_napcat()
    return {"ok": started, "message": message, "status": build_status()}


@router.post("/napcat/stop", dependencies=[Depends(require_local_request)])
def stop_napcat_endpoint() -> dict[str, Any]:
    stopped, message = napcat_process.stop()
    return {"ok": stopped, "message": message, "status": build_status()}


@router.post("/napcat/restart", dependencies=[Depends(require_local_request)])
async def restart_napcat_endpoint() -> dict[str, Any]:
    napcat_process.stop()
    await asyncio.sleep(0.8)
    started, message = start_napcat()
    return {"ok": started, "message": message, "status": build_status()}


@router.post("/napcat/configure", dependencies=[Depends(require_local_request)])
def configure_napcat_endpoint() -> dict[str, Any]:
    ok, message, paths = configure_napcat(runtime.settings)
    return {"ok": ok, "message": message, "paths": paths, "status": build_status()}


@router.post("/napcat/test", dependencies=[Depends(require_local_request)])
def test_napcat_endpoint() -> dict[str, Any]:
    result = probe_onebot(runtime.settings, timeout=2)
    if result["connected"]:
        activity_log.add("success", "OneBot", "QQ 连接测试成功")
        return {"ok": True, "message": "QQ / OneBot 连接正常", "onebot": result}
    activity_log.add("error", "OneBot", "QQ 连接测试失败")
    return {"ok": False, "message": "无法连接 OneBot，请确认已登录并重启 NapCat", "onebot": result}


@router.get(
    "/napcat/qrcode",
    dependencies=[Depends(require_local_request)],
    include_in_schema=False,
)
def napcat_qrcode_endpoint() -> FileResponse:
    path = napcat_qrcode_path(runtime.settings)
    if path is None:
        raise HTTPException(status_code=404, detail="NapCat 尚未生成登录二维码")
    return FileResponse(
        path,
        media_type="image/png",
        headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
    )


@router.post("/start-all", dependencies=[Depends(require_local_request)])
def start_all() -> dict[str, Any]:
    status_data = napcat_status(runtime.settings)
    if status_data["running"]:
        return {"ok": True, "message": "Bot 和 NapCat 均已运行", "status": build_status()}
    if not status_data["installed"]:
        started, message = install_napcat(start_after_install=True)
    else:
        started, message = start_napcat()
    return {"ok": started, "message": message, "status": build_status()}
