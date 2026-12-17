"""Меню гостя на настоящем PostgreSQL (#88, #89, #91, #95, #99, #100; ADR-10.2, 10.3, 10.6; spec AC-1…AC-4,
AC-12, AC-13, E-1…E-6, E-22, E-24, E-25; NFR-1).

Сервисы ``app.guest.menu`` вызываются без HTTP с ``GuestContext`` — так же их вызовут функции ИИ #11.
"""

from __future__ import annotations

import logging
import time
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import event, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.ids import new_id
from app.guest.context import GuestContext
from app.guest.errors import MenuItemNotFoundError, MenuItemUnavailableError
from app.guest.menu import get_dish, list_menu, resolve_orderable_item, search_menu
from app.models.enums import Lang
from app.models.menu import Category, MenuItem, MenuItemPrice
from app.models.tenant import Table, Tenant
from app.models.visit import Visit
from app.schemas.guest_menu import MenuSearchQuery
from tests.db.factories import create_allergen, create_table, create_tenant, create_visit
from tests.db.guest_menu_data import category, dish, guest_ctx

pytestmark = pytest.mark.db


@pytest.fixture
async def tenant(db_session: AsyncSession) -> Tenant:
    return await create_tenant(db_session, name="Кафе А", languages=["az", "ru"])


@pytest.fixture
async def table(db_session: AsyncSession, tenant: Tenant) -> Table:
    return await create_table(db_session, tenant.id, name="VIP 1", price_tier="vip")


@pytest.fixture
async def visit(db_session: AsyncSession, tenant: Tenant, table: Table) -> Visit:
    return await create_visit(db_session, tenant.id, table.id)


@pytest.fixture
def ctx(tenant: Tenant, table: Table, visit: Visit) -> GuestContext:
    return guest_ctx(tenant, table, visit)


def _names(menu: Any) -> list[tuple[str, list[str]]]:
    return [(c.name, [i.name for i in c.items]) for c in menu.categories]


# ================================================================ #88: тариф стола, порядок, язык


async def test_menu_prices_by_table_tier_with_default_fallback(
    db_session: AsyncSession, tenant: Tenant, ctx: GuestContext
) -> None:
    """AC-1, E-1: цена по тарифу стола ``vip``, без неё — ``default``; в ответе нет тарифа и ``external_id``."""
    mains = await category(db_session, tenant.id, "Esas", name_ru="Горячее", sort_key="2")
    drinks = await category(db_session, tenant.id, "Ickiler", name_ru="Напитки", sort_key="1")
    await dish(db_session, tenant.id, mains.id, "Kabab", prices={"default": "8.00", "vip": "10.00"}, sort_key="1")
    await dish(db_session, tenant.id, drinks.id, "Cay", prices={"default": "2.00"}, meta={"name_ru": "Чай"})

    menu = await list_menu(db_session, ctx)

    assert (menu.currency, menu.lang) == ("AZN", Lang.RU)
    assert _names(menu) == [("Напитки", ["Чай"]), ("Горячее", ["Kabab"])]
    prices = {item.name: item.price for c in menu.categories for item in c.items}
    assert prices == {"Чай": Decimal("2.00"), "Kabab": Decimal("10.00")}
    dumped = menu.model_dump_json()
    for leaked in ("price_tier", "vip", "external_id", "visible_to_ai", "pos_name", str(tenant.id)):
        assert leaked not in dumped
    assert '"price":"10.00"' in dumped


async def test_menu_default_tier_table(db_session: AsyncSession, tenant: Tenant, visit: Visit) -> None:
    table = await create_table(db_session, tenant.id, name="Стол 2")
    ctx = guest_ctx(tenant, table, await create_visit(db_session, tenant.id, table.id))
    cat = await category(db_session, tenant.id, "Esas")
    await dish(db_session, tenant.id, cat.id, "Kabab", prices={"default": "8.00", "vip": "10.00"})
    [item] = (await list_menu(db_session, ctx)).categories[0].items
    assert item.price == Decimal("8.00")


async def test_menu_order_by_sort_key_then_id(db_session: AsyncSession, tenant: Tenant, ctx: GuestContext) -> None:
    """ADR-10.6: категории и позиции по ``sort_key`` (побайтно, ``COLLATE "C"``), затем ``id``."""
    second = await category(db_session, tenant.id, "B", sort_key="b")
    first = await category(db_session, tenant.id, "A", sort_key="B")  # "B" < "b" побайтно
    for name, key in (("z", "2"), ("y", "10"), ("x", "2")):
        await dish(db_session, tenant.id, second.id, name, sort_key=key)
    await dish(db_session, tenant.id, first.id, "only")
    assert _names(await list_menu(db_session, ctx)) == [("A", ["only"]), ("B", ["y", "z", "x"])]


async def test_menu_language_and_fallback_to_pos_name(
    db_session: AsyncSession, tenant: Tenant, table: Table, visit: Visit
) -> None:
    """E-3: имя позиции и категории на языке сессии, иначе ``pos_name``."""
    cat = await category(db_session, tenant.id, "Sorbalar", name_az="Şorbalar", name_ru="Супы")
    await dish(db_session, tenant.id, cat.id, "Mercimek", meta={"name_az": "Mərcimək şorbası", "name_ru": ""})
    ru = await list_menu(db_session, guest_ctx(tenant, table, visit, lang=Lang.RU))
    az = await list_menu(db_session, guest_ctx(tenant, table, visit, lang=Lang.AZ))
    assert _names(ru) == [("Супы", ["Mercimek"])]
    assert _names(az) == [("Şorbalar", ["Mərcimək şorbası"])]
    assert az.lang is Lang.AZ


async def test_menu_card_fields(db_session: AsyncSession, tenant: Tenant, ctx: GuestContext) -> None:
    """ADR-10.6: краткая карточка — фото, вес строкой, теги, острота, ``has_description``."""
    cat = await category(db_session, tenant.id, "Esas")
    await dish(
        db_session,
        tenant.id,
        cat.id,
        "Full",
        meta={
            "photo_path": "menu/суп.jpg",
            "weight_amount": Decimal("250.00"),
            "weight_unit": "g",
            "tags": ["vegetarian", "spicy"],
            "spice_level": 2,
            "ingredients_az": "su",
        },
    )
    await dish(db_session, tenant.id, cat.id, "Blank", meta={"description_ru": "   "})
    await dish(db_session, tenant.id, cat.id, "NoMeta")
    items = {i.name: i for i in (await list_menu(db_session, ctx)).categories[0].items}
    full = items["Full"]
    assert full.photo_url == "/media/menu/%D1%81%D1%83%D0%BF.jpg"
    assert full.weight is not None and (full.weight.amount, full.weight.unit) == ("250", "g")
    assert (full.tags, full.spice_level, full.has_description, full.is_available) == (
        ["vegetarian", "spicy"],
        2,
        True,
        True,
    )
    for name in ("Blank", "NoMeta"):
        item = items[name]
        assert (item.photo_url, item.weight, item.tags, item.spice_level, item.has_description) == (
            None,
            None,
            [],
            None,
            False,
        )


async def test_menu_category_filter_and_tenant_isolation(
    db_session: AsyncSession, tenant: Tenant, ctx: GuestContext
) -> None:
    """``get_menu(category)`` #11 и NFR-4: только своё заведение; чужая категория — пустой список."""
    soups = await category(db_session, tenant.id, "Soups")
    mains = await category(db_session, tenant.id, "Mains")
    await dish(db_session, tenant.id, soups.id, "Soup")
    await dish(db_session, tenant.id, mains.id, "Kabab")
    other = await create_tenant(db_session, name="Кафе Б")
    foreign = await category(db_session, other.id, "Foreign")
    await dish(db_session, other.id, foreign.id, "Foreign dish")

    # sort_key одинаковый — порядок по id (UUIDv7, порядок создания); чужого заведения нет.
    assert _names(await list_menu(db_session, ctx)) == [("Soups", ["Soup"]), ("Mains", ["Kabab"])]
    assert _names(await list_menu(db_session, ctx, category_id=soups.id)) == [("Soups", ["Soup"])]
    assert (await list_menu(db_session, ctx, category_id=foreign.id)).categories == []


# ================================================================ #91, #95: скрытые, без цены, стоп-лист


async def test_hidden_and_priceless_items_are_invisible(
    db_session: AsyncSession, tenant: Tenant, ctx: GuestContext, caplog: pytest.LogCaptureFixture
) -> None:
    """AC-3, E-2, E-6: скрытая позиция, позиция скрытой категории, без цены — нет в меню, 404 в карточке и
    при добавлении; пустые и скрытые категории не отдаются; без цены — WARNING с ``tenant_id``/``menu_item_id``."""
    visible = await category(db_session, tenant.id, "Visible", sort_key="1")
    hidden_cat = await category(db_session, tenant.id, "HiddenCat", is_hidden=True)
    await category(db_session, tenant.id, "Empty")
    stop = await category(db_session, tenant.id, "AllStop", sort_key="2")
    ok = await dish(db_session, tenant.id, visible.id, "Ok")
    hidden = await dish(db_session, tenant.id, visible.id, "Okroshka", is_hidden=True)
    in_hidden_cat = await dish(db_session, tenant.id, hidden_cat.id, "InHiddenCat")
    priceless = await dish(db_session, tenant.id, visible.id, "Priceless", prices={"other": "3.00"})
    await dish(db_session, tenant.id, stop.id, "Dolma", is_available=False)

    with caplog.at_level(logging.WARNING, logger="app.guest.menu"):
        menu = await list_menu(db_session, ctx)
    assert _names(menu) == [("Visible", ["Ok"]), ("AllStop", ["Dolma"])]
    assert menu.categories[1].items[0].is_available is False
    [warning] = [r for r in caplog.records if r.name == "app.guest.menu"]
    assert warning.menu_item_id == str(priceless.id)  # type: ignore[attr-defined]
    assert warning.tenant_id == str(tenant.id)  # type: ignore[attr-defined]

    for item in (hidden, in_hidden_cat, priceless):
        with pytest.raises(MenuItemNotFoundError):
            await get_dish(db_session, ctx, item.id)
        with pytest.raises(MenuItemNotFoundError):
            await resolve_orderable_item(db_session, ctx, item.id)
    assert (await get_dish(db_session, ctx, ok.id)).name == "Ok"
    with pytest.raises(MenuItemNotFoundError):
        await get_dish(db_session, ctx, uuid.uuid4())


async def test_stop_list_item_visible_but_not_orderable(
    db_session: AsyncSession, tenant: Tenant, ctx: GuestContext
) -> None:
    """AC-4, ADR-10.3: стоп-лист виден в карточке; ``resolve_orderable_item`` — 409-ошибка, без проверки — цена."""
    cat = await category(db_session, tenant.id, "Esas")
    dolma = await dish(db_session, tenant.id, cat.id, "Dolma", prices={"default": "6.00"}, is_available=False)
    assert (await get_dish(db_session, ctx, dolma.id)).is_available is False
    with pytest.raises(MenuItemUnavailableError):
        await resolve_orderable_item(db_session, ctx, dolma.id)
    item = await resolve_orderable_item(db_session, ctx, dolma.id, require_available=False)
    assert (item.price, item.is_available, item.name) == (Decimal("6.00"), False, "Dolma")


async def test_foreign_tenant_item_not_found(db_session: AsyncSession, ctx: GuestContext) -> None:
    """AC-12, E-22: позиция другого заведения неотличима от несуществующей."""
    other = await create_tenant(db_session, name="Кафе Б")
    foreign = await dish(db_session, other.id, (await category(db_session, other.id, "X")).id, "Foreign")
    with pytest.raises(MenuItemNotFoundError):
        await get_dish(db_session, ctx, foreign.id)
    with pytest.raises(MenuItemNotFoundError):
        await resolve_orderable_item(db_session, ctx, foreign.id)


# ================================================================ #89: карточка и аллергены


async def test_dish_card_allergens_unknown_without_flag(
    db_session: AsyncSession, tenant: Tenant, ctx: GuestContext
) -> None:
    """AC-2: привязанный аллерген без ``allergens_verified`` не отдаётся — ``allergens: null``."""
    gluten = await create_allergen(db_session, tenant.id)
    cat = await category(db_session, tenant.id, "Esas")
    soup = await dish(
        db_session,
        tenant.id,
        cat.id,
        "Soup",
        prices={"default": "4.00", "vip": "4.50"},
        meta={"description_ru": "Описание", "ingredients_ru": "Чечевица", "prep_minutes": 15},
        allergens=[gluten.id],
    )
    card = await get_dish(db_session, ctx, soup.id)
    assert (card.category_id, card.price, card.description, card.ingredients, card.prep_minutes) == (
        cat.id,
        Decimal("4.50"),
        "Описание",
        "Чечевица",
        15,
    )
    assert (card.allergens_verified, card.allergens) == (False, None)
    assert card.has_description is True


async def test_dish_card_verified_allergens_localized_and_ordered(
    db_session: AsyncSession, tenant: Tenant, table: Table, visit: Visit
) -> None:
    """AI-2: при флаге — список на языке сессии по ``sort_order, code``; пустой список — «аллергенов нет»."""
    milk = await create_allergen(db_session, tenant.id, code="milk", name_az="Süd", name_ru="Молоко", sort_order=20)
    eggs = await create_allergen(db_session, tenant.id, code="eggs", name_az="Yumurta", name_ru="Яйца", sort_order=10)
    cat = await category(db_session, tenant.id, "Esas")
    cake = await dish(
        db_session, tenant.id, cat.id, "Cake", meta={"allergens_verified": True}, allergens=[milk.id, eggs.id]
    )
    salad = await dish(db_session, tenant.id, cat.id, "Salad", meta={"allergens_verified": True})
    az = await get_dish(db_session, guest_ctx(tenant, table, visit, lang=Lang.AZ), cake.id)
    assert [(a.code, a.name) for a in az.allergens or []] == [("eggs", "Yumurta"), ("milk", "Süd")]
    ru = await get_dish(db_session, guest_ctx(tenant, table, visit, lang=Lang.RU), cake.id)
    assert [a.name for a in ru.allergens or []] == ["Яйца", "Молоко"]
    empty = await get_dish(db_session, guest_ctx(tenant, table, visit), salad.id)
    assert (empty.allergens_verified, empty.allergens) == (True, [])


async def test_dish_text_fallback_to_other_language(
    db_session: AsyncSession, tenant: Tenant, table: Table, visit: Visit
) -> None:
    """E-4: описание и состав — язык сессии → другой язык → ``null``."""
    cat = await category(db_session, tenant.id, "Esas")
    item = await dish(db_session, tenant.id, cat.id, "X", meta={"description_az": "Təsvir", "ingredients_ru": "Состав"})
    ru = await get_dish(db_session, guest_ctx(tenant, table, visit, lang=Lang.RU), item.id)
    assert (ru.description, ru.ingredients) == ("Təsvir", "Состав")
    az = await get_dish(db_session, guest_ctx(tenant, table, visit, lang=Lang.AZ), item.id)
    assert (az.description, az.ingredients) == ("Təsvir", "Состав")
    bare = await dish(db_session, tenant.id, cat.id, "Bare")
    card = await get_dish(db_session, guest_ctx(tenant, table, visit), bare.id)
    assert (card.description, card.ingredients, card.prep_minutes, card.has_description) == (None, None, None, False)


# ================================================================ #100: for_ai и поиск


async def test_for_ai_hides_not_visible_to_ai(db_session: AsyncSession, tenant: Tenant, ctx: GuestContext) -> None:
    """E-24: ``visible_to_ai = false`` — экран показывает, ``for_ai`` — нет (меню, карточка, поиск);
    добавление гостем разрешено (``resolve_orderable_item`` не смотрит на флаг)."""
    cat = await category(db_session, tenant.id, "Sorbalar")
    secret = await dish(db_session, tenant.id, cat.id, "Sorba gunun", meta={"visible_to_ai": False})
    await dish(db_session, tenant.id, cat.id, "Sorba mercimek")
    assert _names(await list_menu(db_session, ctx)) == [("Sorbalar", ["Sorba gunun", "Sorba mercimek"])]
    assert _names(await list_menu(db_session, ctx, for_ai=True)) == [("Sorbalar", ["Sorba mercimek"])]
    assert (await get_dish(db_session, ctx, secret.id)).name == "Sorba gunun"
    with pytest.raises(MenuItemNotFoundError):
        await get_dish(db_session, ctx, secret.id, for_ai=True)
    found = await search_menu(db_session, ctx, MenuSearchQuery(query="sorba"), for_ai=True)
    assert [i.name for i in found] == ["Sorba mercimek"]
    found_screen = await search_menu(db_session, ctx, MenuSearchQuery(query="sorba"), for_ai=False)
    assert len(found_screen) == 2
    assert (await resolve_orderable_item(db_session, ctx, secret.id)).menu_item_id == secret.id


async def test_search_menu_ai_scenario(db_session: AsyncSession, tenant: Tenant, ctx: GuestContext) -> None:
    """AC-13: «суп», без глютена, до 6.00, ``for_ai`` — только «Чечевичный суп» по тарифу стола."""
    gluten = await create_allergen(db_session, tenant.id)
    soups = await category(db_session, tenant.id, "Sorbalar")
    verified = {"allergens_verified": True}
    await dish(
        db_session,
        tenant.id,
        soups.id,
        "Mercimek",
        prices={"default": "4.00", "vip": "4.50"},
        meta={**verified, "name_ru": "Чечевичный суп"},
    )
    await dish(
        db_session,
        tenant.id,
        soups.id,
        "Erishte",
        prices={"default": "5.00"},
        meta={**verified, "name_ru": "Суп-лапша"},
        allergens=[gluten.id],
    )
    await dish(db_session, tenant.id, soups.id, "Gobelek", prices={"default": "4.00"}, meta={"name_ru": "Грибной суп"})
    await dish(
        db_session, tenant.id, soups.id, "Xarcho", prices={"default": "9.00"}, meta={**verified, "name_ru": "Суп харчо"}
    )
    await dish(
        db_session,
        tenant.id,
        soups.id,
        "Gunun",
        prices={"default": "3.00"},
        meta={**verified, "name_ru": "Суп дня", "visible_to_ai": False},
    )

    query = MenuSearchQuery(query="суп", exclude_allergens=["gluten"], max_price="6.00")
    result = await search_menu(db_session, ctx, query, for_ai=True)

    assert [(i.name, i.price) for i in result] == [("Чечевичный суп", Decimal("4.50"))]
    assert result[0].model_dump(mode="json")["price"] == "4.50"


async def test_search_menu_filters(db_session: AsyncSession, tenant: Tenant, ctx: GuestContext) -> None:
    """Фильтры ``search_menu``: подстрока в описании/составе на любом языке, категория, теги, наличие, лимит;
    скрытые и без цены не находятся (E-25); ``%``/``_`` в запросе — литералы (AI-3)."""
    a = await category(db_session, tenant.id, "A", sort_key="1")
    b = await category(db_session, tenant.id, "B", sort_key="2")
    await dish(db_session, tenant.id, a.id, "One", meta={"description_az": "Ləzzətli PLOV", "tags": ["hot", "meat"]})
    await dish(db_session, tenant.id, a.id, "Two", meta={"ingredients_ru": "рис, плов", "tags": ["hot"]})
    await dish(db_session, tenant.id, b.id, "Plov stop", is_available=False)
    await dish(db_session, tenant.id, b.id, "Plov hidden", is_hidden=True)
    await dish(db_session, tenant.id, b.id, "Plov priceless", prices={})
    await dish(db_session, tenant.id, b.id, "100% plov_x")

    async def names(**params: Any) -> list[str]:
        return [i.name for i in await search_menu(db_session, ctx, MenuSearchQuery(**params), for_ai=True)]

    assert await names(query="plov") == ["One", "100% plov_x"]
    assert await names(query="плов") == ["Two"]
    assert await names(query="plov", only_available=False) == ["One", "Plov stop", "100% plov_x"]
    assert await names(query="plov", category_id=b.id) == ["100% plov_x"]
    assert await names(tags_all=["hot"]) == ["One", "Two"]
    assert await names(tags_all=["hot", "meat"]) == ["One"]
    assert await names(query="100%") == ["100% plov_x"]
    assert await names(query="%") == ["100% plov_x"]
    assert await names(query="v_x") == ["100% plov_x"]
    assert await names(query="o_e") == []
    assert await names(limit=2) == ["One", "Two"]
    assert await names(max_price="0.99") == []
    assert await names(exclude_allergens=["gluten"]) == []  # непроверенные аллергены исключаются


async def test_search_menu_tenant_isolation(db_session: AsyncSession, ctx: GuestContext) -> None:
    other = await create_tenant(db_session, name="Кафе Б")
    await dish(db_session, other.id, (await category(db_session, other.id, "X")).id, "Plov foreign")
    assert await search_menu(db_session, ctx, MenuSearchQuery(query="plov")) == []


# ================================================================ NFR-1: 2000 позиций — один запрос


async def test_list_menu_2000_items_single_query(db_session: AsyncSession, tenant: Tenant, ctx: GuestContext) -> None:
    """NFR-1, ADR-10.6: 2000 позиций в 20 категориях — один SQL-запрос ``list_menu`` и < 500 мс."""
    categories = [
        {
            "id": new_id(),
            "tenant_id": tenant.id,
            "external_id": f"c{n}",
            "pos_name": f"Cat {n:02}",
            "sort_key": f"{n:02}",
        }
        for n in range(20)
    ]
    await db_session.execute(insert(Category), categories)
    items: list[dict[str, Any]] = []
    prices: list[dict[str, Any]] = []
    for n in range(2000):
        item_id = new_id()
        items.append(
            {
                "id": item_id,
                "tenant_id": tenant.id,
                "category_id": categories[n % 20]["id"],
                "external_id": f"m{n}",
                "pos_name": f"Dish {n}",
                "currency": "AZN",
                "sort_key": f"{n:05}",
            }
        )
        prices.append(
            {"tenant_id": tenant.id, "menu_item_id": item_id, "price_tier": "default", "price": Decimal("5.00")}
        )
    await db_session.execute(insert(MenuItem), items)
    await db_session.execute(insert(MenuItemPrice), prices)
    await db_session.flush()

    connection = await db_session.connection()
    statements: list[str] = []

    def count(*args: Any) -> None:
        statements.append(args[2])

    event.listen(connection.sync_connection, "before_cursor_execute", count)
    try:
        started = time.perf_counter()
        menu = await list_menu(db_session, ctx)
        elapsed = time.perf_counter() - started
    finally:
        event.remove(connection.sync_connection, "before_cursor_execute", count)

    assert len(statements) == 1
    assert len(menu.categories) == 20
    assert sum(len(c.items) for c in menu.categories) == 2000
    assert elapsed < 0.5


# ================================================================ G5 (tester): недостающие проверки spec


async def test_dish_card_price_default_fallback_for_vip_table(
    db_session: AsyncSession, tenant: Tenant, ctx: GuestContext
) -> None:
    """E-1 (карточка): стол ``vip``, у позиции только ``default`` — карточка с ценой ``default``;
    при наличии ``vip`` — цена ``vip``."""
    cat = await category(db_session, tenant.id, "Esas")
    tea = await dish(db_session, tenant.id, cat.id, "Cay", prices={"default": "2.00"})
    kabab = await dish(db_session, tenant.id, cat.id, "Kabab", prices={"default": "8.00", "vip": "10.00"})
    assert (await get_dish(db_session, ctx, tea.id)).model_dump(mode="json")["price"] == "2.00"
    assert (await get_dish(db_session, ctx, kabab.id)).price == Decimal("10.00")


async def test_priceless_dish_card_and_order_log_warning(
    db_session: AsyncSession, tenant: Tenant, ctx: GuestContext, caplog: pytest.LogCaptureFixture
) -> None:
    """E-2: позиция без цены тарифа и без ``default`` — 404 в карточке и при добавлении, неотличимо от
    несуществующей; WARNING с ``tenant_id``/``menu_item_id`` из ``get_dish`` и ``resolve_orderable_item``."""
    cat = await category(db_session, tenant.id, "Esas")
    priceless = await dish(db_session, tenant.id, cat.id, "Priceless", prices={"other": "3.00"})
    with caplog.at_level(logging.WARNING, logger="app.guest.menu"):
        with pytest.raises(MenuItemNotFoundError) as card_error:
            await get_dish(db_session, ctx, priceless.id)
        with pytest.raises(MenuItemNotFoundError):
            await resolve_orderable_item(db_session, ctx, priceless.id)
    with pytest.raises(MenuItemNotFoundError) as missing_error:
        await get_dish(db_session, ctx, uuid.uuid4())
    assert type(card_error.value) is type(missing_error.value)
    records = [r for r in caplog.records if r.name == "app.guest.menu"]
    assert len(records) == 2
    for record in records:
        assert record.levelno == logging.WARNING
        assert record.menu_item_id == str(priceless.id)  # type: ignore[attr-defined]
        assert record.tenant_id == str(tenant.id)  # type: ignore[attr-defined]


async def test_category_name_falls_back_to_pos_name(
    db_session: AsyncSession, tenant: Tenant, table: Table, visit: Visit
) -> None:
    """E-3 (категория): нет названия категории на языке сессии (нет или только пробелы) — ``pos_name``;
    на другом языке название не берётся."""
    first = await category(db_session, tenant.id, "Sorbalar", name_az="Şorbalar", sort_key="1")
    second = await category(db_session, tenant.id, "Salatlar", name_ru="   ", sort_key="2")
    await dish(db_session, tenant.id, first.id, "Mercimek")
    await dish(db_session, tenant.id, second.id, "Coban")
    ru = await list_menu(db_session, guest_ctx(tenant, table, visit, lang=Lang.RU))
    assert [c.name for c in ru.categories] == ["Sorbalar", "Salatlar"]
    az = await list_menu(db_session, guest_ctx(tenant, table, visit, lang=Lang.AZ))
    assert [c.name for c in az.categories] == ["Şorbalar", "Salatlar"]


async def test_menu_reads_do_not_extend_visit(
    db_session: AsyncSession, tenant: Tenant, ctx: GuestContext, visit: Visit
) -> None:
    """FR-1: чтение меню, карточки и поиск не продлевают визит (``last_activity_at`` не меняется)."""
    cat = await category(db_session, tenant.id, "Esas")
    soup = await dish(db_session, tenant.id, cat.id, "Soup")
    past = datetime.now(UTC) - timedelta(hours=2)
    await db_session.execute(update(Visit).where(Visit.id == visit.id).values(last_activity_at=past))
    await list_menu(db_session, ctx)
    await get_dish(db_session, ctx, soup.id)
    await search_menu(db_session, ctx, MenuSearchQuery(query="soup"))
    last = (await db_session.execute(select(Visit.last_activity_at).where(Visit.id == visit.id))).scalar_one()
    assert last == past


async def test_category_of_priceless_or_ai_hidden_items_is_not_returned(
    db_session: AsyncSession, tenant: Tenant, ctx: GuestContext
) -> None:
    """E-6, FR-3: категория, где все позиции без цены, не отдаётся; для ``for_ai`` не отдаётся категория,
    где все позиции «не предлагать ботом» (E-24)."""
    priceless_cat = await category(db_session, tenant.id, "OnlyPriceless", sort_key="1")
    secret_cat = await category(db_session, tenant.id, "OnlySecret", sort_key="2")
    await dish(db_session, tenant.id, priceless_cat.id, "P", prices={})
    await dish(db_session, tenant.id, secret_cat.id, "S", meta={"visible_to_ai": False})
    assert _names(await list_menu(db_session, ctx)) == [("OnlySecret", ["S"])]
    assert (await list_menu(db_session, ctx, for_ai=True)).categories == []


async def test_search_menu_price_by_table_tier_and_default_limit(
    db_session: AsyncSession, tenant: Tenant, ctx: GuestContext
) -> None:
    """FR-13, AC-13: ``max_price`` сравнивается с ценой тарифа стола (``vip``, иначе ``default``), граница
    включительно; по умолчанию не больше 10 результатов, ``limit = 20`` — 20."""
    cat = await category(db_session, tenant.id, "Esas")
    await dish(db_session, tenant.id, cat.id, "A vip over", prices={"default": "5.00", "vip": "7.00"}, sort_key="1")
    await dish(db_session, tenant.id, cat.id, "B vip under", prices={"default": "9.00", "vip": "6.00"}, sort_key="2")
    await dish(db_session, tenant.id, cat.id, "C default", prices={"default": "5.50"}, sort_key="3")
    found = await search_menu(db_session, ctx, MenuSearchQuery(max_price="6.00"))
    assert [(i.name, i.price) for i in found] == [("B vip under", Decimal("6.00")), ("C default", Decimal("5.50"))]

    for n in range(25):
        await dish(db_session, tenant.id, cat.id, f"Many {n:02}", sort_key=f"5{n:02}")
    assert len(await search_menu(db_session, ctx, MenuSearchQuery(query="many"))) == 10
    many = await search_menu(db_session, ctx, MenuSearchQuery(query="many", limit=20))
    assert [i.name for i in many] == [f"Many {n:02}" for n in range(20)]
