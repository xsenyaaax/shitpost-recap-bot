from aiogram import Router
from aiogram.filters import Command, CommandObject
from aiogram.types import Message
import aiosqlite
import structlog

from recap_bot.config import settings
from recap_bot.db import (
    clear_user_context,
    get_all_user_context_entries,
    get_user_context,
    set_user_context,
)

log = structlog.get_logger()
router = Router(name="context")

MAX_MESSAGE_LENGTH = 4096


async def _get_db() -> aiosqlite.Connection:
    conn = await aiosqlite.connect(settings.db_path)
    conn.row_factory = aiosqlite.Row
    return conn


def _parse_mention(message: Message) -> tuple[str | None, int | None]:
    """Return (mention_text, user_id) from the first mention entity found.

    mention_text is like "@alice"; user_id is set for text_mention entities
    where the user may lack a username.
    """
    if not message.entities:
        return None, None

    for entity in message.entities:
        if entity.type == "mention" and message.text:
            mention = message.text[entity.offset : entity.offset + entity.length]
            return mention, None
        if entity.type == "text_mention" and entity.user:
            if entity.user.username:
                return f"@{entity.user.username}", entity.user.id
            display = entity.user.full_name or str(entity.user.id)
            return f"@{display}", entity.user.id

    return None, None


async def _resolve_mention(
    mention: str, chat_id: int, conn: aiosqlite.Connection
) -> tuple[int, str | None, str] | None:
    """Resolve a mention to (user_id, username, display_name) or None."""
    bare = mention.lstrip("@")
    cursor = await conn.execute(
        """SELECT user_id, username, display_name FROM messages
        WHERE chat_id = ? AND (username = ? OR display_name = ?)
        ORDER BY timestamp DESC LIMIT 1""",
        (chat_id, bare, bare),
    )
    row = await cursor.fetchone()
    if row:
        return row["user_id"], row["username"], row["display_name"]
    return None


@router.message(Command("context"))
async def cmd_context(message: Message, command: CommandObject) -> None:
    args_text = (command.args or "").strip()

    conn = await _get_db()
    try:
        if not args_text:
            await message.answer(
                "Usage: /context @user <text> | /context list | /context clear @user"
            )
            return

        if args_text == "list" or args_text.startswith("list "):
            await _handle_list(message, conn)
        elif args_text.startswith("clear "):
            await _handle_clear(message, args_text, conn)
        else:
            await _handle_set_or_get(message, args_text, conn)
    finally:
        await conn.close()


async def _handle_list(message: Message, conn: aiosqlite.Connection) -> None:
    entries_by_user = await get_all_user_context_entries(conn, message.chat.id)
    if not entries_by_user:
        await message.answer("No contexts set in this chat yet.")
        return

    async def _resolve_name(
        user_id: int, username: str | None, display_name: str | None
    ) -> str:
        if username:
            return f"@{username}"
        if display_name:
            return display_name
        cursor = await conn.execute(
            "SELECT username, display_name FROM messages WHERE user_id = ? AND chat_id = ? ORDER BY timestamp DESC LIMIT 1",
            (user_id, message.chat.id),
        )
        row = await cursor.fetchone()
        if row:
            return (
                f"@{row['username']}"
                if row["username"]
                else (row["display_name"] or str(user_id))
            )
        return str(user_id)

    lines: list[str] = []
    for user_id, entries in sorted(
        entries_by_user.items(), key=lambda kv: (kv[1][0].display_name or "").lower()
    ):
        first = entries[0]
        name = await _resolve_name(user_id, first.username, first.display_name)
        entry_lines = []
        for entry in entries:
            setter = await _resolve_name(entry.set_by, None, None)
            entry_lines.append(f'- "{entry.context}" (by {setter})')
        lines.append(f"{name}:\n" + "\n".join(entry_lines))

    text = "\n\n".join(lines)

    if len(text) <= MAX_MESSAGE_LENGTH:
        await message.answer(text)
    else:
        while text:
            chunk = text[:MAX_MESSAGE_LENGTH]
            await message.answer(chunk)
            text = text[MAX_MESSAGE_LENGTH:]


async def _handle_clear(
    message: Message, args_text: str, conn: aiosqlite.Connection
) -> None:
    rest = args_text[len("clear ") :].strip()
    if not rest:
        await message.answer("Usage: /context clear @user")
        return

    mention, entity_user_id = _parse_mention_from_text(rest, message)

    user_id = entity_user_id

    if not user_id:
        resolved = await _resolve_mention(mention or rest, message.chat.id, conn)
        if not resolved:
            await message.answer(f"User {rest} not found in this chat.")
            return
        user_id = resolved[0]

    cleared = await clear_user_context(conn, message.chat.id, user_id)
    label = mention or rest
    if cleared:
        await message.answer(f"Cleared context for {label}.")
    else:
        await message.answer(f"No context was set for {label}.")


async def _handle_set_or_get(
    message: Message, args_text: str, conn: aiosqlite.Connection
) -> None:
    mention, entity_user_id = _parse_mention_from_text(args_text, message)

    if mention:
        after_mention = args_text[len(mention) :].strip()
    else:
        parts = args_text.split(maxsplit=1)
        mention = parts[0]
        after_mention = parts[1] if len(parts) > 1 else ""

    user_id = entity_user_id
    username: str | None = None
    display_name: str = mention.lstrip("@")

    if not user_id:
        resolved = await _resolve_mention(mention, message.chat.id, conn)
        if not resolved:
            await message.answer(f"User {mention} not found in this chat.")
            return
        user_id, username, display_name = resolved

    label = mention if mention.startswith("@") else f"@{mention}"

    if not after_mention:
        ctx = await get_user_context(conn, message.chat.id, user_id)
        if ctx:
            await message.answer(f"Context for {label}: {ctx}")
        else:
            await message.answer(f"No context set for {label}.")
    else:
        await set_user_context(
            conn,
            chat_id=message.chat.id,
            user_id=user_id,
            username=username,
            display_name=display_name,
            context=after_mention,
            set_by=message.from_user.id,
        )
        await message.answer(f"Context set for {label}.")


def _parse_mention_from_text(
    text: str, message: Message
) -> tuple[str | None, int | None]:
    """Extract mention from args text, using entities if available."""
    if message.entities:
        for entity in message.entities:
            if entity.type == "mention" and message.text:
                mention = message.text[entity.offset : entity.offset + entity.length]
                if mention.lstrip("@") in text:
                    return mention, None
            if entity.type == "text_mention" and entity.user:
                if entity.user.username:
                    return f"@{entity.user.username}", entity.user.id
                return f"@{entity.user.full_name or entity.user.id}", entity.user.id

    if text.startswith("@"):
        token = text.split()[0]
        return token, None

    return None, None
