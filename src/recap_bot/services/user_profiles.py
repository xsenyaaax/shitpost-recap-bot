from collections import Counter
from dataclasses import dataclass, field

import aiosqlite

from recap_bot.db import Message, get_all_nicknames, get_user_context, get_user_stats

_STOPWORDS = {
    # English
    "the",
    "a",
    "an",
    "is",
    "are",
    "was",
    "were",
    "be",
    "do",
    "does",
    "did",
    "have",
    "has",
    "had",
    "and",
    "or",
    "but",
    "in",
    "on",
    "at",
    "to",
    "for",
    "of",
    "with",
    "from",
    "by",
    "as",
    "it",
    "this",
    "that",
    "i",
    "you",
    "we",
    "he",
    "she",
    "they",
    "not",
    "no",
    "so",
    "if",
    "my",
    "your",
    "its",
    "will",
    # Russian
    "и",
    "в",
    "на",
    "не",
    "я",
    "что",
    "это",
    "как",
    "с",
    "он",
    "она",
    "они",
    "мы",
    "вы",
    "у",
    "по",
    "к",
    "за",
    "но",
    "а",
    "из",
    "от",
    "то",
    "же",
    "его",
    "ее",
    "их",
    "для",
    "со",
    "о",
    "до",
    "нет",
    "да",
    "вот",
    "ну",
    "так",
    "если",
    "еще",
    "уже",
    "мне",
    "тут",
    "там",
    "чтобы",
    "все",
    "был",
    "была",
    "были",
    "быть",
    "при",
    "без",
    "под",
    "над",
    "через",
    "про",
    "во",
    "об",
    "бы",
    "ли",
    "ведь",
    "даже",
    "или",
    "тоже",
    "также",
    "где",
    "куда",
    "когда",
    "почему",
    "потому",
    "чем",
    "кто",
    "который",
    "которая",
    "которые",
    "которого",
    "которой",
    "меня",
    "тебя",
    "себя",
    "свой",
    "своя",
    "свои",
    "этот",
    "эта",
    "эти",
    "такой",
    "такая",
    "такие",
    "очень",
    "можно",
    "надо",
    "нужно",
    "есть",
    "будет",
    "будут",
    "буду",
    "буду",
    "сейчас",
    "просто",
    "только",
    "вот",
    "ещё",
    "уже",
    "всё",
    "всего",
    "него",
    "неё",
    "них",
}


@dataclass
class UserProfile:
    user_id: int
    username: str | None
    display_name: str
    message_count: int
    total_message_count: int
    manual_context: str | None
    nickname: str | None = None
    top_topics: list[str] = field(default_factory=list)
    avg_message_length: str = "medium"
    reply_ratio: float = 0.0


def _extract_keywords(texts: list[str], top_n: int = 5) -> list[str]:
    words: list[str] = []
    for text in texts:
        for word in text.lower().split():
            cleaned = "".join(c for c in word if c.isalnum())
            if cleaned and len(cleaned) >= 3 and cleaned not in _STOPWORDS:
                words.append(cleaned)
    counts = Counter(words)
    return [w for w, _ in counts.most_common(top_n)]


def _length_category(messages: list[Message]) -> str:
    texts = [m.text for m in messages if m.text and not m.text.startswith("[")]
    if not texts:
        return "medium"
    avg = sum(len(t) for t in texts) / len(texts)
    if avg < 50:
        return "short"
    if avg > 150:
        return "long"
    return "medium"


async def build_profiles(
    chat_id: int, messages: list[Message], conn: aiosqlite.Connection
) -> list[UserProfile]:
    user_ids = {m.user_id for m in messages}
    nicknames = await get_all_nicknames(conn, chat_id)
    profiles: list[UserProfile] = []

    for user_id in user_ids:
        user_messages = [m for m in messages if m.user_id == user_id]
        message_count = len(user_messages)
        stats = await get_user_stats(conn, chat_id, user_id)
        manual_context = await get_user_context(conn, chat_id, user_id)

        first = user_messages[0]
        top_topics = _extract_keywords([m.text for m in user_messages if m.text])
        avg_message_length = _length_category(user_messages)
        reply_count = sum(1 for m in user_messages if m.reply_to_message_id is not None)
        reply_ratio = reply_count / message_count if message_count > 0 else 0.0

        profiles.append(
            UserProfile(
                user_id=user_id,
                username=first.username,
                display_name=first.display_name,
                message_count=message_count,
                total_message_count=stats.total_message_count,
                manual_context=manual_context,
                nickname=nicknames.get(user_id),
                top_topics=top_topics,
                avg_message_length=avg_message_length,
                reply_ratio=reply_ratio,
            )
        )

    profiles.sort(key=lambda p: p.message_count, reverse=True)
    return profiles
