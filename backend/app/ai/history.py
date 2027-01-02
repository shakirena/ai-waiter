"""Диалог визита → ``messages`` запроса (#11, ADR-11.4).

Прошлые ходы — только текст гостя и итоговый текст бота: блоков ``tool_use``, ``tool_result`` и ``thinking``
прошлых ходов нет. Данные меню устаревают, а модель обязана брать их из функций заново (AI-1).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final

from app.ai.chat_model import Block
from app.guest.chat import HistoryTurn

INTERRUPTED_REPLY: Final = "[Ответ прерван. Корзина могла измениться, проверь её функцией cart_view.]"


def build_messages(history: Sequence[HistoryTurn], text: str) -> tuple[Block, ...]:
    """Пары «гость — бот» от старых к новым и последним — текущее сообщение гостя.

    Ход без ответа, изменивший корзину, получает ``INTERRUPTED_REPLY``. Остальные неудачные ходы в
    ``history`` не попадают (``app.guest.chat.begin_turn``)."""
    raise NotImplementedError


__all__ = ["INTERRUPTED_REPLY", "build_messages"]
