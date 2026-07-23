from app.adapters.dingtalk import build_dingtalk_signature, verify_dingtalk_signature
from app.adapters.onebot import OneBotAdapter, onebot_message_for_reply
from app.adapters.telegram import TelegramAdapter
from app.core.models import BotReply, OutboundResult


def test_telegram_adapter_parses_text_message() -> None:
    payload = {
        "message": {
            "message_id": 7,
            "text": "你好",
            "chat": {"id": 123},
            "from": {"id": 456},
        }
    }

    incoming = TelegramAdapter().parse(payload)

    assert incoming is not None
    assert incoming.platform == "telegram"
    assert incoming.conversation_id == "123"
    assert incoming.sender_id == "456"
    assert incoming.text == "你好"


def test_onebot_adapter_parses_group_message() -> None:
    payload = {
        "post_type": "message",
        "message_type": "group",
        "group_id": 10001,
        "user_id": 20002,
        "raw_message": "在吗",
    }

    incoming = OneBotAdapter().parse(payload)

    assert incoming is not None
    assert incoming.platform == "qq_onebot"
    assert incoming.conversation_id == "group:10001"
    assert incoming.sender_id == "20002"
    assert incoming.text == "在吗"


def test_onebot_group_mention_mode_ignores_messages_without_at() -> None:
    payload = {
        "post_type": "message",
        "message_type": "group",
        "self_id": 999,
        "group_id": 10001,
        "user_id": 20002,
        "message": [{"type": "text", "data": {"text": "普通群消息"}}],
    }

    assert OneBotAdapter(group_reply_mode="mention").parse(payload) is None


def test_onebot_group_mention_mode_accepts_at_and_removes_it() -> None:
    payload = {
        "post_type": "message",
        "message_type": "group",
        "self_id": 999,
        "group_id": 10001,
        "user_id": 20002,
        "message": [
            {"type": "at", "data": {"qq": "999"}},
            {"type": "text", "data": {"text": " /image 一只猫"}},
        ],
    }

    incoming = OneBotAdapter(group_reply_mode="mention").parse(payload)

    assert incoming is not None
    assert incoming.text == "/image 一只猫"


def test_onebot_group_mention_mode_supports_cq_raw_message() -> None:
    payload = {
        "post_type": "message",
        "message_type": "group",
        "self_id": 999,
        "group_id": 10001,
        "user_id": 20002,
        "raw_message": "[CQ:at,qq=999] 帮我生成一张图片：晚霞",
    }

    incoming = OneBotAdapter(group_reply_mode="mention").parse(payload)

    assert incoming is not None
    assert incoming.text == "帮我生成一张图片：晚霞"


def test_dingtalk_signature_roundtrip() -> None:
    timestamp = "1890000000000"
    secret = "test-secret"
    sign = build_dingtalk_signature(timestamp, secret)

    assert verify_dingtalk_signature(timestamp, sign, secret, max_age_seconds=10**10)
    assert not verify_dingtalk_signature(timestamp, "bad-sign", secret, max_age_seconds=10**10)


def test_onebot_adapter_builds_active_send_response() -> None:
    incoming = OneBotAdapter().parse(
        {
            "post_type": "message",
            "message_type": "private",
            "user_id": 20002,
            "raw_message": "hi",
        }
    )

    assert incoming is not None
    response = OneBotAdapter().build_response(
        incoming,
        BotReply("hello"),
        OutboundResult(True, "ok"),
    )

    assert response["ok"] is True
    assert "reply" not in response


def test_onebot_adapter_builds_image_and_record_segments() -> None:
    image = onebot_message_for_reply(
        BotReply(
            "图片已生成",
            {"media": {"type": "image", "file_uri": "file:///C:/media/image.png"}},
        )
    )
    record = onebot_message_for_reply(
        BotReply(
            "语音已生成",
            {"media": {"type": "audio", "file_uri": "file:///C:/media/voice.mp3"}},
        )
    )

    assert image == [
        {
            "type": "image",
            "data": {"file": "file:///C:/media/image.png", "summary": "图片已生成"},
        }
    ]
    assert record == [
        {"type": "record", "data": {"file": "file:///C:/media/voice.mp3"}}
    ]


def test_telegram_adapter_uses_public_media_url() -> None:
    incoming = TelegramAdapter().parse(
        {"message": {"message_id": 1, "text": "/image test", "chat": {"id": 2}}}
    )
    assert incoming is not None

    response = TelegramAdapter().build_response(
        incoming,
        BotReply(
            "图片已生成",
            {"media": {"type": "image", "public_url": "https://bot.example/media/a.png"}},
        ),
    )

    assert response["method"] == "sendPhoto"
    assert response["photo"] == "https://bot.example/media/a.png"
