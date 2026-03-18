from datetime import datetime

from recap_bot.db import Message, set_user_context
from recap_bot.services.user_profiles import (
    build_profiles,
    _extract_keywords,
    _length_category,
)


def _make_messages(
    user_id: int,
    username: str,
    display_name: str,
    count: int,
    text: str = "hello world test",
    reply: bool = False,
) -> list[Message]:
    return [
        Message(
            chat_id=1,
            message_id=i,
            user_id=user_id,
            username=username,
            display_name=display_name,
            text=text,
            reply_to_message_id=i - 1 if reply else None,
            timestamp=datetime(2025, 3, 16, 10, i % 60),
        )
        for i in range(1, count + 1)
    ]


async def test_build_profiles_with_manual_context(db):
    messages = _make_messages(10, "alice", "Alice", 5)
    for msg in messages:
        from recap_bot.db import store_message

        await store_message(db, msg)
    await set_user_context(
        db,
        chat_id=1,
        user_id=10,
        username="alice",
        display_name="Alice",
        context="Crypto bro, always bullish",
        set_by=99,
    )
    profiles = await build_profiles(chat_id=1, messages=messages, conn=db)
    assert len(profiles) == 1
    assert profiles[0].manual_context == "Crypto bro, always bullish"


async def test_build_profiles_without_context(db):
    messages = _make_messages(10, "alice", "Alice", 3)
    for msg in messages:
        from recap_bot.db import store_message

        await store_message(db, msg)
    profiles = await build_profiles(chat_id=1, messages=messages, conn=db)
    assert len(profiles) == 1
    assert profiles[0].manual_context is None


async def test_build_profiles_sorted_by_message_count(db_with_messages):
    from recap_bot.db import get_last_messages

    messages = await get_last_messages(db_with_messages, chat_id=1, limit=100)
    profiles = await build_profiles(chat_id=1, messages=messages, conn=db_with_messages)
    assert len(profiles) >= 2
    assert profiles[0].message_count >= profiles[1].message_count


def test_keyword_extraction_filters_stopwords():
    texts = ["the quick brown fox is a very fast animal"]
    keywords = _extract_keywords(texts)
    for sw in ["the", "is", "a"]:
        assert sw not in keywords


def test_keyword_extraction_empty_text():
    assert _extract_keywords([]) == []


def test_keyword_extraction_top_n():
    texts = ["alpha bravo charlie delta echo foxtrot golf hotel india juliet"]
    keywords = _extract_keywords(texts, top_n=5)
    assert len(keywords) <= 5


def test_length_category_short():
    messages = [
        Message(
            chat_id=1,
            message_id=i,
            user_id=10,
            username="a",
            display_name="A",
            text="hi",
            reply_to_message_id=None,
            timestamp=datetime(2025, 1, 1, 0, 0),
        )
        for i in range(5)
    ]
    assert _length_category(messages) == "short"


def test_length_category_long():
    messages = [
        Message(
            chat_id=1,
            message_id=i,
            user_id=10,
            username="a",
            display_name="A",
            text="x" * 200,
            reply_to_message_id=None,
            timestamp=datetime(2025, 1, 1, 0, 0),
        )
        for i in range(5)
    ]
    assert _length_category(messages) == "long"


def test_reply_ratio():
    messages = _make_messages(10, "alice", "Alice", 10, reply=True)
    reply_count = sum(1 for m in messages if m.reply_to_message_id is not None)
    ratio = reply_count / len(messages)
    assert ratio == 1.0


async def test_build_profiles_reply_ratio(db_with_messages):
    from recap_bot.db import get_last_messages

    messages = await get_last_messages(db_with_messages, chat_id=1, limit=100)
    profiles = await build_profiles(chat_id=1, messages=messages, conn=db_with_messages)
    for profile in profiles:
        assert 0.0 <= profile.reply_ratio <= 1.0
