"""Tests for the TubeArchivist API client."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from bot.ta_client import TAClient, TAError


def make_client(handler: Any) -> TAClient:
    transport = httpx.MockTransport(handler)
    return TAClient(
        host="https://ta.example.com",
        token="secret",
        transport=transport,
    )


@pytest.mark.asyncio
async def test_add_to_queue_success() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["method"] = request.method
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("Authorization")
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={"message": "add to queue task started", "task_id": "abc-123"},
        )

    client = make_client(handler)
    result = await client.add_to_queue(
        ["https://youtu.be/dQw4w9WgXcQ", "PL123"], autostart=True, flat=False
    )
    await client.close()

    assert result.task_id == "abc-123"
    assert result.message == "add to queue task started"
    assert seen["method"] == "POST"
    assert seen["url"] == "https://ta.example.com/api/download/?autostart=true"
    assert seen["auth"] == "Token secret"
    assert seen["body"] == {
        "data": [
            {"youtube_id": "https://youtu.be/dQw4w9WgXcQ", "status": "pending"},
            {"youtube_id": "PL123", "status": "pending"},
        ]
    }


@pytest.mark.asyncio
async def test_add_to_queue_flat_and_no_autostart() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        return httpx.Response(200, json={"message": "ok"})

    client = make_client(handler)
    result = await client.add_to_queue(["abc"], autostart=False, flat=True)
    await client.close()

    assert result.task_id is None
    assert "flat=true" in seen["url"]
    assert "autostart" not in seen["url"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "body", "expected"),
    [
        (400, {"detail": "bad payload"}, "rejected"),
        (401, {"detail": "Invalid token."}, "authentication failed"),
        (403, {"detail": "Forbidden"}, "denied"),
        (500, {"detail": "boom"}, "server error"),
    ],
)
async def test_add_to_queue_errors(status: int, body: dict[str, Any], expected: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json=body)

    client = make_client(handler)
    with pytest.raises(TAError) as exc_info:
        await client.add_to_queue(["abc"])
    await client.close()

    assert exc_info.value.status == status
    assert expected in exc_info.value.message


@pytest.mark.asyncio
async def test_add_to_queue_timeout() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timeout", request=request)

    client = make_client(handler)
    with pytest.raises(TAError, match="timed out"):
        await client.add_to_queue(["abc"])
    await client.close()


@pytest.mark.asyncio
async def test_get_queue() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params.get("filter") == "pending"
        return httpx.Response(
            200,
            json={
                "data": [{"youtube_id": "abc", "status": "pending", "title": "T"}],
                "paginate": {"total_hits": 1},
            },
        )

    client = make_client(handler)
    items = await client.get_queue()
    await client.close()
    assert items == [{"youtube_id": "abc", "status": "pending", "title": "T"}]


@pytest.mark.asyncio
async def test_get_queue_empty_404() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"data": []})

    client = make_client(handler)
    assert await client.get_queue() == []
    await client.close()


@pytest.mark.asyncio
async def test_get_task_primary_path() -> None:
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        return httpx.Response(200, json={"status": "SUCCESS", "result": "added 1 Videos"})

    client = make_client(handler)
    task = await client.get_task("task-1")
    await client.close()
    assert task["status"] == "SUCCESS"
    assert paths == ["/api/task/by-id/task-1/"]


@pytest.mark.asyncio
async def test_get_task_fallback_path() -> None:
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        if request.url.path.startswith("/api/task/by-id/"):
            return httpx.Response(404, json={"detail": "not found"})
        return httpx.Response(200, json={"status": "PENDING"})

    client = make_client(handler)
    task = await client.get_task("task-2")
    await client.close()
    assert task["status"] == "PENDING"
    assert paths == ["/api/task/by-id/task-2/", "/api/task-id/task-2/"]


@pytest.mark.asyncio
async def test_get_task_not_found() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"detail": "not found"})

    client = make_client(handler)
    with pytest.raises(TAError, match="not found"):
        await client.get_task("missing")
    await client.close()


@pytest.mark.asyncio
async def test_ping() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/ping/"
        return httpx.Response(
            200,
            json={"response": "pong", "user": "admin", "version": "0.5.0"},
        )

    client = make_client(handler)
    data = await client.ping()
    await client.close()
    assert data["version"] == "0.5.0"


@pytest.mark.asyncio
async def test_get_tasks_by_name_primary_path() -> None:
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        return httpx.Response(
            200,
            json=[{"task_id": "t1", "status": "SUCCESS", "name": "download_pending"}],
        )

    client = make_client(handler)
    tasks = await client.get_tasks_by_name("download_pending")
    await client.close()
    assert tasks == [{"task_id": "t1", "status": "SUCCESS", "name": "download_pending"}]
    assert paths == ["/api/task/by-name/download_pending/"]


@pytest.mark.asyncio
async def test_get_tasks_by_name_fallback_path() -> None:
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        if request.url.path.startswith("/api/task/by-name/"):
            return httpx.Response(404, json={"detail": "not found"})
        return httpx.Response(200, json=[{"task_id": "t2", "status": "PENDING"}])

    client = make_client(handler)
    tasks = await client.get_tasks_by_name("download_pending")
    await client.close()
    assert tasks == [{"task_id": "t2", "status": "PENDING"}]
    assert paths == [
        "/api/task/by-name/download_pending/",
        "/api/task-name/download_pending/",
    ]


@pytest.mark.asyncio
async def test_start_task_primary_path() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["method"] = request.method
        seen["path"] = request.url.path
        return httpx.Response(
            200,
            json={"message": "rescan started", "task_id": "rescan-1"},
        )

    client = make_client(handler)
    result = await client.start_task("update_subscribed")
    await client.close()

    assert result.task_id == "rescan-1"
    assert result.message == "rescan started"
    assert seen == {"method": "POST", "path": "/api/task/by-name/update_subscribed/"}


@pytest.mark.asyncio
async def test_start_task_fallback_path() -> None:
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        if request.url.path.startswith("/api/task/by-name/"):
            return httpx.Response(404, json={"detail": "not found"})
        return httpx.Response(200, json={"task_id": "rescan-2"})

    client = make_client(handler)
    result = await client.start_task("update_subscribed")
    await client.close()

    assert result.task_id == "rescan-2"
    assert result.message == "task started"
    assert paths == [
        "/api/task/by-name/update_subscribed/",
        "/api/task-name/update_subscribed/",
    ]


@pytest.mark.asyncio
async def test_start_task_not_found() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"error": "task name not found"})

    client = make_client(handler)
    with pytest.raises(TAError, match="could not start task update_subscribed"):
        await client.start_task("update_subscribed")
    await client.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("kind", "key", "path"),
    [
        ("video", "dQw4w9WgXcQ", "/api/video/dQw4w9WgXcQ/"),
        ("playlist", "PL123", "/api/playlist/PL123/"),
        ("channel", "UC123", "/api/channel/UC123/"),
    ],
)
async def test_item_exists(kind: str, key: str, path: str) -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        return httpx.Response(200, json={"youtube_id": key})

    client = make_client(handler)
    assert await client.item_exists(kind, key) is True
    await client.close()
    assert seen == [path]


@pytest.mark.asyncio
async def test_item_exists_not_found() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"detail": "not found"})

    client = make_client(handler)
    assert await client.item_exists("video", "missing") is False
    await client.close()


@pytest.mark.asyncio
async def test_item_exists_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"detail": "boom"})

    client = make_client(handler)
    with pytest.raises(TAError, match="server error"):
        await client.item_exists("video", "abc")
    await client.close()
