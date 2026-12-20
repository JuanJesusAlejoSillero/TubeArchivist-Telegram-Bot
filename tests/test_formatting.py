"""Tests for message formatting."""

from __future__ import annotations

from bot import formatting
from bot.extractor import ExtractedItem
from bot.ta_client import QueueResult, TAError, TaskStartResult


def test_escape_html() -> None:
    assert formatting.escape("<b>&") == "&lt;b&gt;&amp;"


def test_truncate() -> None:
    assert formatting.truncate("short", 10) == "short"
    assert formatting.truncate("0123456789abcdef", 10) == "012345678…"


def test_format_queue_success() -> None:
    items = [
        ExtractedItem("video", "https://youtu.be/dQw4w9WgXcQ", "x"),
        ExtractedItem("playlist", "PL123", "PL123"),
    ]
    text = formatting.format_queue_success(
        items, QueueResult(task_id="task-1", message="add to queue task started")
    )
    assert "Queued <b>2</b> items" in text
    assert "task-1" in text
    assert "https://youtu.be/dQw4w9WgXcQ" in text


def test_format_queue_success_singular_without_task() -> None:
    items = [ExtractedItem("video", "abc", "abc")]
    text = formatting.format_queue_success(items, QueueResult(task_id=None, message="ok"))
    assert "Queued <b>1</b> item" in text
    assert "Task ID" not in text


def test_format_queue_error_escapes() -> None:
    items = [ExtractedItem("video", "abc", "abc")]
    text = formatting.format_queue_error(items, TAError("bad <token>", status=401))
    assert "bad &lt;token&gt;" in text


def test_format_queue_empty() -> None:
    assert "empty" in formatting.format_queue([])


def test_format_queue_items() -> None:
    text = formatting.format_queue(
        [
            {"youtube_id": "abc", "status": "pending", "title": "My <Video>"},
            {"youtube_id": "def", "status": "pending"},
        ]
    )
    assert "2 item(s)" in text
    assert "My &lt;Video&gt;" in text


def test_format_queue_truncates() -> None:
    items = [{"youtube_id": f"id{i}", "status": "pending"} for i in range(25)]
    text = formatting.format_queue(items)
    assert "… and 5 more" in text


def test_format_task_success() -> None:
    text = formatting.format_task(
        "t1", {"status": "SUCCESS", "result": "added 3 Videos to Queue", "name": "download"}
    )
    assert "SUCCESS" in text
    assert "added 3 Videos to Queue" in text
    assert "download" in text


def test_format_task_failure() -> None:
    text = formatting.format_task(
        "t1", {"status": "FAILURE", "traceback": "line1\nValueError: boom"}
    )
    assert "FAILURE" in text
    assert "ValueError: boom" in text


def test_format_task_finished_variants() -> None:
    assert "finished" in formatting.format_task_finished(
        "t1", {"status": "SUCCESS", "result": "added 1 Videos to Queue"}
    )
    assert "nothing was added" in formatting.format_task_finished(
        "t1", {"status": "SUCCESS", "result": None}
    )
    assert "failed" in formatting.format_task_finished(
        "t1", {"status": "FAILURE", "traceback": "Error: nope"}
    )
    assert "revoked" in formatting.format_task_finished("t1", {"status": "REVOKED"})
    assert "WEIRD" in formatting.format_task_finished("t1", {"status": "WEIRD"})
    assert "UNKNOWN" in formatting.format_task_finished("t1", {})


def test_format_ping() -> None:
    text = formatting.format_ping(
        {
            "response": "pong",
            "user": "admin",
            "version": "0.5.0",
            "ta_update": {"status": True, "version": "0.6.0"},
        }
    )
    assert "0.5.0" in text
    assert "admin" in text
    assert "0.6.0" in text


def test_format_id() -> None:
    text = formatting.format_id(42, -100)
    assert "42" in text
    assert "-100" in text


def test_format_download_finished_variants() -> None:
    assert "Download finished" in formatting.format_download_finished(
        "d1", {"status": "SUCCESS", "result": "downloaded 2 video(s)."}
    )
    assert "nothing was downloaded" in formatting.format_download_finished(
        "d1", {"status": "SUCCESS", "result": None}
    )
    assert "Download failed" in formatting.format_download_finished(
        "d1", {"status": "FAILURE", "traceback": "Error: bot detection"}
    )
    assert "revoked" in formatting.format_download_finished("d1", {"status": "REVOKED"})
    assert "UNKNOWN" in formatting.format_download_finished("d1", {})


def test_format_rescan_started() -> None:
    text = formatting.format_rescan_started(
        TaskStartResult(task_id="rescan-1", message="rescan started")
    )
    assert "Subscription rescan started" in text
    assert "rescan-1" in text


def test_format_rescan_started_without_task_id() -> None:
    text = formatting.format_rescan_started(TaskStartResult(task_id=None, message="ok"))
    assert "Task ID" not in text


def test_format_already_exists() -> None:
    items = [ExtractedItem("video", "https://youtu.be/dQw4w9WgXcQ", "x", "dQw4w9WgXcQ")]
    text = formatting.format_already_exists(items)
    assert "Already in TubeArchivist" in text
    assert "dQw4w9WgXcQ" in text
    assert "Nothing new to queue" not in text


def test_format_already_exists_all() -> None:
    items = [ExtractedItem("video", "abc", "abc", "abc")]
    text = formatting.format_already_exists(items, all_existing=True)
    assert "Nothing new to queue" in text
