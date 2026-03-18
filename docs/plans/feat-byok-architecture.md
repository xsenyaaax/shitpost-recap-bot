# BYOK Architecture: Telegram User API + Interactive Menu

## Background & Problem

Group admin won't add the bot. Current architecture requires bot membership to passively listen and store messages. Need to flip to **BYOK (Bring Your Own Key)**: each user provides their Telegram User API credentials, bot fetches messages on-demand via Telethon.

Additionally: replace slash commands with **inline keyboard menus** for group selection and delivery options (send to DM or group).

## Key Concepts

| Term | Meaning |
|------|---------|
| Telegram User API | MTProto API at my.telegram.org — gives api_id + api_hash. Allows reading messages from any group the user is in |
| Telethon | Python MTProto library. Creates "sessions" that persist auth state |
| Session string | Serialized Telethon session — portable, storable in DB |
| Fernet | Symmetric encryption (AES-128-CBC + HMAC) from `cryptography` lib. Encrypt session with user passphrase |
| BYOK | Each user brings their own Telegram API credentials |
| Inline keyboard | Telegram `InlineKeyboardMarkup` — buttons inside messages, no slash commands needed |

## Approach

- Bot becomes **DM-only** for setup + recap interaction
- User authenticates once via `/start` → guided setup flow (tutorial + phone auth)
- Session stored encrypted in DB (Fernet, key derived from user passphrase via PBKDF2)
- When user wants recap: pick group from inline menu → pick options → bot decrypts session → fetches messages via Telethon → summarizes → sends to DM or group
- `messages` table dropped — no persistent storage. Stats computed from fetched window
- New `users` table caches (user_id → username, display_name) from Telethon for mention resolution
- `/stats` restricted to ADMIN_USER_ID

## Exploration Checklist

Before implementing, read:
- [ ] `src/recap_bot/db.py` — understand all tables and functions that depend on `messages` table
- [ ] `src/recap_bot/handlers/recap.py` — current flow: fetch → summarize → send
- [ ] `src/recap_bot/handlers/context.py` — mention resolution via `_resolve_mention()` + `find_user_by_mention()`
- [ ] `src/recap_bot/handlers/nick.py` — same mention resolution pattern
- [ ] `src/recap_bot/handlers/stats.py` — `_display_name()` queries messages table
- [ ] `src/recap_bot/services/user_profiles.py` — `build_profiles()` calls `get_user_stats()` which queries messages
- [ ] `src/recap_bot/services/summarizer.py` — expects `list[Message]` input, agnostic to source
- [ ] `src/recap_bot/prompts.py` — pure functions on Message dataclass, won't break
- [ ] `src/recap_bot/main.py` — router wiring order
- [ ] `src/recap_bot/config.py` — current Settings fields

## Changes

### Config
- `[MOD]` `src/recap_bot/config.py` — add `admin_user_id: int` for stats access control

### Database
- `[MOD]` `src/recap_bot/db.py`
  - Drop `messages` table from schema
  - Remove `store_message()`, `get_last_messages()`, `find_user_by_mention()`, `get_user_stats()`, `count_messages_since()`, `cleanup_old_messages()`
  - Remove `Message` dataclass (moves to new module)
  - Add `user_sessions` table: `(user_id PK, api_id INT, api_hash TEXT, encrypted_session BLOB, salt BLOB, created_at, updated_at)`
  - Add `known_users` table: `(chat_id INT, user_id INT, username TEXT, display_name TEXT, last_seen DATETIME, PK(chat_id, user_id))`
  - Add session CRUD: `store_session()`, `get_session()`, `delete_session()`, `has_session()`
  - Add known_users CRUD: `upsert_known_user()`, `get_known_user()`, `find_known_user_by_mention()`
  - Update `recap_log` functions to work without messages table
  - Keep: user_context, nicknames, usage_log, tts_usage, recap_log tables unchanged

### New: Telegram client adapter
- `[NEW]` `src/recap_bot/services/telegram_client.py`
  - `TelegramMessage` dataclass matching current `db.Message` shape (user_id, username, display_name, text, reply_to_message_id, timestamp)
  - `create_client(api_id, api_hash, session_string) -> TelegramClient`
  - `fetch_messages(client, chat_id, limit) -> list[TelegramMessage]` — adapter: Telethon Message → our TelegramMessage
  - `fetch_dialogs(client) -> list[Dialog]` — get user's groups for menu
  - `count_messages_since(client, chat_id, since_timestamp) -> int` — for throttle check
  - `resolve_user(client, chat_id, mention) -> (user_id, username, display_name) | None`

### New: Crypto module
- `[NEW]` `src/recap_bot/services/crypto.py`
  - `encrypt_session(session_string, passphrase) -> (encrypted_bytes, salt)`
  - `decrypt_session(encrypted_bytes, salt, passphrase) -> session_string`
  - Uses `cryptography.fernet.Fernet` + `PBKDF2HMAC` for key derivation

### Handlers — Setup flow
- `[NEW]` `src/recap_bot/handlers/setup.py`
  - FSM (aiogram `StatesGroup`) for multi-step auth:
    1. `/start` → welcome message + tutorial with links
    2. User sends api_id → validate, store in state
    3. User sends api_hash → store in state
    4. Bot sends Telethon auth code to user's phone → user enters code
    5. Optional 2FA password step
    6. User sets passphrase for encryption
    7. Session encrypted + stored in DB
  - `/logout` — delete stored session
  - Tutorial text with clickable link: https://my.telegram.org/apps
  - Step-by-step instructions in Russian

### Handlers — Menu-driven recap
- `[MOD]` `src/recap_bot/handlers/recap.py` — complete rewrite
  - `/recap` → shows inline keyboard with user's groups (fetched via Telethon)
  - Callback handlers for:
    1. Group selection → store in callback data
    2. Message count selection (50/100/200/500/custom)
    3. Style selection (default/tldr)
    4. Voice option (none/elevenlabs/edge-tts)
    5. Delivery: "Send here (DM)" / "Send to group"
  - On confirm: ask passphrase → decrypt session → fetch messages → summarize → deliver
  - Passphrase asked via reply in DM (message deleted after use)
  - Throttle check: count_messages_since via Telethon (not DB)
  - After send: log to recap_log, cache users to known_users

### Handlers — Context & Nick
- `[MOD]` `src/recap_bot/handlers/context.py`
  - Replace `_resolve_mention()` and messages-table queries with `find_known_user_by_mention()` from db.py
  - Fallback: if user not in known_users, try resolving via Telethon client (requires passphrase)
- `[MOD]` `src/recap_bot/handlers/nick.py`
  - Same: replace `find_user_by_mention()` with `find_known_user_by_mention()`

### Handlers — Stats & Help
- `[MOD]` `src/recap_bot/handlers/stats.py`
  - Add admin check: `if message.from_user.id != settings.admin_user_id: return`
  - Replace `_display_name()` to use `known_users` table instead of messages
- `[MOD]` `src/recap_bot/handlers/help.py`
  - Update help text for new menu-driven flow
  - Remove command descriptions for context/nick syntax (keep /start, /recap, /context, /nick, /stats, /help, /logout)

### Handlers — Listener
- `[DEL]` `src/recap_bot/handlers/listener.py` — no longer needed (no passive message storage)

### Services
- `[MOD]` `src/recap_bot/services/user_profiles.py`
  - `build_profiles()`: remove `get_user_stats()` call
  - Compute `total_message_count` from len(messages) (same as window count — no historical data)
  - `avg_length_chars`, `reply_count` already computed from message window — keep as-is
- `[MOD]` `src/recap_bot/services/summarizer.py`
  - Change `messages: list[Message]` → `messages: list[TelegramMessage]` (same shape, different import)

### Main
- `[MOD]` `src/recap_bot/main.py`
  - Remove `listener_router`
  - Add `setup_router`
  - Update bot commands list

### Dependencies
- `[MOD]` `pyproject.toml`
  - Add: `telethon`, `cryptography`
  - Keep all existing deps

### Tests
- `[MOD]` `tests/conftest.py`
  - Remove `db_with_messages` fixture (no messages table)
  - Add `telegram_messages` fixture returning list of `TelegramMessage` objects
  - Add `db_with_session` fixture for testing session CRUD
- `[MOD]` `tests/test_summarizer.py` — use `telegram_messages` fixture instead of `db_with_messages`
- `[MOD]` `tests/test_user_profiles.py` — same
- `[NEW]` `tests/test_crypto.py` — encrypt/decrypt round-trip, wrong passphrase fails
- `[NEW]` `tests/test_telegram_client.py` — adapter tests (mock Telethon)

## Steps

### Milestone 1: Foundation (crypto + DB + Telethon adapter)
These have no handler dependencies and can be built in parallel.

- 1.1 `[NEW]` `services/crypto.py` — Fernet encrypt/decrypt with PBKDF2 key derivation
  - Verify: round-trip test passes, wrong passphrase raises error
- 1.2 `[MOD]` `db.py` — add `user_sessions` + `known_users` tables, session CRUD, known_user CRUD
  - Keep old tables/functions temporarily (remove in M3)
  - Verify: `store_session` + `get_session` round-trip, `upsert_known_user` + `find_known_user_by_mention`
- 1.3 `[NEW]` `services/telegram_client.py` — Telethon wrapper: create_client, fetch_messages, fetch_dialogs, count_messages_since
  - `TelegramMessage` dataclass must match `db.Message` interface (same field names)
  - Verify: adapter converts Telethon message fields correctly (mock test)
- 1.4 `[MOD]` `config.py` — add `admin_user_id: int`
- 1.5 `[MOD]` `pyproject.toml` — add telethon, cryptography

### Milestone 2: Setup flow + Menu-driven recap
Sequential — setup must work before recap can use sessions.

- 2.1 `[NEW]` `handlers/setup.py` — FSM states: WaitApiId → WaitApiHash → WaitPhone → WaitCode → Wait2FA → WaitPassphrase → Done
  - Include tutorial message with my.telegram.org link
  - `/logout` command to delete session
  - Verify: can complete auth flow in DM, session stored encrypted in DB
- 2.2 `[MOD]` `handlers/recap.py` — full rewrite with inline keyboard flow
  - `/recap` → fetch dialogs → show group buttons
  - Callback: group selected → show count buttons (50/100/200/500)
  - Callback: count selected → show style buttons (default/tldr)
  - Callback: style selected → show voice buttons (text/voice/edge)
  - Callback: voice selected → show delivery buttons (DM/group)
  - Callback: delivery selected → ask passphrase → fetch → summarize → deliver
  - Keep throttle check (50 msg minimum) via Telethon count_messages_since
  - Log recap to recap_log, cache participant users to known_users
  - Verify: full flow works end-to-end in DM

### Milestone 3: Migrate remaining handlers + cleanup
- 3.1 `[MOD]` `handlers/context.py` — swap mention resolution to `find_known_user_by_mention()`
- 3.2 `[MOD]` `handlers/nick.py` — same swap
- 3.3 `[MOD]` `handlers/stats.py` — admin-only check, use known_users for display names
- 3.4 `[MOD]` `handlers/help.py` — update text for new flow
- 3.5 `[DEL]` `handlers/listener.py` — remove file
- 3.6 `[MOD]` `main.py` — remove listener_router, add setup_router, update bot commands
- 3.7 `[MOD]` `db.py` — remove messages table, Message dataclass, all messages-dependent functions
- 3.8 `[MOD]` `services/user_profiles.py` — remove `get_user_stats()` call, compute from window
- 3.9 `[MOD]` `services/summarizer.py` — update Message import to TelegramMessage

### Milestone 4: Tests
- 4.1 `[NEW]` `tests/test_crypto.py` — encrypt/decrypt, wrong passphrase
- 4.2 `[MOD]` `tests/conftest.py` — new fixtures, remove db_with_messages
- 4.3 `[MOD]` existing tests — adapt to new data source
- 4.4 Run full suite: `uv run pytest`, `uvx ruff check`, `uvx ruff format`

## Work Decomposition

```
Parallel: M1.1 crypto, M1.2 db, M1.3 telegram_client, M1.4 config, M1.5 pyproject
Sequential: M2.1 setup (needs M1.1 + M1.2) → M2.2 recap (needs M1.3 + M2.1)
Parallel: M3.1-M3.5 (independent handler changes, after M2 complete)
Sequential: M3.6-M3.9 (cleanup, after M3.1-M3.5)
Sequential: M4 (tests, after M3)
```

## Risks

| Risk | Mitigation |
|------|------------|
| Telethon auth flow is multi-step and can fail (wrong code, 2FA, flood wait) | Handle each error state in FSM, show clear error messages, allow retry |
| Session strings contain sensitive auth data | Encrypted at rest with Fernet + PBKDF2. Passphrase never stored. Session deleted on /logout |
| Telegram may rate-limit Telethon fetches | Add retry with backoff in telegram_client.py. Telethon handles flood waits natively |
| User's Telegram account could be flagged for API abuse | Use official api_id/api_hash from my.telegram.org (not shared credentials). Fetch only on explicit user action |
| Inline keyboard callback data has 64-byte limit | Encode selections compactly: `recap:{group_id}:{count}:{style}:{voice}:{delivery}` |

## Done When

- [ ] User can `/start` → complete setup flow → session stored encrypted
- [ ] User can `/recap` → pick group from menu → pick options → get recap in DM or group
- [ ] `/context` and `/nick` work without messages table (use known_users)
- [ ] `/stats` only accessible by admin
- [ ] `/logout` deletes session
- [ ] `listener.py` removed, `messages` table gone
- [ ] All tests pass, lint clean
- [ ] Backup of v1 exists at `shitpost-recap-bot-v1-group-mode`
