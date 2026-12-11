from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]

# Prefix for text commands. Slash commands mirror the same set.
PREFIX = "?"

_VALID_SCOPES = {"global", "guild"}
_VALID_UI_MODES = {"v2", "embed"}
_VALID_LEVELS = {"trace", "debug", "info", "warning", "error", "critical"}


class ConfigError(RuntimeError):
    """Raised when environment configuration is missing or malformed."""


def _env(name: str, default: str | None = None) -> str:
    value = os.getenv(name, default)
    if value is None:
        raise ConfigError(f"missing required environment variable: {name}")
    return value.strip()


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True, slots=True)
class Settings:
    token: str
    sync_scope: str
    dev_guild_id: int | None
    log_level: str
    ui_mode: str
    sync_on_start: bool = True
    web_enabled: bool = True
    web_host: str = "127.0.0.1"
    web_port: int = 8080
    root: Path = ROOT

    @property
    def data_dir(self) -> Path:
        return self.root / "data"

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"

    @property
    def guilds_dir(self) -> Path:
        return self.data_dir / "guilds"

    @property
    def store_dir(self) -> Path:
        return self.data_dir / "store"

    @classmethod
    def load(cls) -> "Settings":
        load_dotenv(cls.root_env(), override=False)

        scope = _env("SYNC_SCOPE", "guild").lower()
        if scope not in _VALID_SCOPES:
            raise ConfigError(f"SYNC_SCOPE must be one of {sorted(_VALID_SCOPES)}, got {scope!r}")

        ui_mode = _env("UI_MODE", "v2").lower()
        if ui_mode not in _VALID_UI_MODES:
            raise ConfigError(f"UI_MODE must be one of {sorted(_VALID_UI_MODES)}, got {ui_mode!r}")

        level = _env("LOG_LEVEL", "info").lower()
        if level not in _VALID_LEVELS:
            raise ConfigError(f"LOG_LEVEL must be one of {sorted(_VALID_LEVELS)}, got {level!r}")

        raw_guild = _env("DEV_GUILD_ID", "")
        dev_guild_id = int(raw_guild) if raw_guild else None
        if scope == "guild" and dev_guild_id is None:
            raise ConfigError("DEV_GUILD_ID is required when SYNC_SCOPE=guild")

        token = _env("DISCORD_TOKEN", "")
        if not token:
            raise ConfigError("DISCORD_TOKEN is required")

        return cls(
            token=token,
            sync_scope=scope,
            dev_guild_id=dev_guild_id,
            log_level=level,
            ui_mode=ui_mode,
            sync_on_start=_env_bool("SYNC_ON_START", True),
            web_enabled=_env_bool("WEB_ENABLED", True),
            web_host=_env("WEB_HOST", "127.0.0.1"),
            web_port=int(_env("WEB_PORT", "8080")),
        )

    @classmethod
    def root_env(cls) -> Path:
        return ROOT / ".env"

    def ensure_dirs(self) -> None:
        for path in (self.logs_dir, self.guilds_dir, self.store_dir):
            path.mkdir(parents=True, exist_ok=True)
