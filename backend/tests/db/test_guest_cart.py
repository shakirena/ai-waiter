"""Корзина гостя на настоящем PostgreSQL (#90, #92…#99; ADR-10.2…10.5; spec AC-4…AC-12, E-7…E-22, E-27…E-30).

Сервисы ``app.guest.cart`` коммитят сами (DEC-007): в ``db_session`` commit фиксирует SAVEPOINT, а ошибка
откатывает его. Поэтому данные теста фиксируются (``commit``) до вызова сервиса, а ORM-объекты после
отката не читаются — идентификаторы сохраняются заранее. Гонка двух устройств — на отдельных соединениях
с настоящим commit и уборкой строк. HTTP-сценарии — приложение с ``get_session``, подменённым на сессию теста.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator, Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.api.deps import get_session
from app.api.guest_auth import GUEST_COOKIE_NAME
from app.core.config import Settings
from app.core.scheduler import TaskRegistry
from app.core.single.ratelimit import InMemoryRateLimiter
from app.guest import cart, visits
from app.guest.context import GuestContext
from app.guest.errors import (
    CartCommentTooLongError,
    CartLineNotFoundError,
    CartLinesLimitError,
    CartQtyLimitError,
    MenuItemNotFoundError,
    MenuItemUnavailableError,
    VisitClosedError,
)
from app.guest.limits import CartLimits
from app.main import create_app
from app.models.enums import VisitClosedBy
from app.models.menu import Category, MenuItem, MenuItemPrice
from app.models.tenant import Table, Tenant
from app.models.visit import CartItem, Visit
from app.schemas.guest_menu import CartLineStatus, GuestCartOut
from tests.conftest import make_settings
from tests.db.factories import create_table, create_tenant, create_visit
from tests.db.guest_menu_data import category, dish, guest_ctx, set_price
from tests.doubles import make_fake_container

pytestmark = pytest.mark.db

CART = "/api/guest/v1/cart"
CART_ITEMS = "/api/guest/v1/cart/items"
MENU = "/api/guest/v1/menu"
ENTRY = "/api/guest/v1/entry"


class Menu:
    """Меню заведения теста: ``soup`` (4.00 / vip 4.50), ``tea`` (2.00), ``dolma`` (стоп-лист, 6.00)."""

    def __init__(self, soup: uuid.UUID, tea: uuid.UUID, dolma: uuid.UUID, category_id: uuid.UUID) -> None:
        self.soup, self.tea, self.dolma, self.category_id = soup, tea, dolma, category_id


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
async def menu(db_session: AsyncSession, tenant: Tenant) -> Menu:
    cat = await category(db_session, tenant.id, "Esas")
    soup = await dish(
        db_session, tenant.id, cat.id, "Mercimek", prices={"default": "4.00", "vip": "4.50"}, meta={"name_ru": "Суп"}
    )
    tea = await dish(db_session, tenant.id, cat.id, "Cay", prices={"default": "2.00"})
    dolma = await dish(db_session, tenant.id, cat.id, "Dolma", prices={"default": "6.00"}, is_available=False)
    return Menu(soup.id, tea.id, dolma.id, cat.id)


@pytest.fixture
async def ctx(db_session: AsyncSession, tenant: Tenant, table: Table, visit: Visit, menu: Menu) -> GuestContext:
    context = guest_ctx(tenant, table, visit)
    await db_session.commit()  # данные теста переживают откат сервиса при ошибке
    return context


def _with_limits(ctx: GuestContext, **limits: int) -> GuestContext:
    return replace(ctx, cart_limits=CartLimits(**limits))


async def _rows(session: AsyncSession, ctx: GuestContext) -> list[tuple[uuid.UUID, int, str, Decimal, str]]:
    result = await session.execute(
        select(CartItem.menu_item_id, CartItem.qty, CartItem.comment, CartItem.price_at_add, CartItem.price_tier)
        .where(CartItem.tenant_id == ctx.tenant_id, CartItem.visit_id == ctx.visit_id)
        .order_by(CartItem.created_at, CartItem.id)
    )
    return [tuple(row) for row in result.all()]  # type: ignore[misc]


async def _last_activity(session: AsyncSession, visit_id: uuid.UUID) -> datetime:
    return (await session.execute(select(Visit.last_activity_at).where(Visit.id == visit_id))).scalar_one()


async def _age_visit(session: AsyncSession, visit_id: uuid.UUID) -> datetime:
    past = datetime.now(UTC) - timedelta(hours=2)
    await session.execute(update(Visit).where(Visit.id == visit_id).values(last_activity_at=past))
    await session.commit()
    return past


def _line(result: GuestCartOut, menu_item_id: uuid.UUID, comment: str = "") -> Any:
    [line] = [x for x in result.lines if x.menu_item_id == menu_item_id and x.comment == comment]
    return line


# ================================================================ #90: добавление и слияние


async def test_add_merges_same_item_and_comment(db_session: AsyncSession, ctx: GuestContext, menu: Menu) -> None:
    """AC-5: строка супа ``qty = 1`` (другое устройство) + ``qty = 2`` → одна строка ``qty = 3`` по тарифу
    стола; ``last_activity_at`` обновлён; ``price_at_add``/``price_tier`` — цена и тариф стола."""
    await cart.add_item(db_session, ctx, menu_item_id=menu.soup)
    past = await _age_visit(db_session, ctx.visit_id)

    result = await cart.add_item(db_session, ctx, menu_item_id=menu.soup, qty=2)

    [line] = result.lines
    assert (line.qty, line.status, line.unit_price, line.line_total) == (
        3,
        CartLineStatus.OK,
        Decimal("4.50"),
        Decimal("13.50"),
    )
    assert (line.name, line.comment, line.price_changed) == ("Суп", "", False)
    assert (result.total, result.item_count, result.has_unavailable, result.currency) == (
        Decimal("13.50"),
        3,
        False,
        "AZN",
    )
    assert await _rows(db_session, ctx) == [(menu.soup, 3, "", Decimal("4.50"), "vip")]
    assert await _last_activity(db_session, ctx.visit_id) > past


async def test_add_with_different_comment_creates_line(db_session: AsyncSession, ctx: GuestContext, menu: Menu) -> None:
    """FR-4, FR-6: нормализованный комментарий — ключ слияния; регистр значим (Q-4); ``price_tier`` —
    тариф стола, даже если цена взята из ``default`` (E-1)."""
    await cart.add_item(db_session, ctx, menu_item_id=menu.soup, comment="без лука")
    await cart.add_item(db_session, ctx, menu_item_id=menu.soup, comment="  без\t‮лука ")
    await cart.add_item(db_session, ctx, menu_item_id=menu.soup, comment="Без лука")
    result = await cart.add_item(db_session, ctx, menu_item_id=menu.tea)
    assert [(x.comment, x.qty) for x in result.lines] == [("без лука", 2), ("Без лука", 1), ("", 1)]
    assert (await _rows(db_session, ctx))[-1] == (menu.tea, 1, "", Decimal("2.00"), "vip")
    assert result.total == Decimal("4.50") * 3 + Decimal("2.00")


async def test_add_unknown_hidden_foreign_item_not_found(
    db_session: AsyncSession, ctx: GuestContext, menu: Menu, tenant: Tenant
) -> None:
    """AC-3, AC-12: скрытая, чужая, несуществующая позиция — ``MenuItemNotFoundError``, корзина не меняется."""
    other = await create_tenant(db_session, name="Кафе Б")
    foreign = await dish(db_session, other.id, (await category(db_session, other.id, "X")).id, "Foreign")
    hidden = await dish(db_session, ctx.tenant_id, menu.category_id, "Okroshka", is_hidden=True)
    ids = [foreign.id, hidden.id, uuid.uuid4()]
    await db_session.commit()
    for item_id in ids:
        with pytest.raises(MenuItemNotFoundError):
            await cart.add_item(db_session, ctx, menu_item_id=item_id)
    assert await _rows(db_session, ctx) == []


async def test_add_stop_list_item_unavailable(db_session: AsyncSession, ctx: GuestContext, menu: Menu) -> None:
    """AC-4: позиция в стоп-листе — ``MenuItemUnavailableError`` (409), корзина не меняется."""
    await cart.add_item(db_session, ctx, menu_item_id=menu.tea)
    with pytest.raises(MenuItemUnavailableError):
        await cart.add_item(db_session, ctx, menu_item_id=menu.dolma)
    assert [row[0] for row in await _rows(db_session, ctx)] == [menu.tea]


# ================================================================ #97: лимиты


async def test_qty_limit_on_add_and_merge(db_session: AsyncSession, ctx: GuestContext, menu: Menu) -> None:
    """AC-10: ``max_qty = 20``, строка чая 18 + 5 → ``CartQtyLimitError``, ``qty`` остаётся 18; 18 + 2 — можно."""
    await cart.add_item(db_session, ctx, menu_item_id=menu.tea, qty=18)
    with pytest.raises(CartQtyLimitError):
        await cart.add_item(db_session, ctx, menu_item_id=menu.tea, qty=5)
    assert [row[1] for row in await _rows(db_session, ctx)] == [18]
    with pytest.raises(CartQtyLimitError):
        await cart.add_item(db_session, ctx, menu_item_id=menu.soup, qty=21)
    result = await cart.add_item(db_session, ctx, menu_item_id=menu.tea, qty=2)
    assert result.lines[0].qty == 20


async def test_lines_limit_allows_merge(db_session: AsyncSession, ctx: GuestContext, menu: Menu) -> None:
    """E-18: при ``max_lines`` строк новая строка — ``CartLinesLimitError``, слияние в существующую — можно."""
    limited = _with_limits(ctx, max_lines=2)
    await cart.add_item(db_session, limited, menu_item_id=menu.soup)
    await cart.add_item(db_session, limited, menu_item_id=menu.tea)
    with pytest.raises(CartLinesLimitError):
        await cart.add_item(db_session, limited, menu_item_id=menu.soup, comment="острый")
    result = await cart.add_item(db_session, limited, menu_item_id=menu.soup, qty=2)
    assert [x.qty for x in result.lines] == [3, 1]


async def test_comment_limit(db_session: AsyncSession, ctx: GuestContext, menu: Menu) -> None:
    """E-19: ``comment_max`` — длина после нормализации; 0 — любой непустой комментарий запрещён."""
    short = _with_limits(ctx, comment_max=5)
    assert (await cart.add_item(db_session, short, menu_item_id=menu.tea, comment="  ab   c\n")).lines[
        0
    ].comment == "ab c"
    with pytest.raises(CartCommentTooLongError):
        await cart.add_item(db_session, short, menu_item_id=menu.soup, comment="abcdef")
    banned = _with_limits(ctx, comment_max=0)
    with pytest.raises(CartCommentTooLongError):
        await cart.add_item(db_session, banned, menu_item_id=menu.soup, comment="x")
    result = await cart.add_item(db_session, banned, menu_item_id=menu.soup, comment=" ​\n ")
    assert _line(result, menu.soup).comment == ""


# ================================================================ #92, #93: правка строки


async def test_update_qty_is_absolute_and_idempotent(db_session: AsyncSession, ctx: GuestContext, menu: Menu) -> None:
    """AC-6: ``qty`` 3 → 1, итог пересчитан по текущей цене; повтор — тот же результат."""
    added = await cart.add_item(db_session, ctx, menu_item_id=menu.soup, qty=3)
    line_id = added.lines[0].id
    first = await cart.update_line(db_session, ctx, line_id, qty=1)
    second = await cart.update_line(db_session, ctx, line_id, qty=1)
    assert first == second
    assert (first.lines[0].qty, first.lines[0].line_total, first.total, first.item_count) == (
        1,
        Decimal("4.50"),
        Decimal("4.50"),
        1,
    )


async def test_update_refreshes_remembered_price(db_session: AsyncSession, ctx: GuestContext, menu: Menu) -> None:
    """E-17, ADR-10.2: цена изменилась — ``price_changed: true``; правка запоминает новую цену."""
    added = await cart.add_item(db_session, ctx, menu_item_id=menu.soup)
    await set_price(db_session, await db_session.get(MenuItem, menu.soup), "vip", "5.00")  # type: ignore[arg-type]
    await db_session.commit()
    before = await cart.get_cart(db_session, ctx)
    assert (before.lines[0].unit_price, before.lines[0].price_changed) == (Decimal("5.00"), True)
    after = await cart.update_line(db_session, ctx, added.lines[0].id, qty=2)
    assert (after.lines[0].price_changed, after.total) == (False, Decimal("10.00"))
    assert await _rows(db_session, ctx) == [(menu.soup, 2, "", Decimal("5.00"), "vip")]


async def test_update_missing_or_foreign_line_not_found(
    db_session: AsyncSession, ctx: GuestContext, menu: Menu, tenant: Tenant, table: Table
) -> None:
    """E-11, AC-12, E-22: строка удалена, другого заведения или закрытого визита своего стола — 404-ошибка;
    удаление такой строки — текущая корзина гостя, чужие строки не меняются."""
    closed = await create_visit(
        db_session, tenant.id, table.id, status="closed", closed_at=datetime.now(UTC), closed_by="staff"
    )
    old_line = CartItem(
        tenant_id=tenant.id, visit_id=closed.id, menu_item_id=menu.tea, qty=1, price_tier="vip", price_at_add=2
    )
    other = await create_tenant(db_session, name="Кафе Б")
    other_item = await dish(db_session, other.id, (await category(db_session, other.id, "X")).id, "X")
    other_visit = await create_visit(db_session, other.id)
    foreign_line = CartItem(
        tenant_id=other.id,
        visit_id=other_visit.id,
        menu_item_id=other_item.id,
        qty=4,
        price_tier="default",
        price_at_add=1,
    )
    db_session.add_all([old_line, foreign_line])
    await db_session.flush()
    old_id, foreign_id = old_line.id, foreign_line.id
    await db_session.commit()
    own = await cart.add_item(db_session, ctx, menu_item_id=menu.soup)

    for line_id in (old_id, foreign_id, uuid.uuid4()):
        with pytest.raises(CartLineNotFoundError):
            await cart.update_line(db_session, ctx, line_id, qty=2)
        assert await cart.remove_line(db_session, ctx, line_id) == own
    qty = select(CartItem.qty).where(CartItem.id.in_([old_id, foreign_id])).order_by(CartItem.qty)
    assert list((await db_session.execute(qty)).scalars()) == [1, 4]


async def test_comment_change_merges_lines(db_session: AsyncSession, ctx: GuestContext, menu: Menu) -> None:
    """AC-7: строки «без лука» ×1 и без комментария ×2; правка второй на «  без   лука » — одна строка ×3,
    правимая удалена, порядок остальных строк не изменился."""
    await cart.add_item(db_session, ctx, menu_item_id=menu.tea)
    first = await cart.add_item(db_session, ctx, menu_item_id=menu.soup, comment="без лука")
    second = await cart.add_item(db_session, ctx, menu_item_id=menu.soup, qty=2)
    kept_id = _line(first, menu.soup, "без лука").id
    edited_id = _line(second, menu.soup).id

    result = await cart.update_line(db_session, ctx, edited_id, comment="  без   лука ")

    assert [(x.menu_item_id, x.comment, x.qty) for x in result.lines] == [(menu.tea, "", 1), (menu.soup, "без лука", 3)]
    assert _line(result, menu.soup, "без лука").id == kept_id
    with pytest.raises(CartLineNotFoundError):
        await cart.update_line(db_session, ctx, edited_id, qty=1)


async def test_comment_merge_over_limit_changes_nothing(
    db_session: AsyncSession, ctx: GuestContext, menu: Menu
) -> None:
    """E-14: слияние превышает ``max_qty`` — ``CartQtyLimitError``, обе строки без изменений."""
    await cart.add_item(db_session, ctx, menu_item_id=menu.soup, qty=15, comment="a")
    added = await cart.add_item(db_session, ctx, menu_item_id=menu.soup, qty=10)
    before = await _rows(db_session, ctx)
    with pytest.raises(CartQtyLimitError):
        await cart.update_line(db_session, ctx, _line(added, menu.soup).id, comment="a")
    assert await _rows(db_session, ctx) == before


async def test_comment_and_qty_in_one_patch(db_session: AsyncSession, ctx: GuestContext, menu: Menu) -> None:
    added = await cart.add_item(db_session, ctx, menu_item_id=menu.soup, qty=2)
    result = await cart.update_line(db_session, ctx, added.lines[0].id, qty=5, comment="\tострый ")
    assert [(x.qty, x.comment) for x in result.lines] == [(5, "острый")]
    with pytest.raises(CartCommentTooLongError):
        await cart.update_line(db_session, _with_limits(ctx, comment_max=2), added.lines[0].id, comment="острый")
    with pytest.raises(CartQtyLimitError):
        await cart.update_line(db_session, ctx, added.lines[0].id, qty=21)


async def test_lowered_limit_applies_to_existing_line(db_session: AsyncSession, ctx: GuestContext, menu: Menu) -> None:
    """E-30: строка 18 при сниженном ``max_qty = 10`` остаётся, рост и правка выше лимита запрещены,
    правка комментария без роста и уменьшение до лимита — можно."""
    added = await cart.add_item(db_session, ctx, menu_item_id=menu.soup, qty=18)
    line_id = added.lines[0].id
    lowered = _with_limits(ctx, max_qty=10)
    assert (await cart.get_cart(db_session, lowered)).lines[0].qty == 18
    with pytest.raises(CartQtyLimitError):
        await cart.add_item(db_session, lowered, menu_item_id=menu.soup)
    with pytest.raises(CartQtyLimitError):
        await cart.update_line(db_session, lowered, line_id, qty=12)
    assert (await cart.update_line(db_session, lowered, line_id, comment="x")).lines[0].qty == 18
    assert (await cart.update_line(db_session, lowered, line_id, qty=10)).lines[0].qty == 10


# ================================================================ #95: строка позиции из стоп-листа / скрытой


async def test_stop_listed_line_can_shrink_comment_delete_not_grow(
    db_session: AsyncSession, ctx: GuestContext, menu: Menu
) -> None:
    """E-7, FR-8: позиция попала в стоп-лист после добавления — уменьшить, сменить комментарий и удалить
    можно; увеличить ``qty`` — ``MenuItemUnavailableError``."""
    added = await cart.add_item(db_session, ctx, menu_item_id=menu.tea, qty=3)
    line_id = added.lines[0].id
    await db_session.execute(update(MenuItem).where(MenuItem.id == menu.tea).values(is_available=False))
    await db_session.commit()

    with pytest.raises(MenuItemUnavailableError):
        await cart.update_line(db_session, ctx, line_id, qty=4)
    shrunk = await cart.update_line(db_session, ctx, line_id, qty=2)
    assert (shrunk.lines[0].qty, shrunk.lines[0].status, shrunk.lines[0].unit_price) == (
        2,
        CartLineStatus.UNAVAILABLE,
        Decimal("2.00"),
    )
    assert (await cart.update_line(db_session, ctx, line_id, comment="потом")).lines[0].comment == "потом"
    assert (await cart.remove_line(db_session, ctx, line_id)).lines == []


async def test_hidden_line_keeps_remembered_price(db_session: AsyncSession, ctx: GuestContext, menu: Menu) -> None:
    """ADR-10.3 (G2): позиция скрыта после добавления — рост ``qty`` — 409-ошибка; уменьшение разрешено,
    ``price_at_add`` остаётся прежним (текущей цены нет)."""
    added = await cart.add_item(db_session, ctx, menu_item_id=menu.soup, qty=3)
    line_id = added.lines[0].id
    await db_session.execute(update(MenuItem).where(MenuItem.id == menu.soup).values(is_hidden=True))
    await db_session.commit()
    with pytest.raises(MenuItemUnavailableError):
        await cart.update_line(db_session, ctx, line_id, qty=4)
    result = await cart.update_line(db_session, ctx, line_id, qty=1)
    assert (result.lines[0].status, result.lines[0].unit_price, result.lines[0].line_total) == (
        CartLineStatus.NOT_IN_MENU,
        None,
        None,
    )
    assert await _rows(db_session, ctx) == [(menu.soup, 1, "", Decimal("4.50"), "vip")]


# ================================================================ #94: удаление


async def test_remove_is_idempotent_and_clear(db_session: AsyncSession, ctx: GuestContext, menu: Menu) -> None:
    """AC-8, E-16: повторное удаление — текущая корзина без ошибки; ``clear_cart`` — пустая корзина."""
    await cart.add_item(db_session, ctx, menu_item_id=menu.soup)
    added = await cart.add_item(db_session, ctx, menu_item_id=menu.tea)
    tea_line = _line(added, menu.tea).id
    once = await cart.remove_line(db_session, ctx, tea_line)
    twice = await cart.remove_line(db_session, ctx, tea_line)
    assert once == twice and [x.menu_item_id for x in twice.lines] == [menu.soup]

    past = await _age_visit(db_session, ctx.visit_id)
    empty = await cart.clear_cart(db_session, ctx)
    assert (empty.lines, empty.total, empty.item_count, empty.has_unavailable) == ([], Decimal("0.00"), 0, False)
    assert empty.model_dump(mode="json")["total"] == "0.00"
    assert await _rows(db_session, ctx) == []
    assert await _last_activity(db_session, ctx.visit_id) > past


# ================================================================ #96: итог по текущим ценам


async def test_cart_totals_and_statuses(db_session: AsyncSession, ctx: GuestContext, menu: Menu) -> None:
    """AC-9: суп подорожал (``ok``, ``price_changed``), долма в стоп-листе (``unavailable`` с ценой), окрошка
    скрыта (``not_in_menu`` без цены); ``total``/``item_count`` — только по ``ok``; чтение не продлевает визит."""
    okroshka = await dish(db_session, ctx.tenant_id, menu.category_id, "Okroshka", prices={"default": "3.00"})
    okroshka_id = okroshka.id
    await db_session.execute(update(MenuItem).where(MenuItem.id == menu.dolma).values(is_available=True))
    await db_session.commit()
    await cart.add_item(db_session, ctx, menu_item_id=menu.soup, qty=2)
    await cart.add_item(db_session, ctx, menu_item_id=menu.dolma)
    await cart.add_item(db_session, ctx, menu_item_id=okroshka_id)
    await set_price(db_session, await db_session.get(MenuItem, menu.soup), "vip", "5.00")  # type: ignore[arg-type]
    await db_session.execute(update(MenuItem).where(MenuItem.id == menu.dolma).values(is_available=False))
    await db_session.execute(update(MenuItem).where(MenuItem.id == okroshka_id).values(is_hidden=True))
    past = await _age_visit(db_session, ctx.visit_id)

    result = await cart.get_cart(db_session, ctx)

    soup, dolma, okroshka_line = result.lines
    assert (soup.status, soup.unit_price, soup.line_total, soup.price_changed) == (
        CartLineStatus.OK,
        Decimal("5.00"),
        Decimal("10.00"),
        True,
    )
    assert (dolma.status, dolma.unit_price, dolma.price_changed) == (
        CartLineStatus.UNAVAILABLE,
        Decimal("6.00"),
        False,
    )
    assert (okroshka_line.status, okroshka_line.unit_price, okroshka_line.line_total, okroshka_line.name) == (
        CartLineStatus.NOT_IN_MENU,
        None,
        None,
        "Okroshka",
    )
    assert (result.total, result.item_count, result.has_unavailable) == (Decimal("10.00"), 2, True)
    assert await _last_activity(db_session, ctx.visit_id) == past


async def test_hidden_category_and_missing_price_are_not_in_menu(
    db_session: AsyncSession, ctx: GuestContext, menu: Menu
) -> None:
    await cart.add_item(db_session, ctx, menu_item_id=menu.soup)
    await cart.add_item(db_session, ctx, menu_item_id=menu.tea)
    await db_session.execute(update(Category).where(Category.id == menu.category_id).values(is_hidden=True))
    result = await cart.get_cart(db_session, ctx)
    assert {x.status for x in result.lines} == {CartLineStatus.NOT_IN_MENU}
    assert (result.total, result.item_count) == (Decimal("0.00"), 0)


# ================================================================ #99: закрытый визит, изоляция


async def test_closed_visit_rejects_mutations_under_lock(
    db_session: AsyncSession, ctx: GuestContext, menu: Menu
) -> None:
    """E-9: визит закрыт между проверкой сессии и правкой — ``VisitClosedError`` (401), корзина не меняется."""
    added = await cart.add_item(db_session, ctx, menu_item_id=menu.soup)
    line_id = added.lines[0].id
    assert await visits.close_visit(
        db_session, tenant_id=ctx.tenant_id, visit_id=ctx.visit_id, closed_by=VisitClosedBy.STAFF
    )
    await db_session.commit()
    calls = [
        cart.add_item(db_session, ctx, menu_item_id=menu.tea),
        cart.update_line(db_session, ctx, line_id, qty=2),
        cart.remove_line(db_session, ctx, line_id),
        cart.clear_cart(db_session, ctx),
    ]
    for call in calls:
        with pytest.raises(VisitClosedError):
            await call
    assert await _rows(db_session, ctx) == [(menu.soup, 1, "", Decimal("4.50"), "vip")]


async def test_foreign_visit_context_cannot_lock(db_session: AsyncSession, ctx: GuestContext, menu: Menu) -> None:
    """NFR-4: контекст с ``visit_id`` другого заведения — блокировка не находит визит."""
    other = await create_tenant(db_session, name="Кафе Б")
    other_visit = await create_visit(db_session, other.id)
    other_visit_id = other_visit.id
    await db_session.commit()
    with pytest.raises(VisitClosedError):
        await cart.clear_cart(db_session, replace(ctx, visit_id=other_visit_id))


# ================================================================ E-8: гонка двух устройств (настоящий commit)


@pytest.fixture
async def committed(migrated_database: str) -> AsyncIterator[tuple[Any, list[uuid.UUID]]]:
    engine = create_async_engine(migrated_database, pool_size=10)
    tenant_ids: list[uuid.UUID] = []
    try:
        yield engine, tenant_ids
    finally:
        async with engine.begin() as connection:
            if tenant_ids:
                for model in (CartItem, Visit, MenuItem, Category, Table, Tenant):
                    column = model.id if model is Tenant else model.tenant_id
                    await connection.execute(delete(model).where(column.in_(tenant_ids)))
        await engine.dispose()


async def _committed_setup(engine: Any, tenant_ids: list[uuid.UUID]) -> tuple[GuestContext, uuid.UUID]:
    async with AsyncSession(engine, expire_on_commit=False) as setup:
        tenant = await create_tenant(setup, name="Гонка корзины")
        tenant_ids.append(tenant.id)
        table = await create_table(setup, tenant.id)
        visit = await create_visit(setup, tenant.id, table.id)
        cat = await category(setup, tenant.id, "Esas")
        soup = await dish(setup, tenant.id, cat.id, "Soup", prices={"default": "4.00"})
        await setup.commit()
        return guest_ctx(tenant, table, visit, limits=CartLimits(max_qty=99)), soup.id


async def test_concurrent_adds_sum_quantity(committed: tuple[Any, list[uuid.UUID]]) -> None:
    """E-8: несколько устройств одновременно добавляют одну позицию — одна строка, ``qty`` = сумма, без 500."""
    engine, tenant_ids = committed
    ctx, soup = await _committed_setup(engine, tenant_ids)

    async def device(qty: int) -> GuestCartOut:
        async with AsyncSession(engine, expire_on_commit=False) as session:
            return await cart.add_item(session, ctx, menu_item_id=soup, qty=qty)

    await asyncio.gather(*(device(n) for n in (1, 2, 3, 4, 5, 6)))
    async with AsyncSession(engine) as check:
        rows = (await check.execute(select(CartItem.qty).where(CartItem.visit_id == ctx.visit_id))).scalars().all()
    assert rows == [21]


async def test_mutation_waits_for_visit_lock(committed: tuple[Any, list[uuid.UUID]]) -> None:
    """ADR-10.4, детерминированно: вторая мутация ждёт блокировку визита первой транзакции и видит её строку."""
    engine, tenant_ids = committed
    ctx, soup = await _committed_setup(engine, tenant_ids)
    async with (
        AsyncSession(engine, expire_on_commit=False) as first,
        AsyncSession(engine, expire_on_commit=False) as second,
    ):
        await cart.lock_open_visit(first, ctx)
        await first.execute(
            CartItem.__table__.insert().values(
                id=uuid.uuid4(),
                tenant_id=ctx.tenant_id,
                visit_id=ctx.visit_id,
                menu_item_id=soup,
                qty=2,
                comment="",
                price_tier="default",
                price_at_add=Decimal("4.00"),
            )
        )
        waiting = asyncio.create_task(cart.add_item(second, ctx, menu_item_id=soup, qty=3))
        await asyncio.sleep(0.5)
        assert not waiting.done()
        await first.commit()
        result = await asyncio.wait_for(waiting, timeout=10)
    assert [x.qty for x in result.lines] == [5]


# ================================================================ HTTP с настоящей БД (лимиты из tenants.settings)


def _app(db_session: AsyncSession, settings: Settings | None = None, limiter: Any = None) -> FastAPI:
    settings = settings or make_settings()
    application = create_app(settings, registry=TaskRegistry())
    application.state.container = make_fake_container(settings, rate_limiter=limiter)

    async def session_override() -> AsyncIterator[AsyncSession]:
        yield db_session

    application.dependency_overrides[get_session] = session_override
    return application


@pytest.fixture
async def http(db_session: AsyncSession) -> AsyncIterator[Callable[..., AsyncClient]]:
    clients: list[AsyncClient] = []

    def factory(limiter: Any = None) -> AsyncClient:
        client = AsyncClient(transport=ASGITransport(app=_app(db_session, limiter=limiter)), base_url="http://t")
        clients.append(client)
        return client

    yield factory
    for client in clients:
        await client.aclose()


async def _enter(client: AsyncClient, token: str) -> dict[str, str]:
    response = await client.post(ENTRY, json={"token": token, "lang": "ru"})
    assert response.status_code == 200
    return {"Cookie": f"{GUEST_COOKIE_NAME}={response.cookies[GUEST_COOKIE_NAME]}"}


def _error(response: Response) -> tuple[int, Any]:
    return response.status_code, response.json()


async def test_http_menu_and_cart_flow_with_tenant_limits(
    http: Callable[..., AsyncClient], db_session: AsyncSession, tenant: Tenant, table: Table, menu: Menu
) -> None:
    """AC-1, AC-5, AC-10 через HTTP: вход по QR → меню по тарифу ``vip`` → корзина; лимит ``max_qty`` —
    из ``tenants.settings["cart"]``, изменение настроек действует со следующего запроса (E-30)."""
    token, tenant_id = table.qr_token, tenant.id
    await db_session.execute(update(Tenant).where(Tenant.id == tenant_id).values(settings={"cart": {"max_qty": 3}}))
    await db_session.commit()
    client = http()
    cookie = await _enter(client, token)

    menu_response = await client.get(MENU, headers=cookie)
    assert menu_response.status_code == 200
    assert menu_response.headers["cache-control"] == "no-store"
    items = {i["name"]: i for c in menu_response.json()["categories"] for i in c["items"]}
    assert (items["Суп"]["price"], items["Cay"]["price"], items["Dolma"]["is_available"]) == ("4.50", "2.00", False)

    body = {"menu_item_id": str(menu.soup), "qty": 2}
    added = await client.post(CART_ITEMS, json=body, headers=cookie)
    assert added.status_code == 200
    assert added.json()["lines"][0]["line_total"] == "9.00"
    assert _error(await client.post(CART_ITEMS, json=body, headers=cookie)) == (
        422,
        {"detail": {"code": "cart_qty_limit"}},
    )
    assert _error(await client.post(CART_ITEMS, json={"menu_item_id": str(menu.dolma)}, headers=cookie)) == (
        409,
        {"detail": {"code": "menu_item_unavailable"}},
    )

    await db_session.execute(update(Tenant).where(Tenant.id == tenant_id).values(settings={"cart": {"max_qty": 9}}))
    await db_session.commit()
    merged = await client.post(CART_ITEMS, json=body, headers=cookie)
    assert merged.status_code == 200 and merged.json()["lines"][0]["qty"] == 4

    line_id = merged.json()["lines"][0]["id"]
    patched = await client.patch(f"{CART_ITEMS}/{line_id}", json={"qty": 1}, headers=cookie)
    assert (patched.status_code, patched.json()["total"]) == (200, "4.50")
    cart_body = (await client.get(CART, headers=cookie)).json()
    assert cart_body == patched.json()
    for leaked in ("price_at_add", "price_tier", "vip", "external_id"):
        assert leaked not in str(cart_body)
    assert (await client.delete(f"{CART_ITEMS}/{line_id}", headers=cookie)).json()["lines"] == []
    assert (await client.delete(f"{CART_ITEMS}/{line_id}", headers=cookie)).status_code == 200
    assert (await client.delete(CART, headers=cookie)).json()["total"] == "0.00"


async def test_http_foreign_ids_and_invalid_settings(
    http: Callable[..., AsyncClient], db_session: AsyncSession, tenant: Tenant, table: Table, menu: Menu
) -> None:
    """AC-12, E-28 через HTTP: чужие ``id`` — 404 без утечки; невалидная настройка лимита — значение по
    умолчанию, гость получает обычный ответ."""
    token, tenant_id = table.qr_token, tenant.id
    await db_session.execute(
        update(Tenant).where(Tenant.id == tenant_id).values(settings={"cart": {"max_qty": "много", "max_lines": 1}})
    )
    other = await create_tenant(db_session, name="Кафе Б")
    foreign = await dish(db_session, other.id, (await category(db_session, other.id, "X")).id, "X")
    foreign_id = foreign.id
    await db_session.commit()
    client = http()
    cookie = await _enter(client, token)

    assert _error(await client.get(f"{MENU}/items/{foreign_id}", headers=cookie)) == (
        404,
        {"detail": {"code": "menu_item_not_found"}},
    )
    assert _error(await client.post(CART_ITEMS, json={"menu_item_id": str(foreign_id)}, headers=cookie)) == (
        404,
        {"detail": {"code": "menu_item_not_found"}},
    )
    assert _error(await client.patch(f"{CART_ITEMS}/{uuid.uuid4()}", json={"qty": 1}, headers=cookie)) == (
        404,
        {"detail": {"code": "cart_item_not_found"}},
    )
    added = await client.post(CART_ITEMS, json={"menu_item_id": str(menu.soup), "qty": 20}, headers=cookie)
    assert added.status_code == 200  # max_qty по умолчанию 20 (невалидное значение отброшено)
    assert _error(await client.post(CART_ITEMS, json={"menu_item_id": str(menu.tea)}, headers=cookie)) == (
        422,
        {"detail": {"code": "cart_lines_limit"}},
    )


async def test_http_cart_rate_limit_per_table(
    http: Callable[..., AsyncClient], db_session: AsyncSession, tenant: Tenant, table: Table, menu: Menu
) -> None:
    """AC-11: ``rate_limit_per_min = 2`` в настройках заведения; третья правка со стола (с любого устройства) —
    429 с ``Retry-After``; чтение меню и корзины — 200."""
    token, tenant_id = table.qr_token, tenant.id
    await db_session.execute(
        update(Tenant).where(Tenant.id == tenant_id).values(settings={"cart": {"rate_limit_per_min": 2}})
    )
    await db_session.commit()
    client = http(limiter=InMemoryRateLimiter())
    phone_a = await _enter(client, token)
    phone_b = await _enter(client, token)
    body = {"menu_item_id": str(menu.tea)}

    assert (await client.post(CART_ITEMS, json=body, headers=phone_a)).status_code == 200
    assert (await client.post(CART_ITEMS, json=body, headers=phone_b)).status_code == 200
    limited = await client.delete(CART, headers=phone_a)
    assert _error(limited) == (429, {"detail": {"code": "rate_limited"}})
    assert int(limited.headers["retry-after"]) >= 1
    assert (await client.get(MENU, headers=phone_a)).status_code == 200
    cart_now = await client.get(CART, headers=phone_b)
    assert (cart_now.status_code, cart_now.json()["lines"][0]["qty"]) == (200, 2)


async def test_http_closed_visit(
    http: Callable[..., AsyncClient], db_session: AsyncSession, table: Table, menu: Menu
) -> None:
    """FR-12: визит закрыт — 401 ``visit_closed`` из ``current_guest`` (#9) на чтение и правку."""
    token = table.qr_token
    client = http()
    cookie = await _enter(client, token)
    await db_session.execute(
        update(Visit)
        .where(Visit.table_id == table.id, Visit.status == "open")
        .values(status="closed", closed_at=datetime.now(UTC), closed_by="staff")
    )
    await db_session.commit()
    for response in (
        await client.get(CART, headers=cookie),
        await client.post(CART_ITEMS, json={"menu_item_id": str(menu.tea)}, headers=cookie),
    ):
        assert _error(response) == (401, {"detail": {"code": "visit_closed"}})


# ================================================================ G5 (tester): недостающие проверки spec


async def test_comment_merge_keeps_order_of_other_lines(
    db_session: AsyncSession, ctx: GuestContext, menu: Menu
) -> None:
    """AC-7: правимая строка между другими — удаляется, сохранённая строка и строки после неё остаются на
    своих местах; итог пересчитан."""
    first = await cart.add_item(db_session, ctx, menu_item_id=menu.soup, comment="без лука")
    second = await cart.add_item(db_session, ctx, menu_item_id=menu.soup, qty=2)
    await cart.add_item(db_session, ctx, menu_item_id=menu.tea)
    kept_id = _line(first, menu.soup, "без лука").id

    result = await cart.update_line(db_session, ctx, _line(second, menu.soup).id, comment="  без   лука ")

    assert [(x.id, x.menu_item_id, x.comment, x.qty) for x in result.lines] == [
        (kept_id, menu.soup, "без лука", 3),
        (result.lines[1].id, menu.tea, "", 1),
    ]
    assert (result.total, result.item_count) == (Decimal("4.50") * 3 + Decimal("2.00"), 4)
    assert len(await _rows(db_session, ctx)) == 2


async def test_priceless_line_is_not_in_menu(db_session: AsyncSession, ctx: GuestContext, menu: Menu) -> None:
    """E-2 (корзина): у позиции пропали все цены после добавления — строка ``not_in_menu`` без цены, вне
    ``total``; повторное добавление — 404-ошибка; рост ``qty`` — 409, уменьшение — можно."""
    added = await cart.add_item(db_session, ctx, menu_item_id=menu.tea, qty=2)
    await cart.add_item(db_session, ctx, menu_item_id=menu.soup)
    line_id = _line(added, menu.tea).id
    await db_session.execute(delete(MenuItemPrice).where(MenuItemPrice.menu_item_id == menu.tea))
    await db_session.commit()

    result = await cart.get_cart(db_session, ctx)
    tea = _line(result, menu.tea)
    assert (tea.status, tea.unit_price, tea.line_total, tea.price_changed) == (
        CartLineStatus.NOT_IN_MENU,
        None,
        None,
        False,
    )
    assert (result.total, result.item_count, result.has_unavailable) == (Decimal("4.50"), 1, True)
    assert result.model_dump(mode="json")["lines"][0]["unit_price"] is None
    with pytest.raises(MenuItemNotFoundError):
        await cart.add_item(db_session, ctx, menu_item_id=menu.tea)
    with pytest.raises(MenuItemUnavailableError):
        await cart.update_line(db_session, ctx, line_id, qty=3)
    assert _line(await cart.update_line(db_session, ctx, line_id, qty=1), menu.tea).qty == 1


async def test_hidden_line_comment_change_and_delete(db_session: AsyncSession, ctx: GuestContext, menu: Menu) -> None:
    """E-7 (скрытая позиция): после скрытия строку можно прокомментировать и удалить; статус ``not_in_menu``."""
    added = await cart.add_item(db_session, ctx, menu_item_id=menu.soup, qty=2)
    line_id = added.lines[0].id
    await db_session.execute(update(MenuItem).where(MenuItem.id == menu.soup).values(is_hidden=True))
    await db_session.commit()
    commented = await cart.update_line(db_session, ctx, line_id, comment=" потом ")
    assert [(x.comment, x.qty, x.status) for x in commented.lines] == [("потом", 2, CartLineStatus.NOT_IN_MENU)]
    assert (await cart.remove_line(db_session, ctx, line_id)).lines == []


async def test_guest_added_ai_hidden_item_is_in_cart(
    db_session: AsyncSession, ctx: GuestContext, menu: Menu, tenant: Tenant
) -> None:
    """E-24, Q-6: гость добавил блюдо «не предлагать ботом» — оно в корзине со статусом ``ok`` и в итоге
    (``cart_view`` бота видит ту же корзину — ``get_cart`` без ``for_ai``)."""
    secret = await dish(
        db_session, tenant.id, menu.category_id, "Gunun", prices={"default": "3.00"}, meta={"visible_to_ai": False}
    )
    secret_id = secret.id
    await db_session.commit()
    await cart.add_item(db_session, ctx, menu_item_id=secret_id)
    result = await cart.get_cart(db_session, ctx)
    [line] = result.lines
    assert (line.menu_item_id, line.status, line.unit_price, result.total) == (
        secret_id,
        CartLineStatus.OK,
        Decimal("3.00"),
        Decimal("3.00"),
    )


async def test_lowered_lines_limit_keeps_lines_blocks_new(
    db_session: AsyncSession, ctx: GuestContext, menu: Menu, tenant: Tenant
) -> None:
    """E-30 (``max_lines``): строки сверх сниженного лимита не удаляются; новая строка — ``CartLinesLimitError``;
    слияние в существующую строку, уменьшение и удаление — можно."""
    bread = await dish(db_session, tenant.id, menu.category_id, "Corek", prices={"default": "0.50"})
    bread_id = bread.id
    await db_session.commit()
    await cart.add_item(db_session, ctx, menu_item_id=menu.soup)
    await cart.add_item(db_session, ctx, menu_item_id=menu.tea)
    added = await cart.add_item(db_session, ctx, menu_item_id=bread_id)
    lowered = _with_limits(ctx, max_lines=2)

    assert len((await cart.get_cart(db_session, lowered)).lines) == 3
    with pytest.raises(CartLinesLimitError):
        await cart.add_item(db_session, lowered, menu_item_id=menu.soup, comment="острый")
    merged = await cart.add_item(db_session, lowered, menu_item_id=menu.tea, qty=2)
    assert [x.qty for x in merged.lines] == [1, 3, 1]
    after_delete = await cart.remove_line(db_session, lowered, _line(added, bread_id).id)
    assert len(after_delete.lines) == 2
    with pytest.raises(CartLinesLimitError):
        await cart.add_item(db_session, lowered, menu_item_id=bread_id)


async def test_comment_limit_on_update(db_session: AsyncSession, ctx: GuestContext, menu: Menu) -> None:
    """E-19 (PATCH): ``comment_max = 0`` — непустой комментарий 422-ошибкой, пробельный (пустой после
    нормализации) — можно, строка не меняется."""
    added = await cart.add_item(db_session, ctx, menu_item_id=menu.soup, qty=2)
    line_id = added.lines[0].id
    banned = _with_limits(ctx, comment_max=0)
    with pytest.raises(CartCommentTooLongError):
        await cart.update_line(db_session, banned, line_id, comment="x")
    result = await cart.update_line(db_session, banned, line_id, comment=" \t​ ")
    assert [(x.comment, x.qty) for x in result.lines] == [("", 2)]


async def test_http_foreign_and_closed_visit_lines(
    http: Callable[..., AsyncClient], db_session: AsyncSession, tenant: Tenant, table: Table, menu: Menu
) -> None:
    """AC-12, E-22 через HTTP: строка корзины заведения B и строка закрытого прошлого визита своего стола —
    ``PATCH`` 404 ``cart_item_not_found`` (как несуществующий ``id``), ``DELETE`` 200 с корзиной гостя;
    чужие строки не меняются."""
    token, tenant_id, table_id = table.qr_token, tenant.id, table.id
    closed = await create_visit(
        db_session, tenant_id, table_id, status="closed", closed_at=datetime.now(UTC), closed_by="staff"
    )
    old_line = CartItem(
        tenant_id=tenant_id, visit_id=closed.id, menu_item_id=menu.tea, qty=3, price_tier="vip", price_at_add=2
    )
    other = await create_tenant(db_session, name="Кафе Б")
    other_item = await dish(db_session, other.id, (await category(db_session, other.id, "X")).id, "X")
    other_visit = await create_visit(db_session, other.id)
    foreign_line = CartItem(
        tenant_id=other.id,
        visit_id=other_visit.id,
        menu_item_id=other_item.id,
        qty=4,
        price_tier="default",
        price_at_add=1,
    )
    db_session.add_all([old_line, foreign_line])
    await db_session.flush()
    ids = {"old": old_line.id, "foreign": foreign_line.id, "missing": uuid.uuid4()}
    await db_session.commit()
    client = http()
    cookie = await _enter(client, token)
    own = (await client.post(CART_ITEMS, json={"menu_item_id": str(menu.soup)}, headers=cookie)).json()

    responses = {}
    for name, line_id in ids.items():
        patched = await client.patch(f"{CART_ITEMS}/{line_id}", json={"qty": 1, "comment": "x"}, headers=cookie)
        deleted = await client.delete(f"{CART_ITEMS}/{line_id}", headers=cookie)
        responses[name] = (_error(patched), deleted.status_code, deleted.json())
    assert responses["old"] == responses["foreign"] == responses["missing"]
    assert responses["missing"] == ((404, {"detail": {"code": "cart_item_not_found"}}), 200, own)
    rows = select(CartItem.id, CartItem.qty, CartItem.comment).where(CartItem.id.in_([ids["old"], ids["foreign"]]))
    assert sorted((qty, comment) for _, qty, comment in (await db_session.execute(rows)).all()) == [(3, ""), (4, "")]


async def test_http_cart_settings_not_object_uses_defaults(
    http: Callable[..., AsyncClient], db_session: AsyncSession, tenant: Tenant, table: Table, menu: Menu
) -> None:
    """E-29 через HTTP: ``settings["cart"]`` — строка; гость получает обычные ответы, лимиты по умолчанию
    (``max_qty = 20``)."""
    token, tenant_id = table.qr_token, tenant.id
    await db_session.execute(update(Tenant).where(Tenant.id == tenant_id).values(settings={"cart": "много"}))
    await db_session.commit()
    client = http()
    cookie = await _enter(client, token)
    assert (await client.get(MENU, headers=cookie)).status_code == 200
    body = {"menu_item_id": str(menu.tea), "qty": 20}
    assert (await client.post(CART_ITEMS, json=body, headers=cookie)).json()["lines"][0]["qty"] == 20
    assert _error(await client.post(CART_ITEMS, json={"menu_item_id": str(menu.tea)}, headers=cookie)) == (
        422,
        {"detail": {"code": "cart_qty_limit"}},
    )


async def test_remove_missing_line_and_clear_empty_cart_touch_visit(
    db_session: AsyncSession, ctx: GuestContext, menu: Menu
) -> None:
    """TC-94-003 (arch «Реализация», п. 5): ``DELETE`` несуществующей строки и очистка пустой корзины —
    текущая корзина без ошибки, но ``visits.last_activity_at`` обновляется (правка корзины — активность гостя)."""
    past = await _age_visit(db_session, ctx.visit_id)
    result = await cart.remove_line(db_session, ctx, uuid.uuid4())
    assert result.lines == []
    after_remove = await _last_activity(db_session, ctx.visit_id)
    assert after_remove > past

    past = await _age_visit(db_session, ctx.visit_id)
    assert (await cart.clear_cart(db_session, ctx)).lines == []
    assert await _last_activity(db_session, ctx.visit_id) > past


async def test_comment_change_merges_unavailable_lines_without_conflict(
    db_session: AsyncSession, ctx: GuestContext, menu: Menu
) -> None:
    """TC-95-004 (arch «Реализация», п. 7, фиксация текущего поведения): у позиции из стоп-листа смена
    комментария сливает строку с другой строкой той же позиции — ``qty`` растёт без 409, проверяется только
    ``max_qty``; статус строки остаётся ``unavailable``."""
    await cart.add_item(db_session, ctx, menu_item_id=menu.tea, qty=2)
    added = await cart.add_item(db_session, ctx, menu_item_id=menu.tea, qty=1, comment="без сахара")
    line_id = _line(added, menu.tea, "без сахара").id
    await db_session.execute(update(MenuItem).where(MenuItem.id == menu.tea).values(is_available=False))
    await db_session.commit()

    merged = await cart.update_line(db_session, ctx, line_id, comment="")
    assert [(x.menu_item_id, x.qty, x.comment, x.status) for x in merged.lines] == [
        (menu.tea, 3, "", CartLineStatus.UNAVAILABLE)
    ]
    assert (merged.total, merged.item_count, merged.has_unavailable) == (Decimal("0.00"), 0, True)

    second = _with_limits(ctx, max_qty=3)  # слияние 3 + 1 сверх max_qty — 422 и для недоступной позиции
    await db_session.execute(update(MenuItem).where(MenuItem.id == menu.tea).values(is_available=True))
    await db_session.commit()
    extra = await cart.add_item(db_session, second, menu_item_id=menu.tea, qty=1, comment="x")
    await db_session.execute(update(MenuItem).where(MenuItem.id == menu.tea).values(is_available=False))
    await db_session.commit()
    with pytest.raises(CartQtyLimitError):
        await cart.update_line(db_session, second, _line(extra, menu.tea, "x").id, comment="")
