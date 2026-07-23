from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.adapters.dingtalk import DingTalkAdapter, verify_dingtalk_signature
from app.adapters.onebot import OneBotAdapter
from app.adapters.telegram import TelegramAdapter
from app.admin import router as admin_router
from app.control import activity_log, shutdown_managed_processes
from app.runtime import runtime
from app.security import verify_optional_bearer_token

STATIC_DIR = Path(__file__).with_name("static")
app = FastAPI(title=runtime.settings.app_name)
app.include_router(admin_router)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


def verify_onebot_token(
    authorization: str | None = Header(default=None),
    access_token: str | None = Query(default=None),
) -> None:
    verify_optional_bearer_token(
        runtime.settings.onebot_access_token,
        authorization,
        access_token,
    )


async def read_json(request: Request) -> dict[str, Any]:
    try:
        payload = await request.json()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="invalid json") from exc
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="json body must be an object")
    return payload


@app.get("/health")
def health() -> dict[str, Any]:
    settings = runtime.settings
    return {
        "ok": True,
        "app": settings.app_name,
        "env": settings.app_env,
        "model": settings.llm_model,
    }


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/favicon.ico", include_in_schema=False)
def favicon() -> FileResponse:
    return FileResponse(STATIC_DIR / "favicon.svg", media_type="image/svg+xml")


@app.get("/media/{filename}", include_in_schema=False)
def generated_media(filename: str) -> FileResponse:
    if Path(filename).name != filename:
        raise HTTPException(status_code=404, detail="media not found")
    media_root = Path(runtime.settings.media_dir).resolve()
    media_path = (media_root / filename).resolve()
    if media_path.parent != media_root or not media_path.is_file():
        raise HTTPException(status_code=404, detail="media not found")
    return FileResponse(media_path)


@app.get("/webhook/onebot")
def onebot_webhook_help() -> dict[str, Any]:
    return {
        "ok": True,
        "message": "QQ/OneBot webhook 已就绪，请让 NapCat 使用 POST 请求发送事件。",
        "method": "POST",
        "path": "/webhook/onebot",
    }


@app.get("/webhook/dingtalk")
def dingtalk_webhook_help() -> dict[str, Any]:
    return {
        "ok": True,
        "message": "钉钉 webhook 已就绪，请配置机器人向这里发送 POST 事件。",
        "method": "POST",
        "path": "/webhook/dingtalk",
    }


@app.get("/webhook/telegram")
def telegram_webhook_help() -> dict[str, Any]:
    return {
        "ok": True,
        "message": "Telegram webhook 已就绪。",
        "method": "POST",
        "path": "/webhook/telegram",
    }


@app.post("/webhook/telegram")
async def telegram_webhook(request: Request) -> dict[str, Any]:
    incoming = TelegramAdapter().parse(await read_json(request))
    if incoming is None:
        return {"ok": True}
    activity_log.add("info", "Telegram", f"收到会话 {incoming.conversation_id} 的消息")
    reply = await asyncio.to_thread(runtime.handle, incoming)
    media_type = reply.metadata.get("media", {}).get("type") if isinstance(reply.metadata.get("media"), dict) else ""
    activity_log.add("success", "Telegram", f"消息已回复{f'（{media_type}）' if media_type else ''}")
    return TelegramAdapter().build_response(incoming, reply)


@app.post("/webhook/dingtalk")
async def dingtalk_webhook(
    request: Request,
    timestamp: str | None = Query(default=None),
    sign: str | None = Query(default=None),
    x_dingtalk_timestamp: str | None = Header(default=None),
    x_dingtalk_signature: str | None = Header(default=None),
) -> dict[str, Any]:
    settings = runtime.settings
    valid = verify_dingtalk_signature(
        timestamp or x_dingtalk_timestamp,
        sign or x_dingtalk_signature,
        settings.dingtalk_signing_secret,
    )
    if not valid:
        raise HTTPException(status_code=401, detail="invalid dingtalk signature")

    adapter = DingTalkAdapter()
    incoming = adapter.parse(await read_json(request))
    if incoming is None:
        return {"msgtype": "text", "text": {"content": ""}}
    activity_log.add("info", "钉钉", f"收到会话 {incoming.conversation_id} 的消息")
    reply = await asyncio.to_thread(runtime.handle, incoming)
    media_type = reply.metadata.get("media", {}).get("type") if isinstance(reply.metadata.get("media"), dict) else ""
    activity_log.add("success", "钉钉", f"消息已回复{f'（{media_type}）' if media_type else ''}")
    return adapter.build_response(incoming, reply)


@app.post("/webhook/onebot")
async def onebot_webhook(
    request: Request,
    _: None = Depends(verify_onebot_token),
) -> dict[str, Any]:
    settings = runtime.settings
    adapter = OneBotAdapter(
        api_base=settings.onebot_api_base,
        access_token=settings.onebot_access_token,
        group_reply_mode=settings.onebot_group_reply_mode,
    )
    incoming = adapter.parse(await read_json(request))
    if incoming is None:
        return {"ok": True}

    activity_log.add("info", "QQ", f"收到 {incoming.conversation_id} 的消息")
    reply = await asyncio.to_thread(runtime.handle, incoming)
    media_type = reply.metadata.get("media", {}).get("type") if isinstance(reply.metadata.get("media"), dict) else ""
    active_send = adapter.send_reply(incoming, reply)
    if active_send.ok:
        activity_log.add("success", "QQ", f"OneBot 主动回复成功{f'（{media_type}）' if media_type else ''}")
        print(f"OneBot active send ok: {active_send.detail}")
    else:
        activity_log.add("error", "QQ", f"OneBot 回复失败：{active_send.detail}")
        print(f"OneBot active send failed: {active_send.detail}")
    return adapter.build_response(incoming, reply, active_send)


@app.on_event("shutdown")
def shutdown() -> None:
    shutdown_managed_processes()
