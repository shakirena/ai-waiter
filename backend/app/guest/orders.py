"""Отправка корзины визита заказом официанту (#12, ADR-12.1…12.6; ТЗ FR-6, INT-3, NFR-3).

Единственное место, где создаётся заказ. Модуль импортирует только ``app/api/guest_orders.py`` (кнопка гостя):
у ИИ функции отправки нет, поэтому ``app.guest.cart`` и функции ИИ #11 его не импортируют. Здесь нет FastAPI,
клиента ИИ, ``EventBus`` и уведомлений (``tests/test_import_boundaries.py``): заказ фиксируется в БД до любых
внешних вызовов, события публикуют #13/#14/#20 после ``COMMIT``.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import and_, insert, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.ids import new_id
from app.guest import cart, menu, visits
from app.guest.cart import CartLine
from app.guest.context import GuestContext
from app.guest.errors import (
    CartChangedError,
    CartEmptyError,
    CartHasUnavailableError,
    IdempotencyKeyConflictError,
    OrderTotalLimitError,
)
from app.models.enums import ActorType, OrderEventType, OrderStatus
from app.models.menu import MenuItem, MenuItemMeta
from app.models.order import Order, OrderEvent, OrderItem
from app.schemas.guest_orders import GuestOrderItemOut, GuestOrderOut
from app.schemas.money import MONEY_MAX, format_money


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
    try:
        await cart.lock_open_visit(session, ctx)
        existing = await _find_order(session, ctx, idempotency_key)
        if existing is None:
            lines = await cart.load_cart_lines(session, ctx)
            total = _check_cart(ctx, lines, cart_version)
            order = await _create_order(session, ctx, idempotency_key, lines, total)
            await cart.delete_visit_lines(session, ctx)
            await visits.touch_visit(session, tenant_id=ctx.tenant_id, visit_id=ctx.visit_id)
    except Exception:
        await session.rollback()
        raise
    if existing is not None:
        await session.rollback()  # только чтение: снять блокировку визита
        return SubmitResult(order=existing, created=False)
    await session.commit()
    return SubmitResult(order=order, created=True)


def _check_cart(ctx: GuestContext, lines: Sequence[CartLine], cart_version: str) -> Decimal:
    """Шаг 4: сумма заказа или отказ. Предел проверяется по сырым строкам, раньше недоступных: корзину с такой
    суммой нельзя вернуть в теле 409 (ADR-12.5, E-18)."""
    if not lines:
        raise CartEmptyError(cart.build_cart(ctx.currency, lines))
    total = cart.cart_total(lines)
    if total > MONEY_MAX or any(line.line_total is not None and line.line_total > MONEY_MAX for line in lines):
        raise OrderTotalLimitError
    if cart.has_unavailable(lines):
        raise CartHasUnavailableError(cart.build_cart(ctx.currency, lines))
    if cart_version != cart.cart_version(ctx.currency, lines):
        raise CartChangedError(cart.build_cart(ctx.currency, lines))
    return total


async def _create_order(
    session: AsyncSession, ctx: GuestContext, idempotency_key: uuid.UUID, lines: Sequence[CartLine], total: Decimal
) -> GuestOrderOut:
    """Шаги 5–6 без корзины и визита: ``orders``, ``order_items`` (один INSERT), ``order_events``.

    Все строки — ``ok`` (проверено ``_check_cart``). ``id`` строк выдаются в порядке корзины: ``created_at`` у них
    общий, порядок восстанавливает ``ORDER BY id``."""
    created = (
        await session.execute(
            pg_insert(Order)
            .values(
                id=new_id(),
                tenant_id=ctx.tenant_id,
                visit_id=ctx.visit_id,
                idempotency_key=idempotency_key,
                status=OrderStatus.SUBMITTED.value,
                price_tier=ctx.price_tier,
                total=total,
                currency=ctx.currency,
            )
            .on_conflict_do_nothing(index_elements=[Order.tenant_id, Order.idempotency_key])
            .returning(Order.id, Order.created_at)
        )
    ).one_or_none()
    if created is None:
        raise IdempotencyKeyConflictError
    item_ids = [new_id() for _ in lines]
    await session.execute(
        insert(OrderItem).values(
            [
                {
                    "id": item_id,
                    "tenant_id": ctx.tenant_id,
                    "order_id": created.id,
                    "menu_item_id": line.menu_item_id,
                    "name_snapshot": line.pos_name,
                    "qty": line.qty,
                    "price_at_order": line.unit_price,
                    "comment": line.comment,
                }
                for item_id, line in zip(item_ids, lines, strict=True)
            ]
        )
    )
    item_count = cart.cart_item_count(lines)
    await session.execute(
        insert(OrderEvent).values(
            id=new_id(),
            tenant_id=ctx.tenant_id,
            order_id=created.id,
            type=OrderEventType.CREATED.value,
            to_status=OrderStatus.SUBMITTED.value,
            actor_type=ActorType.GUEST.value,
            payload={
                "total": format_money(total),
                "currency": ctx.currency,
                "item_count": item_count,
                "line_count": len(lines),
            },
        )
    )
    return GuestOrderOut(
        id=created.id,
        status=OrderStatus.SUBMITTED,
        currency=ctx.currency,
        total=total,
        item_count=item_count,
        created_at=created.created_at,
        items=[
            GuestOrderItemOut(
                id=item_id,
                menu_item_id=line.menu_item_id,
                name=line.name,
                qty=line.qty,
                comment=line.comment,
                unit_price=line.unit_price,
                line_total=line.line_total,
            )
            for item_id, line in zip(item_ids, lines, strict=True)
        ],
    )


async def _find_order(session: AsyncSession, ctx: GuestContext, idempotency_key: uuid.UUID) -> GuestOrderOut | None:
    """Заказ по ключу в заведении гостя: нет — ``None``; другого визита — ``IdempotencyKeyConflictError``
    (без данных чужого заказа в исключении и логе).

    Строки — ``order_items`` с ``removed_by_staff = false`` ⋈ ``menu_items`` ⟕ ``menu_item_meta``,
    ``ORDER BY order_items.id``; все соединения — с ``tenant_id``. Имя — ``menu.localized_text(ctx.lang, …,
    fallback_other=False)`` или ``name_snapshot``."""
    order = (
        await session.execute(
            select(Order.id, Order.visit_id, Order.status, Order.currency, Order.total, Order.created_at).where(
                Order.tenant_id == ctx.tenant_id, Order.idempotency_key == idempotency_key
            )
        )
    ).one_or_none()
    if order is None:
        return None
    if order.visit_id != ctx.visit_id:
        raise IdempotencyKeyConflictError
    statement = (
        select(
            OrderItem.id,
            OrderItem.menu_item_id,
            OrderItem.name_snapshot,
            OrderItem.qty,
            OrderItem.comment,
            OrderItem.price_at_order,
            MenuItemMeta.name_az,
            MenuItemMeta.name_ru,
        )
        .select_from(OrderItem)
        .join(MenuItem, and_(MenuItem.tenant_id == OrderItem.tenant_id, MenuItem.id == OrderItem.menu_item_id))
        .outerjoin(
            MenuItemMeta,
            and_(MenuItemMeta.tenant_id == MenuItem.tenant_id, MenuItemMeta.menu_item_id == MenuItem.id),
        )
        .where(
            OrderItem.tenant_id == ctx.tenant_id,
            OrderItem.order_id == order.id,
            OrderItem.removed_by_staff.is_(False),
        )
        .order_by(OrderItem.id)
    )
    items = [
        GuestOrderItemOut(
            id=row.id,
            menu_item_id=row.menu_item_id,
            name=menu.localized_text(ctx.lang, row.name_az, row.name_ru, fallback_other=False) or row.name_snapshot,
            qty=row.qty,
            comment=row.comment,
            unit_price=row.price_at_order,
            line_total=row.price_at_order * row.qty,
        )
        for row in (await session.execute(statement)).all()
    ]
    return GuestOrderOut(
        id=order.id,
        status=OrderStatus(order.status),
        currency=order.currency,
        total=order.total,
        item_count=sum(item.qty for item in items),
        created_at=order.created_at,
        items=items,
    )


__all__ = ["SubmitResult", "submit_order"]
