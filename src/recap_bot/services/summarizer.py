from dataclasses import dataclass

import aiosqlite
import litellm
import structlog

from recap_bot.config import settings
from recap_bot.db import Message, log_usage
from recap_bot.prompts import STYLES, build_prompt
from recap_bot.services.user_profiles import build_profiles

log = structlog.get_logger()


class SummarizationError(Exception):
    pass


class RateLimitError(SummarizationError):
    pass


@dataclass
class SummaryResult:
    text: str
    input_tokens: int | None
    output_tokens: int | None
    model: str
    messages_count: int


async def summarize(
    chat_id: int,
    messages: list[Message],
    style: str,
    focus_user_id: int | None = None,
    *,
    conn: aiosqlite.Connection,
    msg_truncate_at: int = 300,
) -> SummaryResult:
    if not messages:
        raise SummarizationError("No messages to summarize")
    if style not in STYLES:
        style = "default"

    profiles = await build_profiles(chat_id, messages, conn)
    prompt_messages = build_prompt(
        messages, profiles, style, focus_user_id, msg_truncate_at=msg_truncate_at
    )

    try:
        response = await litellm.acompletion(
            model=settings.default_model,
            messages=prompt_messages,
            api_key=settings.groq_api_key,
            temperature=0.7,
            max_tokens=2000,
        )
    except Exception as e:
        if isinstance(e, litellm.RateLimitError):
            log.warning("groq rate limit hit", error=str(e))
            raise RateLimitError(str(e)) from e
        log.error("llm call failed", error=str(e))
        raise SummarizationError(str(e)) from e

    try:
        text = response.choices[0].message.content
        input_tokens = response.usage.prompt_tokens if response.usage else None
        output_tokens = response.usage.completion_tokens if response.usage else None
    except (IndexError, AttributeError) as e:
        log.error("unexpected llm response format", error=str(e))
        raise SummarizationError("Unexpected response from LLM") from e

    await log_usage(
        conn,
        user_id=0,
        chat_id=chat_id,
        messages_summarized=len(messages),
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        model=settings.default_model,
    )

    return SummaryResult(
        text=text,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        model=settings.default_model,
        messages_count=len(messages),
    )
