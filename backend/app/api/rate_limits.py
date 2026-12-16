"""Общая проверка лимита запросов HTTP-слоя (#10, ADR-10.5) поверх интерфейса ``RateLimiter``.

Поведение — как у входа гостя #9 (ADR-9.7): превышение — 429 ``rate_limited`` с ``Retry-After``
(целые секунды, не меньше 1); исключение самого лимитера, кроме ``CancelledError``, — fail-open с
WARNING, в котором только имена классов исключений по цепочке (текст может содержать адрес Redis).
Вход #9 (``app.api.guest._check_entry_rate_limit``) переходит на этот помощник без изменения поведения.
"""

from __future__ import annotations

import logging
import math
from datetime import timedelta
from typing import Final

from fastapi import status

from app.api.errors import ErrorCode, api_error
from app.core.ratelimit import RateLimiter

logger = logging.getLogger(__name__)

NO_STORE_HEADERS: Final = {"Cache-Control": "no-store"}


async def check_rate_limit(
    limiter: RateLimiter,
    key: str,
    *,
    limit: int,
    window: timedelta,
    log_message: str,
) -> None:
    """``limit == 0`` — без лимита. Иначе ``limiter.hit(key, limit=limit, window=window)``; не разрешено →
    ``raise api_error(429, ErrorCode.RATE_LIMITED, {"Cache-Control": "no-store", "Retry-After": ...})``
    и INFO с кодом. Ошибка лимитера — WARNING ``log_message`` с ``exception_chain_names(exc)`` и
    ``extra={"component": "rate_limiter"}``, запрос пропускается."""
    if limit == 0:
        return
    try:
        result = await limiter.hit(key, limit=limit, window=window)
    except Exception as exc:  # CancelledError — BaseException, не перехватывается
        logger.warning("%s: %s", log_message, exception_chain_names(exc), extra={"component": "rate_limiter"})
        return
    if result.allowed:
        return
    retry_after = max(1, math.ceil(result.retry_after))
    logger.info("Запрос отклонён лимитом частоты", extra={"code": ErrorCode.RATE_LIMITED.value})
    raise api_error(
        status.HTTP_429_TOO_MANY_REQUESTS,
        ErrorCode.RATE_LIMITED,
        {**NO_STORE_HEADERS, "Retry-After": str(retry_after)},
    )


def exception_chain_names(exc: BaseException) -> str:
    """Имена классов по цепочке причин (``ConnectionError <- OSError``), без текста исключений;
    перенос ``app.api.guest._exception_chain_names``."""
    names: list[str] = []
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        names.append(type(current).__name__)
        current = current.__cause__ or (None if current.__suppress_context__ else current.__context__)
    return " <- ".join(names)


__all__ = ["check_rate_limit", "exception_chain_names"]
