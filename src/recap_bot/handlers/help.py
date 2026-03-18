from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message

router = Router(name="help")

HELP_TEXT = """*recap-bot* — пересказчик группового чата

*Команды:*
/recap 200 — Пересказ последних 200 сообщений
/recap 200 tldr — Шитпост по пунктам
/recap 200 voice — Голосовой шитпост (ElevenLabs)
/recap 200 edge — Голосовой шитпост от Микрософта (бесплатный edge-tts)
/recap 200 @alice — Фокус на шитпостинге @alice

/nick @user Имя — Задать псевдоним для recap (Будет использоваться вместо имени в пересказе)
/nick clear @user — Убрать псевдоним

/context @user <текст> — Добавить контекст о пользователе (Используется в пересказе для лучшего понимания персонажа)
/context @user — Показать текущий контекст
/context clear @user — Удалить контекст
/context list — Все контексты в чате
/stats — Статистика чата
/help — Это сообщение"""


@router.message(Command("help"))
async def handle_help(message: Message) -> None:
    await message.answer(HELP_TEXT, parse_mode="Markdown")
