from recap_bot.db import (
    clear_user_context,
    get_all_user_contexts,
    get_user_context,
    set_user_context,
)


async def test_set_and_get_context(db):
    await set_user_context(
        db,
        chat_id=1,
        user_id=10,
        username="alice",
        display_name="Alice",
        context="Loves crypto",
        set_by=99,
    )
    result = await get_user_context(db, chat_id=1, user_id=10)
    assert result == "Loves crypto"


async def test_update_context(db):
    await set_user_context(
        db,
        chat_id=1,
        user_id=10,
        username="alice",
        display_name="Alice",
        context="First context",
        set_by=99,
    )
    await set_user_context(
        db,
        chat_id=1,
        user_id=10,
        username="alice",
        display_name="Alice",
        context="Second context",
        set_by=99,
    )
    result = await get_user_context(db, chat_id=1, user_id=10)
    assert result == "Second context"


async def test_get_nonexistent_context(db):
    result = await get_user_context(db, chat_id=1, user_id=999)
    assert result is None


async def test_clear_context(db):
    await set_user_context(
        db,
        chat_id=1,
        user_id=10,
        username="alice",
        display_name="Alice",
        context="Temporary",
        set_by=99,
    )
    cleared = await clear_user_context(db, chat_id=1, user_id=10)
    assert cleared is True
    result = await get_user_context(db, chat_id=1, user_id=10)
    assert result is None


async def test_clear_nonexistent(db):
    cleared = await clear_user_context(db, chat_id=1, user_id=999)
    assert cleared is False


async def test_get_all_contexts(db):
    for uid, name in [(10, "Alice"), (20, "Bob"), (30, "Charlie")]:
        await set_user_context(
            db,
            chat_id=1,
            user_id=uid,
            username=name.lower(),
            display_name=name,
            context=f"{name}'s context",
            set_by=99,
        )
    contexts = await get_all_user_contexts(db, chat_id=1)
    assert len(contexts) == 3


async def test_get_all_empty(db):
    contexts = await get_all_user_contexts(db, chat_id=1)
    assert contexts == []


async def test_context_per_chat(db):
    await set_user_context(
        db,
        chat_id=1,
        user_id=10,
        username="alice",
        display_name="Alice",
        context="Chat 1 context",
        set_by=99,
    )
    result_chat1 = await get_user_context(db, chat_id=1, user_id=10)
    result_chat2 = await get_user_context(db, chat_id=2, user_id=10)
    assert result_chat1 == "Chat 1 context"
    assert result_chat2 is None
