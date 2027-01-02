"""Ход диалога в БД: таблица ``messages`` (#11, ADR-11.1…11.4). Без ИИ, HTTP и событий.

Ход — строка гостя; её признак — ``turn_status IS NOT NULL`` (не ``text``: обезличивание #23 обнуляет текст).
Остальные строки хода — ответы модели (``assistant``) и результаты функций (``user`` без ``turn_status``).
Итоговый ответ — ``assistant`` с непустым ``text``; у промежуточных шагов ``text`` — NULL.

Каждая функция записи — одна короткая транзакция и коммитит сама (DEC-007). Она начинается с блокировки строки
визита; ``created_at`` пишется как ``clock_timestamp()`` под этой блокировкой: ``now()`` — время начала
транзакции, и ждавший блокировку ход оказался бы раньше ответа, которого он ждал.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Final

from sqlalchemy.ext.asyncio import AsyncSession

from app.guest.context import GuestContext
from app.schemas.guest_chat import ChatHistoryResponse, ChatTurnError

CART_MUTATION_TOOLS: Final = frozenset({"cart_add", "cart_update", "cart_remove"})
"""Функции ИИ, меняющие корзину. Имена нужны и здесь: по сохранённым ``tool_use`` видно, мог ли прерванный ход
изменить корзину."""
TRUNCATED_STOP_REASONS: Final = frozenset({"max_tokens", "model_context_window_exceeded"})
"""``truncated`` итогового ответа — и сразу, и при повторе ``message_id`` — по ``messages.stop_reason``."""
TURN_LEASE_MARGIN_SEC: Final = 15
"""``turn_expires_at = clock_timestamp() + AI_TURN_TIMEOUT_SEC + TURN_LEASE_MARGIN_SEC``."""


@dataclass(frozen=True, slots=True)
class HistoryTurn:
    """Прошлый ход для модели. ``answer is None`` — ход не удался, но корзина могла измениться."""

    text: str
    answer: str | None


@dataclass(frozen=True, slots=True)
class TurnStarted:
    """Ход создан и зафиксирован: его обязан завершить ``finish_turn`` или ``fail_turn``."""

    turn_id: uuid.UUID  # messages.id строки гостя
    message_id: uuid.UUID
    text: str  # нормализованный
    history: tuple[HistoryTurn, ...]


@dataclass(frozen=True, slots=True)
class TurnOutcome:
    """Фактическое состояние завершённого хода в БД — для завершающего события и повтора ``message_id``."""

    message_id: uuid.UUID
    answer_id: uuid.UUID | None = None  # задан ровно при успехе
    text: str | None = None
    truncated: bool = False
    error: ChatTurnError | None = None
    cart_changed: bool = False


@dataclass(frozen=True, slots=True)
class StepRecord:
    """Ответ модели на один запрос — строка ``assistant``. При обрыве потока ``content = []``, а токены — те, что
    успели прийти."""

    content: Sequence[dict[str, Any]]
    stop_reason: str | None  # из API; None — поток оборвался
    model: str
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_creation_tokens: int
    cost_usd: Decimal
    latency_ms: int


def normalize_message(raw: str, *, max_chars: int) -> str:
    """NFC; без Cc/Cf, кроме перевода строки; пробелы внутри строки — один, пустых строк подряд — не больше одной;
    ``strip``. Пусто — ``ChatMessageEmptyError``, длиннее ``max_chars`` — ``ChatMessageTooLongError``."""
    raise NotImplementedError


async def begin_turn(
    session: AsyncSession,
    ctx: GuestContext,
    *,
    message_id: uuid.UUID,
    text: str,
    lease_sec: float,
    history_turns: int,
    visit_budget_usd: Decimal,
) -> TurnStarted | TurnOutcome:
    """T1 (ADR-11.1). ``text`` уже нормализован. Под ``cart.lock_open_visit``:

    1. ход ``running`` с истёкшей арендой → ``failed``/``chat_interrupted``;
    2. строка с этим ``client_message_id``: текст другой — ``ChatMessageConflictError``; ``running`` —
       ``ChatBusyError``; завершён — ``TurnOutcome`` без новой записи;
    3. другой ход ``running`` — ``ChatBusyError``;
    4. ходов за визит (всех, и ``failed``) ≥ ``msg_per_visit`` или ``SUM(cost_usd)`` визита ≥ бюджета (0 — без
       предела) — ``ChatLimitReachedError``;
    5. история, INSERT ``running``, ``touch_visit``, COMMIT → ``TurnStarted``.

    Шаг 1 фиксируется и при отказе на шагах 2–4. После возврата соединение свободно."""
    raise NotImplementedError


async def save_step(session: AsyncSession, ctx: GuestContext, turn_id: uuid.UUID, step: StepRecord) -> bool:
    """Промежуточный ответ модели (``text = NULL``) — до выполнения его функций. Строка пишется всегда: расход
    уже случился. ``False`` — ход больше не ``running``, функции выполнять нельзя; визит закрыт —
    ``VisitClosedError`` после COMMIT строки."""
    raise NotImplementedError


async def save_tool_results(
    session: AsyncSession, ctx: GuestContext, turn_id: uuid.UUID, results: Sequence[dict[str, Any]]
) -> bool:
    """Все ``tool_result`` шага одной строкой ``user`` с ``text = NULL``. ``False`` — ход уже не ``running``."""
    raise NotImplementedError


async def finish_turn(
    session: AsyncSession, ctx: GuestContext, turn_id: uuid.UUID, step: StepRecord, *, text: str
) -> TurnOutcome:
    """Итоговый ответ и ``turn_status = done`` одной транзакцией. Ход уже не ``running`` — ответ сохраняется только
    как расход (``text = NULL``), возвращается состояние из БД. Визит закрыт — ход ``failed``/``visit_closed``."""
    raise NotImplementedError


async def fail_turn(
    session: AsyncSession,
    ctx: GuestContext,
    turn_id: uuid.UUID,
    error: ChatTurnError,
    *,
    step: StepRecord | None = None,
) -> TurnOutcome:
    """``failed`` с кодом, если ход ещё ``running``; иначе — состояние из БД без изменений. Так обрыв на COMMIT
    ``finish_turn`` разрешается в ``done``, а не в ложную ошибку. Работает и для закрытого визита.
    ``step`` — расход неудачного запроса."""
    raise NotImplementedError


async def list_history(session: AsyncSession, ctx: GuestContext, *, available: bool) -> ChatHistoryResponse:
    """Общий диалог визита без записи и блокировки. ``running`` с истёкшей арендой показывается как
    ``failed``/``chat_interrupted``, ``busy`` при этом ``false``."""
    raise NotImplementedError


__all__ = [
    "CART_MUTATION_TOOLS",
    "TRUNCATED_STOP_REASONS",
    "TURN_LEASE_MARGIN_SEC",
    "HistoryTurn",
    "StepRecord",
    "TurnOutcome",
    "TurnStarted",
    "begin_turn",
    "fail_turn",
    "finish_turn",
    "list_history",
    "normalize_message",
    "save_step",
    "save_tool_results",
]
