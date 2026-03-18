# recap-bot

Telegram group chat summarizer. Stores all messages in SQLite, summarizes via Groq LLM, sends voice via ElevenLabs or edge-tts fallback.

## Commands

```bash
uv sync                  # install deps
uv run recap-bot         # run bot (requires .env)
uv run pytest            # tests
uvx ruff format .        # format
uvx ruff check --fix     # lint
```

## Architecture

```
src/recap_bot/
├── main.py              # bot entry point, router wiring
├── config.py            # Settings (pydantic-settings, .env)
├── db.py                # all SQLite access (aiosqlite); schema + migrations
├── prompts.py           # LLM prompt templates (STYLES dict, format_profiles)
├── handlers/
│   ├── listener.py      # stores every group message to DB
│   ├── recap.py         # /recap N [voice|edge] [@user]
│   ├── context.py       # /context — per-user notes, multi-setter
│   ├── nick.py          # /nick — display name overrides in recaps
│   └── help.py          # /help
└── services/
    ├── summarizer.py    # calls litellm → Groq, logs usage
    ├── tts.py           # ElevenLabs + edge-tts synthesis
    └── user_profiles.py # builds UserProfile list from messages + DB
```

## Key Decisions

- **Each handler opens its own aiosqlite connection per request** — no shared connection.
- **Multi-setter context** — `user_context` PK is `(chat_id, user_id, set_by)`; `get_user_context` joins all entries with `"; "`.
- **LLM**: `groq/llama-3.3-70b-versatile` via litellm. Groq free tier: 14,400 tokens/day, 6,000 TPM.
- **Groq token usage** shown in every recap footer. At ≥75% daily usage, message truncation drops from 300 → 150 chars to conserve tokens.
- **TTS priority**: ElevenLabs (`voice`) → edge-tts fallback on quota/failure. `edge` keyword forces edge-tts directly.
- **TTS quota**: ElevenLabs monthly char usage tracked in `tts_usage` table. edge-tts is free/unlimited (unofficial Microsoft endpoint).
- **Nicknames**: `/nick` overrides display name in recap transcript and LLM prompt.
- **Recap style**: single `"default"` style (vulgar/cursed), always responds in Russian.
- **Message preprocessing**: skip None-text messages, collapse whitespace, truncate long messages.

## .env

```
BOT_TOKEN=
GROQ_API_KEY=
ELEVENLABS_API_KEY=       # optional
ELEVENLABS_VOICE_ID=      # optional
DB_PATH=data/recap.db
```
