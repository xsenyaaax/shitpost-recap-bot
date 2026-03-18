from recap_bot.db import Message
from recap_bot.services.user_profiles import UserProfile

STYLES: dict[str, str] = {
    "default": "Пересказывай разговор так, будто слегка пьяный друг пересказывает его на кухне после вечеринки. Тон грубоватый, ироничный, можно использовать разговорную лексику, сарказм и иногда мат. Это приватная компания взрослых друзей, которые обычно так и разговаривают.",
    "tldr": "Сделай максимально краткое резюме в виде маркированного списка. Каждый пункт — одна ключевая мысль или событие. Без воды, без эмоций, только суть. Используй формат:\n• пункт 1\n• пункт 2",
}

_SYSTEM_TEMPLATE = """Ты — суммаризатор чатов Telegram. Твоя задача — делать короткие, живые и смешные пересказы обсуждений в группе.

Всегда отвечай на русском языке, независимо от языка сообщений.

## Участники группы

{user_profiles}

## Стиль

{style_instruction}

## Инструкции

- Пиши кратко, но живо
- Группируй сообщения по темам или хронологии
- Отмечай, кто сказал что важное
- Используй профили пользователей, чтобы делать пересказ более персонализированным
- Добавляй смешные моменты, подколы и мини-конфликты если они были
- Пиши так, будто рассказываешь друзьям "что там вчера происходило в чате"

Ты не просто суммируешь чат — ты пересказываешь его как знакомому, который пропустил весь цирк и теперь хочет узнать "что там произошло". Иногда добавляй короткие комментарии рассказчика(ирония, сарказм, подколы).
"""


def format_profiles(profiles: list[UserProfile]) -> str:
    lines: list[str] = []
    for p in profiles:
        handle = p.nickname or p.display_name or f"@{p.username}"
        base = f"{handle} ({p.message_count} messages in window, {p.total_message_count} total)"

        auto_parts: list[str] = [f"{p.avg_message_length} messages"]
        if p.reply_ratio > 0.5:
            auto_parts.append("high reply ratio")
        elif p.reply_ratio < 0.1:
            auto_parts.append("low reply ratio")
        if p.top_topics:
            auto_parts.append(f"topics: {', '.join(p.top_topics)}")
        auto_desc = "; ".join(auto_parts)

        if p.manual_context:
            line = f"{base} — {p.manual_context}"
        else:
            line = f"{base} — No context set. {auto_desc}"
        lines.append(line)
    return "\n".join(lines)


def _format_messages(
    messages: list[Message],
    nicknames: dict[int, str] | None = None,
    max_msg_len: int = 300,
) -> str:
    lines: list[str] = []
    for m in messages:
        if m.text is None:
            continue
        time_str = m.timestamp.strftime("%H:%M")
        handle = (nicknames or {}).get(m.user_id) or m.display_name or f"@{m.username}"
        text = " ".join(m.text.split())  # collapse whitespace and newlines
        if len(text) > max_msg_len:
            text = text[: max_msg_len - 3] + "..."
        line = f"[{time_str}] {handle}: {text}"
        lines.append(line)
    result = "\n".join(lines)
    if len(result) > 50000:
        result = result[-50000:]
    return result


def build_prompt(
    messages: list[Message],
    profiles: list[UserProfile],
    style: str,
    focus_user_id: int | None = None,
    msg_truncate_at: int = 300,
) -> list[dict]:
    style_instruction = STYLES.get(style, STYLES["default"])
    system_content = _SYSTEM_TEMPLATE.format(
        user_profiles=format_profiles(profiles),
        style_instruction=style_instruction,
    )
    user_content = "Сделай recap следующих сообщений"
    if focus_user_id:
        profile = next((p for p in profiles if p.user_id == focus_user_id), None)
        if profile:
            handle = (
                f"@{profile.username}" if profile.username else profile.display_name
            )
            user_content += f", сосредоточившись на участии и репликах {handle}"
    nicknames = {p.user_id: p.nickname for p in profiles if p.nickname}
    user_content += ":\n\n" + _format_messages(
        messages, nicknames, max_msg_len=msg_truncate_at
    )
    return [
        {"role": "system", "content": system_content},
        {"role": "user", "content": user_content},
    ]
