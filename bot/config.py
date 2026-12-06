"""Environment configuration for the TubeArchivist Telegram Bot."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field


class ConfigError(ValueError):
    """Raised when the environment configuration is invalid."""


_TRUE_VALUES = frozenset({"1", "true", "yes", "on"})
_FALSE_VALUES = frozenset({"0", "false", "no", "off"})
_LOG_LEVELS = frozenset({"CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG"})


def _get(env: Mapping[str, str], name: str, default: str | None = None) -> str:
    value = env.get(name)
    if value is None:
        if default is None:
            raise ConfigError(f"Missing required environment variable: {name}")
        return default
    value = value.strip()
    if not value:
        if default is None:
            raise ConfigError(f"Environment variable {name} must not be empty")
        return default
    return value


def _bool(env: Mapping[str, str], name: str, default: bool) -> bool:
    raw = env.get(name)
    if raw is None or not raw.strip():
        return default
    value = raw.strip().lower()
    if value in _TRUE_VALUES:
        return True
    if value in _FALSE_VALUES:
        return False
    raise ConfigError(f"Invalid boolean for {name}: {raw!r} (use true/false)")


def _int(
    env: Mapping[str, str],
    name: str,
    default: int,
    *,
    minimum: int | None = None,
    maximum: int | None = None,
) -> int:
    raw = env.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw.strip())
    except ValueError as exc:
        raise ConfigError(f"Invalid integer for {name}: {raw!r}") from exc
    if minimum is not None and value < minimum:
        raise ConfigError(f"{name} must be >= {minimum}")
    if maximum is not None and value > maximum:
        raise ConfigError(f"{name} must be <= {maximum}")
    return value


def _float(
    env: Mapping[str, str],
    name: str,
    default: float,
    *,
    minimum: float | None = None,
) -> float:
    raw = env.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = float(raw.strip())
    except ValueError as exc:
        raise ConfigError(f"Invalid number for {name}: {raw!r}") from exc
    if minimum is not None and value < minimum:
        raise ConfigError(f"{name} must be >= {minimum}")
    return value


def _user_ids(env: Mapping[str, str], name: str) -> frozenset[int]:
    raw = env.get(name)
    if raw is None or not raw.strip():
        raise ConfigError(f"Missing required environment variable: {name}")
    ids: set[int] = set()
    for part in raw.replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            ids.add(int(part))
        except ValueError as exc:
            raise ConfigError(f"Invalid Telegram user ID in {name}: {part!r}") from exc
    if not ids:
        raise ConfigError(f"{name} must contain at least one numeric Telegram user ID")
    return frozenset(ids)


def _url(env: Mapping[str, str], name: str, default: str | None = None) -> str:
    value = _get(env, name, default)
    if not value.startswith(("http://", "https://")):
        raise ConfigError(f"{name} must start with http:// or https://")
    return value.rstrip("/")


def _log_level(env: Mapping[str, str], name: str, default: str = "INFO") -> str:
    raw = env.get(name)
    value = (raw or default).strip().upper()
    if value not in _LOG_LEVELS:
        raise ConfigError(f"Invalid {name}: {raw!r}")
    return value


@dataclass(frozen=True, slots=True)
class Config:
    """Validated bot configuration."""

    telegram_bot_token: str = field(repr=False)
    ta_host: str
    ta_api_token: str = field(repr=False)
    allowed_user_ids: frozenset[int]
    telegram_api_base_url: str = "https://api.telegram.org/bot"
    ta_timeout: float = 30.0
    ta_verify_ssl: bool = True
    ta_autostart: bool = True
    ta_flat: bool = False
    max_urls_per_request: int = 20
    ta_follow_task: bool = True
    ta_follow_download: bool = True
    ta_follow_timeout: float = 600.0
    ta_follow_interval: float = 5.0
    log_level: str = "INFO"
    heartbeat_file: str = "/tmp/ta-bot-heartbeat"
    drop_pending_updates: bool = False

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Config:
        env = os.environ if env is None else env
        return cls(
            telegram_bot_token=_get(env, "TELEGRAM_BOT_TOKEN"),
            ta_host=_url(env, "TA_HOST"),
            ta_api_token=_get(env, "TA_API_TOKEN"),
            allowed_user_ids=_user_ids(env, "ALLOWED_USER_IDS"),
            telegram_api_base_url=_url(
                env, "TELEGRAM_API_BASE_URL", "https://api.telegram.org/bot"
            ),
            ta_timeout=_float(env, "TA_TIMEOUT", 30.0, minimum=0.1),
            ta_verify_ssl=_bool(env, "TA_VERIFY_SSL", True),
            ta_autostart=_bool(env, "TA_AUTOSTART", True),
            ta_flat=_bool(env, "TA_FLAT", False),
            max_urls_per_request=_int(
                env, "MAX_URLS_PER_REQUEST", 20, minimum=1, maximum=100
            ),
            ta_follow_task=_bool(env, "TA_FOLLOW_TASK", True),
            ta_follow_download=_bool(env, "TA_FOLLOW_DOWNLOAD", True),
            ta_follow_timeout=_float(env, "TA_FOLLOW_TIMEOUT", 600.0, minimum=0.0),
            ta_follow_interval=_float(env, "TA_FOLLOW_INTERVAL", 5.0, minimum=0.1),
            log_level=_log_level(env, "LOG_LEVEL", "INFO"),
            heartbeat_file=_get(env, "HEARTBEAT_FILE", "/tmp/ta-bot-heartbeat"),
            drop_pending_updates=_bool(env, "DROP_PENDING_UPDATES", False),
        )
