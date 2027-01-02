"""Схемы отправки заказа гостем ``POST /api/guest/v1/orders`` (#12, arch «API Contracts», ADR-12.1…12.4).

Деньги — ``MoneyStr`` (DEC-013), время — ISO 8601 с зоной. Гостю не отдаются ``price_tier``, ``tenant_id``,
``visit_id``, ``idempotency_key``, данные персонала (``confirmed_by_staff_id``) и кассы (``pos_*``).
Модуль не зависит от FastAPI и ``app.api`` (``tests/test_import_boundaries.py``).
"""

from __future__ import annotations

import uuid
from typing import Annotated, Final

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from app.models.enums import OrderStatus
from app.schemas.money import MoneyStr

# Версия корзины непрозрачна для клиента: проверяется только длина, несовпадение — 409 cart_changed, не 422.
CART_VERSION_MAX: Final = 64
CartVersion = Annotated[str, Field(min_length=1, max_length=CART_VERSION_MAX)]


class OrderSubmitRequest(BaseModel):
    """Тело ``POST /orders``. Состав, цены, сумма, стол и визит от клиента не принимаются (``extra=forbid``)."""

    model_config = ConfigDict(extra="forbid")

    idempotency_key: uuid.UUID
    """Создаётся клиентом один раз на экран итога и повторяется до ответа 200/201 (NFR-3)."""
    cart_version: CartVersion
    """``GuestCartOut.version`` корзины, показанной гостю на экране итога, — подтверждение суммы (INT-3)."""


class GuestOrderItemOut(BaseModel):
    """Строка заказа: снимок цены на момент отправки. ``name`` — на языке гостя, запасное — ``name_snapshot``."""

    id: uuid.UUID
    menu_item_id: uuid.UUID
    name: str
    qty: int
    comment: str  # "" — без комментария
    unit_price: MoneyStr  # order_items.price_at_order
    line_total: MoneyStr  # unit_price × qty


class GuestOrderOut(BaseModel):
    """Заказ гостя: ответ 201 (создан) и 200 (повтор ключа — текущее состояние того же заказа).

    ``items`` — без строк ``removed_by_staff``, в порядке корзины (``order_items.id``, UUIDv7);
    ``item_count`` — сумма ``qty`` этих строк; ``total`` — ``orders.total``."""

    id: uuid.UUID
    status: OrderStatus
    currency: str  # ISO 4217, снимок tenants.currency
    total: MoneyStr
    item_count: int
    created_at: AwareDatetime
    items: list[GuestOrderItemOut]


__all__ = ["CART_VERSION_MAX", "CartVersion", "GuestOrderItemOut", "GuestOrderOut", "OrderSubmitRequest"]
