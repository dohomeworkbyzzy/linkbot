from __future__ import annotations

import json
from dataclasses import dataclass
from importlib import resources


@dataclass(frozen=True)
class ProviderPreset:
    id: str
    name: str
    category: str
    protocol: str
    base_url: str
    default_model: str
    models: tuple[str, ...]
    needs_key: bool
    notes: str = ""

    @property
    def label(self) -> str:
        return f"{self.name} ({self.protocol})"


def load_provider_catalog() -> list[ProviderPreset]:
    catalog = resources.files("app.providers").joinpath("catalog.json")
    raw_items = json.loads(catalog.read_text(encoding="utf-8"))
    providers: list[ProviderPreset] = []
    for item in raw_items:
        providers.append(
            ProviderPreset(
                id=item["id"],
                name=item["name"],
                category=item["category"],
                protocol=item["protocol"],
                base_url=item["base_url"],
                default_model=item["default_model"],
                models=tuple(item.get("models", [])),
                needs_key=bool(item.get("needs_key", True)),
                notes=item.get("notes", ""),
            )
        )
    return providers


def find_provider(provider_id: str) -> ProviderPreset | None:
    for provider in load_provider_catalog():
        if provider.id == provider_id:
            return provider
    return None


def default_provider() -> ProviderPreset:
    provider = find_provider("deepseek")
    if provider is None:
        raise RuntimeError("provider catalog is missing the deepseek preset")
    return provider


def provider_from_values(values: dict[str, str]) -> ProviderPreset | None:
    provider_id = values.get("LLM_PROVIDER", "")
    if provider_id:
        return find_provider(provider_id)

    protocol = values.get("LLM_PROTOCOL", "")
    base_url = values.get("LLM_BASE_URL", "")
    for provider in load_provider_catalog():
        if provider.protocol == protocol and provider.base_url == base_url:
            return provider
    return None
