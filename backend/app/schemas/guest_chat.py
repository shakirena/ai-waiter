"""Схемы чата гостя ``/api/guest/v1/chat/messages`` (#11, ``docs/arch/feature-11-ai-chat.md``).

Гостю не отдаются вызовы функций, токены, стоимость, модель и ``tenant_id``. Модуль не зависит от FastAPI и
``app.api`` (``tests/test_import_boundaries.py``).
"""

from __future__ import annotations

import uuid
from enum import StrEnum
from typing import Annotated, Final, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from app.schemas.guest_menu import GuestCartOut

CHAT_HISTORY_LIMIT: Final = 100
CHAT_TEXT_BODY_MAX: Final = 4000
"""Абсолютная граница тела; лимит заведения ``msg_max_chars`` (до 2000) проверяется после нормализации."""


class ChatTurnError(StrEnum):
    """Код события ``error`` и ``messages.turn_error``."""

    CHAT_UNAVAILABLE = "chat_unavailable"  # ключ, права, модель, 400, оплата
    CHAT_FAILED = "chat_failed"  # сеть, таймаут, 429, 5xx, пустой ответ, внутренняя ошибка
    CHAT_REFUSED = "chat_refused"  # stop_reason refusal
    CHAT_INTERRUPTED = "chat_interrupted"  # процесс остановлен или аренда хода истекла
    VISIT_CLOSED = "visit_closed"


RETRYABLE_ERRORS: Final = frozenset({ChatTurnError.CHAT_FAILED, ChatTurnError.CHAT_INTERRUPTED})
"""Повтор имеет смысл — с новым ``message_id``."""


# ---------------------------------------------------------------- запрос и история


class ChatMessageRequest(BaseModel):
    """Тело ``POST /chat/messages``. Пустой и слишком длинный после нормализации текст — не ошибка схемы, а
    422 ``chat_message_empty`` / ``chat_message_too_long`` сервиса."""

    model_config = ConfigDict(extra="forbid")

    message_id: uuid.UUID
    """Создаёт клиент; повтор того же сообщения — тот же ``message_id``, новая попытка — новый."""
    text: str = Field(max_length=CHAT_TEXT_BODY_MAX)


class ChatRole(StrEnum):
    GUEST = "guest"
    ASSISTANT = "assistant"


class ChatMessageStatus(StrEnum):
    DONE = "done"
    RUNNING = "running"
    FAILED = "failed"


class ChatMessageOut(BaseModel):
    """Сообщение истории. ``id`` — строка ``messages`` (у бота — ``answer_id`` события ``done``)."""

    id: uuid.UUID
    message_id: uuid.UUID | None
    """``client_message_id`` гостя: по нему телефон узнаёт своё сообщение; у бота — ``None``."""
    role: ChatRole
    text: str
    created_at: AwareDatetime
    status: ChatMessageStatus  # у бота всегда done
    error_code: ChatTurnError | None


class ChatHistoryResponse(BaseModel):
    """``GET /chat/messages``: общий диалог стола, последние ``CHAT_HISTORY_LIMIT`` сообщений по порядку."""

    available: bool
    busy: bool  # есть ход running с неистёкшей арендой
    messages: list[ChatMessageOut]


# ---------------------------------------------------------------- события SSE


class StatusKind(StrEnum):
    THINKING = "thinking"  # перед каждым запросом к модели
    MENU = "menu"
    CART = "cart"
    STAFF = "staff"


class StartData(BaseModel):
    message_id: uuid.UUID
    replayed: bool


class StatusData(BaseModel):
    kind: StatusKind


class DeltaData(BaseModel):
    text: str


class ResetData(BaseModel):
    """Показанный текст текущего ответа убрать."""


class CartData(BaseModel):
    cart: GuestCartOut


class HintData(BaseModel):
    """Система ничего не отправила: экран показывает, как позвать официанта или оставить отзыв."""

    kind: Literal["call_waiter", "review"]
    reason: Literal["call", "bill", "help"] | None = None
    sent: Literal[False] = False


class DoneData(BaseModel):
    message_id: uuid.UUID
    answer_id: uuid.UUID
    truncated: bool


class ErrorData(BaseModel):
    code: ChatTurnError
    retryable: bool
    cart_changed: bool  # корзина изменилась или могла измениться: перечитать GET /cart


class StartEvent(BaseModel):
    event: Literal["start"] = "start"
    data: StartData


class StatusEvent(BaseModel):
    event: Literal["status"] = "status"
    data: StatusData


class DeltaEvent(BaseModel):
    event: Literal["delta"] = "delta"
    data: DeltaData


class ResetEvent(BaseModel):
    event: Literal["reset"] = "reset"
    data: ResetData = Field(default_factory=ResetData)


class CartEvent(BaseModel):
    event: Literal["cart"] = "cart"
    data: CartData


class HintEvent(BaseModel):
    event: Literal["hint"] = "hint"
    data: HintData


class DoneEvent(BaseModel):
    event: Literal["done"] = "done"
    data: DoneData


class ErrorEvent(BaseModel):
    event: Literal["error"] = "error"
    data: ErrorData


ChatEvent = Annotated[
    StartEvent | StatusEvent | DeltaEvent | ResetEvent | CartEvent | HintEvent | DoneEvent | ErrorEvent,
    Field(discriminator="event"),
]
"""Одно событие потока: ``event:`` — поле ``event``, ``data:`` — JSON поля ``data``. ``done`` или ``error`` —
ровно одно и последнее."""


__all__ = [
    "CHAT_HISTORY_LIMIT",
    "CHAT_TEXT_BODY_MAX",
    "RETRYABLE_ERRORS",
    "CartData",
    "CartEvent",
    "ChatEvent",
    "ChatHistoryResponse",
    "ChatMessageOut",
    "ChatMessageRequest",
    "ChatMessageStatus",
    "ChatRole",
    "ChatTurnError",
    "DeltaData",
    "DeltaEvent",
    "DoneData",
    "DoneEvent",
    "ErrorData",
    "ErrorEvent",
    "HintData",
    "HintEvent",
    "ResetData",
    "ResetEvent",
    "StartData",
    "StartEvent",
    "StatusData",
    "StatusEvent",
    "StatusKind",
]
