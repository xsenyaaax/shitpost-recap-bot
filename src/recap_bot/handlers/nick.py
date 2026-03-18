import aiosqlite
import structlog
from aiogram import Router
from aiogram.filters import Command, CommandObject
from aiogram.types import Message

from recap_bot.config import settings
from recap_bot.db import clear_nickname, find_user_by_mention, set_nickname

log = structlog.get_logger()
router = Router(name="nick")


@router.message(Command("nick"))
async def cmd_nick(message: Message, command: CommandObject) -> None:
    args_text = (command.args or "").strip()
    if not args_text:
        await message.answer("Usage: /nick @user Nickname  |  /nick clear @user")
        return

    async with aiosqlite.connect(settings.db_path) as conn:
        conn.row_factory = aiosqlite.Row

        if args_text.startswith("clear "):
            mention = args_text[len("clear ") :].strip()
            user_id = await find_user_by_mention(conn, message.chat.id, mention)
            if not user_id:
                await message.answer(f"User {mention} not found in this chat.")
                return
            await clear_nickname(conn, message.chat.id, user_id)
            await message.answer(f"Cleared nickname for {mention}.")
            return

        parts = args_text.split(maxsplit=1)
        if len(parts) < 2:
            await message.answer("Usage: /nick @user Nickname")
            return

        mention, nickname = parts[0], parts[1].strip()
        user_id = await find_user_by_mention(conn, message.chat.id, mention)
        if not user_id:
            await message.answer(f"User {mention} not found in this chat.")
            return

        await set_nickname(conn, message.chat.id, user_id, nickname)
        await message.answer(f"Nickname set: {mention} → {nickname}")
