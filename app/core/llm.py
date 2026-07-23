from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass

from app.core.models import ChatMessage


class LLMClient:
    def complete(self, messages: list[ChatMessage]) -> str:
        raise NotImplementedError


def create_llm_client(
    protocol: str,
    api_key: str,
    base_url: str,
    model: str,
    temperature: float,
    timeout_seconds: float,
    reasoning_effort: str = "",
) -> LLMClient:
    normalized = protocol.strip().lower()
    if normalized == "ollama":
        return OllamaLLM(
            base_url=base_url,
            model=model,
            temperature=temperature,
            timeout_seconds=timeout_seconds,
        )
    if normalized == "anthropic-compatible":
        return AnthropicCompatibleLLM(
            api_key=api_key,
            base_url=base_url,
            model=model,
            temperature=temperature,
            timeout_seconds=timeout_seconds,
        )
    if normalized == "openai-responses":
        return OpenAIResponsesLLM(
            api_key=api_key,
            base_url=base_url,
            model=model,
            temperature=temperature,
            timeout_seconds=timeout_seconds,
            reasoning_effort=reasoning_effort,
        )
    return OpenAICompatibleLLM(
        api_key=api_key,
        base_url=base_url,
        model=model,
        temperature=temperature,
        timeout_seconds=timeout_seconds,
    )


@dataclass(frozen=True)
class OpenAICompatibleLLM(LLMClient):
    api_key: str
    base_url: str
    model: str
    temperature: float = 0.7
    timeout_seconds: float = 45

    def complete(self, messages: list[ChatMessage]) -> str:
        if not self.api_key:
            return "大模型 API key 还没有配置。请在 .env 中设置 LLM_API_KEY。"

        payload = {
            "model": self.model,
            "messages": [
                {"role": message.role, "content": message.content}
                for message in messages
            ],
            "temperature": self.temperature,
        }
        data = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            url=f"{self.base_url.rstrip('/')}/chat/completions",
            data=data,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )

        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                body = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            return f"调用大模型失败：HTTP {exc.code} {detail[:200]}"
        except urllib.error.URLError as exc:
            return f"调用大模型失败：{exc.reason}"
        except TimeoutError:
            return "调用大模型超时，请稍后再试。"

        try:
            content = body["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            return "大模型返回格式异常，请检查 LLM_BASE_URL 和模型配置。"
        return str(content).strip()


@dataclass(frozen=True)
class OpenAIResponsesLLM(LLMClient):
    api_key: str
    base_url: str
    model: str
    temperature: float = 0.7
    timeout_seconds: float = 45
    reasoning_effort: str = ""

    def complete(self, messages: list[ChatMessage]) -> str:
        if not self.api_key:
            return "大模型 API key 还没有配置。请在 .env 中设置 LLM_API_KEY。"

        system_parts = [message.content for message in messages if message.role == "system"]
        input_messages = [
            {"role": message.role, "content": message.content}
            for message in messages
            if message.role in ("user", "assistant")
        ]
        payload: dict[str, object] = {
            "model": self.model,
            "input": input_messages,
            "temperature": self.temperature,
        }
        if system_parts:
            payload["instructions"] = "\n\n".join(system_parts)
        if self.reasoning_effort:
            payload["reasoning"] = {"effort": self.reasoning_effort}

        data = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            url=self._responses_url(),
            data=data,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )

        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                body = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            return f"调用 Responses API 失败：HTTP {exc.code} {detail[:200]}"
        except urllib.error.URLError as exc:
            return f"调用 Responses API 失败：{exc.reason}"
        except TimeoutError:
            return "调用 Responses API 超时，请稍后再试。"

        return extract_responses_text(body) or "Responses API 返回格式异常，请检查模型和中转站配置。"

    def _responses_url(self) -> str:
        base = self.base_url.rstrip("/")
        if base.endswith("/v1"):
            return f"{base}/responses"
        return f"{base}/v1/responses"


def extract_responses_text(body: dict[str, object]) -> str:
    output_text = body.get("output_text")
    if isinstance(output_text, str) and output_text.strip():
        return output_text.strip()

    parts: list[str] = []
    output = body.get("output")
    if isinstance(output, list):
        for item in output:
            if not isinstance(item, dict):
                continue
            content = item.get("content")
            if isinstance(content, list):
                for block in content:
                    if isinstance(block, dict):
                        text = block.get("text")
                        if isinstance(text, str):
                            parts.append(text)
    return "\n".join(part for part in parts if part).strip()


@dataclass(frozen=True)
class AnthropicCompatibleLLM(LLMClient):
    api_key: str
    base_url: str
    model: str
    temperature: float = 0.7
    timeout_seconds: float = 45
    max_tokens: int = 2048

    def complete(self, messages: list[ChatMessage]) -> str:
        if not self.api_key:
            return "大模型 API key 还没有配置。请在 .env 中设置 LLM_API_KEY。"

        system_parts = [message.content for message in messages if message.role == "system"]
        chat_messages = [
            {"role": message.role, "content": message.content}
            for message in messages
            if message.role in ("user", "assistant")
        ]
        payload = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "messages": chat_messages,
            "temperature": self.temperature,
        }
        if system_parts:
            payload["system"] = "\n\n".join(system_parts)

        data = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            url=f"{self.base_url.rstrip('/')}/messages",
            data=data,
            headers={
                "x-api-key": self.api_key,
                "anthropic-version": "2023-06-01",
                "Content-Type": "application/json",
            },
            method="POST",
        )

        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                body = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            return f"调用 Anthropic-compatible API 失败：HTTP {exc.code} {detail[:200]}"
        except urllib.error.URLError as exc:
            return f"调用 Anthropic-compatible API 失败：{exc.reason}"
        except TimeoutError:
            return "调用 Anthropic-compatible API 超时，请稍后再试。"

        try:
            content_blocks = body["content"]
        except (KeyError, TypeError):
            return "Anthropic-compatible API 返回格式异常，请检查 LLM_BASE_URL 和模型配置。"

        parts: list[str] = []
        for block in content_blocks:
            if isinstance(block, dict) and block.get("type") == "text":
                parts.append(str(block.get("text", "")))
        return "\n".join(part for part in parts if part).strip()


@dataclass(frozen=True)
class OllamaLLM(LLMClient):
    base_url: str
    model: str
    temperature: float = 0.7
    timeout_seconds: float = 45

    def complete(self, messages: list[ChatMessage]) -> str:
        payload = {
            "model": self.model,
            "messages": [
                {"role": message.role, "content": message.content}
                for message in messages
            ],
            "stream": False,
            "options": {"temperature": self.temperature},
        }
        data = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            url=f"{self.base_url.rstrip('/')}/api/chat",
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                body = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            return f"调用 Ollama 失败：HTTP {exc.code} {detail[:200]}"
        except urllib.error.URLError as exc:
            return f"调用 Ollama 失败：{exc.reason}"
        except TimeoutError:
            return "调用 Ollama 超时，请稍后再试。"

        try:
            content = body["message"]["content"]
        except (KeyError, TypeError):
            return "Ollama 返回格式异常，请检查 LLM_BASE_URL 和模型配置。"
        return str(content).strip()


class EchoLLM(LLMClient):
    def complete(self, messages: list[ChatMessage]) -> str:
        user_messages = [message.content for message in messages if message.role == "user"]
        latest = user_messages[-1] if user_messages else ""
        return f"收到：{latest}"
