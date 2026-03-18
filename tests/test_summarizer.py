import pytest

from recap_bot.db import get_last_messages
from recap_bot.services.summarizer import SummarizationError, SummaryResult, summarize


async def test_summarize_returns_summary_result(db_with_messages, mock_litellm):
    messages = await get_last_messages(db_with_messages, chat_id=1, limit=100)
    result = await summarize(
        chat_id=1, messages=messages, style="default", conn=db_with_messages
    )
    assert isinstance(result, SummaryResult)
    assert "Alice" in result.text
    assert result.messages_count == len(messages)


async def test_summarize_empty_messages_raises(db, mock_litellm):
    with pytest.raises(SummarizationError, match="No messages"):
        await summarize(chat_id=1, messages=[], style="default", conn=db)


async def test_summarize_invalid_style_defaults(db_with_messages, mock_litellm):
    messages = await get_last_messages(db_with_messages, chat_id=1, limit=10)
    result = await summarize(
        chat_id=1, messages=messages, style="nonexistent", conn=db_with_messages
    )
    assert isinstance(result, SummaryResult)


async def test_summarize_logs_usage(db_with_messages, mock_litellm):
    messages = await get_last_messages(db_with_messages, chat_id=1, limit=10)
    await summarize(
        chat_id=1, messages=messages, style="default", conn=db_with_messages
    )
    cursor = await db_with_messages.execute("SELECT COUNT(*) as cnt FROM usage_log")
    row = await cursor.fetchone()
    assert row["cnt"] == 1


async def test_summarize_calls_litellm_with_correct_model(
    db_with_messages, mock_litellm
):
    from recap_bot.config import settings

    messages = await get_last_messages(db_with_messages, chat_id=1, limit=10)
    await summarize(
        chat_id=1, messages=messages, style="default", conn=db_with_messages
    )
    mock_litellm.assert_called_once()
    call_kwargs = mock_litellm.call_args
    assert call_kwargs.kwargs["model"] == settings.default_model


async def test_focus_user_affects_prompt(db_with_messages, mock_litellm):
    messages = await get_last_messages(db_with_messages, chat_id=1, limit=10)
    await summarize(
        chat_id=1,
        messages=messages,
        style="default",
        focus_user_id=10,
        conn=db_with_messages,
    )
    call_kwargs = mock_litellm.call_args
    prompt_messages = call_kwargs.kwargs["messages"]
    user_content = prompt_messages[1]["content"]
    assert "@alice" in user_content


async def test_style_switching(db_with_messages, mock_litellm):
    messages = await get_last_messages(db_with_messages, chat_id=1, limit=10)
    await summarize(chat_id=1, messages=messages, style="default", conn=db_with_messages)
    call_kwargs = mock_litellm.call_args
    prompt_messages = call_kwargs.kwargs["messages"]
    system_content = prompt_messages[0]["content"]
    assert "vulgar" in system_content.lower()
