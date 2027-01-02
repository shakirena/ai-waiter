"""Ход диалога (#11, ADR-11.1…11.4, ADR-11.6): отдельная asyncio-задача процесса api.

Порядок шага: запрос к модели без сессии БД → ``chat.save_step`` (проверяет, что ход ещё ``running``) → функции,
каждая в своей сессии → ``chat.save_tool_results`` → следующий запрос. Ответ модели сохраняется **до**
выполнения функций: после сбоя по нему видно, что корзина могла измениться, а ход с истёкшей арендой
функций уже не выполнит.

Обрыв SSE ход не отменяет: задача живёт в ``ChatTurnRunner``, очередь событий просто никто не читает.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Final

from app.ai.chat_model import ChatModel
from app.ai.pricing import ModelPrices
from app.ai.prompt import VenueInfo
from app.db.session import Database
from app.guest.chat import TurnStarted
from app.guest.context import GuestContext
from app.schemas.guest_chat import ChatEvent
from app.schemas.guest_menu import GuestCartOut

SHUTDOWN_GRACE_SEC: Final = 3.0
"""Сколько ``stop()`` ждёт записи ``chat_interrupted``; не успели — ход закроет аренда."""


@dataclass(frozen=True, slots=True)
class TurnConfig:
    """Параметры хода из env (ADR-11.11)."""

    max_steps: int = 6
    max_tool_calls: int = 12
    turn_timeout_sec: float = 60.0


class ChatTurnRunner:
    """Один на приложение: создаёт lifespan ``app.main``, хранит ``app.state.chat_runner``.

    ``model is None`` или ``prices is None`` — чат недоступен, история диалога работает."""

    def __init__(
        self,
        database: Database,
        *,
        model: ChatModel | None,
        prices: ModelPrices | None,
        config: TurnConfig,
    ) -> None:
        raise NotImplementedError

    @property
    def available(self) -> bool:
        """Есть модель и её цены. Остановка приложения сюда не входит (``stopping``)."""
        raise NotImplementedError

    @property
    def stopping(self) -> bool:
        """``stop()`` начат: новые ходы не принимаются (503 ``try_again``)."""
        raise NotImplementedError

    def start(self, ctx: GuestContext, venue: VenueInfo, turn: TurnStarted) -> AsyncIterator[ChatEvent]:
        """Создать задачу хода и вернуть её события: ``start`` первым, ``done`` или ``error`` последним.

        Синхронный: между COMMIT ``begin_turn`` и созданием задачи нет точки, где запрос можно отменить.
        Ссылку на задачу хранит runner. Закрытие итератора задачу не отменяет."""
        raise NotImplementedError

    async def stop(self) -> None:
        """Отменить ходы (каждый сам пишет ``chat_interrupted``), ждать не дольше ``SHUTDOWN_GRACE_SEC``, закрыть
        модель. Вызывается до ``stop_container``: записи нужна БД."""
        raise NotImplementedError

    async def _run(self, ctx: GuestContext, venue: VenueInfo, turn: TurnStarted) -> None:
        """Цикл шагов под ``asyncio.timeout(turn_timeout_sec)``. Любой исход пишет в БД и только затем
        отправляет завершающее событие; его код — фактическое состояние хода из БД (``TurnOutcome``)."""
        raise NotImplementedError

    async def _cart_mutated(self, ctx: GuestContext, turn_id: uuid.UUID, cart: GuestCartOut) -> None:
        """Единственная точка после COMMIT мутации корзины ботом: событие ``cart`` этому телефону.
        Сюда #13 подключает публикацию ``guest.cart_changed`` (DEC-019)."""
        raise NotImplementedError


__all__ = ["SHUTDOWN_GRACE_SEC", "ChatTurnRunner", "TurnConfig"]
