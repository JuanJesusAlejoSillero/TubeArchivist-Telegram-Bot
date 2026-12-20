"""Telegram update handlers."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence

from telegram import Bot, LinkPreviewOptions, Message, Update
from telegram.constants import ChatAction
from telegram.ext import ContextTypes

from . import formatting
from .config import Config
from .extractor import ExtractedItem, extract_items
from .ta_client import TAClient, TAError

logger = logging.getLogger(__name__)

_TERMINAL_STATUSES = frozenset({"SUCCESS", "FAILURE", "REVOKED"})
_NO_PREVIEW = LinkPreviewOptions(is_disabled=True)


class BotHandlers:
    """Command and message handlers bound to a configuration and TA client."""

    def __init__(self, config: Config, ta_client: TAClient, bot: Bot | None = None) -> None:
        self.config = config
        self.ta_client = ta_client
        self.bot = bot
        self._follow_tasks: set[asyncio.Task[None]] = set()
        self._reported_downloads: set[str] = set()

    # ------------------------------------------------------------------ helpers

    def _is_allowed(self, update: Update) -> bool:
        user = update.effective_user
        if user is None:
            return False
        if user.id in self.config.allowed_user_ids:
            return True
        logger.warning("Ignoring update from unauthorized user %s", user.id)
        return False

    async def _reply(self, message: Message, text: str) -> None:
        await message.reply_text(
            text,
            parse_mode="HTML",
            link_preview_options=_NO_PREVIEW,
        )

    async def _typing(self, context: ContextTypes.DEFAULT_TYPE, chat_id: int) -> None:
        try:
            await context.bot.send_chat_action(chat_id=chat_id, action=ChatAction.TYPING)
        except Exception:  # pragma: no cover - best effort only
            logger.debug("Could not send typing action", exc_info=True)

    # ----------------------------------------------------------------- commands

    async def cmd_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._is_allowed(update) or update.effective_message is None:
            return
        await self._reply(update.effective_message, formatting.format_start())

    async def cmd_help(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._is_allowed(update) or update.effective_message is None:
            return
        await self._reply(update.effective_message, formatting.format_help())

    async def cmd_id(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._is_allowed(update) or update.effective_message is None:
            return
        user = update.effective_user
        chat = update.effective_chat
        await self._reply(
            update.effective_message,
            formatting.format_id(
                user.id if user else None,
                chat.id if chat else None,
            ),
        )

    async def cmd_ping(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._is_allowed(update) or update.effective_message is None:
            return
        message = update.effective_message
        await self._typing(context, message.chat_id)
        try:
            data = await self.ta_client.ping()
        except TAError as exc:
            await self._reply(message, formatting.format_error(exc))
            return
        await self._reply(message, formatting.format_ping(data))

    async def cmd_status(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._is_allowed(update) or update.effective_message is None:
            return
        message = update.effective_message
        await self._typing(context, message.chat_id)
        try:
            items = await self.ta_client.get_queue()
        except TAError as exc:
            await self._reply(message, formatting.format_error(exc))
            return
        await self._reply(message, formatting.format_queue(items))

    async def cmd_task(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._is_allowed(update) or update.effective_message is None:
            return
        message = update.effective_message
        args = context.args or []
        if not args:
            await self._reply(message, "Usage: <code>/task &lt;task_id&gt;</code>")
            return
        task_id = args[0].strip()
        await self._typing(context, message.chat_id)
        try:
            task = await self.ta_client.get_task(task_id)
        except TAError as exc:
            await self._reply(message, formatting.format_error(exc))
            return
        await self._reply(message, formatting.format_task(task_id, task))

    async def cmd_rescan(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._is_allowed(update) or update.effective_message is None:
            return
        message = update.effective_message
        await self._typing(context, message.chat_id)
        try:
            result = await self.ta_client.start_task("update_subscribed")
        except TAError as exc:
            await self._reply(message, formatting.format_error(exc))
            return
        await self._reply(message, formatting.format_rescan_started(result))
        if (
            self.config.ta_follow_task
            and result.task_id
            and self.config.ta_follow_timeout > 0
        ):
            self._start_follow_up(message.chat_id, result.task_id)

    # ------------------------------------------------------------------ messages

    async def handle_message(
        self, update: Update, context: ContextTypes.DEFAULT_TYPE
    ) -> None:
        if not self._is_allowed(update):
            return
        message = update.effective_message
        if message is None:
            return

        text = message.text or message.caption or ""
        items = extract_items(text)
        if not items:
            await self._reply(
                message,
                "🤔 I couldn't find any YouTube link or video ID in that message.\n"
                "Send a YouTube video, playlist or channel URL, or use /help.",
            )
            return

        await self._typing(context, message.chat_id)
        existing, new_items = await self._split_existing(items)
        if existing:
            await self._reply(
                message,
                formatting.format_already_exists(existing, all_existing=not new_items),
            )
        if not new_items:
            return
        chunk_size = self.config.max_urls_per_request
        for start in range(0, len(new_items), chunk_size):
            chunk = new_items[start : start + chunk_size]
            await self._queue_chunk(message, chunk)

    async def _split_existing(
        self, items: Sequence[ExtractedItem]
    ) -> tuple[list[ExtractedItem], list[ExtractedItem]]:
        existing: list[ExtractedItem] = []
        new_items: list[ExtractedItem] = []
        for item in items:
            if item.key and item.kind in {"video", "playlist", "channel"}:
                try:
                    if await self.ta_client.item_exists(item.kind, item.key):
                        existing.append(item)
                        continue
                except TAError as exc:
                    logger.info(
                        "Could not check whether %s %s exists: %s",
                        item.kind,
                        item.key,
                        exc.message,
                    )
            new_items.append(item)
        return existing, new_items

    async def _queue_chunk(self, message: Message, items: Sequence[ExtractedItem]) -> None:
        try:
            result = await self.ta_client.add_to_queue(
                [item.value for item in items],
                autostart=self.config.ta_autostart,
                flat=self.config.ta_flat,
            )
        except TAError as exc:
            await self._reply(message, formatting.format_queue_error(items, exc))
            return
        except Exception:
            logger.exception("Unexpected error while queueing items")
            await self._reply(
                message,
                "❌ Unexpected error while talking to TubeArchivist. "
                "Check the bot logs for details.",
            )
            return

        await self._reply(message, formatting.format_queue_success(items, result))

        if (
            self.config.ta_follow_task
            and result.task_id
            and self.config.ta_follow_timeout > 0
        ):
            self._start_follow_up(message.chat_id, result.task_id)

    # ------------------------------------------------------------------ follow-up

    def _start_follow_up(self, chat_id: int, task_id: str) -> None:
        task = asyncio.create_task(self._follow_task(chat_id, task_id))
        self._follow_tasks.add(task)
        task.add_done_callback(self._follow_tasks.discard)

    async def _follow_task(self, chat_id: int, task_id: str) -> None:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.config.ta_follow_timeout
        interval = self.config.ta_follow_interval
        baseline: set[str] | None = None
        if self.config.ta_follow_download:
            baseline = await self._download_task_ids()
        try:
            while True:
                await asyncio.sleep(interval)
                try:
                    task = await self.ta_client.get_task(task_id)
                except TAError as exc:
                    logger.info("Stopped following task %s: %s", task_id, exc.message)
                    return
                except asyncio.CancelledError:
                    raise
                except Exception:
                    logger.exception("Error while following task %s", task_id)
                    return

                status = str(task.get("status") or "").upper()
                if status in _TERMINAL_STATUSES:
                    await self._send_follow_up(
                        chat_id, formatting.format_task_finished(task_id, task)
                    )
                    if (
                        status == "SUCCESS"
                        and self.config.ta_follow_download
                        and baseline is not None
                    ):
                        await self._follow_download(chat_id, baseline)
                    return
                if loop.time() >= deadline:
                    await self._send_follow_up(
                        chat_id,
                        f"⏳ Task <code>{formatting.escape(task_id)}</code> is still "
                        f"<b>{formatting.escape(status or 'UNKNOWN')}</b>. "
                        f"Use <code>/task {formatting.escape(task_id)}</code> to check later.",
                    )
                    return
        except asyncio.CancelledError:
            raise

    async def _download_task_ids(self) -> set[str] | None:
        try:
            tasks = await self.ta_client.get_tasks_by_name("download_pending")
        except TAError as exc:
            logger.info("Cannot list download_pending tasks: %s", exc.message)
            return None
        except Exception:
            logger.exception("Error while listing download_pending tasks")
            return None
        return {
            str(task.get("task_id"))
            for task in tasks
            if task.get("task_id") is not None
        }

    async def _follow_download(self, chat_id: int, baseline: set[str]) -> None:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.config.ta_follow_timeout
        interval = self.config.ta_follow_interval
        while True:
            await asyncio.sleep(interval)
            try:
                tasks = await self.ta_client.get_tasks_by_name("download_pending")
            except TAError as exc:
                logger.info("Stopped following download task: %s", exc.message)
                return
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Error while following download task")
                return

            new_tasks = [
                task
                for task in tasks
                if task.get("task_id") is not None
                and str(task.get("task_id")) not in baseline
            ]
            if new_tasks:
                new_tasks.sort(key=lambda task: str(task.get("date_done") or ""))
                latest = new_tasks[-1]
                latest_id = str(latest.get("task_id"))
                status = str(latest.get("status") or "").upper()
                if status in _TERMINAL_STATUSES:
                    if latest_id not in self._reported_downloads:
                        self._reported_downloads.add(latest_id)
                        await self._send_follow_up(
                            chat_id, formatting.format_download_finished(latest_id, latest)
                        )
                    return
                await self._follow_download_task(chat_id, latest_id, deadline)
                return
            if loop.time() >= deadline:
                return

    async def _follow_download_task(
        self, chat_id: int, task_id: str, deadline: float
    ) -> None:
        loop = asyncio.get_running_loop()
        interval = self.config.ta_follow_interval
        while True:
            await asyncio.sleep(interval)
            try:
                task = await self.ta_client.get_task(task_id)
            except TAError as exc:
                logger.info("Stopped following download task %s: %s", task_id, exc.message)
                return
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Error while following download task %s", task_id)
                return

            status = str(task.get("status") or "").upper()
            if status in _TERMINAL_STATUSES:
                if task_id not in self._reported_downloads:
                    self._reported_downloads.add(task_id)
                    await self._send_follow_up(
                        chat_id, formatting.format_download_finished(task_id, task)
                    )
                return
            if loop.time() >= deadline:
                await self._send_follow_up(
                    chat_id,
                    f"⏳ Download task <code>{formatting.escape(task_id)}</code> is still "
                    f"<b>{formatting.escape(status or 'UNKNOWN')}</b>.",
                )
                return

    async def _send_follow_up(self, chat_id: int, text: str) -> None:
        if self.bot is None:
            logger.warning("No bot instance available for follow-up messages")
            return
        try:
            await self.bot.send_message(
                chat_id=chat_id,
                text=text,
                parse_mode="HTML",
                link_preview_options=_NO_PREVIEW,
            )
        except Exception:
            logger.exception("Could not send follow-up message to chat %s", chat_id)

    async def shutdown(self) -> None:
        tasks = list(self._follow_tasks)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._follow_tasks.clear()
