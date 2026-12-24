"""Отправка корзины визита заказом официанту (#12, ADR-12.1…12.6; ТЗ FR-6, INT-3, NFR-3).

СТАБ: тела — ``NotImplementedError``, роутер ``app.api.guest_orders`` в ``create_app`` не подключён.

Единственное место, где создаётся заказ. Модуль импортирует только ``app/api/guest_orders.py`` (кнопка гостя):
у ИИ функции отправки нет, поэтому ``app.guest.cart`` и функции ИИ #11 его не импортируют. Здесь нет FastAPI,
клиента ИИ, ``EventBus`` и уведомлений (``tests/test_import_boundaries.py``): заказ фиксируется в БД до любых
внешних вызовов, события публикуют #13/#14/#20 после ``COMMIT``.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.guest.context import GuestContext
from app.schemas.guest_orders import GuestOrderOut


@dataclass(frozen=True, slots=True)
class SubmitResult:
    """Итог отправки. ``created = False`` — повтор ключа: заказ создан раньше (HTTP 200 вместо 201)."""

    order: GuestOrderOut
    created: bool


async def submit_order(
    session: AsyncSession,
    ctx: GuestContext,
    *,
    idempotency_key: uuid.UUID,
    cart_version: str,
) -> SubmitResult:
    """Одна транзакция, коммитит сервис (DEC-007); любое исключение — ``ROLLBACK`` целиком.

    1. ``cart.lock_open_visit`` — ``VisitClosedError``;
    2. ``_find_order`` по ``(tenant_id, idempotency_key)``: заказ этого визита → ``ROLLBACK`` и
       ``SubmitResult(created=False)`` (``cart_version`` не проверяется, корзина не трогается); заказ другого
       визита → ``IdempotencyKeyConflictError``;
    3. ``cart.load_cart_lines`` — один SELECT, его цены попадают в заказ;
    4. строк нет → ``CartEmptyError``; сумма не помещается в ``MONEY_MAX`` → ``OrderTotalLimitError``
       (до построения ``GuestCartOut``, ADR-12.5); есть строки не ``ok`` → ``CartHasUnavailableError``;
       ``cart_version`` не равна текущей → ``CartChangedError``;
    5. ``INSERT orders … ON CONFLICT (tenant_id, idempotency_key) DO NOTHING RETURNING``; пусто — ключ занял
       параллельный запрос другого визита → ``IdempotencyKeyConflictError``;
    6. ``order_items`` (``name_snapshot = pos_name``, ``price_at_order`` — цена шага 3), ``order_events``
       (``created``, ``to_status = submitted``, ``actor_type = guest``, ``actor_id = NULL``, payload без
       комментариев), удаление строк корзины визита, ``visits.touch_visit``;
    7. ``COMMIT`` → ``SubmitResult(created=True)``.

    Лимиты корзины (``ctx.cart_limits``) повторно не проверяются (E-23 spec; DEC-020)."""
    raise NotImplementedError


async def _find_order(session: AsyncSession, ctx: GuestContext, idempotency_key: uuid.UUID) -> GuestOrderOut | None:
    """Заказ по ключу в заведении гостя: нет — ``None``; другого визита — ``IdempotencyKeyConflictError``
    (без данных чужого заказа в исключении и логе).

    Строки — ``order_items`` с ``removed_by_staff = false`` ⋈ ``menu_items`` ⟕ ``menu_item_meta``,
    ``ORDER BY order_items.id``; все соединения — с ``tenant_id``. Имя — ``menu.localized_text(ctx.lang, …,
    fallback_other=False)`` или ``name_snapshot``."""
    raise NotImplementedError


__all__ = ["SubmitResult", "submit_order"]
