"""HTML-safe message formatting for Telegram replies."""

from __future__ import annotations

import html
from collections.abc import Iterable, Sequence
from typing import Any

from .extractor import ExtractedItem
from .ta_client import QueueResult, TAError, TaskStartResult

MAX_ITEM_LENGTH = 80
MAX_QUEUE_ITEMS = 20

_KIND_ICONS = {"video": "🎬", "playlist": "📃", "channel": "📺"}


def escape(text: object) -> str:
    return html.escape(str(text), quote=False)


def truncate(text: str, limit: int = MAX_ITEM_LENGTH) -> str:
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "…"


def format_start() -> str:
    return (
        "👋 <b>TubeArchivist Bot</b>\n\n"
        "Send me a YouTube video, playlist or channel URL (or a bare 11-character "
        "video ID) and I'll queue it for download in TubeArchivist.\n\n"
        "Use /help to see all commands."
    )


def format_help() -> str:
    return (
        "<b>Commands</b>\n"
        "/start – Show a short introduction\n"
        "/help – Show this help\n"
        "/status – Show the pending download queue\n"
        "/task &lt;id&gt; – Show the status of a TubeArchivist task\n"
        "/rescan – Rescan TubeArchivist subscriptions for missing videos\n"
        "/ping – Check the connection to TubeArchivist\n"
        "/id – Show your Telegram user ID and chat ID\n\n"
        "<b>Supported input</b>\n"
        "• Video URLs: youtube.com/watch?v=…, youtu.be/…, /shorts/…, /live/…\n"
        "• Playlist URLs: youtube.com/playlist?list=…\n"
        "• Channel URLs: youtube.com/@handle, /channel/UC…, /c/…, /user/…\n"
        "• Bare IDs: 11-character video IDs, UC… channel IDs, PL… playlist IDs\n\n"
        "You can send several links in one message; they are queued together."
    )


def format_id(user_id: int | None, chat_id: int | None) -> str:
    lines = ["🪪 <b>IDs</b>"]
    if user_id is not None:
        lines.append(f"User ID: <code>{user_id}</code>")
    if chat_id is not None:
        lines.append(f"Chat ID: <code>{chat_id}</code>")
    return "\n".join(lines)


def format_ping(data: dict[str, Any]) -> str:
    lines = ["🏓 <b>TubeArchivist is reachable.</b>"]
    version = data.get("version")
    if isinstance(version, str) and version.strip():
        lines.append(f"Version: {escape(version.strip())}")
    user = data.get("user")
    if isinstance(user, str) and user.strip():
        lines.append(f"User: {escape(user.strip())}")
    update = data.get("ta_update")
    if isinstance(update, dict) and update.get("status"):
        new_version = update.get("version")
        if isinstance(new_version, str) and new_version.strip():
            lines.append(f"Update available: {escape(new_version.strip())}")
    return "\n".join(lines)


def _format_item_lines(items: Iterable[ExtractedItem]) -> list[str]:
    lines = []
    for item in items:
        icon = _KIND_ICONS.get(item.kind, "•")
        lines.append(f"{icon} <code>{escape(truncate(item.value, 120))}</code>")
    return lines


def format_queue_success(items: Sequence[ExtractedItem], result: QueueResult) -> str:
    count = len(items)
    noun = "item" if count == 1 else "items"
    lines = [f"✅ Queued <b>{count}</b> {noun} for download."]
    if result.task_id:
        lines.append(f"Task ID: <code>{escape(result.task_id)}</code>")
    lines.append("")
    lines.extend(_format_item_lines(items))
    return "\n".join(lines)


def format_already_exists(
    items: Sequence[ExtractedItem], *, all_existing: bool = False
) -> str:
    lines = ["ℹ️ <b>Already in TubeArchivist</b> (skipped):"]
    lines.extend(_format_item_lines(items))
    if all_existing:
        lines.append("")
        lines.append("Nothing new to queue.")
    return "\n".join(lines)


def format_queue_error(items: Sequence[ExtractedItem], exc: TAError) -> str:
    count = len(items)
    noun = "item" if count == 1 else "items"
    lines = [f"❌ Failed to queue <b>{count}</b> {noun}: {escape(exc.message)}"]
    lines.append("")
    lines.extend(_format_item_lines(items))
    return "\n".join(lines)


def format_queue(items: Sequence[dict[str, Any]]) -> str:
    if not items:
        return "📥 The pending queue is empty."
    lines = [f"📥 <b>Pending queue</b> — {len(items)} item(s)"]
    for index, item in enumerate(items[:MAX_QUEUE_ITEMS], start=1):
        youtube_id = item.get("youtube_id") or item.get("id") or "unknown"
        status = item.get("status") or "unknown"
        line = (
            f"{index}. <code>{escape(truncate(str(youtube_id), 60))}</code>"
            f" — {escape(str(status))}"
        )
        title = item.get("title")
        if isinstance(title, str) and title.strip():
            line += f" — {escape(truncate(title.strip(), 60))}"
        lines.append(line)
    remaining = len(items) - MAX_QUEUE_ITEMS
    if remaining > 0:
        lines.append(f"… and {remaining} more")
    return "\n".join(lines)


def format_task(task_id: str, task: dict[str, Any]) -> str:
    status = str(task.get("status") or "UNKNOWN").upper()
    lines = [
        f"🧵 <b>Task</b> <code>{escape(task_id)}</code>",
        f"Status: <b>{escape(status)}</b>",
    ]
    name = task.get("name")
    if isinstance(name, str) and name.strip():
        lines.append(f"Name: {escape(name.strip())}")
    result = task.get("result")
    if isinstance(result, str) and result.strip():
        lines.append(f"Result: {escape(truncate(result.strip(), 300))}")
    date_done = task.get("date_done")
    if isinstance(date_done, str) and date_done.strip():
        lines.append(f"Finished: {escape(date_done.strip())}")
    if status == "FAILURE":
        traceback = task.get("traceback")
        if isinstance(traceback, str) and traceback.strip():
            last_line = traceback.strip().splitlines()[-1]
            lines.append(f"Error: {escape(truncate(last_line, 300))}")
    return "\n".join(lines)


def format_task_finished(task_id: str, task: dict[str, Any]) -> str:
    status = str(task.get("status") or "").upper()
    result = task.get("result")
    if status == "SUCCESS":
        if isinstance(result, str) and result.strip():
            return (
                f"✅ Task <code>{escape(task_id)}</code> finished: "
                f"{escape(truncate(result.strip(), 300))}"
            )
        return (
            f"✅ Task <code>{escape(task_id)}</code> finished, but nothing was added "
            "(the URL may already be queued or invalid)."
        )
    if status == "FAILURE":
        detail = ""
        traceback = task.get("traceback")
        if isinstance(traceback, str) and traceback.strip():
            last_line = traceback.strip().splitlines()[-1]
            detail = f": {escape(truncate(last_line, 300))}"
        return f"❌ Task <code>{escape(task_id)}</code> failed{detail}"
    if status == "REVOKED":
        return f"🚫 Task <code>{escape(task_id)}</code> was revoked."
    return (
        f"ℹ️ Task <code>{escape(task_id)}</code> finished with status "
        f"<b>{escape(status or 'UNKNOWN')}</b>."
    )


def format_download_finished(task_id: str, task: dict[str, Any]) -> str:
    status = str(task.get("status") or "").upper()
    result = task.get("result")
    if status == "SUCCESS":
        if isinstance(result, str) and result.strip():
            return f"⬇️ Download finished: {escape(truncate(result.strip(), 300))}"
        return (
            "⬇️ Download task finished, but nothing was downloaded "
            "(the queue may already be running or the video was skipped)."
        )
    if status == "FAILURE":
        detail = ""
        traceback = task.get("traceback")
        if isinstance(traceback, str) and traceback.strip():
            last_line = traceback.strip().splitlines()[-1]
            detail = f": {escape(truncate(last_line, 300))}"
        return f"❌ Download failed{detail}"
    if status == "REVOKED":
        return "🚫 Download task was revoked."
    return (
        f"ℹ️ Download task finished with status "
        f"<b>{escape(status or 'UNKNOWN')}</b>."
    )


def format_rescan_started(result: TaskStartResult) -> str:
    lines = ["🔄 <b>Subscription rescan started.</b>"]
    if result.task_id:
        lines.append(f"Task ID: <code>{escape(result.task_id)}</code>")
    lines.append("Missing videos will be added to the download queue.")
    return "\n".join(lines)


def format_error(exc: TAError) -> str:
    return f"❌ {escape(exc.message)}"
