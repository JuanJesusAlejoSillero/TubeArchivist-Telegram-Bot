"""Tests for environment configuration."""

from __future__ import annotations

import pytest

from bot.config import Config, ConfigError

BASE_ENV = {
    "TELEGRAM_BOT_TOKEN": "123:abc",
    "TA_HOST": "https://tube.example.com/",
    "TA_API_TOKEN": "secret-token",
    "ALLOWED_USER_IDS": "1, 2,3",
}


def test_from_env_minimal() -> None:
    config = Config.from_env(BASE_ENV)
    assert config.telegram_bot_token == "123:abc"
    assert config.ta_host == "https://tube.example.com"
    assert config.ta_api_token == "secret-token"
    assert config.allowed_user_ids == frozenset({1, 2, 3})
    assert config.ta_autostart is True
    assert config.ta_flat is False
    assert config.max_urls_per_request == 20
    assert config.ta_follow_task is True
    assert config.ta_follow_download is True
    assert config.ta_verify_ssl is True


def test_secrets_hidden_from_repr() -> None:
    config = Config.from_env(BASE_ENV)
    text = repr(config)
    assert "secret-token" not in text
    assert "123:abc" not in text


@pytest.mark.parametrize(
    "missing",
    ["TELEGRAM_BOT_TOKEN", "TA_HOST", "TA_API_TOKEN", "ALLOWED_USER_IDS"],
)
def test_missing_required(missing: str) -> None:
    env = dict(BASE_ENV)
    env.pop(missing)
    with pytest.raises(ConfigError, match=missing):
        Config.from_env(env)


def test_invalid_user_ids() -> None:
    env = dict(BASE_ENV, ALLOWED_USER_IDS="abc")
    with pytest.raises(ConfigError, match="ALLOWED_USER_IDS"):
        Config.from_env(env)


def test_empty_user_ids() -> None:
    env = dict(BASE_ENV, ALLOWED_USER_IDS=" , ")
    with pytest.raises(ConfigError, match="ALLOWED_USER_IDS"):
        Config.from_env(env)


def test_invalid_host() -> None:
    env = dict(BASE_ENV, TA_HOST="tube.example.com")
    with pytest.raises(ConfigError, match="TA_HOST"):
        Config.from_env(env)


def test_booleans_and_numbers() -> None:
    env = dict(
        BASE_ENV,
        TA_AUTOSTART="false",
        TA_FLAT="yes",
        TA_VERIFY_SSL="0",
        MAX_URLS_PER_REQUEST="5",
        TA_TIMEOUT="12.5",
        TA_FOLLOW_TASK="off",
        TA_FOLLOW_DOWNLOAD="false",
        TA_FOLLOW_TIMEOUT="0",
        TA_FOLLOW_INTERVAL="2.5",
        LOG_LEVEL="debug",
    )
    config = Config.from_env(env)
    assert config.ta_autostart is False
    assert config.ta_flat is True
    assert config.ta_verify_ssl is False
    assert config.max_urls_per_request == 5
    assert config.ta_timeout == 12.5
    assert config.ta_follow_task is False
    assert config.ta_follow_download is False
    assert config.ta_follow_timeout == 0.0
    assert config.ta_follow_interval == 2.5
    assert config.log_level == "DEBUG"


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("TA_AUTOSTART", "maybe"),
        ("MAX_URLS_PER_REQUEST", "0"),
        ("MAX_URLS_PER_REQUEST", "abc"),
        ("TA_TIMEOUT", "0"),
        ("LOG_LEVEL", "verbose"),
    ],
)
def test_invalid_values(name: str, value: str) -> None:
    env = dict(BASE_ENV)
    env[name] = value
    with pytest.raises(ConfigError):
        Config.from_env(env)
