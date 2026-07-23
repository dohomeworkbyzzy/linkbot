from app.core.bot import ChatBot
from app.core.llm import EchoLLM
from app.core.memory import InMemoryConversationStore
from app.core.models import IncomingMessage


def test_bot_stores_conversation_history() -> None:
    store = InMemoryConversationStore()
    bot = ChatBot(
        llm=EchoLLM(),
        store=store,
        system_prompt="system",
        max_history_messages=4,
    )

    first = bot.handle(
        IncomingMessage(
            platform="telegram",
            conversation_id="chat-1",
            sender_id="user-1",
            text="你好",
        )
    )
    second = bot.handle(
        IncomingMessage(
            platform="telegram",
            conversation_id="chat-1",
            sender_id="user-1",
            text="继续",
        )
    )

    history = store.get_recent_messages("telegram", "chat-1", limit=10)
    assert first.text == "收到：你好"
    assert second.text == "收到：继续"
    assert [message.role for message in history] == [
        "user",
        "assistant",
        "user",
        "assistant",
    ]
