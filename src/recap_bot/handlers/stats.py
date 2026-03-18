import aiosqlite
import structlog
from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message
from datetime import datetime, timezone

from recap_bot.config import settings

log = structlog.get_logger()
router = Router(name="stats")


async def _display_name(conn: aiosqlite.Connection, chat_id: int, user_id: int) -> str:
    cursor = await conn.execute(
        "SELECT username, display_name FROM messages WHERE user_id = ? AND chat_id = ? ORDER BY timestamp DESC LIMIT 1",
        (user_id, chat_id),
    )
    row = await cursor.fetchone()
    if row:
        return f"@{row['username']}" if row["username"] else row["display_name"]
    return str(user_id)


@router.message(Command("stats"))
async def handle_stats(message: Message) -> None:
    async with aiosqlite.connect(settings.db_path) as conn:
        conn.row_factory = aiosqlite.Row
        chat_id = message.chat.id

        # Recap counts
        cursor = await conn.execute(
            "SELECT COUNT(*) FROM recap_log WHERE chat_id = ?", (chat_id,)
        )
        total_recaps = (await cursor.fetchone())[0]

        month_start = (
            datetime.now(timezone.utc)
            .replace(day=1, hour=0, minute=0, second=0, microsecond=0, tzinfo=None)
            .isoformat()
        )
        cursor = await conn.execute(
            "SELECT COUNT(*) FROM recap_log WHERE chat_id = ? AND timestamp >= ?",
            (chat_id, month_start),
        )
        monthly_recaps = (await cursor.fetchone())[0]

        # Top recap callers
        cursor = await conn.execute(
            "SELECT user_id, COUNT(*) as cnt FROM recap_log WHERE chat_id = ? GROUP BY user_id ORDER BY cnt DESC LIMIT 3",
            (chat_id,),
        )
        top_callers = await cursor.fetchall()

        # Context entries
        cursor = await conn.execute(
            "SELECT COUNT(*) FROM user_context WHERE chat_id = ?", (chat_id,)
        )
        total_context = (await cursor.fetchone())[0]

        # Top context setters
        cursor = await conn.execute(
            "SELECT set_by, COUNT(*) as cnt FROM user_context WHERE chat_id = ? GROUP BY set_by ORDER BY cnt DESC LIMIT 3",
            (chat_id,),
        )
        top_setters = await cursor.fetchall()

        # Total messages stored
        cursor = await conn.execute(
            "SELECT COUNT(*) FROM messages WHERE chat_id = ?", (chat_id,)
        )
        total_messages = (await cursor.fetchone())[0]

        lines = [
            "📊 *Статистика чата*\n",
            f"💬 Сообщений в базе: {total_messages:,}",
            f"🔁 Рекапов всего: {total_recaps} (в этом месяце: {monthly_recaps})",
        ]

        if top_callers:
            caller_lines = []
            for row in top_callers:
                name = await _display_name(conn, chat_id, row["user_id"])
                caller_lines.append(f"  • {name} — {row['cnt']}")
            lines.append("🏆 Топ по рекапам:\n" + "\n".join(caller_lines))

        lines.append(f"📝 Контекстов установлено: {total_context}")

        if top_setters:
            setter_lines = []
            for row in top_setters:
                name = await _display_name(conn, chat_id, row["set_by"])
                setter_lines.append(f"  • {name} — {row['cnt']}")
            lines.append("✍️ Топ по контексту:\n" + "\n".join(setter_lines))

        await message.reply("\n".join(lines), parse_mode="Markdown")
