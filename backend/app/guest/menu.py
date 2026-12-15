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

import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Final
from urllib.parse import quote

from sqlalchemy import ColumnElement, Row, Select, and_, exists, false, func, or_, select, true
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.guest.context import GuestContext
from app.guest.errors import MenuItemNotFoundError, MenuItemUnavailableError
from app.models.enums import DEFAULT_PRICE_TIER, Lang, WeightUnit
from app.models.menu import Allergen, Category, MenuItem, MenuItemAllergen, MenuItemMeta, MenuItemPrice
from app.schemas.guest_menu import (
    AllergenOut,
    GuestCategoryOut,
    GuestDishOut,
    GuestMenuItemOut,
    GuestMenuResponse,
    MenuSearchQuery,
    WeightOut,
)

logger = logging.getLogger(__name__)

# Префикс адреса фото: раздачу /media/* добавляет story админки фото (#28, открытый вопрос 5 arch).
MEDIA_URL_PREFIX: Final = "/media/"
LIKE_ESCAPE: Final = "\\"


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
    statement, _ = _visible_items_select(
        ctx,
        Category.pos_name.label("category_pos_name"),
        Category.name_az.label("category_name_az"),
        Category.name_ru.label("category_name_ru"),
        for_ai=for_ai,
    )
    if category_id is not None:
        statement = statement.where(MenuItem.category_id == category_id)
    rows = (await session.execute(_menu_order(statement))).all()

    categories: list[GuestCategoryOut] = []
    current: GuestCategoryOut | None = None
    for row in rows:
        if row.price is None:
            _warn_no_price(ctx, row.id)
            continue
        if current is None or current.id != row.category_id:
            name = (
                localized_text(ctx.lang, row.category_name_az, row.category_name_ru, fallback_other=False)
                or row.category_pos_name
            )
            current = GuestCategoryOut(id=row.category_id, name=name, items=[])
            categories.append(current)
        current.items.append(GuestMenuItemOut(**_item_fields(ctx, row)))
    return GuestMenuResponse(currency=ctx.currency, lang=ctx.lang, categories=categories)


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
    statement, _ = _visible_items_select(
        ctx,
        MenuItemMeta.description_az,
        MenuItemMeta.description_ru,
        MenuItemMeta.ingredients_az,
        MenuItemMeta.ingredients_ru,
        MenuItemMeta.prep_minutes,
        func.coalesce(MenuItemMeta.allergens_verified, false()).label("allergens_verified"),
        for_ai=for_ai,
    )
    row = (await session.execute(statement.where(MenuItem.id == item_id))).one_or_none()
    if row is None:
        raise MenuItemNotFoundError
    if row.price is None:
        _warn_no_price(ctx, row.id)
        raise MenuItemNotFoundError
    verified = bool(row.allergens_verified)
    return GuestDishOut(
        **_item_fields(ctx, row),
        category_id=row.category_id,
        description=localized_text(ctx.lang, row.description_az, row.description_ru, fallback_other=True),
        ingredients=localized_text(ctx.lang, row.ingredients_az, row.ingredients_ru, fallback_other=True),
        prep_minutes=row.prep_minutes,
        allergens_verified=verified,
        allergens=await _load_allergens(session, ctx, row.id) if verified else None,
    )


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
    Порядок — как в меню, не больше ``query.limit``. Позиции без цены не находятся (как в ``list_menu``)."""
    statement, price = _visible_items_select(ctx, for_ai=for_ai)
    statement = statement.where(price.is_not(None))
    if query.query is not None:
        pattern = f"%{escape_like(query.query)}%"
        columns = (
            MenuItem.pos_name,
            MenuItemMeta.name_az,
            MenuItemMeta.name_ru,
            MenuItemMeta.description_az,
            MenuItemMeta.description_ru,
            MenuItemMeta.ingredients_az,
            MenuItemMeta.ingredients_ru,
        )
        statement = statement.where(or_(*(column.ilike(pattern, escape=LIKE_ESCAPE) for column in columns)))
    if query.category_id is not None:
        statement = statement.where(MenuItem.category_id == query.category_id)
    if query.max_price is not None:
        statement = statement.where(price <= query.max_price)
    if query.tags_all:
        statement = statement.where(MenuItemMeta.tags.contains(list(query.tags_all)))
    if query.exclude_allergens:
        has_excluded = exists(
            select(MenuItemAllergen.menu_item_id)
            .join(
                Allergen,
                and_(Allergen.tenant_id == MenuItemAllergen.tenant_id, Allergen.id == MenuItemAllergen.allergen_id),
            )
            .where(
                MenuItemAllergen.tenant_id == ctx.tenant_id,
                MenuItemAllergen.menu_item_id == MenuItem.id,
                Allergen.code.in_(list(query.exclude_allergens)),
            )
        )
        statement = statement.where(MenuItemMeta.allergens_verified.is_(true()), ~has_excluded)
    if query.only_available:
        statement = statement.where(MenuItem.is_available.is_(true()))
    rows = (await session.execute(_menu_order(statement).limit(query.limit))).all()
    return _items_out(ctx, rows)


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
    statement, _ = _visible_items_select(ctx, for_ai=False)
    statement = statement.where(MenuItem.id == item_id)
    row = (await session.execute(statement)).one_or_none()
    if row is None:
        raise MenuItemNotFoundError
    if row.price is None:
        _warn_no_price(ctx, row.id)
        raise MenuItemNotFoundError
    if require_available and not row.is_available:
        raise MenuItemUnavailableError
    return OrderableItem(menu_item_id=row.id, name=_item_name(ctx, row), price=row.price, is_available=row.is_available)


def localized_text(lang: Lang, az: str | None, ru: str | None, *, fallback_other: bool) -> str | None:
    """Текст на ``lang``; пустая строка — как отсутствие. ``fallback_other`` — при отсутствии взять
    текст на другом языке (описание, состав), иначе ``None`` (имя: вызывающий подставляет ``pos_name``)."""
    primary, other = (az, ru) if lang is Lang.AZ else (ru, az)
    if primary and primary.strip():
        return primary
    if fallback_other and other and other.strip():
        return other
    return None


def build_photo_url(photo_path: str | None) -> str | None:
    """``MEDIA_URL_PREFIX + urllib.parse.quote(photo_path)`` или ``None``. ``photo_path`` относительный
    и без ``..`` (CHECK ``menu_item_meta.photo_path``); файловая система не читается."""
    if not photo_path:
        return None
    return MEDIA_URL_PREFIX + quote(photo_path)


def format_weight_amount(amount: Decimal) -> str:
    """``Decimal`` веса → строка без лишних нулей и экспоненты: ``250.00`` → ``"250"``, ``0.50`` → ``"0.5"``."""
    return format(amount.normalize(), "f")


def escape_like(text: str) -> str:
    """Экранирование ``\\``, ``%``, ``_`` для ``ILIKE … ESCAPE '\\'``: подстрока гостя или модели —
    данные, а не шаблон."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


# ---------------------------------------------------------------- запросы


def _price_aliases() -> tuple[Any, Any]:
    return aliased(MenuItemPrice, name="p_tier"), aliased(MenuItemPrice, name="p_default")


def _non_empty(column: Any) -> ColumnElement[bool]:
    """``length(btrim(col)) > 0``; ``NULL`` — ``false`` (как ``localized_text``: пустое — отсутствие)."""
    return func.coalesce(func.length(func.btrim(column)) > 0, false())


def _visible_items_select(ctx: GuestContext, *extra: Any, for_ai: bool) -> tuple[Select[Any], ColumnElement[Any]]:
    """Видимые позиции заведения с ценой по тарифу стола (ADR-10.2, ADR-10.3) и колонками краткой карточки.

    Цена в выборке — ``COALESCE(p_tier.price, p_default.price)`` (``price``); строки без цены не
    отфильтрованы — вызывающий решает сам (WARNING или фильтр). Возвращает запрос и выражение цены."""
    p_tier, p_default = _price_aliases()
    price = func.coalesce(p_tier.price, p_default.price)
    statement = (
        select(
            MenuItem.id,
            MenuItem.category_id,
            MenuItem.pos_name,
            MenuItem.is_available,
            price.label("price"),
            MenuItemMeta.name_az,
            MenuItemMeta.name_ru,
            MenuItemMeta.photo_path,
            MenuItemMeta.weight_amount,
            MenuItemMeta.weight_unit,
            MenuItemMeta.tags,
            MenuItemMeta.spice_level,
            or_(
                _non_empty(MenuItemMeta.description_az),
                _non_empty(MenuItemMeta.description_ru),
                _non_empty(MenuItemMeta.ingredients_az),
                _non_empty(MenuItemMeta.ingredients_ru),
            ).label("has_description"),
            *extra,
        )
        .select_from(MenuItem)
        .join(Category, and_(Category.tenant_id == MenuItem.tenant_id, Category.id == MenuItem.category_id))
        .outerjoin(
            p_tier,
            and_(
                p_tier.tenant_id == MenuItem.tenant_id,
                p_tier.menu_item_id == MenuItem.id,
                p_tier.price_tier == ctx.price_tier,
            ),
        )
        .outerjoin(
            p_default,
            and_(
                p_default.tenant_id == MenuItem.tenant_id,
                p_default.menu_item_id == MenuItem.id,
                p_default.price_tier == DEFAULT_PRICE_TIER,
            ),
        )
        .outerjoin(
            MenuItemMeta,
            and_(MenuItemMeta.tenant_id == MenuItem.tenant_id, MenuItemMeta.menu_item_id == MenuItem.id),
        )
        .where(
            MenuItem.tenant_id == ctx.tenant_id,
            MenuItem.is_hidden.is_(false()),
            Category.is_hidden.is_(false()),
        )
    )
    if for_ai:
        statement = statement.where(func.coalesce(MenuItemMeta.visible_to_ai, true()).is_(true()))
    return statement, price


def _menu_order(statement: Select[Any]) -> Select[Any]:
    return statement.order_by(Category.sort_key, Category.id, MenuItem.sort_key, MenuItem.id)


def _warn_no_price(ctx: GuestContext, item_id: uuid.UUID) -> None:
    logger.warning(
        "У позиции меню нет цены ни по тарифу стола, ни по умолчанию — гостю не показывается",
        extra={"tenant_id": str(ctx.tenant_id), "menu_item_id": str(item_id)},
    )


def _item_name(ctx: GuestContext, row: Row[Any]) -> str:
    return localized_text(ctx.lang, row.name_az, row.name_ru, fallback_other=False) or row.pos_name


def _item_fields(ctx: GuestContext, row: Row[Any]) -> dict[str, Any]:
    """Поля ``GuestMenuItemOut`` из строки ``_visible_items_select`` (цена уже проверена на ``None``)."""
    weight = None
    if row.weight_amount is not None and row.weight_unit is not None:
        weight = WeightOut(amount=format_weight_amount(row.weight_amount), unit=WeightUnit(row.weight_unit))
    return {
        "id": row.id,
        "name": _item_name(ctx, row),
        "price": row.price,
        "is_available": row.is_available,
        "photo_url": build_photo_url(row.photo_path),
        "weight": weight,
        "tags": list(row.tags or []),
        "spice_level": row.spice_level,
        "has_description": bool(row.has_description),
    }


def _items_out(ctx: GuestContext, rows: Sequence[Row[Any]]) -> list[GuestMenuItemOut]:
    return [GuestMenuItemOut(**_item_fields(ctx, row)) for row in rows]


async def _load_allergens(session: AsyncSession, ctx: GuestContext, item_id: uuid.UUID) -> list[AllergenOut]:
    statement = (
        select(Allergen.code, Allergen.name_az, Allergen.name_ru)
        .join(
            MenuItemAllergen,
            and_(MenuItemAllergen.tenant_id == Allergen.tenant_id, MenuItemAllergen.allergen_id == Allergen.id),
        )
        .where(
            Allergen.tenant_id == ctx.tenant_id,
            MenuItemAllergen.tenant_id == ctx.tenant_id,
            MenuItemAllergen.menu_item_id == item_id,
        )
        .order_by(Allergen.sort_order, Allergen.code)
    )
    rows = (await session.execute(statement)).all()
    return [AllergenOut(code=row.code, name=row.name_az if ctx.lang is Lang.AZ else row.name_ru) for row in rows]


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
