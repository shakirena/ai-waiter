"""Лимиты корзины гостя из настроек заведения (#10, ADR-10.5, DEC-018).

Источник — ``tenants.settings["cart"]`` (``app.schemas.tenant_settings.CartSettings``), не переменные
окружения. ``current_guest`` (#9) строит ``CartLimits`` из уже загруженной строки ``tenants`` и кладёт в
``GuestContext.cart_limits``: лишнего запроса на каждую мутацию нет, а функции ИИ #11 получают те же
лимиты через тот же контекст. Изменение настроек действует со следующего запроса гостя.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from app.schemas.tenant_settings import (
    CART_COMMENT_MAX_DEFAULT,
    CART_MAX_LINES_DEFAULT,
    CART_MAX_QTY_DEFAULT,
    CART_RATE_LIMIT_DEFAULT,
    CART_SETTINGS_KEY,
    CartSettings,
)

logger = logging.getLogger(__name__)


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
    section = raw.get(CART_SETTINGS_KEY) if isinstance(raw, Mapping) else None
    if section is None:
        if isinstance(raw, Mapping) and CART_SETTINGS_KEY in raw:
            _warn_not_object(tenant_id)
        return DEFAULT_CART_LIMITS
    if not isinstance(section, Mapping):
        _warn_not_object(tenant_id)
        return DEFAULT_CART_LIMITS
    valid: dict[str, Any] = {}
    invalid: list[str] = []
    for key in CartSettings.model_fields:
        if key not in section:
            continue
        try:
            CartSettings.model_validate({key: section[key]})
        except ValidationError:  # текст ошибки содержит значение — в лог не пишется
            invalid.append(key)
        else:
            valid[key] = section[key]
    settings = CartSettings.model_validate(valid)
    if invalid:
        logger.warning(
            "Невалидные лимиты корзины в настройках заведения, применены значения по умолчанию: %s",
            ", ".join(invalid),
            extra={"tenant_id": str(tenant_id), "keys": invalid},
        )
    return CartLimits(
        max_qty=settings.max_qty,
        max_lines=settings.max_lines,
        comment_max=settings.comment_max,
        rate_limit_per_min=settings.rate_limit_per_min,
    )


def _warn_not_object(tenant_id: uuid.UUID) -> None:
    logger.warning(
        "Раздел настроек заведения %r не объект, лимиты корзины по умолчанию",
        CART_SETTINGS_KEY,
        extra={"tenant_id": str(tenant_id)},
    )


__all__ = ["DEFAULT_CART_LIMITS", "CartLimits", "cart_limits_from_tenant_settings"]
