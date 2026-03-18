import pytest
import pytest_asyncio
import aiosqlite
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock

from recap_bot.db import Message, _SCHEMA, store_message


@pytest_asyncio.fixture
async def db():
    """In-memory SQLite database with schema initialized."""
    conn = await aiosqlite.connect(":memory:")
    await conn.executescript(_SCHEMA)
    conn.row_factory = aiosqlite.Row
    yield conn
    await conn.close()


@pytest_asyncio.fixture
async def db_with_messages(db):
    """DB with 24 sample messages pre-inserted."""
    messages = [
        Message(
            chat_id=1,
            message_id=i,
            user_id=10 if i % 3 != 0 else 20,
            username="alice" if i % 3 != 0 else "bob",
            display_name="Alice" if i % 3 != 0 else "Bob",
            text=f"Bitcoin dipped again! Message {i}" if i % 3 != 0 else "[GIF]",
            reply_to_message_id=i - 1 if i % 4 == 0 else None,
            timestamp=datetime(2025, 3, 16, 10, i % 60),
        )
        for i in range(1, 25)
    ]
    for msg in messages:
        await store_message(db, msg)
    return db


@pytest.fixture
def mock_litellm(monkeypatch):
    """Mock litellm.acompletion to return a canned response."""
    mock_response = MagicMock()
    mock_response.choices = [MagicMock()]
    mock_response.choices[
        0
    ].message.content = "Summary: Alice talked about crypto. Bob replied with memes."
    mock_response.usage = MagicMock()
    mock_response.usage.prompt_tokens = 150
    mock_response.usage.completion_tokens = 50

    mock = AsyncMock(return_value=mock_response)
    import litellm

    monkeypatch.setattr(litellm, "acompletion", mock)
    return mock
