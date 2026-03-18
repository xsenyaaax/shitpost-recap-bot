import aiosqlite
import structlog
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

log = structlog.get_logger()


@dataclass
class Message:
    chat_id: int
    message_id: int
    user_id: int
    username: str | None
    display_name: str
    text: str | None
    reply_to_message_id: int | None
    timestamp: datetime
    id: int | None = None


@dataclass
class UserContext:
    chat_id: int
    user_id: int
    username: str | None
    display_name: str | None
    context: str
    set_by: int
    created_at: datetime
    updated_at: datetime


@dataclass
class UserStats:
    message_count: int
    total_message_count: int
    avg_length_chars: float
    reply_count: int


@dataclass
class RecapLogEntry:
    chat_id: int
    user_id: int
    recap_message_id: int
    messages_summarized: int
    style: str
    timestamp: datetime
    id: int | None = None


_SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER NOT NULL,
    message_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    username TEXT,
    display_name TEXT NOT NULL,
    text TEXT,
    reply_to_message_id INTEGER,
    timestamp DATETIME NOT NULL,
    UNIQUE(chat_id, message_id)
);

CREATE TABLE IF NOT EXISTS user_context (
    chat_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    username TEXT,
    display_name TEXT,
    context TEXT NOT NULL,
    set_by INTEGER NOT NULL,
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL,
    PRIMARY KEY (chat_id, user_id, set_by)
);

CREATE TABLE IF NOT EXISTS usage_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    chat_id INTEGER NOT NULL,
    messages_summarized INTEGER NOT NULL,
    input_tokens INTEGER,
    output_tokens INTEGER,
    model TEXT NOT NULL,
    timestamp DATETIME NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_messages_chat_ts ON messages(chat_id, timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_messages_chat_id ON messages(chat_id, message_id DESC);
CREATE INDEX IF NOT EXISTS idx_messages_user ON messages(chat_id, user_id);

CREATE TABLE IF NOT EXISTS nicknames (
    chat_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    nickname TEXT NOT NULL,
    PRIMARY KEY (chat_id, user_id)
);

CREATE TABLE IF NOT EXISTS tts_usage (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    chars_used INTEGER NOT NULL,
    timestamp DATETIME NOT NULL
);

CREATE TABLE IF NOT EXISTS recap_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    recap_message_id INTEGER NOT NULL,
    messages_summarized INTEGER NOT NULL,
    style TEXT NOT NULL,
    timestamp DATETIME NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_recap_log_chat_ts ON recap_log(chat_id, timestamp DESC);
"""


async def _migrate(conn: aiosqlite.Connection) -> None:
    cursor = await conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='user_context'"
    )
    row = await cursor.fetchone()
    if row is None or "PRIMARY KEY (chat_id, user_id, set_by)" in row[0]:
        return
    # Old schema (PK on chat_id, user_id only) — migrate
    await conn.execute("ALTER TABLE user_context RENAME TO _user_context_old")
    await conn.execute("""
        CREATE TABLE user_context (
            chat_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            username TEXT,
            display_name TEXT,
            context TEXT NOT NULL,
            set_by INTEGER NOT NULL,
            created_at DATETIME NOT NULL,
            updated_at DATETIME NOT NULL,
            PRIMARY KEY (chat_id, user_id, set_by)
        )
    """)
    await conn.execute("INSERT INTO user_context SELECT * FROM _user_context_old")
    await conn.execute("DROP TABLE _user_context_old")
    await conn.commit()
    log.info("migrated user_context to multi-setter schema")


async def init_db(db_path: str) -> aiosqlite.Connection:
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = await aiosqlite.connect(db_path)
    conn.row_factory = aiosqlite.Row
    await _migrate(conn)
    await conn.executescript(_SCHEMA)
    return conn


async def store_message(conn: aiosqlite.Connection, msg: Message) -> None:
    await conn.execute(
        """INSERT OR REPLACE INTO messages
        (chat_id, message_id, user_id, username, display_name, text, reply_to_message_id, timestamp)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            msg.chat_id,
            msg.message_id,
            msg.user_id,
            msg.username,
            msg.display_name,
            msg.text,
            msg.reply_to_message_id,
            msg.timestamp.isoformat(),
        ),
    )
    await conn.commit()


async def get_last_messages(
    conn: aiosqlite.Connection, chat_id: int, limit: int
) -> list[Message]:
    cursor = await conn.execute(
        "SELECT * FROM messages WHERE chat_id = ? ORDER BY timestamp DESC LIMIT ?",
        (chat_id, limit),
    )
    rows = await cursor.fetchall()
    messages = [
        Message(
            chat_id=row["chat_id"],
            message_id=row["message_id"],
            user_id=row["user_id"],
            username=row["username"],
            display_name=row["display_name"],
            text=row["text"],
            reply_to_message_id=row["reply_to_message_id"],
            timestamp=datetime.fromisoformat(row["timestamp"]),
            id=row["id"],
        )
        for row in rows
    ]
    messages.reverse()
    return messages


async def cleanup_old_messages(conn: aiosqlite.Connection, retention_days: int) -> int:
    cutoff = (datetime.now(timezone.utc) - timedelta(days=retention_days)).replace(
        tzinfo=None
    )
    cursor = await conn.execute(
        "DELETE FROM messages WHERE timestamp < ?", (cutoff.isoformat(),)
    )
    await conn.commit()
    return cursor.rowcount


async def get_user_stats(
    conn: aiosqlite.Connection, chat_id: int, user_id: int
) -> UserStats:
    cursor = await conn.execute(
        """SELECT
            COUNT(*) as total_message_count,
            COALESCE(AVG(LENGTH(text)), 0) as avg_length_chars,
            SUM(CASE WHEN reply_to_message_id IS NOT NULL THEN 1 ELSE 0 END) as reply_count
        FROM messages WHERE chat_id = ? AND user_id = ?""",
        (chat_id, user_id),
    )
    row = await cursor.fetchone()
    return UserStats(
        message_count=row["total_message_count"],
        total_message_count=row["total_message_count"],
        avg_length_chars=row["avg_length_chars"],
        reply_count=row["reply_count"],
    )


async def find_user_by_mention(
    conn: aiosqlite.Connection, chat_id: int, mention: str
) -> int | None:
    username = mention.lstrip("@")
    cursor = await conn.execute(
        """SELECT user_id FROM messages
        WHERE chat_id = ? AND (username = ? OR display_name = ?)
        ORDER BY timestamp DESC LIMIT 1""",
        (chat_id, username, username),
    )
    row = await cursor.fetchone()
    return row["user_id"] if row else None


async def set_user_context(
    conn: aiosqlite.Connection,
    chat_id: int,
    user_id: int,
    username: str | None,
    display_name: str,
    context: str,
    set_by: int,
) -> None:
    now = datetime.now(timezone.utc).isoformat()
    await conn.execute(
        """INSERT INTO user_context (chat_id, user_id, username, display_name, context, set_by, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(chat_id, user_id) DO UPDATE SET
            context = excluded.context,
            username = excluded.username,
            display_name = excluded.display_name,
            set_by = excluded.set_by,
            updated_at = excluded.updated_at""",
        (chat_id, user_id, username, display_name, context, set_by, now, now),
    )
    await conn.commit()


async def get_user_context(
    conn: aiosqlite.Connection, chat_id: int, user_id: int
) -> str | None:
    cursor = await conn.execute(
        "SELECT context FROM user_context WHERE chat_id = ? AND user_id = ? ORDER BY updated_at",
        (chat_id, user_id),
    )
    rows = await cursor.fetchall()
    if not rows:
        return None
    return "; ".join(row["context"] for row in rows)


async def get_all_user_contexts(
    conn: aiosqlite.Connection, chat_id: int
) -> list[UserContext]:
    """Returns one UserContext per user with all entries combined. For LLM use."""
    cursor = await conn.execute(
        "SELECT * FROM user_context WHERE chat_id = ? ORDER BY user_id, updated_at",
        (chat_id,),
    )
    rows = await cursor.fetchall()
    grouped: dict[int, list] = {}
    for row in rows:
        grouped.setdefault(row["user_id"], []).append(row)
    result = []
    for entries in grouped.values():
        first = entries[0]
        result.append(
            UserContext(
                chat_id=first["chat_id"],
                user_id=first["user_id"],
                username=first["username"],
                display_name=first["display_name"],
                context="; ".join(e["context"] for e in entries),
                set_by=first["set_by"],
                created_at=datetime.fromisoformat(first["created_at"]),
                updated_at=datetime.fromisoformat(entries[-1]["updated_at"]),
            )
        )
    return sorted(result, key=lambda c: (c.display_name or "").lower())


async def get_all_user_context_entries(
    conn: aiosqlite.Connection, chat_id: int
) -> dict[int, list[UserContext]]:
    """Returns all raw entries grouped by user_id. For display use."""
    cursor = await conn.execute(
        "SELECT * FROM user_context WHERE chat_id = ? ORDER BY user_id, updated_at",
        (chat_id,),
    )
    rows = await cursor.fetchall()
    grouped: dict[int, list[UserContext]] = {}
    for row in rows:
        grouped.setdefault(row["user_id"], []).append(
            UserContext(
                chat_id=row["chat_id"],
                user_id=row["user_id"],
                username=row["username"],
                display_name=row["display_name"],
                context=row["context"],
                set_by=row["set_by"],
                created_at=datetime.fromisoformat(row["created_at"]),
                updated_at=datetime.fromisoformat(row["updated_at"]),
            )
        )
    return grouped


async def clear_user_context(
    conn: aiosqlite.Connection, chat_id: int, user_id: int
) -> bool:
    cursor = await conn.execute(
        "DELETE FROM user_context WHERE chat_id = ? AND user_id = ?",
        (chat_id, user_id),
    )
    await conn.commit()
    return cursor.rowcount > 0


async def set_nickname(
    conn: aiosqlite.Connection, chat_id: int, user_id: int, nickname: str
) -> None:
    await conn.execute(
        "INSERT INTO nicknames (chat_id, user_id, nickname) VALUES (?, ?, ?) ON CONFLICT(chat_id, user_id) DO UPDATE SET nickname = excluded.nickname",
        (chat_id, user_id, nickname),
    )
    await conn.commit()


async def get_all_nicknames(conn: aiosqlite.Connection, chat_id: int) -> dict[int, str]:
    cursor = await conn.execute(
        "SELECT user_id, nickname FROM nicknames WHERE chat_id = ?", (chat_id,)
    )
    rows = await cursor.fetchall()
    return {row["user_id"]: row["nickname"] for row in rows}


async def clear_nickname(
    conn: aiosqlite.Connection, chat_id: int, user_id: int
) -> bool:
    cursor = await conn.execute(
        "DELETE FROM nicknames WHERE chat_id = ? AND user_id = ?", (chat_id, user_id)
    )
    await conn.commit()
    return cursor.rowcount > 0


async def log_tts_usage(
    conn: aiosqlite.Connection,
    *,
    chat_id: int,
    user_id: int,
    chars_used: int,
) -> None:
    await conn.execute(
        "INSERT INTO tts_usage (chat_id, user_id, chars_used, timestamp) VALUES (?, ?, ?, ?)",
        (
            chat_id,
            user_id,
            chars_used,
            datetime.now(timezone.utc).replace(tzinfo=None).isoformat(),
        ),
    )
    await conn.commit()


async def get_daily_token_usage(conn: aiosqlite.Connection) -> int:
    today = datetime.now(timezone.utc).replace(tzinfo=None).date().isoformat()
    cursor = await conn.execute(
        "SELECT COALESCE(SUM(input_tokens + output_tokens), 0) FROM usage_log WHERE timestamp >= ?",
        (today,),
    )
    row = await cursor.fetchone()
    return int(row[0])


async def get_monthly_tts_chars(conn: aiosqlite.Connection) -> int:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    cursor = await conn.execute(
        "SELECT COALESCE(SUM(chars_used), 0) FROM tts_usage WHERE timestamp >= ?",
        (month_start.isoformat(),),
    )
    row = await cursor.fetchone()
    return int(row[0])


async def log_usage(
    conn: aiosqlite.Connection,
    *,
    user_id: int,
    chat_id: int,
    messages_summarized: int,
    input_tokens: int | None,
    output_tokens: int | None,
    model: str,
) -> None:
    await conn.execute(
        """INSERT INTO usage_log (user_id, chat_id, messages_summarized, input_tokens, output_tokens, model, timestamp)
        VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (
            user_id,
            chat_id,
            messages_summarized,
            input_tokens,
            output_tokens,
            model,
            datetime.now(timezone.utc).isoformat(),
        ),
    )
    await conn.commit()


async def log_recap(
    conn: aiosqlite.Connection,
    *,
    chat_id: int,
    user_id: int,
    recap_message_id: int,
    messages_summarized: int,
    style: str,
) -> None:
    await conn.execute(
        """INSERT INTO recap_log (chat_id, user_id, recap_message_id, messages_summarized, style, timestamp)
        VALUES (?, ?, ?, ?, ?, ?)""",
        (
            chat_id,
            user_id,
            recap_message_id,
            messages_summarized,
            style,
            datetime.now(timezone.utc).replace(tzinfo=None).isoformat(),
        ),
    )
    await conn.commit()


async def get_last_recap(
    conn: aiosqlite.Connection, chat_id: int
) -> RecapLogEntry | None:
    cursor = await conn.execute(
        "SELECT * FROM recap_log WHERE chat_id = ? ORDER BY timestamp DESC LIMIT 1",
        (chat_id,),
    )
    row = await cursor.fetchone()
    if not row:
        return None
    return RecapLogEntry(
        chat_id=row["chat_id"],
        user_id=row["user_id"],
        recap_message_id=row["recap_message_id"],
        messages_summarized=row["messages_summarized"],
        style=row["style"],
        timestamp=datetime.fromisoformat(row["timestamp"]),
        id=row["id"],
    )


async def count_messages_since(
    conn: aiosqlite.Connection, chat_id: int, since: datetime
) -> int:
    cursor = await conn.execute(
        "SELECT COUNT(*) FROM messages WHERE chat_id = ? AND timestamp > ?",
        (chat_id, since.isoformat()),
    )
    row = await cursor.fetchone()
    return int(row[0])
