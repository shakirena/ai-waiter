"""Отправка заказа на настоящем PostgreSQL (#103…#112; ADR-12.1…12.5; spec AC-1…AC-10).

Граничные случаи: E-3 (правка до отправки), E-5…E-7, E-9…E-11, E-13…E-18, E-20, E-21, E-23…E-25, E-27, E-29…E-31.
E-1, E-2, E-8, E-12, E-22 и пересечения E-3, E-6 — ``test_guest_orders_races.py``; E-4 (обрыв на ``COMMIT``) —
``test_guest_orders_commit_loss.py``; E-26, E-28 — ``tests/test_guest_orders_api.py`` без БД.

Сценарии AC — через HTTP: приложение с ``get_session``, подменённым на сессию теста, вход по QR; остальное —
вызовы ``app.guest.orders``. Сервис коммитит сам (DEC-007): в ``db_session`` commit фиксирует SAVEPOINT, ошибка
откатывает его, поэтому данные теста фиксируются до вызова, а ORM-объекты после отката не читаются.
Гонки и AC-11 с настоящим COMMIT — ``test_guest_orders_races.py``.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import Row, delete, event, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_session
from app.api.guest_auth import GUEST_COOKIE_NAME
from app.core.scheduler import TaskRegistry
from app.core.single.ratelimit import InMemoryRateLimiter
from app.guest import cart, orders, visits
from app.guest.context import GuestContext
from app.guest.errors import (
    CartChangedError,
    CartEmptyError,
    CartHasUnavailableError,
    IdempotencyKeyConflictError,
    OrderTotalLimitError,
    VisitClosedError,
)
from app.guest.limits import CartLimits
from app.guest.orders import SubmitResult
from app.main import create_app
from app.menu_sync.service import apply_menu_snapshot, record_rejected_run
from app.menu_sync.snapshot import MenuSnapshot
from app.models.enums import MenuSyncSource, MenuSyncStatus, OrderStatus, VisitClosedBy
from app.models.menu import Category, MenuItem, MenuItemPrice
from app.models.menu_sync import MenuSyncRun
from app.models.order import Order, OrderEvent, OrderItem
from app.models.tenant import Table, Tenant
from app.models.visit import CartItem, Visit
from app.schemas.guest_menu import CartLineStatus
from tests.conftest import make_settings
from tests.db.factories import create_table, create_tenant, create_visit
from tests.db.guest_menu_data import category, dish, guest_ctx
from tests.doubles import make_fake_container

pytestmark = pytest.mark.db

CART = "/api/guest/v1/cart"
CART_ITEMS = f"{CART}/items"
ORDERS = "/api/guest/v1/orders"
ENTRY = "/api/guest/v1/entry"


@dataclass(frozen=True)
class Venue:
    """Заведение теста: стол ``vip`` с открытым визитом; шашлык 8.00/vip 10.00, чай 2.00, суп 4.50, долма 6.00."""

    ctx: GuestContext
    token: str
    category_id: uuid.UUID
    kebab: uuid.UUID
    tea: uuid.UUID
    soup: uuid.UUID
    dolma: uuid.UUID


async def _create_venue(session: AsyncSession, name: str) -> Venue:
    tenant = await create_tenant(session, name=name, languages=["az", "ru"])
    table = await create_table(session, tenant.id, name="VIP 1", price_tier="vip")
    visit = await create_visit(session, tenant.id, table.id)
    cat = await category(session, tenant.id, "Esas")
    kebab = await dish(
        session,
        tenant.id,
        cat.id,
        "Kabab",
        prices={"default": "8.00", "vip": "10.00"},
        meta={"name_ru": "Шашлык", "name_az": "Şaşlıq"},
    )
    tea = await dish(session, tenant.id, cat.id, "Cay", prices={"default": "2.00"}, meta={"name_ru": "Чай"})
    soup = await dish(session, tenant.id, cat.id, "Sorba", prices={"default": "4.50"}, meta={"name_ru": "Суп"})
    dolma = await dish(session, tenant.id, cat.id, "Dolma", prices={"default": "6.00"}, meta={"name_ru": "Долма"})
    venue = Venue(guest_ctx(tenant, table, visit), table.qr_token, cat.id, kebab.id, tea.id, soup.id, dolma.id)
    await session.commit()  # данные теста переживают откат сервиса при ошибке
    return venue


@pytest.fixture
async def venue(db_session: AsyncSession) -> Venue:
    return await _create_venue(db_session, "Кафе А")


@pytest.fixture
def ctx(venue: Venue) -> GuestContext:
    return venue.ctx


# ---------------------------------------------------------------- помощники


async def _submit(
    session: AsyncSession, ctx: GuestContext, *, key: uuid.UUID | None = None, version: str | None = None
) -> SubmitResult:
    """Отправка; ``version = None`` — версия текущей корзины (гость видел именно её)."""
    if version is None:
        version = (await cart.get_cart(session, ctx)).version
    return await orders.submit_order(session, ctx, idempotency_key=key or uuid.uuid4(), cart_version=version)


async def _set_price(session: AsyncSession, item_id: uuid.UUID, price: str, tier: str = "default") -> None:
    """Синхронизация меню изменила цену."""
    await session.execute(
        update(MenuItemPrice)
        .where(MenuItemPrice.menu_item_id == item_id, MenuItemPrice.price_tier == tier)
        .values(price=Decimal(price))
    )
    await session.commit()


async def _set_item(session: AsyncSession, item_id: uuid.UUID, **values: Any) -> None:
    await session.execute(update(MenuItem).where(MenuItem.id == item_id).values(**values))
    await session.commit()


async def _orders(session: AsyncSession, tenant_id: uuid.UUID) -> list[Row[Any]]:
    statement = (
        select(Order.id, Order.visit_id, Order.idempotency_key, Order.status, Order.price_tier, Order.total)
        .where(Order.tenant_id == tenant_id)
        .order_by(Order.id)
    )
    return list((await session.execute(statement)).all())


async def _order_items(session: AsyncSession, order_id: uuid.UUID) -> list[tuple[Any, ...]]:
    statement = (
        select(OrderItem.name_snapshot, OrderItem.qty, OrderItem.price_at_order, OrderItem.comment)
        .where(OrderItem.order_id == order_id)
        .order_by(OrderItem.id)
    )
    return [tuple(row) for row in (await session.execute(statement)).all()]


async def _event_count(session: AsyncSession, tenant_id: uuid.UUID) -> int:
    statement = select(func.count()).select_from(OrderEvent).where(OrderEvent.tenant_id == tenant_id)
    return (await session.execute(statement)).scalar_one()


async def _cart_rows(session: AsyncSession, ctx: GuestContext) -> list[tuple[Any, ...]]:
    statement = (
        select(CartItem.id, CartItem.menu_item_id, CartItem.qty, CartItem.comment, CartItem.price_at_add)
        .where(CartItem.tenant_id == ctx.tenant_id, CartItem.visit_id == ctx.visit_id)
        .order_by(CartItem.created_at, CartItem.id)
    )
    return [tuple(row) for row in (await session.execute(statement)).all()]


async def _last_activity(session: AsyncSession, visit_id: uuid.UUID) -> datetime:
    return (await session.execute(select(Visit.last_activity_at).where(Visit.id == visit_id))).scalar_one()


async def _age_visit(session: AsyncSession, visit_id: uuid.UUID) -> datetime:
    past = datetime.now(UTC) - timedelta(hours=2)
    await session.execute(update(Visit).where(Visit.id == visit_id).values(last_activity_at=past))
    await session.commit()
    return past


async def _state(session: AsyncSession, ctx: GuestContext) -> tuple[Any, ...]:
    """Всё, что отказ обязан оставить без изменений: заказы, число событий, корзина, активность визита."""
    return (
        [tuple(row) for row in await _orders(session, ctx.tenant_id)],
        await _event_count(session, ctx.tenant_id),
        await _cart_rows(session, ctx),
        await _last_activity(session, ctx.visit_id),
    )


# ---------------------------------------------------------------- HTTP


@pytest.fixture
async def http(db_session: AsyncSession) -> AsyncIterator[Callable[..., AsyncClient]]:
    clients: list[AsyncClient] = []

    def build(limiter: Any) -> FastAPI:
        settings = make_settings()
        application = create_app(settings, registry=TaskRegistry())
        application.state.container = make_fake_container(settings, rate_limiter=limiter)

        async def session_override() -> AsyncIterator[AsyncSession]:
            yield db_session

        application.dependency_overrides[get_session] = session_override
        return application

    def factory(limiter: Any = None) -> AsyncClient:
        client = AsyncClient(transport=ASGITransport(app=build(limiter)), base_url="http://t")
        clients.append(client)
        return client

    yield factory
    for client in clients:
        await client.aclose()


class Phone:
    """Телефон гостя: своя cookie сессии поверх общего приложения."""

    def __init__(self, client: AsyncClient, cookie: dict[str, str]) -> None:
        self.client, self.cookie = client, cookie

    @classmethod
    async def enter(cls, client: AsyncClient, token: str, lang: str = "ru") -> Phone:
        response = await client.post(ENTRY, json={"token": token, "lang": lang})
        assert response.status_code == 200
        return cls(client, {"Cookie": f"{GUEST_COOKIE_NAME}={response.cookies[GUEST_COOKIE_NAME]}"})

    async def add(self, item_id: uuid.UUID, qty: int = 1, comment: str = "") -> Any:
        body = {"menu_item_id": str(item_id), "qty": qty, "comment": comment}
        response = await self.client.post(CART_ITEMS, json=body, headers=self.cookie)
        assert response.status_code == 200
        return response.json()

    async def cart(self) -> Any:
        response = await self.client.get(CART, headers=self.cookie)
        assert response.status_code == 200
        return response.json()

    async def submit(self, key: uuid.UUID, version: str) -> Response:
        body = {"idempotency_key": str(key), "cart_version": version}
        response = await self.client.post(ORDERS, json=body, headers=self.cookie)
        assert response.headers["cache-control"] == "no-store"
        return response


# ================================================================ AC-1…AC-10 через HTTP


async def test_ac1_submit_creates_order_from_cart(
    http: Callable[..., AsyncClient], db_session: AsyncSession, venue: Venue
) -> None:
    """AC-1 (#103): 201 с заказом на 22.00; в БД — заказ ``vip`` со снимками, событие ``created``; корзина пуста,
    активность визита обновлена; служебных полей в ответе нет."""
    phone = await Phone.enter(http(), venue.token)
    await phone.add(venue.kebab, 2, "без лука")
    shown = await phone.add(venue.tea)
    assert (await phone.cart())["version"] == shown["version"]
    assert shown["total"] == "22.00"
    past = await _age_visit(db_session, venue.ctx.visit_id)
    key = uuid.uuid4()

    response = await phone.submit(key, shown["version"])

    assert response.status_code == 201
    body = response.json()
    assert (body["status"], body["currency"], body["total"], body["item_count"]) == ("submitted", "AZN", "22.00", 3)
    assert [(x["name"], x["qty"], x["comment"], x["unit_price"], x["line_total"]) for x in body["items"]] == [
        ("Шашлык", 2, "без лука", "10.00", "20.00"),
        ("Чай", 1, "", "2.00", "2.00"),
    ]
    assert datetime.fromisoformat(body["created_at"]).tzinfo is not None
    for leaked in ("price_tier", "tenant_id", "visit_id", "idempotency_key", "pos_", "staff", str(key)):
        assert leaked not in response.text

    [order] = await _orders(db_session, venue.ctx.tenant_id)
    assert tuple(order) == (
        uuid.UUID(body["id"]),
        venue.ctx.visit_id,
        key,
        "submitted",
        "vip",
        Decimal("22.00"),
    )
    assert await _order_items(db_session, order.id) == [
        ("Kabab", 2, Decimal("10.00"), "без лука"),
        ("Cay", 1, Decimal("2.00"), ""),
    ]
    [created] = (await db_session.execute(select(OrderEvent).where(OrderEvent.order_id == order.id))).scalars()
    assert (created.type, created.from_status, created.to_status) == ("created", None, "submitted")
    assert (created.actor_type, created.actor_id) == ("guest", None)
    assert created.payload == {"total": "22.00", "currency": "AZN", "item_count": 3, "line_count": 2}
    assert (await phone.cart())["lines"] == []
    assert await _last_activity(db_session, venue.ctx.visit_id) > past


async def test_ac2_repeat_returns_same_order(
    http: Callable[..., AsyncClient], db_session: AsyncSession, venue: Venue
) -> None:
    """AC-2 (#104), E-5: ответ потерян, за столом добавили чай; повтор с тем же ключом и прежней версией — 200 и
    тот же заказ, второго заказа и события нет, чай остаётся в корзине, визит не продлевается."""
    phone = await Phone.enter(http(), venue.token)
    shown = await phone.add(venue.soup, 2, "горячий")
    key = uuid.uuid4()
    created = await phone.submit(key, shown["version"])
    await phone.add(venue.tea)
    await _age_visit(db_session, venue.ctx.visit_id)
    before = await _state(db_session, venue.ctx)

    repeated = await phone.submit(key, shown["version"])

    assert (created.status_code, repeated.status_code) == (201, 200)
    assert repeated.json() == created.json()
    assert await _state(db_session, venue.ctx) == before
    assert (len(before[0]), before[1], [row[1] for row in before[2]]) == (1, 1, [venue.tea])


async def test_ac3_ac4_changed_price_needs_confirmation(
    http: Callable[..., AsyncClient], db_session: AsyncSession, venue: Venue
) -> None:
    """AC-3 (#105), AC-4 (#106): суп 4.50 → 5.00 после показа итога — 409 ``cart_changed`` с корзиной на 10.00,
    ничего не записано, ``price_at_add`` прежний; тот же ключ с новой версией — 201 по новой цене без правки
    строки, хотя у неё ``price_changed: true``."""
    phone = await Phone.enter(http(), venue.token)
    shown = await phone.add(venue.soup, 2)
    assert shown["total"] == "9.00"
    await _set_price(db_session, venue.soup, "5.00")
    before = await _state(db_session, venue.ctx)
    key = uuid.uuid4()

    refused = await phone.submit(key, shown["version"])

    assert refused.status_code == 409
    detail = refused.json()["detail"]
    assert set(detail) == {"code", "cart"} and detail["code"] == "cart_changed"
    assert detail["cart"] == await phone.cart()
    assert (detail["cart"]["total"], detail["cart"]["lines"][0]["price_changed"]) == ("10.00", True)
    assert detail["cart"]["version"] != shown["version"]
    assert await _state(db_session, venue.ctx) == before
    assert before[0] == [] and before[2][0][4] == Decimal("4.50")

    confirmed = await phone.submit(key, detail["cart"]["version"])

    assert (confirmed.status_code, confirmed.json()["total"]) == (201, "10.00")
    [order] = await _orders(db_session, venue.ctx.tenant_id)
    assert (order.idempotency_key, order.total) == (key, Decimal("10.00"))
    assert await _order_items(db_session, order.id) == [("Sorba", 2, Decimal("5.00"), "")]
    assert await _cart_rows(db_session, venue.ctx) == []


async def test_ac5_stop_listed_line_rejects_whole_order(
    http: Callable[..., AsyncClient], db_session: AsyncSession, venue: Venue
) -> None:
    """AC-5 (#107), E-16: долма попала в стоп-лист — 409 ``cart_has_unavailable``, частичного заказа нет, обе
    строки в корзине; стоп-лист снят — версия из ответа устарела (``cart_changed``), с новой — 201."""
    phone = await Phone.enter(http(), venue.token)
    await phone.add(venue.soup)
    shown = await phone.add(venue.dolma)
    await _set_item(db_session, venue.dolma, is_available=False)
    before = await _state(db_session, venue.ctx)
    key = uuid.uuid4()

    refused = await phone.submit(key, shown["version"])

    assert refused.status_code == 409
    detail = refused.json()["detail"]
    assert detail["code"] == "cart_has_unavailable"
    assert [(x["name"], x["status"]) for x in detail["cart"]["lines"]] == [("Суп", "ok"), ("Долма", "unavailable")]
    assert (detail["cart"]["has_unavailable"], detail["cart"]["total"]) == (True, "4.50")
    assert await _state(db_session, venue.ctx) == before
    assert before[0] == [] and len(before[2]) == 2

    await _set_item(db_session, venue.dolma, is_available=True)
    stale = await phone.submit(key, detail["cart"]["version"])
    assert (stale.status_code, stale.json()["detail"]["code"]) == (409, "cart_changed")
    accepted = await phone.submit(key, stale.json()["detail"]["cart"]["version"])
    assert (accepted.status_code, accepted.json()["total"]) == (201, "10.50")


async def test_ac6_second_phone_gets_empty_cart(
    http: Callable[..., AsyncClient], db_session: AsyncSession, venue: Venue
) -> None:
    """AC-6 (#108): второй телефон отправляет ту же корзину со своим ключом — 409 ``cart_empty`` с пустой
    корзиной; в визите один заказ."""
    client = http()
    first = await Phone.enter(client, venue.token)
    second = await Phone.enter(client, venue.token)
    shown = await first.add(venue.soup)
    assert (await second.cart())["version"] == shown["version"]
    assert (await first.submit(uuid.uuid4(), shown["version"])).status_code == 201
    before = await _state(db_session, venue.ctx)

    refused = await second.submit(uuid.uuid4(), shown["version"])

    assert refused.status_code == 409
    detail = refused.json()["detail"]
    assert detail["code"] == "cart_empty"
    assert (detail["cart"]["lines"], detail["cart"]["total"]) == ([], "0.00")
    assert await _state(db_session, venue.ctx) == before and len(before[0]) == 1


async def test_ac7_reorder_is_separate_order(
    http: Callable[..., AsyncClient], db_session: AsyncSession, venue: Venue
) -> None:
    """AC-7 (#109): первый заказ подтверждён официантом; чай уходит вторым заказом того же визита, первый не
    меняется."""
    phone = await Phone.enter(http(), venue.token)
    first = await phone.submit(uuid.uuid4(), (await phone.add(venue.kebab))["version"])
    first_id = uuid.UUID(first.json()["id"])
    await db_session.execute(
        update(Order).where(Order.id == first_id).values(status="confirmed", confirmed_at=datetime.now(UTC))
    )
    await db_session.commit()
    first_items = await _order_items(db_session, first_id)

    second = await phone.submit(uuid.uuid4(), (await phone.add(venue.tea))["version"])

    assert second.status_code == 201
    body = second.json()
    assert body["id"] != str(first_id)
    assert (body["status"], body["total"], [x["name"] for x in body["items"]]) == ("submitted", "2.00", ["Чай"])
    old, new = await _orders(db_session, venue.ctx.tenant_id)
    assert (old.id, old.status, old.total) == (first_id, "confirmed", Decimal("10.00"))
    assert (new.id, new.status, new.visit_id) == (uuid.UUID(body["id"]), "submitted", old.visit_id)
    assert await _order_items(db_session, first_id) == first_items


async def test_ac8_total_over_limit(http: Callable[..., AsyncClient], db_session: AsyncSession, venue: Venue) -> None:
    """AC-8 (#110): 20 × 6 000 000.00 — 422 ``order_total_limit`` без корзины, ничего не записано."""
    await _set_price(db_session, venue.soup, "4000000.00")
    phone = await Phone.enter(http(), venue.token)
    shown = await phone.add(venue.soup, 20)
    await _set_price(db_session, venue.soup, "6000000.00")
    before = await _state(db_session, venue.ctx)

    refused = await phone.submit(uuid.uuid4(), shown["version"])

    assert (refused.status_code, refused.json()) == (422, {"detail": {"code": "order_total_limit"}})
    assert await _state(db_session, venue.ctx) == before
    assert before[0] == [] and len(before[2]) == 1


async def test_ac9_rate_limit_per_table(
    http: Callable[..., AsyncClient], db_session: AsyncSession, venue: Venue
) -> None:
    """AC-9 (#111), E-29: 60 запросов со стола с двух телефонов (повторы ключа тоже считаются), 61-й — 429 с
    ``Retry-After``; корзина цела, её правки этим счётчиком не ограничены."""
    await db_session.execute(
        update(Tenant).where(Tenant.id == venue.ctx.tenant_id).values(settings={"cart": {"rate_limit_per_min": 60}})
    )
    await db_session.commit()
    client = http(limiter=InMemoryRateLimiter())
    phones = [await Phone.enter(client, venue.token), await Phone.enter(client, venue.token)]
    key, version = uuid.uuid4(), (await phones[0].add(venue.soup))["version"]
    codes = [(await phones[n % 2].submit(key, version)).status_code for n in range(60)]
    assert codes == [201] + [200] * 59
    shown = await phones[0].add(venue.tea)
    before = await _state(db_session, venue.ctx)

    limited = await phones[1].submit(uuid.uuid4(), shown["version"])

    assert (limited.status_code, limited.json()) == (429, {"detail": {"code": "rate_limited"}})
    assert int(limited.headers["retry-after"]) >= 1
    assert await _state(db_session, venue.ctx) == before and len(before[0]) == 1
    assert (await phones[1].add(venue.tea))["item_count"] == 2


async def test_ac10_key_of_previous_visit(
    http: Callable[..., AsyncClient], db_session: AsyncSession, venue: Venue
) -> None:
    """AC-10 (#112), E-20: ключ заказа прошлого визита стола — 409 ``idempotency_key_conflict`` только с кодом;
    новый заказ не создан, корзина и прошлый заказ не изменились."""
    client = http()
    old_phone = await Phone.enter(client, venue.token)
    key = uuid.uuid4()
    old = await old_phone.submit(key, (await old_phone.add(venue.kebab, 1, "прошлый гость"))["version"])
    await visits.close_visit(
        db_session, tenant_id=venue.ctx.tenant_id, visit_id=venue.ctx.visit_id, closed_by=VisitClosedBy.STAFF
    )
    await db_session.commit()
    phone = await Phone.enter(client, venue.token)
    shown = await phone.add(venue.tea)
    orders_before = [tuple(row) for row in await _orders(db_session, venue.ctx.tenant_id)]

    refused = await phone.submit(key, shown["version"])

    assert (refused.status_code, refused.json()) == (409, {"detail": {"code": "idempotency_key_conflict"}})
    assert old.json()["id"] not in refused.text
    assert [tuple(row) for row in await _orders(db_session, venue.ctx.tenant_id)] == orders_before
    assert await _event_count(db_session, venue.ctx.tenant_id) == 1
    assert await phone.cart() == shown


async def test_http_closed_visit(http: Callable[..., AsyncClient], db_session: AsyncSession, venue: Venue) -> None:
    """E-6, E-7: визит закрыт до отправки или до повтора — 401 ``visit_closed``; созданный заказ остаётся."""
    phone = await Phone.enter(http(), venue.token)
    key, version = uuid.uuid4(), (await phone.add(venue.soup))["version"]
    assert (await phone.submit(key, version)).status_code == 201
    await visits.close_visit(
        db_session, tenant_id=venue.ctx.tenant_id, visit_id=venue.ctx.visit_id, closed_by=VisitClosedBy.STAFF
    )
    await db_session.commit()
    for attempt in (key, uuid.uuid4()):
        response = await phone.submit(attempt, version)
        assert (response.status_code, response.json()) == (401, {"detail": {"code": "visit_closed"}})
    assert len(await _orders(db_session, venue.ctx.tenant_id)) == 1


async def test_http_other_language_sees_same_version_and_order(http: Callable[..., AsyncClient], venue: Venue) -> None:
    """E-25: версия корзины от языка не зависит; повтор с телефона на азербайджанском — тот же заказ, названия на
    языке этого телефона, без перевода — кассовое название."""
    client = http()
    ru, az = await Phone.enter(client, venue.token, "ru"), await Phone.enter(client, venue.token, "az")
    await ru.add(venue.kebab)
    shown = await ru.add(venue.tea)
    assert (await az.cart())["version"] == shown["version"]
    key = uuid.uuid4()
    created = (await ru.submit(key, shown["version"])).json()
    repeated = (await az.submit(key, shown["version"])).json()
    assert repeated["id"] == created["id"]
    assert [x["name"] for x in created["items"]] == ["Шашлык", "Чай"]
    assert [x["name"] for x in repeated["items"]] == ["Şaşlıq", "Cay"]


async def test_http_old_key_with_current_version(
    http: Callable[..., AsyncClient], db_session: AsyncSession, venue: Venue
) -> None:
    """E-5 (#104): ответ 201 потерян, гость добавил чай и отправил новую корзину (её актуальная версия) со старым
    ключом — 200 со старым заказом, чай остаётся в корзине; с новым ключом чай уходит дозаказом."""
    phone = await Phone.enter(http(), venue.token)
    key = uuid.uuid4()
    created = await phone.submit(key, (await phone.add(venue.soup))["version"])
    shown = await phone.add(venue.tea)
    before = await _state(db_session, venue.ctx)

    repeated = await phone.submit(key, shown["version"])

    assert (repeated.status_code, repeated.json()) == (200, created.json())
    assert await _state(db_session, venue.ctx) == before
    assert await phone.cart() == shown and [x["name"] for x in shown["lines"]] == ["Чай"]

    reorder = await phone.submit(uuid.uuid4(), shown["version"])
    assert (reorder.status_code, [x["name"] for x in reorder.json()["items"]]) == (201, ["Чай"])
    assert len(await _orders(db_session, venue.ctx.tenant_id)) == 2


async def test_http_table_moved_to_other_tier(
    http: Callable[..., AsyncClient], db_session: AsyncSession, venue: Venue
) -> None:
    """E-13 (#105): тариф стола изменён в ``tables`` после показа итога — сессия гостя видит его сразу: 409
    ``cart_changed`` с ценой нового тарифа, затем заказ с новым ``price_tier``. Цена чая у тарифов одна — смена
    тарифа обратно подтверждения не требует."""
    phone = await Phone.enter(http(), venue.token)
    shown = await phone.add(venue.kebab)
    assert shown["total"] == "10.00"

    async def move(tier: str) -> None:
        await db_session.execute(update(Table).where(Table.id == venue.ctx.table_id).values(price_tier=tier))
        await db_session.commit()

    await move("default")
    before = await _state(db_session, venue.ctx)
    key = uuid.uuid4()
    refused = await phone.submit(key, shown["version"])
    detail = refused.json()["detail"]
    assert (refused.status_code, detail["code"], detail["cart"]["total"]) == (409, "cart_changed", "8.00")
    assert await _state(db_session, venue.ctx) == before and before[0] == []
    confirmed = await phone.submit(key, detail["cart"]["version"])
    assert (confirmed.status_code, confirmed.json()["total"]) == (201, "8.00")

    tea = await phone.add(venue.tea)
    await move("vip")
    assert (await phone.submit(uuid.uuid4(), tea["version"])).status_code == 201
    assert [(row.price_tier, row.total) for row in await _orders(db_session, venue.ctx.tenant_id)] == [
        ("default", Decimal("8.00")),
        ("vip", Decimal("2.00")),
    ]


async def test_http_same_key_after_rate_limit(
    http: Callable[..., AsyncClient], db_session: AsyncSession, venue: Venue
) -> None:
    """E-29 (#111): повторы исчерпали лимит — 429 и на прежний ключ; по истечении ``Retry-After`` тот же ключ
    возвращает тот же заказ."""
    await db_session.execute(
        update(Tenant).where(Tenant.id == venue.ctx.tenant_id).values(settings={"cart": {"rate_limit_per_min": 2}})
    )
    await db_session.commit()
    now = [1000.0]
    phone = await Phone.enter(http(limiter=InMemoryRateLimiter(clock=lambda: now[0])), venue.token)
    key, version = uuid.uuid4(), (await phone.add(venue.soup))["version"]
    created, repeated, limited = [await phone.submit(key, version) for _ in range(3)]
    assert (created.status_code, repeated.status_code, limited.status_code) == (201, 200, 429)

    now[0] += int(limited.headers["retry-after"])
    after = await phone.submit(key, version)

    assert (after.status_code, after.json()) == (200, created.json())
    assert len(await _orders(db_session, venue.ctx.tenant_id)) == 1


# ================================================================ устаревшее меню (ТЗ INT-4)


async def test_stale_menu_order_uses_last_snapshot(
    http: Callable[..., AsyncClient], db_session: AsyncSession, venue: Venue
) -> None:
    """E-31 (#103, INT-4): последний применённый снимок коннектора — месячной давности, вчерашний отклонён целиком
    (чужая валюта, другая цена). Заказ принимается — 201 с ценами последнего применённого снимка."""
    tenant_id = venue.ctx.tenant_id
    rows = (
        await db_session.execute(
            select(MenuItem.id, MenuItem.external_id, MenuItem.pos_name, Category.external_id.label("category"))
            .join(Category, Category.id == MenuItem.category_id)
            .where(MenuItem.tenant_id == tenant_id)
        )
    ).all()

    def snapshot(soup_price: str, currency: str) -> MenuSnapshot:
        prices = {
            venue.kebab: {"default": "8.00", "vip": "11.00"},
            venue.tea: {"default": "2.00"},
            venue.soup: {"default": soup_price},
            venue.dolma: {"default": "6.00"},
        }
        items = [
            {
                "external_id": row.external_id,
                "category_external_id": row.category,
                "name": row.pos_name,
                "prices": prices[row.id],
                "currency": currency,
            }
            for row in rows
        ]
        categories = [{"external_id": rows[0].category, "name": "Esas"}]
        return MenuSnapshot.model_validate({"categories": categories, "items": items})

    source = MenuSyncSource.CONNECTOR
    applied = await apply_menu_snapshot(
        db_session, tenant_id=tenant_id, snapshot=snapshot("4.80", "AZN"), source=source
    )
    month_ago, yesterday = (datetime.now(UTC) - timedelta(days=days) for days in (30, 1))
    await db_session.execute(
        update(MenuSyncRun)
        .where(MenuSyncRun.id == applied.run_id)
        .values(started_at=month_ago, finished_at=month_ago, created_at=month_ago)
    )
    for model in (Category, MenuItem):
        await db_session.execute(update(model).where(model.tenant_id == tenant_id).values(synced_at=month_ago))
    await db_session.commit()

    rejected = await apply_menu_snapshot(
        db_session, tenant_id=tenant_id, snapshot=snapshot("9.99", "USD"), source=source
    )
    await db_session.rollback()  # как вызывающий синхронизацию: отклонённый снимок только журналируется
    run_id = await record_rejected_run(
        db_session, tenant_id=tenant_id, source=source, source_ref=None, issues=rejected.issues, started_at=yesterday
    )
    await db_session.execute(update(MenuSyncRun).where(MenuSyncRun.id == run_id).values(finished_at=yesterday))
    await db_session.commit()
    journal = await db_session.execute(
        select(MenuSyncRun.status, MenuSyncRun.finished_at)
        .where(MenuSyncRun.tenant_id == tenant_id)
        .order_by(MenuSyncRun.finished_at)
    )
    assert [tuple(row) for row in journal.all()] == [
        (MenuSyncStatus.APPLIED, month_ago),
        (MenuSyncStatus.REJECTED, yesterday),
    ]

    phone = await Phone.enter(http(), venue.token)
    await phone.add(venue.soup, 2)
    shown = await phone.add(venue.kebab)
    response = await phone.submit(uuid.uuid4(), shown["version"])

    assert response.status_code == 201
    body = response.json()
    assert (body["total"], [x["unit_price"] for x in body["items"]]) == ("20.60", ["4.80", "11.00"])
    [order] = await _orders(db_session, tenant_id)
    assert order.total == Decimal("20.60")
    assert await _order_items(db_session, order.id) == [
        ("Sorba", 2, Decimal("4.80"), ""),
        ("Kabab", 1, Decimal("11.00"), ""),
    ]


# ================================================================ повтор ключа (#104)


@pytest.mark.parametrize(
    ("status", "extra"),
    [
        ("confirmed", {"confirmed_at": datetime(2026, 12, 24, tzinfo=UTC)}),
        ("rejected", {"reject_reason": "Кухня закрыта"}),
        ("escalated", {}),
    ],
)
async def test_repeat_after_staff_decision(
    db_session: AsyncSession, venue: Venue, status: str, extra: dict[str, Any]
) -> None:
    """E-24: повтор показывает текущий статус, новый заказ не создаётся и при отклонённом прежнем."""
    await cart.add_item(db_session, venue.ctx, menu_item_id=venue.soup)
    key = uuid.uuid4()
    created = await _submit(db_session, venue.ctx, key=key)
    await db_session.execute(update(Order).where(Order.id == created.order.id).values(status=status, **extra))
    await db_session.commit()

    repeated = await _submit(db_session, venue.ctx, key=key, version="уже другая корзина")

    assert (repeated.created, repeated.order.id, repeated.order.status) == (False, created.order.id, status)
    assert len(await _orders(db_session, venue.ctx.tenant_id)) == 1


async def test_repeat_hides_lines_removed_by_staff(db_session: AsyncSession, venue: Venue) -> None:
    """E-24, FR-2: убранная официантом строка не отдаётся; ``total`` — ``orders.total``; убраны все — пусто."""
    await cart.add_item(db_session, venue.ctx, menu_item_id=venue.soup, qty=2)
    await cart.add_item(db_session, venue.ctx, menu_item_id=venue.tea)
    key = uuid.uuid4()
    created = (await _submit(db_session, venue.ctx, key=key)).order
    await db_session.execute(
        update(OrderItem)
        .where(OrderItem.order_id == created.id, OrderItem.menu_item_id == venue.soup)
        .values(removed_by_staff=True)
    )
    await db_session.execute(update(Order).where(Order.id == created.id).values(status="edited", total=Decimal("2.00")))
    await db_session.commit()
    edited = (await _submit(db_session, venue.ctx, key=key, version="x")).order
    assert (edited.status, edited.total, edited.item_count) == (OrderStatus.EDITED, Decimal("2.00"), 1)
    assert [x.menu_item_id for x in edited.items] == [venue.tea]

    await db_session.execute(update(OrderItem).where(OrderItem.order_id == created.id).values(removed_by_staff=True))
    await db_session.commit()
    emptied = (await _submit(db_session, venue.ctx, key=key, version="x")).order
    assert (emptied.items, emptied.item_count) == ([], 0)


async def test_order_keeps_prices_after_menu_change(db_session: AsyncSession, venue: Venue) -> None:
    """D-2: после отправки меню изменилось (цена, скрытие) — в заказе прежние цена и сумма."""
    await cart.add_item(db_session, venue.ctx, menu_item_id=venue.soup)
    key = uuid.uuid4()
    created = await _submit(db_session, venue.ctx, key=key)
    await _set_price(db_session, venue.soup, "99.00")
    await _set_item(db_session, venue.soup, is_hidden=True, pos_name="Novruz")
    repeated = await _submit(db_session, venue.ctx, key=key, version="x")
    assert repeated.order == created.order
    assert await _order_items(db_session, created.order.id) == [("Sorba", 1, Decimal("4.50"), "")]


# ================================================================ версия и подтверждение суммы (#105, #106)


@pytest.mark.parametrize("change", ["qty", "comment", "add", "remove"])
async def test_cart_edit_requires_new_version(db_session: AsyncSession, venue: Venue, change: str) -> None:
    """E-3, FR-3: правка корзины другим гостем или ботом после показа итога — ``CartChangedError`` с
    актуальной корзиной."""
    ctx = venue.ctx
    await cart.add_item(db_session, ctx, menu_item_id=venue.tea)
    shown = await cart.add_item(db_session, ctx, menu_item_id=venue.soup)
    line_id = shown.lines[1].id
    if change == "qty":
        await cart.update_line(db_session, ctx, line_id, qty=2)
    elif change == "comment":
        await cart.update_line(db_session, ctx, line_id, comment="без соли")
    elif change == "add":
        await cart.add_item(db_session, ctx, menu_item_id=venue.dolma)
    else:
        await cart.remove_line(db_session, ctx, line_id)
    before = await _state(db_session, ctx)
    with pytest.raises(CartChangedError) as info:
        await _submit(db_session, ctx, version=shown.version)
    assert info.value.cart == await cart.get_cart(db_session, ctx)
    assert info.value.cart.version != shown.version
    assert await _state(db_session, ctx) == before


async def test_replacing_dish_with_same_price_is_detected(db_session: AsyncSession, venue: Venue) -> None:
    """ADR-12.2: сумма та же, состав другой — отказ."""
    await _set_price(db_session, venue.dolma, "4.50")
    shown = await cart.add_item(db_session, venue.ctx, menu_item_id=venue.soup)
    await cart.clear_cart(db_session, venue.ctx)
    replaced = await cart.add_item(db_session, venue.ctx, menu_item_id=venue.dolma)
    assert replaced.total == shown.total
    with pytest.raises(CartChangedError):
        await _submit(db_session, venue.ctx, version=shown.version)


async def test_price_returned_before_submit(db_session: AsyncSession, venue: Venue) -> None:
    """E-9: цена изменилась и вернулась к показанной — заказ создаётся."""
    shown = await cart.add_item(db_session, venue.ctx, menu_item_id=venue.soup)
    await _set_price(db_session, venue.soup, "5.00")
    await _set_price(db_session, venue.soup, "4.50")
    assert (await _submit(db_session, venue.ctx, version=shown.version)).created


async def test_price_changed_twice(db_session: AsyncSession, venue: Venue) -> None:
    """E-10: цена выросла ещё раз после ``cart_changed`` — снова отказ с последней суммой."""
    shown = await cart.add_item(db_session, venue.ctx, menu_item_id=venue.soup)
    key = uuid.uuid4()
    versions = [shown.version]
    for price in ("5.00", "6.00"):
        await _set_price(db_session, venue.soup, price)
        with pytest.raises(CartChangedError) as info:
            await _submit(db_session, venue.ctx, key=key, version=versions[-1])
        assert info.value.cart.total == Decimal(price)
        versions.append(info.value.cart.version)
    assert (await _submit(db_session, venue.ctx, key=key, version=versions[-1])).order.total == Decimal("6.00")


async def test_already_shown_new_price_is_confirmation(db_session: AsyncSession, venue: Venue) -> None:
    """E-11, Q-1: цена выросла до экрана итога; гость видел новую сумму — заказ создаётся с первого раза."""
    await cart.add_item(db_session, venue.ctx, menu_item_id=venue.soup)
    await _set_price(db_session, venue.soup, "5.00")
    shown = await cart.get_cart(db_session, venue.ctx)
    assert shown.lines[0].price_changed is True
    assert (await _submit(db_session, venue.ctx, version=shown.version)).order.total == Decimal("5.00")


async def test_table_tier_change(db_session: AsyncSession, venue: Venue) -> None:
    """E-13: стол переведён на ``default``: цены другие — отказ; те же — заказ с новым тарифом."""
    standard = replace(venue.ctx, price_tier="default")
    shown = await cart.add_item(db_session, venue.ctx, menu_item_id=venue.kebab)
    with pytest.raises(CartChangedError) as info:
        await _submit(db_session, standard, version=shown.version)
    assert info.value.cart.total == Decimal("8.00")
    await cart.clear_cart(db_session, venue.ctx)
    same = await cart.add_item(db_session, venue.ctx, menu_item_id=venue.tea)
    await _submit(db_session, standard, version=same.version)
    [order] = await _orders(db_session, venue.ctx.tenant_id)
    assert (order.price_tier, order.total) == ("default", Decimal("2.00"))


async def test_arbitrary_version_is_cart_changed(db_session: AsyncSession, ctx: GuestContext, venue: Venue) -> None:
    """E-27: произвольная строка (в том числе не ASCII) — ``CartChangedError``, а не сбой."""
    await cart.add_item(db_session, ctx, menu_item_id=venue.soup)
    for version in ("x", "версия", "0" * 64):
        with pytest.raises(CartChangedError):
            await _submit(db_session, ctx, version=version)


# ================================================================ недоступные позиции и пустая корзина (#107, #108)


@pytest.mark.parametrize(
    ("case", "status"),
    [
        ("stop_list", CartLineStatus.UNAVAILABLE),
        ("hidden", CartLineStatus.NOT_IN_MENU),
        ("hidden_category", CartLineStatus.NOT_IN_MENU),
        ("no_price", CartLineStatus.NOT_IN_MENU),
    ],
)
async def test_unavailable_line_blocks_order(
    db_session: AsyncSession, venue: Venue, case: str, status: CartLineStatus
) -> None:
    """E-14, E-15: стоп-лист, скрытая позиция или категория, нет цены — ``CartHasUnavailableError`` (не
    ``cart_changed`` и не ``cart_empty``, хотя других строк нет); с актуальной версией — тоже отказ."""
    shown = await cart.add_item(db_session, venue.ctx, menu_item_id=venue.soup)
    if case == "stop_list":
        await _set_item(db_session, venue.soup, is_available=False)
    elif case == "hidden":
        await _set_item(db_session, venue.soup, is_hidden=True)
    elif case == "hidden_category":
        await db_session.execute(update(Category).where(Category.id == venue.category_id).values(is_hidden=True))
    else:
        await db_session.execute(delete(MenuItemPrice).where(MenuItemPrice.menu_item_id == venue.soup))
    await db_session.commit()
    before = await _state(db_session, venue.ctx)
    for version in (shown.version, None):
        with pytest.raises(CartHasUnavailableError) as info:
            await _submit(db_session, venue.ctx, version=version)
        assert [x.status for x in info.value.cart.lines] == [status]
    assert await _state(db_session, venue.ctx) == before


async def test_empty_cart_with_its_own_version(db_session: AsyncSession, ctx: GuestContext) -> None:
    """FR-6: пустую корзину нельзя отправить и с её настоящей версией."""
    before = await _state(db_session, ctx)
    with pytest.raises(CartEmptyError) as info:
        await _submit(db_session, ctx)
    assert (info.value.cart.lines, info.value.cart.total) == ([], Decimal("0.00"))
    assert await _state(db_session, ctx) == before


# ================================================================ предел суммы (#110)


async def _cart_at_price(session: AsyncSession, venue: Venue, item_id: uuid.UUID, qty: int, price: str) -> None:
    """Строка добавлена по обычной цене, затем касса прислала ``price`` (иначе мутация #10 не проходит)."""
    await cart.add_item(session, venue.ctx, menu_item_id=item_id, qty=qty)
    await _set_price(session, item_id, price)


async def test_total_exactly_at_limit(db_session: AsyncSession, venue: Venue) -> None:
    """E-17: ровно 99 999 999.99 — заказ создаётся; на копейку больше (двумя строками) — отказ."""
    await _cart_at_price(db_session, venue, venue.soup, 1, "99999999.99")
    result = await _submit(db_session, venue.ctx)
    assert result.order.model_dump(mode="json")["total"] == "99999999.99"

    await _set_price(db_session, venue.soup, "4.50")
    await cart.add_item(db_session, venue.ctx, menu_item_id=venue.tea)
    await _cart_at_price(db_session, venue, venue.soup, 1, "99999998.00")
    with pytest.raises(OrderTotalLimitError):
        await _submit(db_session, venue.ctx, version="x")


@pytest.mark.parametrize("over_limit_is_unavailable", [True, False])
async def test_limit_is_checked_before_unavailable(
    db_session: AsyncSession, venue: Venue, over_limit_is_unavailable: bool
) -> None:
    """E-18: сверх предела — сама недоступная строка либо соседняя доступная: ``OrderTotalLimitError``, а не
    ``cart_has_unavailable`` (корзину нельзя сериализовать) и не ошибка валидации (500)."""
    await cart.add_item(db_session, venue.ctx, menu_item_id=venue.tea)
    await _cart_at_price(db_session, venue, venue.soup, 20, "6000000.00")
    unavailable = venue.soup if over_limit_is_unavailable else venue.tea
    await _set_item(db_session, unavailable, is_available=False)
    before = await _state(db_session, venue.ctx)
    with pytest.raises(OrderTotalLimitError):
        await _submit(db_session, venue.ctx, version="x")
    assert await _state(db_session, venue.ctx) == before


async def test_zero_price_order(db_session: AsyncSession, venue: Venue) -> None:
    """E-30: цена 0.00 допустима."""
    await _set_price(db_session, venue.tea, "0.00")
    await cart.add_item(db_session, venue.ctx, menu_item_id=venue.tea)
    assert (await _submit(db_session, venue.ctx)).order.total == Decimal("0.00")


# ================================================================ изоляция (#112, NFR-2)


async def test_key_of_other_table_conflicts(db_session: AsyncSession, venue: Venue) -> None:
    """E-20: ключ занят открытым визитом другого стола того же заведения — отказ без данных заказа."""
    ctx = venue.ctx
    table = await create_table(db_session, ctx.tenant_id, name="Стол 2")
    visit = await create_visit(db_session, ctx.tenant_id, table.id)
    neighbour = replace(ctx, table_id=table.id, visit_id=visit.id)
    await db_session.commit()
    key = uuid.uuid4()
    await cart.add_item(db_session, neighbour, menu_item_id=venue.kebab)
    await _submit(db_session, neighbour, key=key)
    await cart.add_item(db_session, ctx, menu_item_id=venue.tea)
    before = await _state(db_session, ctx)
    with pytest.raises(IdempotencyKeyConflictError) as info:
        await _submit(db_session, ctx, key=key)
    assert info.value.args == () and vars(info.value) == {}
    assert await _state(db_session, ctx) == before


async def test_same_key_in_other_tenant_is_independent(db_session: AsyncSession, venue: Venue) -> None:
    """E-21: тот же ключ в другом заведении — самостоятельный заказ; корзины и заказы не смешиваются."""
    other = await _create_venue(db_session, "Кафе Б")
    key = uuid.uuid4()
    await cart.add_item(db_session, venue.ctx, menu_item_id=venue.soup)
    await cart.add_item(db_session, other.ctx, menu_item_id=other.tea)
    first = await _submit(db_session, venue.ctx, key=key)
    assert len(await _cart_rows(db_session, other.ctx)) == 1
    second = await _submit(db_session, other.ctx, key=key)
    assert first.created and second.created and first.order.id != second.order.id
    for owner, result in ((venue, first), (other, second)):
        [order] = await _orders(db_session, owner.ctx.tenant_id)
        assert (order.id, order.visit_id) == (result.order.id, owner.ctx.visit_id)


async def test_foreign_visit_context_is_rejected(db_session: AsyncSession, venue: Venue) -> None:
    """NFR-2: ``visit_id`` другого заведения не находится под ``tenant_id`` гостя — ``VisitClosedError``."""
    other = await _create_venue(db_session, "Кафе Б")
    shown = await cart.add_item(db_session, other.ctx, menu_item_id=other.tea)
    with pytest.raises(VisitClosedError):
        await _submit(db_session, replace(venue.ctx, visit_id=other.ctx.visit_id), version=shown.version)
    assert len(await _cart_rows(db_session, other.ctx)) == 1
    assert await _orders(db_session, other.ctx.tenant_id) == []


# ================================================================ транзакция (#103, NFR-1, NFR-4)


async def test_lowered_limits_do_not_block_order(db_session: AsyncSession, venue: Venue) -> None:
    """E-23: лимиты корзины снижены после добавления строк — при отправке не проверяются."""
    await cart.add_item(db_session, venue.ctx, menu_item_id=venue.soup, qty=18, comment="длинный комментарий")
    await cart.add_item(db_session, venue.ctx, menu_item_id=venue.tea)
    lowered = replace(venue.ctx, cart_limits=CartLimits(max_qty=1, max_lines=1, comment_max=0))
    assert (await _submit(db_session, lowered)).order.item_count == 19


async def test_same_dish_with_different_comments(db_session: AsyncSession, venue: Venue) -> None:
    """Строки одного блюда с разными комментариями остаются отдельными, порядок — как в корзине."""
    for comment in ("острый", "", "без лука"):
        await cart.add_item(db_session, venue.ctx, menu_item_id=venue.soup, comment=comment)
    key = uuid.uuid4()
    created = (await _submit(db_session, venue.ctx, key=key)).order
    assert [x.comment for x in created.items] == ["острый", "", "без лука"]
    assert (await _submit(db_session, venue.ctx, key=key, version="x")).order == created


@pytest.mark.parametrize(
    ("module", "name"), [(cart, "delete_visit_lines"), (visits, "touch_visit")], ids=["очистка корзины", "визит"]
)
async def test_failure_after_insert_rolls_back_everything(
    db_session: AsyncSession, venue: Venue, monkeypatch: pytest.MonkeyPatch, module: Any, name: str
) -> None:
    """NFR-1: сбой после ``INSERT`` заказа откатывает заказ, строки, событие и корзину; ключ не занят."""
    await cart.add_item(db_session, venue.ctx, menu_item_id=venue.soup)
    before = await _state(db_session, venue.ctx)
    key = uuid.uuid4()
    inserted: list[int] = []

    async def fail(session: AsyncSession, *args: Any, **kwargs: Any) -> None:
        inserted.append(len(await _orders(session, venue.ctx.tenant_id)))
        raise RuntimeError("сбой")

    with monkeypatch.context() as patch:
        patch.setattr(module, name, fail)
        with pytest.raises(RuntimeError, match="сбой"):
            await _submit(db_session, venue.ctx, key=key)
    assert inserted == [1]  # заказ уже был вставлен в этой транзакции
    assert await _state(db_session, venue.ctx) == before
    assert (await _submit(db_session, venue.ctx, key=key)).created


async def test_only_own_visit_cart_is_cleared(db_session: AsyncSession, venue: Venue) -> None:
    """Отправка не трогает корзину соседнего стола того же заведения."""
    table = await create_table(db_session, venue.ctx.tenant_id, name="Стол 2")
    visit = await create_visit(db_session, venue.ctx.tenant_id, table.id)
    neighbour = replace(venue.ctx, table_id=table.id, visit_id=visit.id)
    await db_session.commit()
    await cart.add_item(db_session, neighbour, menu_item_id=venue.tea)
    await cart.add_item(db_session, venue.ctx, menu_item_id=venue.soup)
    result = await _submit(db_session, venue.ctx)
    assert [x.menu_item_id for x in result.order.items] == [venue.soup]
    assert [row[1] for row in await _cart_rows(db_session, neighbour)] == [venue.tea]


async def test_query_count_does_not_depend_on_lines(db_session: AsyncSession, venue: Venue) -> None:
    """NFR-4 spec: отправка и повтор 1 и 10 строк — одинаковое число SQL-запросов."""
    connection = (await db_session.connection()).sync_connection
    statements: list[str] = []

    def record(_conn: Any, _cursor: Any, statement: str, *_args: Any) -> None:
        if "SAVEPOINT" not in statement:
            statements.append(statement)

    counts: list[tuple[int, int]] = []
    for lines in (1, 10):
        for n in range(lines):
            await cart.add_item(db_session, venue.ctx, menu_item_id=venue.soup, comment=f"гость {n}")
        key, version = uuid.uuid4(), (await cart.get_cart(db_session, venue.ctx)).version
        event.listen(connection, "before_cursor_execute", record)
        try:
            created = await _submit(db_session, venue.ctx, key=key, version=version)
            submitted = len(statements)
            await _submit(db_session, venue.ctx, key=key, version=version)
        finally:
            event.remove(connection, "before_cursor_execute", record)
        assert len(created.order.items) == lines
        counts.append((submitted, len(statements) - submitted))
        statements.clear()
    assert counts[0] == counts[1]
    assert counts[0][0] <= 9 and counts[0][1] == 3
