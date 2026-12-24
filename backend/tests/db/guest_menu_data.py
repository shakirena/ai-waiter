"""Данные меню и контекст гостя для db-тестов #10 (меню и корзина гостя).

Построители добавляют строки в сессию и делают ``flush``. Цены — ``Decimal``; тариф стола задаёт
``GuestContext.price_tier``. Позиция без ``meta`` — значения по умолчанию (``visible_to_ai = true``,
``allergens_verified = false``).
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.guest.context import GuestContext
from app.guest.limits import DEFAULT_CART_LIMITS, CartLimits
from app.models.enums import Lang
from app.models.menu import Category, MenuItem, MenuItemAllergen, MenuItemMeta, MenuItemPrice
from app.models.tenant import Table, Tenant
from app.models.visit import Visit
from tests.db.factories import create_category, create_menu_item


def guest_ctx(
    tenant: Tenant,
    table: Table,
    visit: Visit,
    *,
    lang: Lang = Lang.RU,
    limits: CartLimits = DEFAULT_CART_LIMITS,
) -> GuestContext:
    return GuestContext(
        tenant_id=tenant.id,
        table_id=table.id,
        visit_id=visit.id,
        lang=lang,
        price_tier=table.price_tier,
        languages=tuple(Lang(x) for x in tenant.languages),
        currency=tenant.currency,
        cart_limits=limits,
    )


async def category(session: AsyncSession, tenant_id: uuid.UUID, pos_name: str, **values: Any) -> Category:
    return await create_category(session, tenant_id, pos_name=pos_name, **values)


async def dish(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    category_id: uuid.UUID,
    pos_name: str,
    *,
    prices: dict[str, str] | None = None,
    meta: dict[str, Any] | None = None,
    allergens: list[uuid.UUID] | None = None,
    **values: Any,
) -> MenuItem:
    """Позиция с ценами ``{tier: "8.00"}`` (по умолчанию ``default`` 1.00), мета и привязкой аллергенов."""
    item = await create_menu_item(session, tenant_id, category_id, pos_name=pos_name, **values)
    for tier, price in (prices if prices is not None else {"default": "1.00"}).items():
        session.add(MenuItemPrice(tenant_id=tenant_id, menu_item_id=item.id, price_tier=tier, price=Decimal(price)))
    if meta is not None:
        session.add(MenuItemMeta(tenant_id=tenant_id, menu_item_id=item.id, **meta))
    for allergen_id in allergens or []:
        session.add(MenuItemAllergen(tenant_id=tenant_id, menu_item_id=item.id, allergen_id=allergen_id))
    await session.flush()
    return item


async def set_price(session: AsyncSession, item: MenuItem, tier: str, price: str) -> None:
    await session.execute(
        update(MenuItemPrice)
        .where(MenuItemPrice.menu_item_id == item.id, MenuItemPrice.price_tier == tier)
        .values(price=Decimal(price))
    )


__all__ = ["category", "dish", "guest_ctx", "set_price"]
