"""Отправка заказа гостем ``POST /api/guest/v1/orders`` (#12, ADR-12.1…12.7; ТЗ FR-6, INT-3, NFR-3).

СТАБ: роутер НЕ подключён в ``create_app`` — это делает developer вместе с реализацией.

Маршрут — на ``GuestRoute`` (#9): ``Cache-Control: no-store`` и 503 ``try_again`` при недоступной БД (клиент
повторяет с тем же ``idempotency_key``). Гость — только из ``CurrentGuest``. Порядок отказов: 401 сессии →
429 ``rate_limited`` → 422 тела (битый JSON — 422 раньше всех) → доменные ошибки сервиса.
Это единственный импортёр ``app.guest.orders``
(``tests/test_import_boundaries.py``): заказ уходит только по кнопке гостя.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Annotated, Final

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel

from app.api.deps import SessionDep, get_rate_limiter
from app.api.errors import ApiErrorBody, ApiErrorDetail, ErrorCode
from app.api.guest import GuestRoute
from app.api.guest_auth import CurrentGuest
from app.core.ratelimit import RateLimiter
from app.guest import orders  # noqa: F401 — стаб: сервис вызывает submit_order (developer уберёт noqa)
from app.guest.errors import (
    CartChangedError,
    CartEmptyError,
    CartHasUnavailableError,
    GuestError,
    IdempotencyKeyConflictError,
    OrderTotalLimitError,
    VisitClosedError,
)
from app.schemas.guest_menu import GuestCartOut
from app.schemas.guest_orders import GuestOrderOut, OrderSubmitRequest

router = APIRouter(prefix="/api/guest/v1", tags=["guest"], route_class=GuestRoute)

ORDER_RATE_SCOPE: Final = "guest_order"
ORDER_RATE_WINDOW: Final = timedelta(seconds=60)

RateLimiterDep = Annotated[RateLimiter, Depends(get_rate_limiter)]

# Доменное исключение → (HTTP-статус, код ошибки); таблица — app/guest/errors.py.
DOMAIN_ERRORS: Final[dict[type[GuestError], tuple[int, ErrorCode]]] = {
    VisitClosedError: (status.HTTP_401_UNAUTHORIZED, ErrorCode.VISIT_CLOSED),
    IdempotencyKeyConflictError: (status.HTTP_409_CONFLICT, ErrorCode.IDEMPOTENCY_KEY_CONFLICT),
    CartEmptyError: (status.HTTP_409_CONFLICT, ErrorCode.CART_EMPTY),
    CartHasUnavailableError: (status.HTTP_409_CONFLICT, ErrorCode.CART_HAS_UNAVAILABLE),
    CartChangedError: (status.HTTP_409_CONFLICT, ErrorCode.CART_CHANGED),
    OrderTotalLimitError: (status.HTTP_422_UNPROCESSABLE_CONTENT, ErrorCode.ORDER_TOTAL_LIMIT),
}


class CartErrorDetail(ApiErrorDetail):
    """``cart_empty`` | ``cart_has_unavailable`` | ``cart_changed`` — с актуальной корзиной (DEC-022)."""

    cart: GuestCartOut


class OrderConflictBody(BaseModel):
    """Тело 409: с ``cart`` — отказ по состоянию корзины; без него — ``idempotency_key_conflict``."""

    detail: CartErrorDetail | ApiErrorDetail


async def enforce_order_rate_limit(guest: CurrentGuest, limiter: RateLimiterDep) -> None:
    """Лимит отправок со стола (ADR-12.7): ``check_rate_limit(limiter, rate_key(ORDER_RATE_SCOPE, "table",
    str(guest.tenant_id), str(guest.table_id)), limit=guest.cart_limits.rate_limit_per_min,
    window=ORDER_RATE_WINDOW, log_message=…)`` — отдельный от корзины счётчик, 0 — без лимита, fail-open.
    Выполняется после сессии и до валидации тела."""
    raise NotImplementedError


def order_error(exc: GuestError) -> HTTPException:
    """``DOMAIN_ERRORS`` → ``HTTPException`` с ``{"code": …}`` и ``NO_STORE_HEADERS``; для ``OrderCartError`` —
    ещё ``"cart": exc.cart.model_dump(mode="json")``. INFO только с кодом: корзина содержит комментарии гостя.
    Исключение вне таблицы пробрасывается (500)."""
    raise NotImplementedError


@router.post(
    "/orders",
    response_model=GuestOrderOut,
    status_code=status.HTTP_201_CREATED,
    description="Отправить корзину визита заказом официанту; повтор idempotency_key возвращает тот же заказ (200).",
    dependencies=[Depends(enforce_order_rate_limit)],
    # 422 не переопределяется моделью: иначе OpenAPI потеряет схему ошибки валидации тела (как #9, #10);
    # 422 order_total_limit имеет тело ApiErrorBody.
    responses={
        status.HTTP_200_OK: {"model": GuestOrderOut, "description": "Повтор ключа: заказ уже создан"},
        status.HTTP_401_UNAUTHORIZED: {
            "model": ApiErrorBody,
            "description": "guest_session_required | guest_session_invalid | visit_closed",
        },
        status.HTTP_409_CONFLICT: {
            "model": OrderConflictBody,
            "description": "cart_empty | cart_has_unavailable | cart_changed (с cart) | idempotency_key_conflict",
        },
        status.HTTP_429_TOO_MANY_REQUESTS: {"model": ApiErrorBody, "description": "rate_limited (+ Retry-After)"},
        status.HTTP_503_SERVICE_UNAVAILABLE: {"model": ApiErrorBody, "description": "try_again"},
    },
)
async def submit_order(
    body: OrderSubmitRequest,
    guest: CurrentGuest,
    session: SessionDep,
    response: Response,
) -> GuestOrderOut:
    """``orders.submit_order(session, guest, idempotency_key=…, cart_version=…)``; ``created = False`` →
    ``response.status_code = 200``; ``GuestError`` → ``order_error``."""
    raise NotImplementedError


__all__ = ["DOMAIN_ERRORS", "CartErrorDetail", "OrderConflictBody", "router"]
