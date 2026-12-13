"""Лимиты корзины гостя из настроек заведения (#10, ADR-10.5, DEC-018).

Источник — ``tenants.settings["cart"]`` (``app.schemas.tenant_settings.CartSettings``), не переменные
окружения. ``current_guest`` (#9) строит ``CartLimits`` из уже загруженной строки ``tenants`` и кладёт в
``GuestContext.cart_limits``: лишнего запроса на каждую мутацию нет, а функции ИИ #11 получают те же
лимиты через тот же контекст. Изменение настроек действует со следующего запроса гостя.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from app.schemas.tenant_settings import (
    CART_COMMENT_MAX_DEFAULT,
    CART_MAX_LINES_DEFAULT,
    CART_MAX_QTY_DEFAULT,
    CART_RATE_LIMIT_DEFAULT,
)


@dataclass(frozen=True, slots=True)
class CartLimits:
    """Действующие лимиты корзины заведения. Значения по умолчанию — ``CartSettings``."""

    max_qty: int = CART_MAX_QTY_DEFAULT
    max_lines: int = CART_MAX_LINES_DEFAULT
    comment_max: int = CART_COMMENT_MAX_DEFAULT
    rate_limit_per_min: int = CART_RATE_LIMIT_DEFAULT


DEFAULT_CART_LIMITS = CartLimits()


def cart_limits_from_tenant_settings(raw: Mapping[str, Any] | None, *, tenant_id: uuid.UUID) -> CartLimits:
    """``CartLimits`` из ``tenants.settings`` (ADR-10.5).

    - нет раздела ``"cart"`` или ключа — значение по умолчанию, без записи в лог;
    - значение ключа не проходит ``CartSettings`` (тип, границы) — значение по умолчанию **для этого
      ключа**, остальные ключи применяются; WARNING с ``tenant_id`` и именами ключей (без значений);
    - ``settings["cart"]`` не объект — все значения по умолчанию, WARNING с ``tenant_id``.

    Функция не бросает исключений: ошибка настройки не должна закрывать гостю меню и корзину."""
    raise NotImplementedError


__all__ = ["DEFAULT_CART_LIMITS", "CartLimits", "cart_limits_from_tenant_settings"]
