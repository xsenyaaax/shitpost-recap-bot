from datetime import datetime, timezone

import aiosqlite
import structlog
from aiogram import F, Router
from aiogram.enums import ChatType

# from aiogram.filters import ChatTypeFilter
from aiogram.types import Message

from recap_bot.config import settings
from recap_bot.db import Message as DbMessage
from recap_bot.db import store_message

log = structlog.get_logger()

router = Router(name="listener")


def _extract_text(message: Message) -> str | None:
    if message.photo:
        return f"[photo] {message.caption}" if message.caption else "[photo]"
    if message.sticker:
        return (
            f"[sticker: {message.sticker.emoji}]"
            if message.sticker.emoji
            else "[sticker]"
        )
    if message.animation:
        return f"[GIF] {message.caption}" if message.caption else "[GIF]"
    if message.voice:
        return "[voice]"
    if message.video:
        return f"[video] {message.caption}" if message.caption else "[video]"
    if message.video_note:
        return "[video note]"
    if message.document:
        return f"[file: {message.document.file_name or 'unknown'}]"
    return message.text


def _build_db_message(message: Message) -> DbMessage | None:
    if message.new_chat_members or message.left_chat_member or message.new_chat_title:
        return None

    if message.from_user is None:
        return None

    user_id = message.from_user.id
    username = message.from_user.username
    display_name = (
        f"{message.from_user.first_name or ''} {message.from_user.last_name or ''}".strip()
        or username
        or "Unknown"
    )

    text = _extract_text(message)

    if message.forward_origin and text:
        text = f"(forwarded) {text}"

    reply_to_message_id = (
        message.reply_to_message.message_id if message.reply_to_message else None
    )
    timestamp = datetime.now(timezone.utc).replace(tzinfo=None)

    return DbMessage(
        chat_id=message.chat.id,
        message_id=message.message_id,
        user_id=user_id,
        username=username,
        display_name=display_name,
        text=text,
        reply_to_message_id=reply_to_message_id,
        timestamp=timestamp,
    )


@router.message(
    F.chat.type.in_({ChatType.GROUP, ChatType.SUPERGROUP}), ~F.text.startswith("/")
)
async def on_message(message: Message) -> None:
    try:
        db_msg = _build_db_message(message)
        if db_msg is None:
            return

        async with aiosqlite.connect(settings.db_path) as conn:
            await store_message(conn, db_msg)

        log.debug(
            "message stored",
            chat_id=message.chat.id,
            message_id=message.message_id,
            user_id=db_msg.user_id,
        )
    except Exception:
        log.exception(
            "failed to store message",
            chat_id=message.chat.id,
            message_id=message.message_id,
        )


@router.message(
    F.chat.type.in_({ChatType.GROUP, ChatType.SUPERGROUP}), ~F.text.startswith("/")
)
async def on_edited_message(message: Message) -> None:
    try:
        db_msg = _build_db_message(message)
        if db_msg is None:
            return

        async with aiosqlite.connect(settings.db_path) as conn:
            await store_message(conn, db_msg)

        log.debug(
            "edited message stored",
            chat_id=message.chat.id,
            message_id=message.message_id,
            user_id=db_msg.user_id,
        )
    except Exception:
        log.exception(
            "failed to store edited message",
            chat_id=message.chat.id,
            message_id=message.message_id,
        )
