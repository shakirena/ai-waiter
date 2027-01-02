"""Интерфейс модели чата (#11, ADR-11.5). Без SDK: ход (``app.ai.runner``) и тесты знают только эти типы.

Блоки ``messages``, ``system`` и ``content`` — обычные словари в формате Claude API: их же хранит
``messages.content``. Контракт потока: ``ModelStarted`` первым, затем ``ModelTextDelta`` и
``ModelToolUseStarted``, последним — ровно один ``ModelResponse``. Сбой в любой точке — ``ChatModelError``;
других исключений, кроме ``CancelledError``, реализация не пропускает.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Protocol

Block = dict[str, Any]
"""Блок содержимого или сообщение в формате Claude API (JSON-объект)."""


@dataclass(frozen=True, slots=True)
class ModelUsage:
    """Токены одного запроса. Всего на входе — сумма трёх первых полей; ``output_tokens`` включает thinking."""

    input_tokens: int = 0  # мимо кэша, после последней точки кэширования
    cache_read_tokens: int = 0
    cache_creation_tokens: int = 0
    output_tokens: int = 0


@dataclass(frozen=True, slots=True)
class ModelRequest:
    """Запрос к модели. Модель, thinking, effort и ``max_tokens`` — параметры реализации (env), не запроса."""

    system: tuple[Block, ...]
    tools: tuple[Block, ...]
    messages: tuple[Block, ...]
    allow_tools: bool = True
    """``False`` — ``tool_choice: none``: последний разрешённый шаг хода, модель обязана ответить текстом.
    ``tools`` при этом передаются без изменений: иначе пропал бы кэш префикса."""


@dataclass(frozen=True, slots=True)
class ModelStarted:
    """``message_start``: входные токены уже известны. При обрыве потока это нижняя граница расхода."""

    model: str
    request_id: str | None
    usage: ModelUsage


@dataclass(frozen=True, slots=True)
class ModelTextDelta:
    """Фрагмент текста ответа."""

    text: str


@dataclass(frozen=True, slots=True)
class ModelToolUseStarted:
    """Модель начала вызов функции; аргументов ещё нет. Имя — недоверенная строка."""

    name: str


@dataclass(frozen=True, slots=True)
class ModelResponse:
    """Ответ целиком — последнее событие потока."""

    content: tuple[Block, ...]  # все блоки без изменений, вместе с thinking и signature
    stop_reason: str | None
    usage: ModelUsage
    model: str
    request_id: str | None

    @property
    def text(self) -> str:
        """Текстовые блоки подряд, без пробелов по краям; нет текста — ``""``."""
        raise NotImplementedError

    @property
    def tool_uses(self) -> tuple[Block, ...]:
        """Блоки ``tool_use`` в порядке ответа."""
        raise NotImplementedError


ModelEvent = ModelStarted | ModelTextDelta | ModelToolUseStarted | ModelResponse


class ChatModelErrorKind(StrEnum):
    """Вид сбоя: определяет код события ``error`` гостю (ADR-11.7)."""

    UNAVAILABLE = "unavailable"  # ключ, права, модель, 400, оплата — повтор не поможет: chat_unavailable
    TRANSIENT = "transient"  # сеть, таймаут, 429, 5xx, overloaded: chat_failed


class ChatModelError(Exception):
    """Сбой запроса к модели. Текста ошибки провайдера нет: в нём может быть содержимое запроса."""

    def __init__(
        self,
        kind: ChatModelErrorKind,
        *,
        error_type: str,
        status_code: int | None = None,
        request_id: str | None = None,
    ) -> None:
        super().__init__(f"{kind.value}: {error_type}")
        self.kind = kind
        self.error_type = error_type  # type из тела ошибки API или имя класса исключения
        self.status_code = status_code
        self.request_id = request_id


class ChatModel(Protocol):
    """Модель чата. Реализации: ``AnthropicChatModel``; в тестах — сценарная подставная модель."""

    @property
    def name(self) -> str:
        """``AI_MODEL`` — ключ таблицы цен и поле лога."""
        ...

    def stream(self, request: ModelRequest) -> AbstractAsyncContextManager[AsyncIterator[ModelEvent]]:
        """Один запрос. Выход из контекста (и отмена задачи) закрывает HTTP-поток: генерация прекращается."""
        ...

    async def aclose(self) -> None:
        """Закрыть HTTP-клиент."""
        ...


__all__ = [
    "Block",
    "ChatModel",
    "ChatModelError",
    "ChatModelErrorKind",
    "ModelEvent",
    "ModelRequest",
    "ModelResponse",
    "ModelStarted",
    "ModelTextDelta",
    "ModelToolUseStarted",
    "ModelUsage",
]
