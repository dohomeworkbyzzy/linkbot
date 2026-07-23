from app.core.llm import extract_responses_text


def test_extract_responses_text_from_output_text() -> None:
    assert extract_responses_text({"output_text": "hello"}) == "hello"


def test_extract_responses_text_from_output_blocks() -> None:
    body = {
        "output": [
            {
                "type": "message",
                "content": [
                    {"type": "output_text", "text": "hello"},
                    {"type": "output_text", "text": "world"},
                ],
            }
        ]
    }

    assert extract_responses_text(body) == "hello\nworld"
