"""Контекст гостя без HTTP (#10, ADR-10.1).

``GuestContext`` строит ``app.api.guest_auth.current_guest`` из проверенной сессии (#9) и передаёт в
сервисы меню и корзины (``app.guest.menu``, ``app.guest.cart``); функции ИИ #11 получают тот же объект.
Все запросы сервисов фильтруются по ``tenant_id`` (и ``visit_id`` для корзины); тариф и визит из
клиента не принимаются. Лимиты корзины заведения — ``cart_limits`` (из настроек заведения, не из env).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from app.guest.limits import DEFAULT_CART_LIMITS, CartLimits
from app.models.enums import Lang


@dataclass(frozen=True, slots=True)
class GuestContext:
    """Гость текущего запроса или диалога ИИ (arch #9 «Зависимость current_guest», ADR-10.1)."""

    tenant_id: uuid.UUID
    table_id: uuid.UUID
    visit_id: uuid.UUID
    lang: Lang
    price_tier: str  # тариф стола — цены меню (ADR-10.2); гостю не отдаётся
    languages: tuple[Lang, ...]
    currency: str
    cart_limits: CartLimits = DEFAULT_CART_LIMITS
    """Лимиты корзины из ``tenants.settings["cart"]`` (ADR-10.5, DEC-018); ``current_guest`` заполняет их
    ``cart_limits_from_tenant_settings`` из уже загруженной строки ``tenants``."""


__all__ = ["GuestContext"]
