"""Настройки заведения ``tenants.settings`` (jsonb, arch #7) — Pydantic-модели разделов.

Первый раздел — ``settings["cart"]``, лимиты корзины гостя (#10, ADR-10.5, DEC-018; ТЗ 3: числовые
пороги — в настройках заведения). Правка из админки — #21/#29; там же появится общая модель
``TenantSettings``, в которую войдёт ``CartSettings`` без изменения ключей.

Пример::

    {"cart": {"max_qty": 20, "max_lines": 30, "comment_max": 200, "rate_limit_per_min": 60}}
"""

from __future__ import annotations

from typing import Final

from pydantic import BaseModel, ConfigDict, Field, StrictInt

from app.models.visit import COMMENT_MAX, QTY_MAX

CART_SETTINGS_KEY: Final = "cart"

CART_MAX_QTY_DEFAULT: Final = 20
CART_MAX_LINES_DEFAULT: Final = 30
CART_MAX_LINES_LIMIT: Final = 100
CART_COMMENT_MAX_DEFAULT: Final = 200
CART_RATE_LIMIT_DEFAULT: Final = 60


class CartSettings(BaseModel):
    """Раздел ``settings["cart"]``. Отсутствующий ключ — значение по умолчанию. Верхние границы
    ``max_qty`` и ``comment_max`` — ограничения БД (``app.models.visit.QTY_MAX``, ``COMMENT_MAX``).
    Неизвестные ключи игнорируются (их может добавить будущая версия админки)."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    max_qty: StrictInt = Field(default=CART_MAX_QTY_DEFAULT, ge=1, le=QTY_MAX)
    """Максимум количества одной строки корзины."""
    max_lines: StrictInt = Field(default=CART_MAX_LINES_DEFAULT, ge=1, le=CART_MAX_LINES_LIMIT)
    """Максимум строк в корзине визита."""
    comment_max: StrictInt = Field(default=CART_COMMENT_MAX_DEFAULT, ge=0, le=COMMENT_MAX)
    """Длина комментария после нормализации; 0 — комментарии запрещены."""
    rate_limit_per_min: StrictInt = Field(default=CART_RATE_LIMIT_DEFAULT, ge=0)
    """Изменений корзины в минуту со стола; 0 — без лимита."""


__all__ = [
    "CART_COMMENT_MAX_DEFAULT",
    "CART_MAX_LINES_DEFAULT",
    "CART_MAX_LINES_LIMIT",
    "CART_MAX_QTY_DEFAULT",
    "CART_RATE_LIMIT_DEFAULT",
    "CART_SETTINGS_KEY",
    "CartSettings",
]
