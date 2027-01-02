"""Цены моделей и стоимость запроса (#11, ADR-11.9; ТЗ NFR-7).

Встроенная таблица сверена с документацией Claude API 2027-01-02. ``AI_PRICES`` заменяет её для текущей
модели и обязательна для модели, которой в таблице нет: без цены бюджет визита не посчитать, и чат выключен.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from app.ai.chat_model import ModelUsage


@dataclass(frozen=True, slots=True)
class ModelPrices:
    """Доллары за миллион токенов."""

    input: Decimal
    cache_write: Decimal  # кэш на 5 минут
    cache_read: Decimal
    output: Decimal


BUILTIN_PRICES: Final[dict[str, ModelPrices]] = {
    "claude-sonnet-5": ModelPrices(Decimal("2"), Decimal("2.50"), Decimal("0.20"), Decimal("10")),
    "claude-sonnet-5-6": ModelPrices(Decimal("2"), Decimal("2.50"), Decimal("0.10"), Decimal("10")),
    "claude-haiku-4-5": ModelPrices(Decimal("1"), Decimal("1.25"), Decimal("0.10"), Decimal("5")),
    # Цена запроса до 100 тыс. токенов; запросы чата намного короче.
    "claude-haiku-5-5": ModelPrices(Decimal("0.10"), Decimal("0.125"), Decimal("0.01"), Decimal("0.50")),
}


def parse_prices(raw: str) -> ModelPrices:
    """JSON ``AI_PRICES``: ровно ``input``, ``output``, ``cache_write``, ``cache_read``, неотрицательные.
    Числа читаются без float (``parse_float=Decimal``). Ошибка — ``ValueError`` без значения."""
    raise NotImplementedError


def resolve_prices(model: str, override: ModelPrices | None) -> ModelPrices | None:
    """``override`` → встроенная таблица по точному имени → ``None`` (чат недоступен)."""
    raise NotImplementedError


def request_cost(usage: ModelUsage, prices: ModelPrices) -> Decimal:
    """Стоимость запроса в долларах, 6 знаков, ``ROUND_HALF_UP`` (``messages.cost_usd NUMERIC(12,6)``)."""
    raise NotImplementedError


__all__ = ["BUILTIN_PRICES", "ModelPrices", "parse_prices", "request_cost", "resolve_prices"]
