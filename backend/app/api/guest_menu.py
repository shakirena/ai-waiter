"""Меню и корзина гостя ``/api/guest/v1`` (#10, ADR-10.1…10.6; ТЗ FR-3, FR-5, FR-15, NFR-4).

- ``GET /menu`` — меню по категориям с ценой по тарифу стола;
- ``GET /menu/items/{item_id}`` — карточка позиции (описание, состав, аллергены);
- ``GET /cart`` — корзина визита;
- ``POST /cart/items``, ``PATCH /cart/items/{line_id}``, ``DELETE /cart/items/{line_id}``, ``DELETE /cart`` —
  изменения корзины; ответ — полная корзина.

Маршруты — на ``GuestRoute`` (#9): ``Cache-Control: no-store`` на всех ответах и 503 ``try_again`` при
недоступной БД. Гость — только из ``CurrentGuest``: ``tenant_id``, стол, тариф и визит из клиента не
принимаются. 401 отдаёт только ``current_guest`` (коды #9); доменные ошибки — 404/409/422, никогда 401,
кроме ``visit_closed`` при закрытии визита между проверкой сессии и блокировкой (arch «Влияние на тихий
повторный вход»). Роутер подключает ``create_app`` (``app.include_router(guest_menu.router)``) — developer.
"""

from __future__ import annotations

import logging
import uuid
from datetime import timedelta
from typing import Annotated, Final

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.deps import SessionDep, get_rate_limiter
from app.api.errors import ApiErrorBody, ErrorCode, api_error
from app.api.guest import NO_STORE_HEADERS, GuestRoute
from app.api.guest_auth import CurrentGuest
from app.api.rate_limits import check_rate_limit
from app.core.ratelimit import RateLimiter, rate_key
from app.guest import cart, menu
from app.guest.errors import (
    CartCommentTooLongError,
    CartLineNotFoundError,
    CartLinesLimitError,
    CartQtyLimitError,
    GuestError,
    MenuItemNotFoundError,
    MenuItemUnavailableError,
    VisitClosedError,
)
from app.schemas.guest_menu import (
    CartAddRequest,
    CartUpdateRequest,
    GuestCartOut,
    GuestDishOut,
    GuestMenuResponse,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/guest/v1", tags=["guest"], route_class=GuestRoute)

CART_RATE_SCOPE: Final = "guest_cart"
CART_RATE_WINDOW: Final = timedelta(seconds=60)

RateLimiterDep = Annotated[RateLimiter, Depends(get_rate_limiter)]

# Доменное исключение → (HTTP-статус, код ошибки) (ADR-10.3, ADR-10.5; app/guest/errors.py).
DOMAIN_ERRORS: Final[dict[type[GuestError], tuple[int, ErrorCode]]] = {
    MenuItemNotFoundError: (status.HTTP_404_NOT_FOUND, ErrorCode.MENU_ITEM_NOT_FOUND),
    MenuItemUnavailableError: (status.HTTP_409_CONFLICT, ErrorCode.MENU_ITEM_UNAVAILABLE),
    CartLineNotFoundError: (status.HTTP_404_NOT_FOUND, ErrorCode.CART_ITEM_NOT_FOUND),
    CartQtyLimitError: (status.HTTP_422_UNPROCESSABLE_CONTENT, ErrorCode.CART_QTY_LIMIT),
    CartLinesLimitError: (status.HTTP_422_UNPROCESSABLE_CONTENT, ErrorCode.CART_LINES_LIMIT),
    CartCommentTooLongError: (status.HTTP_422_UNPROCESSABLE_CONTENT, ErrorCode.CART_COMMENT_TOO_LONG),
    VisitClosedError: (status.HTTP_401_UNAUTHORIZED, ErrorCode.VISIT_CLOSED),
}

_SESSION_ERRORS: Final[dict[int | str, dict[str, object]]] = {
    status.HTTP_401_UNAUTHORIZED: {
        "model": ApiErrorBody,
        "description": "guest_session_required | guest_session_invalid | visit_closed",
    },
    status.HTTP_503_SERVICE_UNAVAILABLE: {"model": ApiErrorBody, "description": "try_again"},
}
# 422 не переопределяется моделью: иначе OpenAPI потеряет схему ошибки валидации тела (как #9);
# 422 cart_* имеют тело ApiErrorBody.
_MUTATION_ERRORS: Final[dict[int | str, dict[str, object]]] = {
    **_SESSION_ERRORS,
    status.HTTP_429_TOO_MANY_REQUESTS: {"model": ApiErrorBody, "description": "rate_limited (+ Retry-After)"},
}


async def enforce_cart_rate_limit(guest: CurrentGuest, limiter: RateLimiterDep) -> None:
    """Лимит изменений корзины со стола (ADR-10.5): ``check_rate_limit(limiter, rate_key(CART_RATE_SCOPE,
    "table", str(guest.tenant_id), str(guest.table_id)), limit=guest.cart_limits.rate_limit_per_min,
    window=CART_RATE_WINDOW, ...)``. Проверяется после сессии (ключ — стол) и до валидации тела;
    fail-open при ошибке лимитера. Лимит — из настроек заведения (DEC-018), 0 — без лимита."""
    await check_rate_limit(
        limiter,
        rate_key(CART_RATE_SCOPE, "table", str(guest.tenant_id), str(guest.table_id)),
        limit=guest.cart_limits.rate_limit_per_min,
        window=CART_RATE_WINDOW,
        log_message="Лимит изменений корзины гостя не проверен, изменение без лимита",
    )


def domain_error(exc: GuestError) -> HTTPException:
    """``api_error(*DOMAIN_ERRORS[type(exc)], NO_STORE_HEADERS)``; INFO с кодом (без комментария гостя).
    Исключение вне таблицы — ошибка программиста, пробрасывается (500)."""
    mapped = DOMAIN_ERRORS.get(type(exc))
    if mapped is None:
        raise exc
    status_code, code = mapped
    logger.info("Операция гостя отклонена", extra={"code": code.value})
    return api_error(status_code, code, NO_STORE_HEADERS)


@router.get(
    "/menu",
    response_model=GuestMenuResponse,
    description="Меню заведения по категориям с ценами по тарифу стола гостя.",
    responses=_SESSION_ERRORS,
)
async def read_menu(guest: CurrentGuest, session: SessionDep) -> GuestMenuResponse:
    """``menu.list_menu(session, guest)``. Визит не продлевается."""
    return await menu.list_menu(session, guest)


@router.get(
    "/menu/items/{item_id}",
    response_model=GuestDishOut,
    description="Карточка позиции меню: описание, состав, аллергены.",
    responses={
        **_SESSION_ERRORS,
        status.HTTP_404_NOT_FOUND: {"model": ApiErrorBody, "description": "menu_item_not_found"},
    },
)
async def read_dish(item_id: uuid.UUID, guest: CurrentGuest, session: SessionDep) -> GuestDishOut:
    """``menu.get_dish(session, guest, item_id)``; ``MenuItemNotFoundError`` → 404 ``menu_item_not_found``."""
    try:
        return await menu.get_dish(session, guest, item_id)
    except GuestError as exc:
        raise domain_error(exc) from None


@router.get(
    "/cart",
    response_model=GuestCartOut,
    description="Корзина визита: строки, итог по текущему меню.",
    responses=_SESSION_ERRORS,
)
async def read_cart(guest: CurrentGuest, session: SessionDep) -> GuestCartOut:
    """``cart.get_cart(session, guest)``. Визит не продлевается."""
    return await cart.get_cart(session, guest)


@router.post(
    "/cart/items",
    response_model=GuestCartOut,
    description="Добавить позицию в корзину; та же позиция с тем же комментарием увеличивает количество.",
    dependencies=[Depends(enforce_cart_rate_limit)],
    responses={
        **_MUTATION_ERRORS,
        status.HTTP_404_NOT_FOUND: {"model": ApiErrorBody, "description": "menu_item_not_found"},
        status.HTTP_409_CONFLICT: {"model": ApiErrorBody, "description": "menu_item_unavailable"},
    },
)
async def add_cart_item(
    body: CartAddRequest,
    guest: CurrentGuest,
    session: SessionDep,
) -> GuestCartOut:
    """``cart.add_item(session, guest, menu_item_id=body.menu_item_id, qty=body.qty,
    comment=body.comment)``; ``GuestError`` → ``domain_error``. Ответ 200 и при новой строке, и при слиянии."""
    try:
        return await cart.add_item(session, guest, menu_item_id=body.menu_item_id, qty=body.qty, comment=body.comment)
    except GuestError as exc:
        raise domain_error(exc) from None


@router.patch(
    "/cart/items/{line_id}",
    response_model=GuestCartOut,
    description="Изменить количество и/или комментарий строки корзины.",
    dependencies=[Depends(enforce_cart_rate_limit)],
    responses={
        **_MUTATION_ERRORS,
        status.HTTP_404_NOT_FOUND: {"model": ApiErrorBody, "description": "cart_item_not_found"},
        status.HTTP_409_CONFLICT: {"model": ApiErrorBody, "description": "menu_item_unavailable"},
    },
)
async def update_cart_item(
    line_id: uuid.UUID,
    body: CartUpdateRequest,
    guest: CurrentGuest,
    session: SessionDep,
) -> GuestCartOut:
    """``cart.update_line(session, guest, line_id, qty=body.qty, comment=body.comment)``;
    ``GuestError`` → ``domain_error``."""
    try:
        return await cart.update_line(session, guest, line_id, qty=body.qty, comment=body.comment)
    except GuestError as exc:
        raise domain_error(exc) from None


@router.delete(
    "/cart/items/{line_id}",
    response_model=GuestCartOut,
    description="Удалить строку корзины (повторное удаление — не ошибка).",
    dependencies=[Depends(enforce_cart_rate_limit)],
    responses=_MUTATION_ERRORS,
)
async def delete_cart_item(line_id: uuid.UUID, guest: CurrentGuest, session: SessionDep) -> GuestCartOut:
    """``cart.remove_line(session, guest, line_id)``; ``VisitClosedError`` → 401 ``visit_closed``."""
    try:
        return await cart.remove_line(session, guest, line_id)
    except GuestError as exc:
        raise domain_error(exc) from None


@router.delete(
    "/cart",
    response_model=GuestCartOut,
    description="Очистить корзину визита.",
    dependencies=[Depends(enforce_cart_rate_limit)],
    responses=_MUTATION_ERRORS,
)
async def clear_cart(guest: CurrentGuest, session: SessionDep) -> GuestCartOut:
    """``cart.clear_cart(session, guest)``; ``VisitClosedError`` → 401 ``visit_closed``."""
    try:
        return await cart.clear_cart(session, guest)
    except GuestError as exc:
        raise domain_error(exc) from None
