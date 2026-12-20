"""Tests for Telegram handlers."""

from __future__ import annotations

import asyncio
from typing import Any

import httpx
import pytest

from bot.config import Config
from bot.handlers import BotHandlers
from bot.ta_client import TAClient

from .conftest import FakeContext, command_entities, make_bot, make_update

VIDEO_ID = "dQw4w9WgXcQ"


def make_config(**overrides: Any) -> Config:
    values: dict[str, Any] = {
        "telegram_bot_token": "123:abc",
        "ta_host": "https://ta.example.com",
        "ta_api_token": "secret",
        "allowed_user_ids": frozenset({42}),
        "ta_follow_task": False,
        "ta_follow_download": False,
    }
    values.update(overrides)
    return Config(**values)


def make_ta(handler: Any, existing: set[str] | None = None) -> TAClient:
    existing = existing or set()

    def wrapped(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        for prefix in ("/api/video/", "/api/playlist/", "/api/channel/"):
            if path.startswith(prefix):
                key = path[len(prefix) :].strip("/")
                if key in existing:
                    return httpx.Response(200, json={"youtube_id": key})
                return httpx.Response(404, json={"detail": "not found"})
        return handler(request)

    return TAClient(
        host="https://ta.example.com",
        token="secret",
        transport=httpx.MockTransport(wrapped),
    )


def sent_messages(request: Any) -> list[dict[str, Any]]:
    return [call["params"] for call in request.calls if call["endpoint"] == "sendMessage"]


@pytest.mark.asyncio
async def test_unauthorized_user_is_ignored() -> None:
    bot, request = make_bot()
    ta = make_ta(lambda r: httpx.Response(200, json={"task_id": "t"}))
    handlers = BotHandlers(make_config(), ta, bot)
    update = make_update(bot, text=f"https://youtu.be/{VIDEO_ID}", user_id=999)
    await handlers.handle_message(update, FakeContext(bot))
    await ta.close()
    assert sent_messages(request) == []


@pytest.mark.asyncio
async def test_unauthorized_command_is_ignored() -> None:
    bot, request = make_bot()
    ta = make_ta(lambda r: httpx.Response(200, json={}))
    handlers = BotHandlers(make_config(), ta, bot)
    update = make_update(
        bot, text="/start", user_id=999, entities=command_entities("/start")
    )
    await handlers.cmd_start(update, FakeContext(bot))
    await ta.close()
    assert sent_messages(request) == []


@pytest.mark.asyncio
async def test_start_and_help() -> None:
    bot, request = make_bot()
    ta = make_ta(lambda r: httpx.Response(200, json={}))
    handlers = BotHandlers(make_config(), ta, bot)

    await handlers.cmd_start(
        make_update(bot, text="/start", entities=command_entities("/start")),
        FakeContext(bot),
    )
    await handlers.cmd_help(
        make_update(bot, text="/help", entities=command_entities("/help")),
        FakeContext(bot),
    )
    await ta.close()

    messages = sent_messages(request)
    assert len(messages) == 2
    assert "TubeArchivist Bot" in messages[0]["text"]
    assert "/status" in messages[1]["text"]


@pytest.mark.asyncio
async def test_id_command() -> None:
    bot, request = make_bot()
    ta = make_ta(lambda r: httpx.Response(200, json={}))
    handlers = BotHandlers(make_config(), ta, bot)
    await handlers.cmd_id(
        make_update(bot, text="/id", user_id=42, chat_id=42, entities=command_entities("/id")),
        FakeContext(bot),
    )
    await ta.close()
    messages = sent_messages(request)
    assert "42" in messages[0]["text"]


@pytest.mark.asyncio
async def test_message_without_links() -> None:
    bot, request = make_bot()
    ta = make_ta(lambda r: httpx.Response(200, json={}))
    handlers = BotHandlers(make_config(), ta, bot)
    await handlers.handle_message(make_update(bot, text="hello there"), FakeContext(bot))
    await ta.close()
    messages = sent_messages(request)
    assert len(messages) == 1
    assert "couldn't find" in messages[0]["text"]


@pytest.mark.asyncio
async def test_message_queues_batch() -> None:
    bot, request = make_bot()
    seen: list[dict[str, Any]] = []

    def ta_handler(req: httpx.Request) -> httpx.Response:
        import json

        seen.append(
            {
                "url": str(req.url),
                "body": json.loads(req.content),
                "auth": req.headers.get("Authorization"),
            }
        )
        return httpx.Response(
            200, json={"message": "add to queue task started", "task_id": "task-9"}
        )

    ta = make_ta(ta_handler)
    handlers = BotHandlers(make_config(), ta, bot)
    text = (
        f"https://youtu.be/{VIDEO_ID} "
        "https://www.youtube.com/playlist?list=PLFgquLnL59alCl_2TQvOiD5Vgm1hCaGSI"
    )
    await handlers.handle_message(make_update(bot, text=text), FakeContext(bot))
    await ta.close()

    assert len(seen) == 1
    assert seen[0]["url"].endswith("/api/download/?autostart=true")
    assert seen[0]["auth"] == "Token secret"
    assert len(seen[0]["body"]["data"]) == 2
    assert all(item["status"] == "pending" for item in seen[0]["body"]["data"])

    messages = sent_messages(request)
    assert len(messages) == 1
    assert "task-9" in messages[0]["text"]
    assert "Queued <b>2</b> items" in messages[0]["text"]


@pytest.mark.asyncio
async def test_caption_is_processed() -> None:
    bot, request = make_bot()
    ta = make_ta(lambda r: httpx.Response(200, json={"task_id": "t"}))
    handlers = BotHandlers(make_config(), ta, bot)
    await handlers.handle_message(
        make_update(bot, caption=f"https://youtu.be/{VIDEO_ID}"), FakeContext(bot)
    )
    await ta.close()
    assert len(sent_messages(request)) == 1


@pytest.mark.asyncio
async def test_chunking() -> None:
    bot, request = make_bot()
    calls: list[int] = []

    def ta_handler(req: httpx.Request) -> httpx.Response:
        import json

        calls.append(len(json.loads(req.content)["data"]))
        return httpx.Response(200, json={"task_id": f"t{len(calls)}"})

    ta = make_ta(ta_handler)
    handlers = BotHandlers(make_config(max_urls_per_request=2), ta, bot)
    ids = ["dQw4w9WgXcQ", "aaaaaaaaaa1", "bbbbbbbbbb2", "cccccccccc3", "dddddddddd4"]
    await handlers.handle_message(make_update(bot, text=" ".join(ids)), FakeContext(bot))
    await ta.close()
    assert calls == [2, 2, 1]
    assert len(sent_messages(request)) == 3


@pytest.mark.asyncio
async def test_ta_error_is_reported() -> None:
    bot, request = make_bot()
    ta = make_ta(lambda r: httpx.Response(401, json={"detail": "Invalid token."}))
    handlers = BotHandlers(make_config(), ta, bot)
    await handlers.handle_message(
        make_update(bot, text=f"https://youtu.be/{VIDEO_ID}"), FakeContext(bot)
    )
    await ta.close()
    messages = sent_messages(request)
    assert len(messages) == 1
    assert "Failed to queue" in messages[0]["text"]
    assert "Invalid token." in messages[0]["text"]


@pytest.mark.asyncio
async def test_status_command() -> None:
    bot, request = make_bot()
    ta = make_ta(
        lambda r: httpx.Response(
            200,
            json={"data": [{"youtube_id": "abc", "status": "pending", "title": "T"}]},
        )
    )
    handlers = BotHandlers(make_config(), ta, bot)
    await handlers.cmd_status(
        make_update(bot, text="/status", entities=command_entities("/status")),
        FakeContext(bot),
    )
    await ta.close()
    messages = sent_messages(request)
    assert "Pending queue" in messages[0]["text"]
    assert "abc" in messages[0]["text"]


@pytest.mark.asyncio
async def test_status_command_empty() -> None:
    bot, request = make_bot()
    ta = make_ta(lambda r: httpx.Response(404, json={"data": []}))
    handlers = BotHandlers(make_config(), ta, bot)
    await handlers.cmd_status(
        make_update(bot, text="/status", entities=command_entities("/status")),
        FakeContext(bot),
    )
    await ta.close()
    assert "empty" in sent_messages(request)[0]["text"]


@pytest.mark.asyncio
async def test_task_command() -> None:
    bot, request = make_bot()
    ta = make_ta(
        lambda r: httpx.Response(
            200, json={"status": "SUCCESS", "result": "added 1 Videos to Queue"}
        )
    )
    handlers = BotHandlers(make_config(), ta, bot)
    await handlers.cmd_task(
        make_update(bot, text="/task abc", entities=command_entities("/task abc")),
        FakeContext(bot, args=["abc"]),
    )
    await ta.close()
    messages = sent_messages(request)
    assert "SUCCESS" in messages[0]["text"]
    assert "added 1 Videos to Queue" in messages[0]["text"]


@pytest.mark.asyncio
async def test_task_command_usage() -> None:
    bot, request = make_bot()
    ta = make_ta(lambda r: httpx.Response(200, json={}))
    handlers = BotHandlers(make_config(), ta, bot)
    await handlers.cmd_task(
        make_update(bot, text="/task", entities=command_entities("/task")),
        FakeContext(bot, args=[]),
    )
    await ta.close()
    assert "Usage" in sent_messages(request)[0]["text"]


@pytest.mark.asyncio
async def test_ping_command() -> None:
    bot, request = make_bot()
    ta = make_ta(
        lambda r: httpx.Response(
            200, json={"response": "pong", "user": "admin", "version": "0.5.0"}
        )
    )
    handlers = BotHandlers(make_config(), ta, bot)
    await handlers.cmd_ping(
        make_update(bot, text="/ping", entities=command_entities("/ping")),
        FakeContext(bot),
    )
    await ta.close()
    messages = sent_messages(request)
    assert "reachable" in messages[0]["text"]
    assert "0.5.0" in messages[0]["text"]


@pytest.mark.asyncio
async def test_follow_up_sends_final_message() -> None:
    bot, request = make_bot()
    statuses = iter(["PENDING", "SUCCESS"])

    def ta_handler(req: httpx.Request) -> httpx.Response:
        if req.method == "POST":
            return httpx.Response(200, json={"task_id": "task-1"})
        if req.url.path.startswith("/api/task/by-name/"):
            return httpx.Response(200, json=[])
        status = next(statuses, "SUCCESS")
        return httpx.Response(
            200,
            json={"status": status, "result": "added 1 Videos to Queue"},
        )

    ta = make_ta(ta_handler)
    handlers = BotHandlers(
        make_config(
            ta_follow_task=True,
            ta_follow_download=False,
            ta_follow_interval=0.01,
            ta_follow_timeout=5,
        ),
        ta,
        bot,
    )
    await handlers.handle_message(
        make_update(bot, text=f"https://youtu.be/{VIDEO_ID}"), FakeContext(bot)
    )
    await asyncio.sleep(0.1)
    await handlers.shutdown()
    await ta.close()

    messages = sent_messages(request)
    assert len(messages) == 2
    assert "task-1" in messages[0]["text"]
    assert "finished" in messages[1]["text"]


@pytest.mark.asyncio
async def test_follow_up_reports_download_failure() -> None:
    bot, request = make_bot()
    download_tasks: list[dict[str, Any]] = []

    def ta_handler(req: httpx.Request) -> httpx.Response:
        if req.method == "POST":
            return httpx.Response(200, json={"task_id": "extract-1"})
        if req.url.path.startswith("/api/task/by-name/download_pending/"):
            return httpx.Response(200, json=list(download_tasks))
        if req.url.path.startswith("/api/task/by-id/extract-1/"):
            return httpx.Response(
                200, json={"status": "SUCCESS", "result": "added 1 Videos to Queue"}
            )
        if req.url.path.startswith("/api/task/by-id/download-1/"):
            return httpx.Response(
                200,
                json={
                    "status": "FAILURE",
                    "traceback": "ConnectionError: YouTube bot detection, abort!",
                },
            )
        return httpx.Response(404, json={"detail": "not found"})

    ta = make_ta(ta_handler)
    handlers = BotHandlers(
        make_config(
            ta_follow_task=True,
            ta_follow_download=True,
            ta_follow_interval=0.01,
            ta_follow_timeout=5,
        ),
        ta,
        bot,
    )
    await handlers.handle_message(
        make_update(bot, text=f"https://youtu.be/{VIDEO_ID}"), FakeContext(bot)
    )
    await asyncio.sleep(0.05)
    download_tasks.append(
        {
            "task_id": "download-1",
            "status": "PENDING",
            "date_done": "2026-12-19T00:48:05+01:00",
        }
    )
    await asyncio.sleep(0.15)
    await handlers.shutdown()
    await ta.close()

    messages = sent_messages(request)
    assert len(messages) == 3
    assert "finished" in messages[1]["text"]
    assert "Download failed" in messages[2]["text"]
    assert "YouTube bot detection" in messages[2]["text"]


@pytest.mark.asyncio
async def test_follow_up_reports_download_success() -> None:
    bot, request = make_bot()
    download_tasks: list[dict[str, Any]] = []

    def ta_handler(req: httpx.Request) -> httpx.Response:
        if req.method == "POST":
            return httpx.Response(200, json={"task_id": "extract-2"})
        if req.url.path.startswith("/api/task/by-name/download_pending/"):
            return httpx.Response(200, json=list(download_tasks))
        if req.url.path.startswith("/api/task/by-id/extract-2/"):
            return httpx.Response(
                200, json={"status": "SUCCESS", "result": "added 1 Videos to Queue"}
            )
        if req.url.path.startswith("/api/task/by-id/download-2/"):
            return httpx.Response(
                200, json={"status": "SUCCESS", "result": "downloaded 1 video(s)."}
            )
        return httpx.Response(404, json={"detail": "not found"})

    ta = make_ta(ta_handler)
    handlers = BotHandlers(
        make_config(
            ta_follow_task=True,
            ta_follow_download=True,
            ta_follow_interval=0.01,
            ta_follow_timeout=5,
        ),
        ta,
        bot,
    )
    await handlers.handle_message(
        make_update(bot, text=f"https://youtu.be/{VIDEO_ID}"), FakeContext(bot)
    )
    await asyncio.sleep(0.05)
    download_tasks.append(
        {
            "task_id": "download-2",
            "status": "SUCCESS",
            "result": "downloaded 1 video(s).",
            "date_done": "2026-12-19T00:51:18+01:00",
        }
    )
    await asyncio.sleep(0.15)
    await handlers.shutdown()
    await ta.close()

    messages = sent_messages(request)
    assert len(messages) == 3
    assert "Download finished" in messages[2]["text"]
    assert "downloaded 1 video(s)." in messages[2]["text"]


@pytest.mark.asyncio
async def test_follow_up_timeout_message() -> None:
    bot, request = make_bot()

    def ta_handler(req: httpx.Request) -> httpx.Response:
        if req.method == "POST":
            return httpx.Response(200, json={"task_id": "task-2"})
        return httpx.Response(200, json={"status": "STARTED"})

    ta = make_ta(ta_handler)
    handlers = BotHandlers(
        make_config(ta_follow_task=True, ta_follow_interval=0.01, ta_follow_timeout=0.03),
        ta,
        bot,
    )
    await handlers.handle_message(
        make_update(bot, text=f"https://youtu.be/{VIDEO_ID}"), FakeContext(bot)
    )
    await asyncio.sleep(0.15)
    await handlers.shutdown()
    await ta.close()

    messages = sent_messages(request)
    assert len(messages) == 2
    assert "still" in messages[1]["text"]


@pytest.mark.asyncio
async def test_rescan_command() -> None:
    bot, request = make_bot()
    seen: list[tuple[str, str]] = []

    def ta_handler(req: httpx.Request) -> httpx.Response:
        seen.append((req.method, req.url.path))
        return httpx.Response(200, json={"task_id": "rescan-1", "message": "started"})

    ta = make_ta(ta_handler)
    handlers = BotHandlers(make_config(), ta, bot)
    await handlers.cmd_rescan(
        make_update(bot, text="/rescan", entities=command_entities("/rescan")),
        FakeContext(bot),
    )
    await ta.close()

    assert seen == [("POST", "/api/task/by-name/update_subscribed/")]
    messages = sent_messages(request)
    assert len(messages) == 1
    assert "Subscription rescan started" in messages[0]["text"]
    assert "rescan-1" in messages[0]["text"]


@pytest.mark.asyncio
async def test_rescan_command_error() -> None:
    bot, request = make_bot()
    ta = make_ta(lambda r: httpx.Response(404, json={"error": "task name not found"}))
    handlers = BotHandlers(make_config(), ta, bot)
    await handlers.cmd_rescan(
        make_update(bot, text="/rescan", entities=command_entities("/rescan")),
        FakeContext(bot),
    )
    await ta.close()

    messages = sent_messages(request)
    assert len(messages) == 1
    assert "could not start task" in messages[0]["text"]


@pytest.mark.asyncio
async def test_existing_items_are_skipped() -> None:
    bot, request = make_bot()
    queued: list[list[str]] = []

    def ta_handler(req: httpx.Request) -> httpx.Response:
        import json

        queued.append([item["youtube_id"] for item in json.loads(req.content)["data"]])
        return httpx.Response(200, json={"task_id": "task-1"})

    ta = make_ta(ta_handler, existing={"dQw4w9WgXcQ"})
    handlers = BotHandlers(make_config(), ta, bot)
    text = "https://youtu.be/dQw4w9WgXcQ https://youtu.be/aaaaaaaaaa1"
    await handlers.handle_message(make_update(bot, text=text), FakeContext(bot))
    await ta.close()

    assert queued == [["https://youtu.be/aaaaaaaaaa1"]]
    messages = sent_messages(request)
    assert len(messages) == 2
    assert "Already in TubeArchivist" in messages[0]["text"]
    assert "dQw4w9WgXcQ" in messages[0]["text"]
    assert "Queued <b>1</b> item" in messages[1]["text"]


@pytest.mark.asyncio
async def test_all_items_existing_queues_nothing() -> None:
    bot, request = make_bot()
    called: list[str] = []

    def ta_handler(req: httpx.Request) -> httpx.Response:
        called.append(req.url.path)
        return httpx.Response(200, json={"task_id": "task-1"})

    ta = make_ta(ta_handler, existing={"dQw4w9WgXcQ"})
    handlers = BotHandlers(make_config(), ta, bot)
    await handlers.handle_message(
        make_update(bot, text="https://youtu.be/dQw4w9WgXcQ"), FakeContext(bot)
    )
    await ta.close()

    assert called == []
    messages = sent_messages(request)
    assert len(messages) == 1
    assert "Already in TubeArchivist" in messages[0]["text"]
    assert "Nothing new to queue" in messages[0]["text"]
