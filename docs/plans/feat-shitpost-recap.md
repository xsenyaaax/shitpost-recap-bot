# feat: recap-bot — Telegram Group Chat Summarizer

## Background & Problem

Group chats accumulate 500+ messages while you're away. Reading them all is painful. Existing Telegram summarizer bots are either paid, complex to set up, or lack personality.

**Goal**: A Telegram bot that summarizes the last N messages on demand using Google Gemini free tier. Supports user context annotations so summaries are personalized and insider-aware. Simple to deploy on any free hosting.

## Key Concepts

| Term | Meaning |
|------|---------|
| **Message store** | The Telegram Bot API has **no history endpoint**. The bot listens to all group messages and stores them in SQLite. Summarization queries pull from this store. |
| **User context** | Manual annotations about group members (e.g., "Alice is the crypto guy", "Bob posts memes"). Stored per-chat. Injected into the system prompt so the LLM writes personalized, insider-aware summaries. Anyone in the group can add/edit context. |
| **User history** | Auto-derived per-user behavioral profile from the message store: message count, active hours, frequent topics. Built from data, not manual input. Enriches the LLM prompt alongside manual context. |
| **Gemini free tier** | Google Gemini 2.0 Flash via AI Studio. Free: 15 RPM, 1M tokens/min. Bot owner gets one key from aistudio.google.com, sets as env var. No user registration needed. |
| **litellm** | Unified LLM API library. Using it even for Gemini-only keeps the door open for multi-provider support later without rewriting. |
| **aiogram** | Async-first Telegram bot framework (Python). |

## Architecture

```
┌──────────────────────────────────────────┐
│              Telegram                     │
│  Group Chat                              │
│  ┌────────────────────────────────────┐  │
│  │ messages (passively stored)        │  │
│  │ /recap 200                         │  │
│  │ /recap 500 spicy                   │  │
│  │ /context @alice crypto enthusiast  │  │
│  └───────────────┬────────────────────┘  │
└──────────────────┼───────────────────────┘
                   │
                   ▼
┌──────────────────────────────────────────┐
│           recap-bot (Python)             │
│                                          │
│  ┌──────────┐  ┌──────────┐             │
│  │ listener │  │ recap    │             │
│  │ (stores  │  │ handler  │             │
│  │ messages)│  │          │             │
│  └────┬─────┘  └────┬─────┘             │
│       │              │                   │
│       ▼              ▼                   │
│  ┌────────────────────────────────────┐  │
│  │         SQLite database            │  │
│  │  messages | user_context |         │  │
│  │  usage_log                         │  │
│  └────────────────┬───────────────────┘  │
│                   │                      │
│    ┌──────────────┴──────────────┐       │
│    │ user_profiles service       │       │
│    │ (manual context + auto      │       │
│    │  history → LLM system       │       │
│    │  prompt enrichment)         │       │
│    └──────────────┬──────────────┘       │
│                   │                      │
│            ┌──────┴───────┐              │
│            │   litellm    │              │
│            │  → Gemini    │              │
│            └──────────────┘              │
└──────────────────────────────────────────┘
```

## Commands

| Command | What it does |
|---------|-------------|
| `/recap 200` | Summarize last 200 messages |
| `/recap 500 spicy` | Summarize with a style/tone modifier |
| `/recap 200 @alice` | Summarize but focus on what @alice was involved in |
| `/context @user <text>` | Add/update context annotation (e.g., `/context @alice crypto bro, always bullish`) |
| `/context @user` | Show current context for a user |
| `/context clear @user` | Remove context for a user |
| `/context list` | Show all user contexts in this chat |
| `/help` | Usage instructions |

## User Context & History — How It Works

### Manual context (`/context`)

Anyone in the group can annotate any member:
```
/context @alice Our resident crypto expert. Posts 50 messages about Bitcoin every dip.
/context @bob The meme lord. Communicates exclusively in images and shitposts.
/context @charlie Lurker. When he speaks, it's important.
```

These annotations are stored per-chat (same user can have different context in different groups).

### Auto-derived history

On each `/recap`, the bot queries the message store to build lightweight user profiles for everyone who appears in the requested messages:

```python
@dataclass
class UserProfile:
    user_id: int
    username: str | None
    display_name: str
    message_count: int              # In the recap window
    total_message_count: int        # All-time in this chat
    manual_context: str | None      # From /context
    top_topics: list[str]           # Simple keyword extraction from recent messages
    avg_message_length: str         # "short" / "medium" / "long"
    reply_ratio: float              # How often they reply vs start new threads
```

No ML, no embeddings — just SQL aggregates + basic text analysis. Fast and cheap.

### Prompt injection

Both manual context and auto history are injected into the system prompt:

```
## Group Members
@alice (42 messages in window, 1,203 total) — Crypto expert. Posts about Bitcoin every dip. Writes long messages, often starts threads.
@bob (28 messages) — The meme lord. Short messages, high reply ratio. Lots of [sticker] and [GIF].
@charlie (3 messages) — Lurker. When he speaks, it's important. Rarely replies.
@dave (67 messages) — No context set. Very active, medium-length messages.
```

This gives the LLM context about WHO these people are, making summaries like:
> "Alice went on another Bitcoin rant (surprise) when BTC dipped 2%. Bob replied with 14 consecutive memes. Charlie actually spoke up to say the server is down — so that's probably important."

Instead of:
> "User alice discussed cryptocurrency. User bob sent several images. User charlie mentioned a server issue."

## Tech Stack

| Component | Choice | Why |
|-----------|--------|-----|
| Bot framework | **aiogram 3.x** | Async-first, modern, middleware support |
| LLM | **litellm** → Gemini 2.0 Flash | Free tier, 1M context (plenty for 500+ messages), unified API |
| Database | **SQLite** (via `aiosqlite`) | Zero infra, single file |
| Config | **Pydantic Settings** | Bot token, Gemini key, DB path, max messages |
| Deployment | **Docker** → any free platform or your own machine |

## Data Model

```sql
CREATE TABLE messages (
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

CREATE TABLE user_context (
    chat_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    username TEXT,
    display_name TEXT,
    context TEXT NOT NULL,
    set_by INTEGER NOT NULL,
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL,
    PRIMARY KEY (chat_id, user_id)
);

CREATE TABLE usage_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    chat_id INTEGER NOT NULL,
    messages_summarized INTEGER NOT NULL,
    input_tokens INTEGER,
    output_tokens INTEGER,
    model TEXT NOT NULL,
    timestamp DATETIME NOT NULL
);

CREATE INDEX idx_messages_chat_ts ON messages(chat_id, timestamp DESC);
CREATE INDEX idx_messages_chat_id ON messages(chat_id, message_id DESC);
CREATE INDEX idx_messages_user ON messages(chat_id, user_id);
```

## File Layout

```
recap-bot/
├── pyproject.toml
├── Dockerfile
├── docker-compose.yml
├── .env.example
├── src/recap_bot/
│   ├── __init__.py
│   ├── main.py                   # Entry point: init bot, register handlers, start polling
│   ├── config.py                 # Pydantic BaseSettings
│   ├── db.py                     # SQLite setup, migrations, query helpers
│   ├── handlers/
│   │   ├── __init__.py
│   │   ├── listener.py           # Stores every group message
│   │   ├── recap.py              # /recap command handler
│   │   ├── context.py            # /context commands
│   │   └── help.py               # /help
│   ├── services/
│   │   ├── __init__.py
│   │   ├── summarizer.py         # Build prompt, call litellm, return summary
│   │   └── user_profiles.py      # Build profiles from context + message history
│   └── prompts.py                # System prompt template, style variants
└── tests/
    ├── conftest.py               # In-memory SQLite, sample messages, mock litellm
    ├── test_summarizer.py
    ├── test_user_profiles.py     # Profile building from context + message stats
    └── test_handlers/
        ├── test_recap.py
        └── test_context.py
```

## Exploration Checklist

Before coding, read:

- [ ] aiogram 3.x docs: routers, handlers, middleware, filters — https://docs.aiogram.dev/en/latest/
- [ ] litellm Gemini integration — https://docs.litellm.ai/docs/providers/gemini
- [ ] litellm `completion()` docs — https://docs.litellm.ai/docs/completion/input
- [ ] aiogram message handler — how to listen to ALL messages in a group (not just commands)
- [ ] aiosqlite docs — async SQLite wrapper
- [ ] Google AI Studio — https://aistudio.google.com/ — get a free Gemini API key

## Steps

### Milestone 1 — Scaffold & Message Storage

> Goal: bot joins group, stores every message in SQLite.

- 1.1 `[NEW]` `pyproject.toml` — project setup
  - Python >=3.12, deps: `aiogram>=3.15`, `aiosqlite`, `litellm`, `pydantic-settings`
  - Entry point: `recap-bot = "recap_bot.main:main"`
  - Dev deps: `pytest`, `pytest-asyncio`, `ruff`
- 1.2 `[NEW]` `.env.example`
  ```
  BOT_TOKEN=                        # From @BotFather
  GEMINI_API_KEY=                   # From aistudio.google.com (free)
  DEFAULT_MODEL=gemini/gemini-2.0-flash
  DB_PATH=data/recap.db
  MAX_RECAP_MESSAGES=1000
  MESSAGE_RETENTION_DAYS=30
  ```
- 1.3 `[NEW]` `src/recap_bot/config.py` — Pydantic BaseSettings loading from `.env`
- 1.4 `[NEW]` `src/recap_bot/db.py` — database layer
  - `init_db()` — create tables if not exist
  - `store_message(...)` / `get_last_messages(chat_id, limit)` / `cleanup_old_messages()`
  - `get_user_stats(chat_id, user_ids) -> dict[int, UserStats]` — message count, avg length, reply ratio
  - Use `aiosqlite`
- 1.5 `[NEW]` `src/recap_bot/handlers/listener.py`
  - Listen to ALL messages in groups (not just commands)
  - Store: user info, text, reply_to, timestamp
  - Media: `[photo]`, `[sticker: emoji]`, `[GIF]`, `[voice]`; caption stored as text
- 1.6 `[NEW]` `src/recap_bot/main.py` — entry point, init bot + dispatcher, start polling
- 1.7 `[NEW]` `src/recap_bot/handlers/help.py` — `/help`

**Verification**: Bot in test group, send messages, verify `SELECT count(*) FROM messages` grows.

### Milestone 2 — User Context

> Goal: `/context` commands work, annotations stored in DB.

- 2.1 `[MOD]` `src/recap_bot/db.py` — add context CRUD
  - `set_user_context(chat_id, user_id, username, display_name, context, set_by)`
  - `get_user_context(chat_id, user_id) -> str | None`
  - `get_all_user_contexts(chat_id) -> list[UserContext]`
  - `clear_user_context(chat_id, user_id)`
- 2.2 `[NEW]` `src/recap_bot/handlers/context.py`
  - `/context @user <text>` — set/update. Parse @mention to get user_id. If user not found by mention, try by display name.
  - `/context @user` — show current context
  - `/context clear @user` — remove
  - `/context list` — show all, formatted nicely
- 2.3 Tests: `test_context.py` — set, get, update, clear, list

**Verification**: `/context @alice crypto bro` → `/context list` shows it.

### Milestone 3 — Summarization with User Profiles

> Goal: `/recap 200` produces a personalized summary enriched with user context and history.

- 3.1 `[NEW]` `src/recap_bot/services/user_profiles.py`
  - `build_profiles(chat_id, user_ids, messages) -> list[UserProfile]`
  - For each user in the message window:
    - Query manual context from `user_context` table
    - Compute stats from messages: count, avg length category, reply ratio
    - Query total all-time count from `messages` table
    - Extract top keywords (simple: split words, count frequency, skip stopwords — no ML needed)
  - Return sorted by message count (most active first)
- 3.2 `[NEW]` `src/recap_bot/prompts.py`
  - System prompt template with `{user_profiles}` and `{style}` placeholders
  - `build_prompt(messages, profiles, style) -> list[dict]` — returns litellm-compatible message list
  - Styles:
    ```python
    STYLES = {
        "default": "Summarize concisely. Group by topic. Mention who said key things. Use the user profiles to add personality.",
        "spicy": "Summarize like a gossip columnist. Be dramatic. Use what you know about each person.",
        "formal": "Meeting-minutes style. Bullet points, action items.",
        "tldr": "Max 5 bullet points. Only the essentials.",
    }
    ```
  - Format user profiles as described in "Prompt injection" section above
- 3.3 `[NEW]` `src/recap_bot/services/summarizer.py`
  - `summarize(chat_id, messages, style, focus_user_id=None) -> SummaryResult`
  - Build user profiles → build prompt → call `litellm.completion()`
  - If `focus_user_id` set (from `/recap 200 @alice`), add instruction to focus on that user
  - Handle token limits: Gemini 2.0 Flash has 1M context — unlikely to hit, but truncate if needed
  - Log to `usage_log`
- 3.4 `[NEW]` `src/recap_bot/handlers/recap.py`
  - Parse: `/recap [count] [style] [@user]`
    - `/recap 200` → 200 messages, default style
    - `/recap 500 spicy` → 500 messages, spicy style
    - `/recap 200 @alice` → 200 messages, focused on alice
    - `/recap 300 spicy @bob` → all three
  - Fetch messages from DB → call summarizer → send response
  - Show "typing..." while processing
  - Split long responses across multiple Telegram messages (4096 char limit)
  - Friendly errors: no messages stored yet, count too high, etc.
- 3.5 Tests:
  - `test_user_profiles.py`: profile building with/without manual context, keyword extraction
  - `test_summarizer.py`: prompt construction, style switching, focus user
  - `test_recap.py`: end-to-end with mocked litellm

**Verification**: Set context for a few users → send 20+ messages → `/recap 20` includes personalized descriptions → `/recap 20 spicy` changes tone → `/recap 20 @alice` focuses on alice.

### Milestone 4 — Polish & Deploy

> Goal: production-ready, deployed.

- 4.1 `[MOD]` `src/recap_bot/db.py` — scheduled cleanup (delete messages older than retention)
- 4.2 `[MOD]` `src/recap_bot/handlers/listener.py` — edge cases
  - Edited messages: update existing record
  - Forwarded messages: attribution
  - Stickers/GIFs: `[sticker: emoji]`, `[GIF]`
- 4.3 `[NEW]` `Dockerfile`
  ```dockerfile
  FROM python:3.13-slim
  WORKDIR /app
  COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
  COPY pyproject.toml uv.lock ./
  RUN uv sync --frozen --no-dev
  COPY src/ src/
  CMD ["uv", "run", "recap-bot"]
  ```
- 4.4 `[NEW]` `docker-compose.yml`
  ```yaml
  services:
    recap-bot:
      build: .
      env_file: .env
      volumes:
        - bot-data:/app/data
      restart: unless-stopped
  volumes:
    bot-data:
  ```
- 4.5 Deployment options (all free or near-free):
  - **Your machine**: `docker compose up -d` — simplest, you control everything
  - **Oracle Cloud free tier**: always-free ARM VM, full control, no credit card charges
  - **Fly.io free tier**: 3 shared VMs, persistent volumes, `fly launch`
  - **render.com free tier**: Docker deploy from GitHub, auto-deploys on push
  - No sensitive data on the platform — only a Gemini key (free, easily rotatable) and chat messages (low stakes for a shitpost group)
- 4.6 `[NEW]` `README.md` — setup guide

**Verification**: Deployed, bot live in friend group, survives restarts.

### Milestone 5 (stretch) — Future Ideas

- 5.1 **BYOK support** — users register their own API keys (Anthropic, OpenAI) for higher quality. Add encryption, key management. (See git history for the original BYOK plan if needed.)
- 5.2 **Telethon fallback** — fetch messages the bot missed while offline.
- 5.3 `/recap` with reply — "summarize everything since this message."
- 5.4 Multi-language — `/recap 200 ua` → summarize in Ukrainian.
- 5.5 Scheduled recaps — `/daily 8:00` → auto-post every morning.
- 5.6 Topic/thread scoping.
- 5.7 `/stats` — usage stats per user.
- 5.8 Auto-context — bot suggests context annotations based on message patterns ("@alice seems to talk about crypto a lot. Set context?").
- 5.9 Rate limiting — prevent spam of `/recap` (e.g., 5/hour per user).

## Work Decomposition

```
Milestone 1 (scaffold + storage)          — foundation
Milestone 2 (user context)                — depends on M1
Milestone 3 (summarization + profiles)    — depends on M1 + M2
Milestone 4 (polish + deploy)             — depends on M1-M3
Milestone 5 (stretch)                     — after v1
```

## Risks

| Risk | Mitigation |
|------|------------|
| Bot misses messages while offline | Messages sent while bot is down are lost. Document this. Stretch: Telethon backup. |
| Gemini free tier rate limited | 15 RPM is fine for a friend group. If hit, queue and retry after 60s. |
| Gemini key exposed on hosting platform | It's a free key — easy to rotate. No billing attached. Low stakes. |
| Context annotations abused (offensive) | Moderation is social — it's a friend group. Add `/context clear` for cleanup. |
| SQLite grows too large | `MESSAGE_RETENTION_DAYS` auto-cleans. 30 days of a busy group ≈ 50-100MB. |

## Done When

- [ ] Bot stores all group messages in SQLite while running
- [ ] `/context @user <text>` adds personalized annotations
- [ ] `/recap N` produces summaries enriched with user context and auto-derived profiles
- [ ] `/recap N style` changes tone (default, spicy, formal, tldr)
- [ ] `/recap N @user` focuses summary on a specific person
- [ ] Deployed and running on free hosting or your machine
- [ ] Friends are using it and the summaries reference who people actually are
