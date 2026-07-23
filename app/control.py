from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import deque
from pathlib import Path
from typing import Callable, Sequence

from app.core.config import Settings


class ActivityLog:
    def __init__(self, limit: int = 300) -> None:
        self._entries: deque[dict[str, object]] = deque(maxlen=limit)
        self._lock = threading.Lock()
        self._sequence = 0

    def add(self, level: str, source: str, message: str) -> None:
        clean_message = message.strip()
        if not clean_message:
            return
        with self._lock:
            self._sequence += 1
            self._entries.append(
                {
                    "id": self._sequence,
                    "timestamp": time.time(),
                    "level": level,
                    "source": source,
                    "message": clean_message[:1000],
                }
            )

    def recent(self, limit: int = 100) -> list[dict[str, object]]:
        with self._lock:
            return list(self._entries)[-max(1, min(limit, 300)) :]


activity_log = ActivityLog()


class ManagedProcess:
    def __init__(self, name: str) -> None:
        self.name = name
        self._lock = threading.RLock()
        self._process: subprocess.Popen[str] | None = None
        self._last_exit_code: int | None = None
        self._started_at: float | None = None

    def start(
        self,
        command: str | Sequence[str],
        cwd: Path | None = None,
        on_success: Callable[[], None] | None = None,
    ) -> tuple[bool, str]:
        with self._lock:
            if self._process is not None and self._process.poll() is None:
                return False, f"{self.name} 已在运行"

            creationflags = 0
            if os.name == "nt":
                creationflags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW

            try:
                process = subprocess.Popen(
                    command,
                    cwd=cwd,
                    shell=isinstance(command, str),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                    creationflags=creationflags,
                )
            except OSError as exc:
                activity_log.add("error", self.name, f"启动失败：{exc}")
                return False, str(exc)

            self._process = process
            self._last_exit_code = None
            self._started_at = time.time()
            activity_log.add("info", self.name, f"进程已启动，PID {process.pid}")
            threading.Thread(
                target=self._read_output,
                args=(process, on_success),
                daemon=True,
                name=f"{self.name}-output",
            ).start()
            return True, f"{self.name} 已启动"

    def _read_output(
        self,
        process: subprocess.Popen[str],
        on_success: Callable[[], None] | None,
    ) -> None:
        if process.stdout is not None:
            for line in process.stdout:
                activity_log.add("info", self.name, line)
        exit_code = process.wait()
        with self._lock:
            self._last_exit_code = exit_code
            if self._process is process:
                self._process = None
        level = "info" if exit_code == 0 else "error"
        activity_log.add(level, self.name, f"进程已退出，代码 {exit_code}")
        if exit_code == 0 and on_success is not None:
            try:
                on_success()
            except Exception as exc:  # pragma: no cover - defensive process callback
                activity_log.add("error", self.name, f"后续操作失败：{exc}")

    def stop(self) -> tuple[bool, str]:
        with self._lock:
            process = self._process
        if process is None or process.poll() is not None:
            return False, f"{self.name} 当前未由控制台运行"

        activity_log.add("info", self.name, "正在停止进程")
        try:
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=False,
                    timeout=10,
                )
            else:
                process.terminate()
                process.wait(timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            process.kill()
        return True, f"{self.name} 已停止"

    def status(self) -> dict[str, object]:
        with self._lock:
            process = self._process
            running = process is not None and process.poll() is None
            return {
                "running": running,
                "pid": process.pid if running and process is not None else None,
                "started_at": self._started_at if running else None,
                "last_exit_code": self._last_exit_code,
            }


napcat_process = ManagedProcess("NapCat")
install_process = ManagedProcess("NapCat 安装")


def napcat_paths() -> tuple[Path, Path]:
    napcat_dir = Path("vendor/napcat")
    return napcat_dir, napcat_dir / "napcat-manifest.json"


def napcat_qrcode_path(settings: Settings) -> Path | None:
    napcat_dir = Path(settings.napcat_dir)
    candidates = (
        napcat_dir / "napcat" / "cache" / "qrcode.png",
        napcat_dir / "cache" / "qrcode.png",
    )
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    return None


def read_napcat_manifest() -> dict[str, object]:
    _, manifest_path = napcat_paths()
    if not manifest_path.exists():
        return {}
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def start_napcat() -> tuple[bool, str]:
    from app.cli import command_working_directory, normalize_shell_command, resolve_napcat_login_command
    from app.core.config import load_settings

    settings = load_settings(refresh=True)
    command = normalize_shell_command(settings.qq_login_command) or resolve_napcat_login_command()
    if not command:
        return False, "未找到 NapCat 启动程序，请先安装 NapCat"
    return napcat_process.start(command, cwd=command_working_directory(command))


def install_napcat(start_after_install: bool = False) -> tuple[bool, str]:
    def after_install() -> None:
        if start_after_install:
            start_napcat()

    return install_process.start(
        [sys.executable, "-u", "-m", "app.cli", "install-qq"],
        cwd=Path.cwd(),
        on_success=after_install,
    )


def configure_napcat(settings: Settings) -> tuple[bool, str, list[str]]:
    from app.cli import configure_napcat_onebot_file, find_napcat_onebot_config_paths

    config_paths = find_napcat_onebot_config_paths()
    if not config_paths:
        return False, "登录 QQ 后才会生成 OneBot 配置，请先在 NapCat 登录页扫码", []

    webhook_url = f"http://127.0.0.1:{settings.port}/webhook/onebot"
    for config_path in config_paths:
        configure_napcat_onebot_file(
            config_path=config_path,
            webhook_url=webhook_url,
            api_base=settings.onebot_api_base,
            access_token=settings.onebot_access_token,
        )
    activity_log.add("info", "NapCat", f"已写入 {len(config_paths)} 个 OneBot 配置文件")
    return True, "OneBot 连接已配置，请重启 NapCat 使配置生效", [str(path) for path in config_paths]


def probe_onebot(settings: Settings, timeout: float = 0.8) -> dict[str, object]:
    base_url = settings.onebot_api_base.rstrip("/")
    request = urllib.request.Request(f"{base_url}/get_login_info")
    if settings.onebot_access_token:
        request.add_header("Authorization", f"Bearer {settings.onebot_access_token}")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = json.loads(response.read().decode("utf-8", errors="replace"))
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, ValueError):
        return {"connected": False, "qq": None, "nickname": ""}

    data = body.get("data", {}) if isinstance(body, dict) else {}
    if not isinstance(data, dict):
        data = {}
    return {
        "connected": True,
        "qq": data.get("user_id"),
        "nickname": str(data.get("nickname", "")),
    }


def is_qqbot_onebot_configured(config_path: Path) -> bool:
    try:
        data = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    network = data.get("network", {}) if isinstance(data, dict) else {}
    if not isinstance(network, dict):
        return False
    servers = network.get("httpServers", [])
    clients = network.get("httpClients", [])
    server_ready = isinstance(servers, list) and any(
        isinstance(item, dict) and item.get("name") == "qqbot-api" and item.get("enable")
        for item in servers
    )
    client_ready = isinstance(clients, list) and any(
        isinstance(item, dict) and item.get("name") == "qqbot-webhook" and item.get("enable")
        for item in clients
    )
    return server_ready and client_ready


def napcat_status(settings: Settings) -> dict[str, object]:
    from app.cli import find_napcat_onebot_config_paths, resolve_napcat_login_command

    napcat_dir, _ = napcat_paths()
    managed = napcat_process.status()
    onebot = probe_onebot(settings)
    manifest = read_napcat_manifest()
    config_paths = find_napcat_onebot_config_paths() if napcat_dir.exists() else []
    configured_count = sum(is_qqbot_onebot_configured(path) for path in config_paths)
    return {
        "installed": napcat_dir.exists() and bool(resolve_napcat_login_command()),
        "version": str(manifest.get("version", settings.napcat_version or "")),
        "running": bool(managed["running"] or onebot["connected"]),
        "managed": managed,
        "external": bool(onebot["connected"] and not managed["running"]),
        "onebot": onebot,
        "configured": configured_count > 0,
        "config_count": len(config_paths),
        "configured_count": configured_count,
        "webui_url": settings.napcat_webui_url,
        "install": install_process.status(),
    }


def shutdown_managed_processes() -> None:
    install_process.stop()
    napcat_process.stop()
