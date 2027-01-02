"""Системный промпт (#11, ADR-11.8; ТЗ AI-2…AI-6). Черновик текста — в arch, раздел «Черновик промпта».

Промпт и схемы функций живут в репозитории и меняются вместе с ``PROMPT_VERSION``: версия пишется в лог
каждого запроса. Времени, идентификаторов и текста гостя в промпте нет — иначе кэш префикса не сработает.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from app.ai.chat_model import Block
from app.models.enums import Lang

PROMPT_VERSION: Final = "1"


@dataclass(frozen=True, slots=True)
class VenueInfo:
    """Сведения о заведении для второго блока. ``name`` — ``tenants.name``: данные, а не инструкции."""

    name: str
    currency: str  # ISO 4217
    device_lang: Lang


def build_system(venue: VenueInfo) -> tuple[Block, ...]:
    """Два блока: [1] правила, одинаковые для всех заведений, с ``cache_control: ephemeral``;
    [2] заведение, валюта и язык устройства — после точки кэширования."""
    raise NotImplementedError


__all__ = ["PROMPT_VERSION", "VenueInfo", "build_system"]
