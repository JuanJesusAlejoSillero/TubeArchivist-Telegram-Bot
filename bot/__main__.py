"""Entry point for the TubeArchivist Telegram Bot."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import signal
import sys
import time
from pathlib import Path

from telegram import BotCommand
from telegram.ext import Application, ApplicationBuilder, CommandHandler, MessageHandler, filters

from . import __version__
from .config import Config, ConfigError
from .handlers import BotHandlers
from .ta_client import TAClient

logger = logging.getLogger("ta_bot")

HEARTBEAT_INTERVAL = 30.0

COMMANDS = [
    BotCommand("start", "Show a short introduction"),
    BotCommand("help", "Show help"),
    BotCommand("status", "Show the pending download queue"),
    BotCommand("task", "Show the status of a TubeArchivist task"),
    BotCommand("rescan", "Rescan TubeArchivist subscriptions"),
    BotCommand("ping", "Check the connection to TubeArchivist"),
    BotCommand("id", "Show your Telegram user and chat IDs"),
]


def configure_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level, logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stdout,
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


def _write_heartbeat(path: str) -> None:
    try:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(str(int(time.time())), encoding="utf-8")
    except OSError:
        logger.debug("Could not write heartbeat file %s", path, exc_info=True)


async def _heartbeat_loop(path: str) -> None:
    while True:
        _write_heartbeat(path)
        await asyncio.sleep(HEARTBEAT_INTERVAL)


def build_application(config: Config) -> Application:
    ta_client = TAClient(
        host=config.ta_host,
        token=config.ta_api_token,
        timeout=config.ta_timeout,
        verify_ssl=config.ta_verify_ssl,
    )
    handlers = BotHandlers(config, ta_client)

    builder = (
        ApplicationBuilder()
        .token(config.telegram_bot_token)
        .base_url(config.telegram_api_base_url)
        .concurrent_updates(True)
    )
    application = builder.build()
    handlers.bot = application.bot

    application.bot_data["ta_client"] = ta_client
    application.bot_data["handlers"] = handlers
    application.bot_data["heartbeat_task"] = None

    async def post_init(app: Application) -> None:
        try:
            await app.bot.set_my_commands(COMMANDS)
        except Exception:
            logger.warning("Could not register bot commands", exc_info=True)
        app.bot_data["heartbeat_task"] = asyncio.create_task(
            _heartbeat_loop(config.heartbeat_file)
        )
        _write_heartbeat(config.heartbeat_file)
        logger.info("Bot started (version %s)", __version__)

    async def post_shutdown(app: Application) -> None:
        heartbeat_task: asyncio.Task[None] | None = app.bot_data.get("heartbeat_task")
        if heartbeat_task is not None:
            heartbeat_task.cancel()
            await asyncio.gather(heartbeat_task, return_exceptions=True)
        await handlers.shutdown()
        await ta_client.close()
        logger.info("Bot stopped")

    application.post_init = post_init
    application.post_shutdown = post_shutdown

    application.add_handler(CommandHandler("start", handlers.cmd_start))
    application.add_handler(CommandHandler("help", handlers.cmd_help))
    application.add_handler(CommandHandler("status", handlers.cmd_status))
    application.add_handler(CommandHandler("task", handlers.cmd_task))
    application.add_handler(CommandHandler("rescan", handlers.cmd_rescan))
    application.add_handler(CommandHandler("ping", handlers.cmd_ping))
    application.add_handler(CommandHandler("id", handlers.cmd_id))
    application.add_handler(
        MessageHandler(
            (filters.TEXT | filters.CAPTION) & ~filters.COMMAND,
            handlers.handle_message,
        )
    )
    return application


def main() -> int:
    try:
        config = Config.from_env()
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2

    configure_logging(config.log_level)
    application = build_application(config)

    def _handle_signal(signum: int, _frame: object) -> None:
        logger.info("Received signal %s, shutting down", signum)
        application.stop_running()

    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(ValueError):
            signal.signal(sig, _handle_signal)

    application.run_polling(drop_pending_updates=config.drop_pending_updates)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
