"""Общая проверка лимита запросов HTTP-слоя (#10, ADR-10.5) поверх интерфейса ``RateLimiter``.

Поведение — как у входа гостя #9 (ADR-9.7): превышение — 429 ``rate_limited`` с ``Retry-After``
(целые секунды, не меньше 1); исключение самого лимитера, кроме ``CancelledError``, — fail-open с
WARNING, в котором только имена классов исключений по цепочке (текст может содержать адрес Redis).
Вход #9 (``app.api.guest._check_entry_rate_limit``) переходит на этот помощник без изменения поведения.
"""

from __future__ import annotations

from datetime import timedelta

from app.core.ratelimit import RateLimiter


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
    raise NotImplementedError


def exception_chain_names(exc: BaseException) -> str:
    """Имена классов по цепочке причин (``ConnectionError <- OSError``), без текста исключений;
    перенос ``app.api.guest._exception_chain_names``."""
    raise NotImplementedError


__all__ = ["check_rate_limit", "exception_chain_names"]
