"""Формат ошибки API ``/api/*`` (#9, ADR-9.6, DEC-015): ``{"detail": {"code": "<snake_case>"}}``.

Совместим с FastAPI ``{"detail": …}``: ``HTTPException(detail={"code": …})``. 422 валидации тела
остаётся стандартным ``{"detail": [...]}``. Текст ошибки локализует фронтенд по ``code``: язык в
ошибку не вкладывается, деталей (токена, названий, причины) нет.
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum

from fastapi import HTTPException
from pydantic import BaseModel


class ErrorCode(StrEnum):
    """Коды ошибок гостевого API (arch «API Contracts»)."""

    QR_INVALID = "qr_invalid"  # 404
    TABLE_INACTIVE = "table_inactive"  # 403
    RATE_LIMITED = "rate_limited"  # 429 + Retry-After
    TRY_AGAIN = "try_again"  # 503
    GUEST_SESSION_REQUIRED = "guest_session_required"  # 401
    GUEST_SESSION_INVALID = "guest_session_invalid"  # 401
    VISIT_CLOSED = "visit_closed"  # 401
    LANG_NOT_SUPPORTED = "lang_not_supported"  # 422
    # меню и корзина гостя (#10, ADR-10.3, ADR-10.5)
    MENU_ITEM_NOT_FOUND = "menu_item_not_found"  # 404
    MENU_ITEM_UNAVAILABLE = "menu_item_unavailable"  # 409
    CART_ITEM_NOT_FOUND = "cart_item_not_found"  # 404
    CART_QTY_LIMIT = "cart_qty_limit"  # 422
    CART_LINES_LIMIT = "cart_lines_limit"  # 422
    CART_COMMENT_TOO_LONG = "cart_comment_too_long"  # 422
    # отправка заказа (#12); первые три — с актуальной корзиной detail.cart (DEC-022)
    CART_EMPTY = "cart_empty"  # 409
    CART_HAS_UNAVAILABLE = "cart_has_unavailable"  # 409
    CART_CHANGED = "cart_changed"  # 409
    IDEMPOTENCY_KEY_CONFLICT = "idempotency_key_conflict"  # 409
    ORDER_TOTAL_LIMIT = "order_total_limit"  # 422
    # чат с ИИ (#11): ошибки до начала потока; коды события error — app.schemas.guest_chat.ChatTurnError
    CHAT_UNAVAILABLE = "chat_unavailable"  # 503
    CHAT_MESSAGE_EMPTY = "chat_message_empty"  # 422
    CHAT_MESSAGE_TOO_LONG = "chat_message_too_long"  # 422
    CHAT_MESSAGE_CONFLICT = "chat_message_conflict"  # 409
    CHAT_BUSY = "chat_busy"  # 409
    CHAT_LIMIT_REACHED = "chat_limit_reached"  # 429 без Retry-After


class ApiErrorDetail(BaseModel):
    code: ErrorCode


class ApiErrorBody(BaseModel):
    """Тело ошибки для ``responses=`` в OpenAPI."""

    detail: ApiErrorDetail


def api_error(status_code: int, code: ErrorCode, headers: Mapping[str, str] | None = None) -> HTTPException:
    """``HTTPException(status_code, detail={"code": code.value}, headers=dict(headers) if headers else None)``.

    Вызывающий делает ``raise api_error(...)``. ``Cache-Control: no-store`` к ошибкам гостевого API
    добавляет роутер (ADR-9.6: ответы ``qr_invalid`` одинаковы по коду, телу и заголовкам)."""
    return HTTPException(status_code, detail={"code": code.value}, headers=dict(headers) if headers else None)
