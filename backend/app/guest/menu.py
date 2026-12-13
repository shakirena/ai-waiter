"""Меню гостя: список, карточка, поиск, проверка позиции перед добавлением в корзину (#10, ADR-10.1…10.3, 10.6).

Общие правила всех запросов:

- фильтр ``tenant_id = ctx.tenant_id``; соединения — по составным ключам ``(tenant_id, id)`` (NFR-4);
- видимость: ``NOT menu_items.is_hidden AND NOT categories.is_hidden`` и есть цена; при ``for_ai`` — ещё
  ``COALESCE(menu_item_meta.visible_to_ai, true)`` (FR-16);
- цена: ``COALESCE(p_tier.price, p_default.price)`` — два ``LEFT JOIN menu_item_prices`` по
  ``ctx.price_tier`` и ``DEFAULT_PRICE_TIER``; нет ни той, ни другой — позиция невидима, WARNING с
  ``tenant_id``/``menu_item_id`` (ADR-10.2);
- тексты на ``ctx.lang``: имя ``meta.name_<lang> → pos_name``, описание и состав ``<lang> → другой язык → None``,
  категория ``name_<lang> → pos_name`` (ADR-10.6);
- стоп-лист (``is_available = false``) в списке и карточке виден, в корзину не добавляется (ADR-10.3).

Чтение меню не продлевает визит и не коммитит. Кеша в памяти процесса нет (DEC-011).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from sqlalchemy.ext.asyncio import AsyncSession

from app.guest.context import GuestContext
from app.models.enums import Lang
from app.schemas.guest_menu import GuestDishOut, GuestMenuItemOut, GuestMenuResponse, MenuSearchQuery

# Префикс адреса фото: раздачу /media/* добавляет story админки фото (#28, открытый вопрос 5 arch).
MEDIA_URL_PREFIX: Final = "/media/"


@dataclass(frozen=True, slots=True)
class OrderableItem:
    """Позиция, которую гость может держать в корзине: видима и имеет цену по тарифу стола (ADR-10.2).

    ``price`` — действующая цена за единицу для ``ctx.price_tier`` (с запасным ``default``); её пишут в
    ``cart_items.price_at_add``, а в ``cart_items.price_tier`` — ``ctx.price_tier``."""

    menu_item_id: uuid.UUID
    name: str
    price: Decimal
    is_available: bool


async def list_menu(
    session: AsyncSession,
    ctx: GuestContext,
    *,
    category_id: uuid.UUID | None = None,
    for_ai: bool = False,
) -> GuestMenuResponse:
    """Меню гостя одним SELECT (arch «Производительность»): ``menu_items`` ⋈ видимые ``categories``
    ⟕ цена по тарифу ⟕ цена ``default`` ⟕ ``menu_item_meta``, ``WHERE tenant_id``,
    ``ORDER BY c.sort_key, c.id, i.sort_key, i.id``; группировка по категориям — в Python за один проход.

    ``category_id`` — только эта категория (функция ИИ ``get_menu(category)``); чужая, скрытая или пустая —
    пустой список категорий. Категории без видимых позиций не отдаются. ``has_description`` — есть
    описание или состав хотя бы на одном языке. ``currency = ctx.currency``, ``lang = ctx.lang``."""
    raise NotImplementedError


async def get_dish(
    session: AsyncSession,
    ctx: GuestContext,
    item_id: uuid.UUID,
    *,
    for_ai: bool = False,
) -> GuestDishOut:
    """Карточка позиции: запрос позиции с ценой и мета; аллергены (``allergens`` ⋈ ``menu_item_allergens``,
    ``ORDER BY sort_order, code``, имя на ``ctx.lang``) — вторым запросом и только при
    ``allergens_verified = true`` (AI-2). Невидимая или чужая позиция — ``MenuItemNotFoundError``."""
    raise NotImplementedError


async def search_menu(
    session: AsyncSession,
    ctx: GuestContext,
    query: MenuSearchQuery,
    *,
    for_ai: bool = True,
) -> list[GuestMenuItemOut]:
    """Поиск для функции ИИ ``search_menu`` (#11): видимые позиции (как ``list_menu``), фильтры
    ``MenuSearchQuery``. ``query`` — ``ILIKE '%' || escape_like(query) || '%' ESCAPE '\\'`` по
    ``pos_name``, ``meta.name_*``, ``description_*``, ``ingredients_*``; ``max_price`` — по действующей
    цене; ``tags_all`` — ``meta.tags @> :tags``; ``exclude_allergens`` — только позиции с
    ``allergens_verified = true`` без указанных кодов; ``only_available`` — без стоп-листа.
    Порядок — как в меню, не больше ``query.limit``."""
    raise NotImplementedError


async def resolve_orderable_item(
    session: AsyncSession,
    ctx: GuestContext,
    item_id: uuid.UUID,
    *,
    require_available: bool = True,
) -> OrderableItem:
    """Позиция для корзины (``cart.add_item``, ``cart.update_line``; #12 — перепроверка цены).

    Видимость — без учёта ``visible_to_ai`` (гость или бот по просьбе гостя может добавить позицию,
    которую бот не рекомендует, ADR-10.3). Невидимая, чужая, без цены — ``MenuItemNotFoundError``;
    стоп-лист при ``require_available`` — ``MenuItemUnavailableError``."""
    raise NotImplementedError


def localized_text(lang: Lang, az: str | None, ru: str | None, *, fallback_other: bool) -> str | None:
    """Текст на ``lang``; пустая строка — как отсутствие. ``fallback_other`` — при отсутствии взять
    текст на другом языке (описание, состав), иначе ``None`` (имя: вызывающий подставляет ``pos_name``)."""
    raise NotImplementedError


def build_photo_url(photo_path: str | None) -> str | None:
    """``MEDIA_URL_PREFIX + urllib.parse.quote(photo_path)`` или ``None``. ``photo_path`` относительный
    и без ``..`` (CHECK ``menu_item_meta.photo_path``); файловая система не читается."""
    raise NotImplementedError


def format_weight_amount(amount: Decimal) -> str:
    """``Decimal`` веса → строка без лишних нулей и экспоненты: ``250.00`` → ``"250"``, ``0.50`` → ``"0.5"``."""
    raise NotImplementedError


def escape_like(text: str) -> str:
    """Экранирование ``\\``, ``%``, ``_`` для ``ILIKE … ESCAPE '\\'``: подстрока гостя или модели —
    данные, а не шаблон."""
    raise NotImplementedError


__all__ = [
    "MEDIA_URL_PREFIX",
    "OrderableItem",
    "build_photo_url",
    "escape_like",
    "format_weight_amount",
    "get_dish",
    "list_menu",
    "localized_text",
    "resolve_orderable_item",
    "search_menu",
]
