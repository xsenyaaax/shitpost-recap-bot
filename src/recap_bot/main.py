import asyncio
import logging

import structlog
from aiogram import Bot, Dispatcher
from aiogram.types import BotCommand

from recap_bot.config import settings
from recap_bot.db import init_db
from recap_bot.handlers.context import router as context_router
from recap_bot.handlers.help import router as help_router
from recap_bot.handlers.listener import router as listener_router
from recap_bot.handlers.nick import router as nick_router
from recap_bot.handlers.recap import router as recap_router
from recap_bot.handlers.stats import router as stats_router

log = structlog.get_logger()


def _masked_key(key: str) -> str:
    return "*" * (len(key) - 4) + key[-4:]


async def _set_commands(bot: Bot) -> None:
    await bot.set_my_commands(
        [
            BotCommand(command="recap", description="Summarize last N messages"),
            BotCommand(command="context", description="Manage user annotations"),
            BotCommand(command="help", description="Show usage"),
        ]
    )


async def _run() -> None:
    logging.basicConfig(level=logging.INFO)
    bot = Bot(token=settings.bot_token)
    dp = Dispatcher()

    conn = await init_db(settings.db_path)
    await conn.close()

    dp.include_router(help_router)
    dp.include_router(listener_router)
    dp.include_router(context_router)
    dp.include_router(nick_router)
    dp.include_router(recap_router)
    dp.include_router(stats_router)

    await _set_commands(bot)
    log.info("bot started")
    try:
        await dp.start_polling(bot)
    finally:
        await bot.session.close()


def main() -> None:
    asyncio.run(_run())
