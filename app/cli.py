from __future__ import annotations

import argparse
import getpass
import json
import shutil
import subprocess
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
import zipfile
from pathlib import Path
from typing import Callable

from app.core.config import Settings, load_settings
from app.core.envfile import parse_env_file, write_env_file
from app.core.llm import create_llm_client
from app.core.models import ChatMessage
from app.core.providers import (
    ProviderPreset,
    default_provider,
    find_provider,
    load_provider_catalog,
    provider_from_values,
)

ENV_PATH = Path(".env")
VENDOR_DIR = Path("vendor")
NAPCAT_DIR = VENDOR_DIR / "napcat"
NAPCAT_DOWNLOAD_DIR = VENDOR_DIR / "downloads"
NAPCAT_MANIFEST = NAPCAT_DIR / "napcat-manifest.json"
NAPCAT_RELEASE_API = "https://api.github.com/repos/NapNeko/NapCatQQ/releases/latest"
NAPCAT_ASSETS = {
    "windows-node": "NapCat.Shell.Windows.Node.zip",
    "windows-onekey": "NapCat.Shell.Windows.OneKey.zip",
    "shell": "NapCat.Shell.zip",
    "framework": "NapCat.Framework.zip",
}

PLATFORMS = {
    "1": ("onebot", "QQ via NapCat/qbot/OneBot"),
    "2": ("dingtalk", "DingTalk outgoing robot"),
    "3": ("telegram", "Telegram Bot API"),
}

CATEGORY_LABELS = {
    "official-cn": "Official China",
    "official-global": "Official Global",
    "aggregator-global": "Aggregator Global",
    "relay": "Relay / Zhongzhuan",
    "local-gateway": "Local Gateway",
    "local-model": "Local Model",
    "custom": "Custom",
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.cli",
        description="First-run setup and launcher for the multi-platform LLM bot.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    init_parser = subparsers.add_parser("init", help="Run first-time setup wizard.")
    init_parser.add_argument("--force", action="store_true", help="Overwrite .env.")
    init_parser.add_argument(
        "--quick",
        action="store_true",
        help="Write a default QQ/OneBot + DeepSeek .env without prompts.",
    )
    init_parser.add_argument(
        "--hide-secrets",
        action="store_true",
        help="Hide API keys while typing. By default they are visible to avoid confusion.",
    )

    install_parser = subparsers.add_parser(
        "install",
        help="Install Python dependencies and bundled QQ runtime.",
    )
    install_parser.add_argument("--force-qq", action="store_true", help="Reinstall NapCatQQ.")
    install_parser.add_argument(
        "--qq-asset",
        choices=sorted(NAPCAT_ASSETS),
        default="windows-node",
        help="NapCatQQ release asset to install.",
    )

    install_qq_parser = subparsers.add_parser(
        "install-qq",
        help="Download and install NapCatQQ into vendor/napcat.",
    )
    install_qq_parser.add_argument("--force", action="store_true", help="Reinstall NapCatQQ.")
    install_qq_parser.add_argument(
        "--asset",
        choices=sorted(NAPCAT_ASSETS),
        default="windows-node",
        help="NapCatQQ release asset to install.",
    )

    subparsers.add_parser("providers", help="List built-in LLM providers and relays.")
    test_llm_parser = subparsers.add_parser(
        "test-llm",
        help="Send a small test prompt to the configured LLM provider.",
    )
    test_llm_parser.add_argument(
        "--prompt",
        default="请回复：配置测试成功",
        help="Prompt to send to the configured LLM.",
    )
    configure_napcat_parser = subparsers.add_parser(
        "configure-napcat",
        help="Configure local NapCatQQ OneBot HTTP client/server.",
    )
    configure_napcat_parser.add_argument(
        "--webhook-url",
        help="Webhook URL for NapCat HTTP client post.",
    )
    configure_napcat_parser.add_argument(
        "--api-base",
        help="OneBot API base URL exposed by NapCat HTTP server.",
    )
    subparsers.add_parser("doctor", help="Check the current configuration.")
    subparsers.add_parser("qq-login", help="Run the configured QQ login command.")

    run_parser = subparsers.add_parser("run", help="Start the webhook server.")
    run_parser.add_argument("--host", help="Override HOST from .env.")
    run_parser.add_argument("--port", type=int, help="Override PORT from .env.")
    run_parser.add_argument("--reload", action="store_true", help="Enable reload mode.")

    dashboard_parser = subparsers.add_parser(
        "dashboard",
        help="Start the local control panel and launch NapCat when installed.",
    )
    dashboard_parser.add_argument("--host", help="Override HOST from .env.")
    dashboard_parser.add_argument("--port", type=int, help="Override PORT from .env.")
    dashboard_parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Do not open the control panel in the default browser.",
    )
    dashboard_parser.add_argument(
        "--no-napcat",
        action="store_true",
        help="Do not launch an installed NapCat process automatically.",
    )

    args = parser.parse_args(argv)
    handlers: dict[str, Callable[[argparse.Namespace], int]] = {
        "init": command_init,
        "install": command_install,
        "install-qq": command_install_qq,
        "providers": command_providers,
        "test-llm": command_test_llm,
        "configure-napcat": command_configure_napcat,
        "doctor": command_doctor,
        "qq-login": command_qq_login,
        "run": command_run,
        "dashboard": command_dashboard,
    }
    return handlers[args.command](args)


def command_init(args: argparse.Namespace) -> int:
    existing_values = parse_env_file(ENV_PATH) if ENV_PATH.exists() and not args.force else {}
    if existing_values and not args.quick:
        print(".env found. Continuing setup with existing values as defaults.")
        print("Use --force if you want to reset every value.")
        print("")

    if args.quick:
        values = quick_values()
        if existing_values:
            values.update(existing_values)
    else:
        values = ask_values(existing_values, hide_secrets=args.hide_secrets)

    write_env_file(ENV_PATH, values)
    print("")
    print("Configuration written to .env")
    print("Next:")
    print("  python -m app.cli doctor")
    print("  python -m app.cli qq-login     # only if QQ/OneBot is enabled")
    print("  python -m app.cli run")
    return 0


def quick_values() -> dict[str, str]:
    provider = default_provider()
    return {
        "APP_NAME": "multi-platform-llm-bot",
        "APP_ENV": "local",
        "HOST": "127.0.0.1",
        "PORT": "8000",
        "DATABASE_PATH": "bot.sqlite3",
        "ENABLED_PLATFORMS": "onebot",
        "PUBLIC_BASE_URL": "",
        "LLM_PROVIDER": provider.id,
        "LLM_PROTOCOL": provider.protocol,
        "LLM_API_KEY": "",
        "LLM_BASE_URL": provider.base_url,
        "LLM_MODEL": provider.default_model,
        "LLM_TEMPERATURE": "0.7",
        "LLM_TIMEOUT_SECONDS": "45",
        "LLM_REASONING_EFFORT": "",
        "SYSTEM_PROMPT": "你是一个接入社交平台的中文 AI 助手。回答要自然、简洁、有帮助。",
        "MAX_HISTORY_MESSAGES": "12",
        "MEDIA_DIR": "media/generated",
        "IMAGE_GENERATION_ENABLED": "false",
        "IMAGE_API_BASE": "",
        "IMAGE_API_KEY": "",
        "IMAGE_MODEL": "gpt-image-1",
        "IMAGE_SIZE": "1024x1024",
        "IMAGE_QUALITY": "",
        "TTS_ENABLED": "false",
        "TTS_API_BASE": "",
        "TTS_API_KEY": "",
        "TTS_MODEL": "gpt-4o-mini-tts",
        "TTS_VOICE": "alloy",
        "TTS_RESPONSE_FORMAT": "mp3",
        "TTS_INSTRUCTIONS": "",
        "ONEBOT_ACCESS_TOKEN": "",
        "ONEBOT_API_BASE": "http://127.0.0.1:5700",
        "ONEBOT_GROUP_REPLY_MODE": "mention",
        "QQ_LOGIN_COMMAND": "",
        "NAPCAT_DIR": str(NAPCAT_DIR),
        "NAPCAT_VERSION": "",
        "NAPCAT_WEBUI_URL": "http://127.0.0.1:6099/webui/",
        "DINGTALK_SIGNING_SECRET": "",
        "TELEGRAM_BOT_TOKEN": "",
    }


def ask_values(
    existing_values: dict[str, str] | None = None,
    hide_secrets: bool = False,
) -> dict[str, str]:
    print("Multi-platform LLM Bot first-run setup")
    print("")
    print("Tip: values inside [brackets] are defaults. Press Enter to keep them.")
    print("")

    values = quick_values()
    if existing_values:
        values.update(existing_values)

    values["APP_NAME"] = ask("App name", values["APP_NAME"])
    values["APP_ENV"] = ask("Environment", values["APP_ENV"])
    values["HOST"] = ask("Server host", values["HOST"])
    values["PORT"] = ask("Server port", values["PORT"])
    values["PUBLIC_BASE_URL"] = ask(
        "Public HTTPS base URL, optional",
        values["PUBLIC_BASE_URL"],
    )

    selected_platforms = ask_platforms(values["ENABLED_PLATFORMS"])
    values["ENABLED_PLATFORMS"] = ",".join(selected_platforms)

    provider = ask_provider(values)
    values["LLM_PROVIDER"] = provider.id
    values["LLM_PROTOCOL"] = provider.protocol
    values["LLM_BASE_URL"] = ask("LLM base URL", provider.base_url)
    values["LLM_MODEL"] = ask_model(provider, values.get("LLM_MODEL", ""))
    values["LLM_API_KEY"] = (
        ask_secret("LLM API key", values["LLM_API_KEY"], hide=hide_secrets)
        if provider.needs_key
        else ""
    )
    values["LLM_TEMPERATURE"] = ask("LLM temperature", values["LLM_TEMPERATURE"])
    values["LLM_REASONING_EFFORT"] = ask(
        "Reasoning effort, optional",
        values["LLM_REASONING_EFFORT"],
    )
    values["SYSTEM_PROMPT"] = ask("System prompt", values["SYSTEM_PROMPT"])
    values["MAX_HISTORY_MESSAGES"] = ask(
        "Max history messages",
        values["MAX_HISTORY_MESSAGES"],
    )

    if "onebot" in selected_platforms:
        print("")
        print("QQ / OneBot setup")
        values["ONEBOT_ACCESS_TOKEN"] = ask_secret(
            "OneBot webhook access token, optional",
            values["ONEBOT_ACCESS_TOKEN"],
            hide=hide_secrets,
        )
        values["ONEBOT_API_BASE"] = ask("OneBot API base", values["ONEBOT_API_BASE"])
        values["QQ_LOGIN_COMMAND"] = ask(
            "QQ login command, optional",
            values["QQ_LOGIN_COMMAND"],
        )
        print("Example login command: napcat, qbot, or your own script that starts QR login.")

    if "dingtalk" in selected_platforms:
        print("")
        print("DingTalk setup")
        values["DINGTALK_SIGNING_SECRET"] = ask_secret(
            "DingTalk signing secret, optional",
            values["DINGTALK_SIGNING_SECRET"],
            hide=hide_secrets,
        )

    if "telegram" in selected_platforms:
        print("")
        print("Telegram setup")
        values["TELEGRAM_BOT_TOKEN"] = ask_secret(
            "Telegram bot token",
            values["TELEGRAM_BOT_TOKEN"],
            hide=hide_secrets,
        )

    return values


def ask_platforms(default_platforms: str = "onebot") -> list[str]:
    print("Choose platforms:")
    for number, (_, label) in PLATFORMS.items():
        print(f"  {number}. {label}")
    default_numbers = platform_numbers_from_names(default_platforms)
    raw = ask("Platform numbers, comma separated", default_numbers)
    selected: list[str] = []
    for item in raw.split(","):
        item = item.strip()
        if item in PLATFORMS:
            selected.append(PLATFORMS[item][0])
    return selected or ["onebot"]


def platform_numbers_from_names(platforms: str) -> str:
    names = {item.strip() for item in platforms.split(",") if item.strip()}
    numbers = [
        number
        for number, (name, _) in PLATFORMS.items()
        if name in names
    ]
    return ",".join(numbers) or "1"


def ask_provider(values: dict[str, str]) -> ProviderPreset:
    catalog = load_provider_catalog()
    current = provider_from_values(values) or default_provider()

    print("")
    print("Choose LLM provider / relay:")
    numbered: list[ProviderPreset] = []
    last_category = ""
    for provider in catalog:
        if provider.category != last_category:
            print(f"  {CATEGORY_LABELS.get(provider.category, provider.category)}")
            last_category = provider.category
        numbered.append(provider)
        print(f"    {len(numbered)}. {provider.name} [{provider.protocol}]")

    default_number = str(numbered.index(current) + 1) if current in numbered else "1"
    raw = ask("Provider number", default_number)
    try:
        index = int(raw) - 1
    except ValueError:
        return current
    if index < 0 or index >= len(numbered):
        return current
    selected = numbered[index]
    if selected.notes:
        print(f"Selected: {selected.name} - {selected.notes}")
    return selected


def ask_model(provider: ProviderPreset, existing_model: str) -> str:
    default_model = existing_model or provider.default_model
    if provider.models:
        print("Suggested models:")
        for model in provider.models:
            print(f"  - {model}")
    return ask("LLM model", default_model)


def command_providers(_: argparse.Namespace) -> int:
    last_category = ""
    for provider in load_provider_catalog():
        if provider.category != last_category:
            print("")
            print(CATEGORY_LABELS.get(provider.category, provider.category))
            last_category = provider.category
        print(f"  {provider.id}: {provider.name}")
        print(f"    protocol: {provider.protocol}")
        print(f"    base_url: {provider.base_url}")
        print(f"    default_model: {provider.default_model}")
        if provider.notes:
            print(f"    notes: {provider.notes}")
    print("")
    return 0


def command_test_llm(args: argparse.Namespace) -> int:
    settings = load_settings()
    if settings.llm_protocol != "ollama" and not settings.llm_api_key:
        print("LLM_API_KEY is empty. Edit .env and fill LLM_API_KEY first.")
        return 1

    print("Testing LLM provider")
    print(f"  provider: {settings.llm_provider}")
    print(f"  protocol: {settings.llm_protocol}")
    print(f"  base_url: {settings.llm_base_url}")
    print(f"  model:    {settings.llm_model}")
    if settings.llm_reasoning_effort:
        print(f"  reasoning_effort: {settings.llm_reasoning_effort}")
    print("")

    client = create_llm_client(
        protocol=settings.llm_protocol,
        api_key=settings.llm_api_key,
        base_url=settings.llm_base_url,
        model=settings.llm_model,
        temperature=settings.llm_temperature,
        timeout_seconds=settings.llm_timeout_seconds,
        reasoning_effort=settings.llm_reasoning_effort,
    )
    answer = client.complete(
        [
            ChatMessage("system", "你是一个简洁的配置测试助手。"),
            ChatMessage("user", args.prompt),
        ]
    )
    print("Response:")
    print(answer)
    if answer.startswith("调用") or "失败" in answer:
        return 1
    return 0


def command_install(args: argparse.Namespace) -> int:
    print("Installing Python dependencies...")
    result = subprocess.run(
        [sys.executable, "-m", "pip", "install", "-r", "requirements.txt"],
        check=False,
    )
    if result.returncode != 0:
        return result.returncode

    qq_args = argparse.Namespace(force=args.force_qq, asset=args.qq_asset)
    return command_install_qq(qq_args)


def command_install_qq(args: argparse.Namespace) -> int:
    if NAPCAT_DIR.exists() and not args.force:
        command = resolve_napcat_login_command()
        print(f"NapCatQQ already exists: {NAPCAT_DIR}")
        if command:
            print(f"Launch command: {command}")
            ensure_env_values(
                {
                    "NAPCAT_DIR": str(NAPCAT_DIR),
                    "QQ_LOGIN_COMMAND": command,
                },
                preserve_existing=True,
            )
        print("Use --force to reinstall.")
        return 0

    asset_name = NAPCAT_ASSETS[args.asset]
    try:
        release = fetch_latest_napcat_release()
        asset = find_release_asset(release, asset_name)
        if asset is None:
            print(f"Could not find NapCatQQ asset: {asset_name}")
            return 1
        version = str(release.get("tag_name", "latest"))
        download_url = str(asset["browser_download_url"])
    except urllib.error.HTTPError as exc:
        if exc.code != 403:
            raise
        version = "latest"
        download_url = latest_release_asset_url(asset_name)
        print("GitHub API rate limited this request; falling back to latest download URL.")
    except urllib.error.URLError:
        version = "latest"
        download_url = latest_release_asset_url(asset_name)
        print("GitHub API was unavailable; falling back to latest download URL.")
    zip_path = NAPCAT_DOWNLOAD_DIR / f"{version}-{asset_name}"

    if NAPCAT_DIR.exists():
        shutil.rmtree(NAPCAT_DIR)
    NAPCAT_DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
    NAPCAT_DIR.mkdir(parents=True, exist_ok=True)

    print(f"Downloading NapCatQQ {version}: {asset_name}")
    print(download_url)
    download_file(download_url, zip_path)

    print(f"Extracting to {NAPCAT_DIR}")
    safe_extract_zip(zip_path, NAPCAT_DIR)

    manifest = {
        "version": version,
        "asset": asset_name,
        "download_url": download_url,
    }
    NAPCAT_MANIFEST.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    command = resolve_napcat_login_command()
    env_updates = {
        "NAPCAT_DIR": str(NAPCAT_DIR),
        "NAPCAT_VERSION": version,
    }
    if command:
        env_updates["QQ_LOGIN_COMMAND"] = command
    ensure_env_values(env_updates, preserve_existing=False)

    print("")
    print("NapCatQQ installed.")
    if command:
        print(f"Launch command: {command}")
        print("Next: python -m app.cli qq-login")
    else:
        print(f"Open {NAPCAT_DIR} and run the NapCat startup script manually.")
    return 0


def fetch_latest_napcat_release() -> dict[str, object]:
    request = urllib.request.Request(
        NAPCAT_RELEASE_API,
        headers={"User-Agent": "multi-platform-llm-bot"},
    )
    with urllib.request.urlopen(request, timeout=45) as response:
        return json.loads(response.read().decode("utf-8"))


def find_release_asset(
    release: dict[str, object], asset_name: str
) -> dict[str, object] | None:
    assets = release.get("assets", [])
    if not isinstance(assets, list):
        return None
    for asset in assets:
        if isinstance(asset, dict) and asset.get("name") == asset_name:
            return asset
    return None


def latest_release_asset_url(asset_name: str) -> str:
    return f"https://github.com/NapNeko/NapCatQQ/releases/latest/download/{asset_name}"


def download_file(url: str, destination: Path) -> None:
    request = urllib.request.Request(url, headers={"User-Agent": "multi-platform-llm-bot"})
    with urllib.request.urlopen(request, timeout=120) as response:
        with destination.open("wb") as file:
            shutil.copyfileobj(response, file)


def safe_extract_zip(zip_path: Path, destination: Path) -> None:
    destination_root = destination.resolve()
    with zipfile.ZipFile(zip_path) as archive:
        for member in archive.infolist():
            target = (destination / member.filename).resolve()
            if not str(target).startswith(str(destination_root)):
                raise RuntimeError(f"Refusing to extract outside destination: {member.filename}")
        archive.extractall(destination)


def resolve_napcat_login_command() -> str:
    if not NAPCAT_DIR.exists():
        return ""

    candidates = [
        path
        for path in NAPCAT_DIR.rglob("*")
        if path.is_file() and path.suffix.lower() in (".bat", ".cmd", ".exe", ".ps1")
    ]
    if not candidates:
        return ""

    def score(path: Path) -> tuple[int, int, str]:
        name = path.name.lower()
        priority = 100
        if "napcat" in name:
            priority -= 40
        if "launcher" in name or "launch" in name:
            priority -= 30
        if name.startswith("start"):
            priority -= 25
        if "shell" in name:
            priority -= 15
        if path.suffix.lower() in (".bat", ".cmd"):
            priority -= 10
        if "node" in name or "npm" in name:
            priority += 20
        return (priority, len(path.parts), str(path))

    selected = sorted(candidates, key=score)[0]
    if selected.suffix.lower() == ".ps1":
        return f'powershell -ExecutionPolicy Bypass -File "{selected.resolve()}"'
    return f'"{selected.resolve()}"'


def normalize_shell_command(command: str) -> str:
    normalized = command.strip()
    for _ in range(8):
        previous = normalized
        normalized = normalized.replace('\\"', '"')
        normalized = normalized.replace("\\\\", "\\")
        normalized = normalized.strip()
        if normalized == previous:
            break
    return normalized


def command_working_directory(command: str) -> Path | None:
    cleaned = normalize_shell_command(command).strip('"')
    command_path = Path(cleaned)
    if command_path.exists() and command_path.is_file():
        try:
            command_path.relative_to(NAPCAT_DIR.resolve())
            return NAPCAT_DIR.resolve()
        except ValueError:
            return command_path.parent
    if NAPCAT_DIR.exists() and "napcat" in cleaned.lower():
        return NAPCAT_DIR.resolve()
    return None


def ensure_env_values(updates: dict[str, str], preserve_existing: bool) -> None:
    values = quick_values()
    values.update(parse_env_file(ENV_PATH))
    for key, value in updates.items():
        if preserve_existing and values.get(key):
            continue
        values[key] = value
    write_env_file(ENV_PATH, values)


def command_configure_napcat(args: argparse.Namespace) -> int:
    values = quick_values()
    values.update(parse_env_file(ENV_PATH))
    host = values.get("HOST", "127.0.0.1")
    port = values.get("PORT", "8000")
    webhook_url = args.webhook_url or f"http://{host}:{port}/webhook/onebot"
    api_base = args.api_base or values.get("ONEBOT_API_BASE", "http://127.0.0.1:5700")
    access_token = values.get("ONEBOT_ACCESS_TOKEN", "")

    config_paths = find_napcat_onebot_config_paths()
    if not config_paths:
        print("No NapCat onebot11_*.json config file found.")
        print("Start NapCat and login once, then run this command again.")
        return 1

    for config_path in config_paths:
        configure_napcat_onebot_file(
            config_path=config_path,
            webhook_url=webhook_url,
            api_base=api_base,
            access_token=access_token,
        )
        print(f"Configured: {config_path}")

    ensure_env_values(
        {
            "ONEBOT_API_BASE": api_base,
            "NAPCAT_DIR": str(NAPCAT_DIR),
        },
        preserve_existing=False,
    )
    print("")
    print("NapCat OneBot HTTP client/server configured.")
    print("Restart NapCat for the config to take effect.")
    print(f"Webhook URL: {webhook_url}")
    print(f"OneBot API:  {api_base}")
    return 0


def find_napcat_onebot_config_paths() -> list[Path]:
    config_dir = NAPCAT_DIR / "napcat" / "config"
    if not config_dir.exists():
        return []
    return sorted(config_dir.glob("onebot11_*.json"))


def configure_napcat_onebot_file(
    config_path: Path,
    webhook_url: str,
    api_base: str,
    access_token: str,
) -> None:
    data = json.loads(config_path.read_text(encoding="utf-8"))
    network = data.setdefault("network", {})
    network.setdefault("httpSseServers", [])
    network.setdefault("websocketServers", [])
    network.setdefault("websocketClients", [])
    network.setdefault("plugins", [])
    http_servers = network.setdefault("httpServers", [])
    http_clients = network.setdefault("httpClients", [])

    server_host, server_port = parse_api_base(api_base)
    upsert_named_config(
        http_servers,
        "qqbot-api",
        {
            "enable": True,
            "name": "qqbot-api",
            "host": server_host,
            "port": server_port,
            "enableCors": True,
            "enableWebsocket": False,
            "messagePostFormat": "array",
            "token": access_token,
            "debug": False,
        },
    )
    upsert_named_config(
        http_clients,
        "qqbot-webhook",
        {
            "enable": True,
            "name": "qqbot-webhook",
            "url": webhook_url,
            "messagePostFormat": "array",
            "reportSelfMessage": False,
            "token": access_token,
            "debug": False,
        },
    )
    config_path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def parse_api_base(api_base: str) -> tuple[str, int]:
    parsed = urllib.parse.urlparse(api_base)
    if not parsed.hostname:
        return "127.0.0.1", 5700
    return parsed.hostname, parsed.port or 5700


def upsert_named_config(items: list[dict[str, object]], name: str, value: dict[str, object]) -> None:
    for index, item in enumerate(items):
        if item.get("name") == name:
            items[index] = value
            return
    items.append(value)


def ask(label: str, default: str) -> str:
    suffix = f" [{default}]" if default else ""
    value = input(f"{label}{suffix}: ").strip()
    return value if value else default


def ask_secret(label: str, default: str, hide: bool = False) -> str:
    if hide:
        suffix = " [hidden; already set]" if default else " [hidden; blank allowed]"
        value = getpass.getpass(f"{label}{suffix}: ").strip()
        return value if value else default

    suffix = " [already set, press Enter to keep]" if default else " [blank allowed]"
    value = input(f"{label}{suffix}: ").strip()
    return value if value else default


def command_doctor(_: argparse.Namespace) -> int:
    settings = load_settings()
    values = parse_env_file(ENV_PATH)
    problems = check_settings(settings, values)

    print("Configuration summary")
    print(f"  env file: {'found' if ENV_PATH.exists() else 'missing'}")
    print(f"  server: http://{settings.host}:{settings.port}")
    print(f"  platforms: {', '.join(settings.enabled_platforms) or '(none)'}")
    print(f"  llm provider: {settings.llm_provider}")
    print(f"  llm: {settings.llm_protocol} / {settings.llm_base_url} / {settings.llm_model}")
    print("")
    print("Webhook paths")
    if "onebot" in settings.enabled_platforms:
        print(f"  QQ/OneBot: http://{settings.host}:{settings.port}/webhook/onebot")
    if "dingtalk" in settings.enabled_platforms:
        print(f"  DingTalk:  http://{settings.host}:{settings.port}/webhook/dingtalk")
    if "telegram" in settings.enabled_platforms:
        print(f"  Telegram:  http://{settings.host}:{settings.port}/webhook/telegram")

    if problems:
        print("")
        print("Problems")
        for problem in problems:
            print(f"  - {problem}")
        print("")
        print("Fix:")
        print("  python -m app.cli init")
        return 1

    print("")
    print("OK")
    return 0


def check_settings(settings: Settings, values: dict[str, str]) -> list[str]:
    problems: list[str] = []
    if not ENV_PATH.exists():
        problems.append("Run: python -m app.cli init")
    if settings.llm_provider and find_provider(settings.llm_provider) is None:
        problems.append(f"Unknown LLM_PROVIDER: {settings.llm_provider}")
    if settings.llm_protocol not in (
        "openai-compatible",
        "openai-responses",
        "anthropic-compatible",
        "ollama",
    ):
        problems.append(f"Unsupported LLM_PROTOCOL: {settings.llm_protocol}")
    if settings.llm_protocol != "ollama" and not settings.llm_api_key:
        problems.append("LLM_API_KEY is empty.")
    if not settings.llm_base_url:
        problems.append("LLM_BASE_URL is empty.")
    if not settings.llm_model:
        problems.append("LLM_MODEL is empty.")
    if settings.image_generation_enabled:
        if not settings.image_model:
            problems.append("IMAGE_MODEL is empty.")
        if not (settings.image_api_key or settings.llm_api_key):
            problems.append("IMAGE_API_KEY and LLM_API_KEY are both empty.")
    if settings.tts_enabled:
        if not settings.tts_model:
            problems.append("TTS_MODEL is empty.")
        if not (settings.tts_api_key or settings.llm_api_key):
            problems.append("TTS_API_KEY and LLM_API_KEY are both empty.")
    if settings.onebot_group_reply_mode not in {"mention", "all", "off"}:
        problems.append("ONEBOT_GROUP_REPLY_MODE must be mention, all, or off.")
    if "telegram" in settings.enabled_platforms and not settings.telegram_bot_token:
        problems.append("TELEGRAM_BOT_TOKEN is empty.")
    return problems


def command_qq_login(_: argparse.Namespace) -> int:
    settings = load_settings()
    if "onebot" not in settings.enabled_platforms:
        print("QQ/OneBot is not enabled. Run: python -m app.cli init --force")
        return 1
    command = normalize_shell_command(settings.qq_login_command) or resolve_napcat_login_command()
    if not command:
        print("QQ_LOGIN_COMMAND is empty.")
        print("Run: python -m app.cli install-qq")
        print("Or start NapCat/qbot manually and configure its OneBot HTTP post URL.")
        return 1

    print(f"Running QQ login command: {command}")
    print("Keep this process open until the QQ adapter says login is complete.")
    cwd = command_working_directory(command)
    if cwd:
        print(f"Working directory: {cwd}")
    return subprocess.run(command, shell=True, cwd=cwd).returncode


def command_run(args: argparse.Namespace) -> int:
    settings = load_settings(refresh=True)
    host = args.host or settings.host
    port = args.port or settings.port
    print_enabled_webhooks(settings, host, port)

    try:
        import uvicorn
    except ImportError:
        print("uvicorn is not installed. Run: python -m pip install -r requirements.txt")
        return 1

    uvicorn.run(
        "app.main:app",
        host=host,
        port=port,
        reload=args.reload,
    )
    return 0


def command_dashboard(args: argparse.Namespace) -> int:
    if not ENV_PATH.exists():
        write_env_file(ENV_PATH, quick_values())

    settings = load_settings(refresh=True)
    host = args.host or settings.host
    port = args.port or settings.port
    browser_host = "127.0.0.1" if host in ("0.0.0.0", "::") else host
    dashboard_url = f"http://{browser_host}:{port}/"

    if not args.no_napcat:
        from app.control import napcat_status, start_napcat

        status = napcat_status(settings)
        if status["installed"] and not status["running"]:
            started, message = start_napcat()
            print(message)
            if not started:
                print("You can install or start NapCat from the web control panel.")

    if not args.no_browser:
        threading.Timer(1.2, lambda: webbrowser.open(dashboard_url)).start()

    print("Starting local control panel")
    print(f"  {dashboard_url}")
    print("  Keep this window open while the bot is running.")
    print("")

    try:
        import uvicorn
    except ImportError:
        print("uvicorn is not installed. Run: python -m pip install -r requirements.txt")
        return 1

    uvicorn.run("app.main:app", host=host, port=port)
    return 0


def print_enabled_webhooks(settings: Settings, host: str, port: int) -> None:
    print("Starting webhook server")
    print(f"  http://{host}:{port}")
    if "onebot" in settings.enabled_platforms:
        print(f"  QQ/OneBot webhook: http://{host}:{port}/webhook/onebot")
    if "dingtalk" in settings.enabled_platforms:
        print(f"  DingTalk webhook:  http://{host}:{port}/webhook/dingtalk")
    if "telegram" in settings.enabled_platforms:
        print(f"  Telegram webhook:  http://{host}:{port}/webhook/telegram")
    print("")


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("")
        print("Cancelled.")
        raise SystemExit(130)
