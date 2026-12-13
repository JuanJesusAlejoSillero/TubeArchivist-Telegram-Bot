"""Shared pytest fixtures and helpers."""

from __future__ import annotations

import json
from typing import Any

import pytest
from telegram import Bot, Update
from telegram.request import BaseRequest, RequestData

BOT_TOKEN = "123456:TEST-TOKEN"
BOT_USERNAME = "ta_test_bot"
BOT_ID = 123456


class RecordingRequest(BaseRequest):
    """A PTB request implementation that records calls and returns canned results."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.fail_next: Exception | None = None

    @property
    def read_timeout(self) -> float:
        return 5.0

    async def initialize(self) -> None:
        return None

    async def shutdown(self) -> None:
        return None

    async def do_request(
        self,
        url: str,
        method: str,
        request_data: RequestData,
        read_timeout: float,
        write_timeout: float,
        connect_timeout: float,
        pool_timeout: float,
    ) -> tuple[int, bytes]:
        endpoint = url.rsplit("/", 1)[-1]
        params = request_data.json_parameters if request_data else {}
        self.calls.append({"endpoint": endpoint, "method": method, "params": params})

        if self.fail_next is not None:
            exc = self.fail_next
            self.fail_next = None
            raise exc

        if endpoint == "getMe":
            result: Any = {
                "id": BOT_ID,
                "is_bot": True,
                "first_name": "TA Bot",
                "username": BOT_USERNAME,
            }
        elif endpoint == "sendMessage":
            chat_id = params.get("chat_id")
            result = {
                "message_id": 1000 + len(self.calls),
                "date": 1700000000,
                "chat": {"id": int(chat_id), "type": "private"},
                "text": params.get("text", ""),
            }
        else:
            result = True

        payload = {"ok": True, "result": result}
        return 200, json.dumps(payload).encode("utf-8")


def make_bot(request: RecordingRequest | None = None) -> tuple[Bot, RecordingRequest]:
    request = request or RecordingRequest()
    bot = Bot(token=BOT_TOKEN, request=request)
    return bot, request


def make_update(
    bot: Bot,
    *,
    text: str | None = None,
    caption: str | None = None,
    user_id: int = 42,
    chat_id: int = 42,
    update_id: int = 1,
    message_id: int = 10,
    entities: list[dict[str, Any]] | None = None,
) -> Update:
    message: dict[str, Any] = {
        "message_id": message_id,
        "date": 1700000000,
        "chat": {"id": chat_id, "type": "private"},
        "from": {
            "id": user_id,
            "is_bot": False,
            "first_name": "Tester",
            "username": "tester",
        },
    }
    if text is not None:
        message["text"] = text
    if caption is not None:
        message["caption"] = caption
    if entities is not None:
        message["entities"] = entities
    data = {"update_id": update_id, "message": message}
    update = Update.de_json(data, bot)
    assert update is not None
    return update


def command_entities(text: str) -> list[dict[str, Any]]:
    command = text.split()[0]
    return [{"type": "bot_command", "offset": 0, "length": len(command)}]


class FakeContext:
    """Minimal stand-in for ``CallbackContext``."""

    def __init__(self, bot: Bot, args: list[str] | None = None) -> None:
        self.bot = bot
        self.args = args or []


@pytest.fixture
def bot_and_request() -> tuple[Bot, RecordingRequest]:
    return make_bot()
