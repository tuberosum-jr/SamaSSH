from __future__ import annotations

import json
import os
import sys
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path


_RESOLVED_HOME: Path | None = None


def _ensure_writable(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / f".write-test-{os.getpid()}"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return True
    except OSError:
        return False


def app_home() -> Path:
    """Use AppData when writable, otherwise keep local data beside the app.

    The fallback matters when the executable is launched in a restricted or
    sandboxed desktop session where %APPDATA% is readable but not writable.
    """
    global _RESOLVED_HOME
    if _RESOLVED_HOME is not None:
        return _RESOLVED_HOME
    override = os.environ.get("SAMASSH_HOME")
    if override:
        path = Path(override).expanduser()
        if _ensure_writable(path):
            _RESOLVED_HOME = path
            return path
    appdata = os.environ.get("APPDATA")
    local = os.environ.get("LOCALAPPDATA")
    portable = (Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent) / "data"
    candidates = []
    if appdata:
        candidates.append(Path(appdata) / "SamaSSH")
    if local:
        candidates.append(Path(local) / "SamaSSH")
    candidates.extend([portable, Path.home() / ".samassh", Path(tempfile.gettempdir()) / "SamaSSH"])
    for candidate in candidates:
        if _ensure_writable(candidate):
            _RESOLVED_HOME = candidate
            return candidate
    raise OSError("SamaSSH could not find a writable local data directory.")


def config_path() -> Path:
    return app_home() / "config.json"


def history_path() -> Path:
    return app_home() / "history.sqlite3"


def bridge_path() -> Path:
    return app_home() / "bridge.json"


@dataclass
class Target:
    name: str = "My server"
    host: str = ""
    port: int = 22
    username: str = "root"
    key_path: str = "~/.ssh/id_ed25519"
    services: list[str] = field(default_factory=lambda: ["ssh.service"])

    def valid(self) -> bool:
        return bool(self.host.strip() and self.username.strip() and self.name.strip() and 1 <= int(self.port) <= 65535)


@dataclass
class ActionSpec:
    id: str
    title: str
    description: str
    command: str
    risk: str = "confirm"

    def valid(self) -> bool:
        return bool(self.id.strip() and self.title.strip() and self.command.strip())


@dataclass
class AppConfig:
    target: Target | None = None
    actions: list[ActionSpec] = field(default_factory=list)
    # read_only | confirm (default) | allow
    autonomy: str = "confirm"
    language: str = "zh"
    dock_height: int = 190

    def normalized(self) -> "AppConfig":
        if self.autonomy not in ("read_only", "confirm", "allow"):
            self.autonomy = "confirm"
        if self.language not in ("zh", "en"):
            self.language = "zh"
        self.dock_height = max(110, min(420, int(self.dock_height or 190)))
        self.actions = [a for a in self.actions if a.valid()]
        return self

    @classmethod
    def from_dict(cls, raw) -> "AppConfig":
        if not isinstance(raw, dict):
            raise ValueError("config must be a JSON object")
        target_raw = raw.get("target")
        target = None
        if target_raw is not None:
            if not isinstance(target_raw, dict):
                raise ValueError("target must be an object or null")
            allowed = {key: target_raw[key] for key in ("name", "host", "port", "username", "key_path", "services") if key in target_raw}
            try:
                target = Target(**allowed)
            except TypeError as exc:
                raise ValueError(f"invalid target field: {exc}") from exc
            if not isinstance(target.services, list):
                raise ValueError("target.services must be a list")
            try:
                target.port = int(target.port)
            except (TypeError, ValueError) as exc:
                raise ValueError("target.port must be an integer") from exc
            if target.host and not target.valid():
                raise ValueError("target needs name, host, username and a port in 1..65535")
        actions = []
        for item in raw.get("actions", []) if isinstance(raw, dict) else []:
            if not isinstance(item, dict):
                raise ValueError("each action must be an object")
            try:
                action = ActionSpec(**{key: item[key] for key in ("id", "title", "description", "command", "risk") if key in item})
            except TypeError as exc:
                raise ValueError(f"invalid action field: {exc}") from exc
            if not action.valid():
                raise ValueError("each action needs id, title and command")
            if action.risk not in ("confirm", "read_only"):
                raise ValueError("action risk must be confirm or read_only")
            actions.append(action)
        if len({a.id for a in actions}) != len(actions):
            raise ValueError("action ids must be unique")
        autonomy = raw.get("autonomy", "confirm"); language = raw.get("language", "zh")
        if autonomy not in ("read_only", "confirm", "allow"):
            raise ValueError("autonomy must be read_only, confirm or allow")
        if language not in ("zh", "en"):
            raise ValueError("language must be zh or en")
        try:
            dock_height = int(raw.get("dock_height", 190))
        except (TypeError, ValueError) as exc:
            raise ValueError("dock_height must be an integer") from exc
        return cls(target=target, actions=actions, autonomy=autonomy, language=language, dock_height=dock_height).normalized()

    @classmethod
    def load(cls) -> "AppConfig":
        try:
            raw = json.loads(config_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()
        try:
            return cls.from_dict(raw)
        except ValueError:
            return cls()

    def save(self) -> Path:
        path = config_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2), encoding="utf-8")
        return path


def example_config() -> dict:
    return {
        "target": {
            "name": "Example VPS", "host": "203.0.113.10", "port": 22, "username": "deploy",
            "key_path": "~/.ssh/id_ed25519", "services": ["ssh.service", "nginx.service"],
        },
        "actions": [
            {"id": "reload-web", "title": "Reload web server", "description": "Reload Nginx after a configuration change.", "command": "systemctl reload nginx.service", "risk": "confirm"},
            {"id": "disk-usage", "title": "Disk usage", "description": "Read how much space the filesystem uses.", "command": "df -h /", "risk": "read_only"},
        ],
        "autonomy": "confirm",
        "dock_height": 190,
    }
