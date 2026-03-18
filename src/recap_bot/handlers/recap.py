import aiosqlite
import structlog
from aiogram import Router
from aiogram.enums import ChatAction
from aiogram.filters import Command
from aiogram.types import BufferedInputFile, Message

from recap_bot.config import settings
from recap_bot.db import (
    count_messages_since,
    find_user_by_mention,
    get_daily_token_usage,
    get_last_messages,
    get_last_recap,
    get_monthly_tts_chars,
    log_recap,
    log_tts_usage,
)
from recap_bot.services.summarizer import RateLimitError, SummarizationError, summarize
from recap_bot.services.tts import TTSError, synthesize, synthesize_edge

log = structlog.get_logger()
router = Router(name="recap")

_TG_MAX = 4096
_GROQ_DAILY_LIMIT = 14_400
_MIN_NEW_MESSAGES = 50


def _split_message(text: str, limit: int = _TG_MAX) -> list[str]:
    chunks: list[str] = []
    while text:
        if len(text) <= limit:
            chunks.append(text)
            break
        split_at = text.rfind("\n", 0, limit)
        if split_at == -1:
            split_at = limit
        chunks.append(text[:split_at])
        text = text[split_at:].lstrip("\n")
    return chunks


@router.message(Command("recap"))
async def handle_recap(message: Message) -> None:
    args_text = (
        message.text.split(maxsplit=1)[1] if len(message.text.split()) > 1 else ""
    )
    parts = args_text.split()

    count = settings.max_recap_messages
    focus_mention: str | None = None
    voice = False
    force_edge = False
    tldr = False

    idx = 0
    if parts and parts[0].isdigit():
        count = int(parts[0])
        idx = 1

    for part in parts[idx:]:
        if part.startswith("@"):
            focus_mention = part
        elif part == "voice":
            voice = True
        elif part == "edge":
            voice = True
            force_edge = True
        elif part == "tldr":
            tldr = True

    if not 1 <= count <= settings.max_recap_messages:
        await message.reply(
            f"Message count must be between 1 and {settings.max_recap_messages}."
        )
        return

    async with aiosqlite.connect(settings.db_path) as conn:
        conn.row_factory = aiosqlite.Row

        # Lazy check — block recap if not enough new messages since last one
        last_recap = await get_last_recap(conn, message.chat.id)
        if last_recap:
            new_count = await count_messages_since(
                conn, message.chat.id, last_recap.timestamp
            )
            log.info(
                "recap requested",
                chat_id=message.chat.id,
                user_id=message.from_user.id,
                new_messages_since_last=new_count,
            )
            if new_count < _MIN_NEW_MESSAGES:
                await message.bot.send_message(
                    message.chat.id,
                    f"Не ленись и почитай хотя бы {_MIN_NEW_MESSAGES} сообщений, группа должна жить",
                    reply_to_message_id=last_recap.recap_message_id,
                )
                return

        messages_list = await get_last_messages(conn, message.chat.id, count)
        if not messages_list:
            await message.reply("No messages stored yet. Start chatting!")
            return

        focus_user_id: int | None = None
        if focus_mention:
            focus_user_id = await find_user_by_mention(
                conn, message.chat.id, focus_mention
            )

        await message.bot.send_chat_action(
            chat_id=message.chat.id, action=ChatAction.TYPING
        )

        daily_used = await get_daily_token_usage(conn)
        msg_truncate_at = 150 if daily_used >= _GROQ_DAILY_LIMIT * 0.75 else 300

        log.info(
            "summarizing",
            chat_id=message.chat.id,
            user_id=message.from_user.id,
            messages=len(messages_list),
            style="tldr" if tldr and not voice else "default",
            daily_tokens=daily_used,
            truncate_at=msg_truncate_at,
        )

        style = "tldr" if tldr and not voice else "default"

        try:
            result = await summarize(
                message.chat.id,
                messages_list,
                style,
                focus_user_id,
                conn=conn,
                msg_truncate_at=msg_truncate_at,
            )
        except RateLimitError:
            log.warning(
                "groq rate limit", chat_id=message.chat.id, daily_tokens=daily_used
            )
            await message.reply(
                f"Groq rate limit reached. Used {daily_used:,}/{_GROQ_DAILY_LIMIT:,} tokens today. Try again later."
            )
            return
        except SummarizationError as e:
            log.error("summarization failed", chat_id=message.chat.id, error=str(e))
            await message.reply("Oops, something went wrong. Try again?")
            return

        log.info(
            "recap generated",
            chat_id=message.chat.id,
            user_id=message.from_user.id,
            style=style,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
        )

        if voice:
            sent_msg_id = await _send_voice(
                message, result.text, conn, daily_used, force_edge=force_edge
            )
        else:
            sent_msg_id = await _send_text(message, result.text, daily_used)

        await log_recap(
            conn,
            chat_id=message.chat.id,
            user_id=message.from_user.id,
            recap_message_id=sent_msg_id,
            messages_summarized=result.messages_count,
            style=style,
        )


async def _send_text(message: Message, text: str, daily_tokens: int) -> int:
    footer = f"\n\n📊 Groq: {daily_tokens:,}/{_GROQ_DAILY_LIMIT:,} tokens today"
    chunks = _split_message(text)
    first_msg_id: int | None = None
    for i, chunk in enumerate(chunks):
        if i == len(chunks) - 1:
            chunk += footer
        sent = await message.reply(chunk)
        if first_msg_id is None:
            first_msg_id = sent.message_id
    return first_msg_id  # type: ignore[return-value]


async def _send_voice(
    message: Message,
    text: str,
    conn: aiosqlite.Connection,
    daily_tokens: int,
    *,
    force_edge: bool = False,
) -> int:
    groq_footer = f"📊 Groq: {daily_tokens:,}/{_GROQ_DAILY_LIMIT:,} tokens today"

    elevenlabs_configured = settings.elevenlabs_api_key and settings.elevenlabs_voice_id
    if elevenlabs_configured and not force_edge:
        monthly_used = await get_monthly_tts_chars(conn)
        remaining = settings.tts_monthly_char_limit - monthly_used
        if len(text) <= remaining:
            await message.bot.send_chat_action(
                chat_id=message.chat.id, action=ChatAction.RECORD_VOICE
            )
            try:
                audio = await synthesize(text)
                await log_tts_usage(
                    conn,
                    chat_id=message.chat.id,
                    user_id=message.from_user.id,
                    chars_used=len(text),
                )
                used_after = monthly_used + len(text)
                caption = f"🎙 ElevenLabs: {used_after}/{settings.tts_monthly_char_limit} chars · {groq_footer}"
                sent = await message.reply_voice(
                    BufferedInputFile(audio, filename="recap.mp3"), caption=caption
                )
                log.info("voice sent", engine="elevenlabs", chat_id=message.chat.id)
                return sent.message_id
            except TTSError as e:
                log.warning("elevenlabs failed, trying edge-tts fallback", error=str(e))
        else:
            log.warning(
                "tts quota exceeded, trying edge-tts fallback",
                remaining=remaining,
                needed=len(text),
            )
            await message.reply(
                f"ElevenLabs quota low ({remaining} chars left). Using free voice."
            )

    await message.bot.send_chat_action(
        chat_id=message.chat.id, action=ChatAction.RECORD_VOICE
    )
    try:
        audio = await synthesize_edge(text)
        caption = f"🎙 edge-tts · {groq_footer}"
        sent = await message.reply_voice(
            BufferedInputFile(audio, filename="recap.mp3"), caption=caption
        )
        log.info("voice sent", engine="edge-tts", chat_id=message.chat.id)
        return sent.message_id
    except TTSError as e:
        log.error("edge-tts failed, falling back to text", error=str(e))
        await message.reply("Voice synthesis failed. Sending text instead.")
        return await _send_text(message, text, daily_tokens)
