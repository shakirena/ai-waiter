"""``ChatModel`` на Claude API (#11, ADR-11.5…11.8). Единственный модуль, которому разрешён импорт ``anthropic``
(ruff TID251, ``tests/test_import_boundaries.py``).

Стаб: зависимости ``anthropic>=2.25,<3`` в проекте ещё нет, импорт добавляет фаза разработки. Модуль
импортируется лениво и только при заданном ``ANTHROPIC_API_KEY``: без ключа SDK не загружается.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import Final, Literal

from pydantic import SecretStr

from app.ai.chat_model import ChatModelError, ModelEvent, ModelRequest

SDK_MAX_RETRIES: Final = 1

Thinking = Literal["disabled", "adaptive", "omit"]


@dataclass(frozen=True, slots=True)
class AnthropicParams:
    """Параметры модели из env (ADR-11.11). ``temperature``/``top_p``/``top_k`` не отправляются: API отвечает 400."""

    model: str
    thinking: Thinking = "disabled"  # omit — поле не отправляется
    effort: str | None = None  # None — не отправляется (Haiku 4.5 его не поддерживает)
    max_output_tokens: int = 1024  # включает thinking
    request_timeout_sec: float = 20.0  # тишина в потоке, не длительность ответа


class AnthropicChatModel:
    """Реализация ``ChatModel``."""

    def __init__(self, api_key: SecretStr, params: AnthropicParams) -> None:
        """``AsyncAnthropic(api_key=…, max_retries=SDK_MAX_RETRIES, timeout=…)``. Ключ — явно: иначе SDK ищет
        другие учётные данные машины. Логгер ``anthropic`` — не ниже WARNING."""
        raise NotImplementedError

    @property
    def name(self) -> str:
        raise NotImplementedError

    def stream(self, request: ModelRequest) -> AbstractAsyncContextManager[AsyncIterator[ModelEvent]]:
        """``client.messages.stream(...)`` с автоматическим ``cache_control`` верхнего уровня; события SDK →
        ``ModelEvent``, исключения → ``map_error``. Ответ целиком — из ``get_final_message()``."""
        raise NotImplementedError

    async def aclose(self) -> None:
        raise NotImplementedError


def map_error(exc: Exception) -> ChatModelError:
    """Исключение SDK или транспорта → ``ChatModelError`` (таблица ADR-11.7).

    Ошибка в середине потока — ``APIStatusError`` со ``status_code = 200``: вид определяет ``type``.
    Неизвестное исключение — ``TRANSIENT`` с именем класса. Текст исключения не сохраняется."""
    raise NotImplementedError


__all__ = ["SDK_MAX_RETRIES", "AnthropicChatModel", "AnthropicParams", "Thinking", "map_error"]
