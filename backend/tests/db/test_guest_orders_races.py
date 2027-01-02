"""Отправка заказа: гонки и видимость из другого соединения (#103, #104, #108, #112, #113; ADR-12.1, 12.4).

Каждый участник — отдельное соединение и настоящий ``COMMIT``. Пересечение гарантировано, а не вероятно:
блокировку удерживает отдельная транзакция, и тест продолжается только после того, как PostgreSQL показал
ожидание (``pg_blocking_pids``). Порядок ожидающих в очереди на строку — порядок их прихода.

Уборка: ``DELETE`` из ``order_events`` запрещает триггер append-only, поэтому заказы убирает ``TRUNCATE``
(DEC-023). Он допустим только в тестовой БД: имя ``*_test`` проверяет фикстура ``migrated_database``.
"""

from __future__ import annotations

import asyncio
import sys
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Coroutine
from contextlib import asynccontextmanager
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine

from app.api.deps import get_session
from app.api.guest_auth import GUEST_COOKIE_NAME
from app.core.scheduler import TaskRegistry
from app.db.session import SERVER_SETTINGS, Database
from app.guest import cart, orders, visits
from app.guest.context import GuestContext
from app.guest.errors import (
    CartChangedError,
    CartEmptyError,
    CartLineNotFoundError,
    GuestError,
    IdempotencyKeyConflictError,
    VisitClosedError,
)
from app.guest.orders import SubmitResult
from app.main import create_app
from app.models.enums import VisitClosedBy
from app.models.menu import Category, MenuItem, MenuItemPrice
from app.models.order import Order, OrderEvent, OrderItem
from app.models.tenant import Table, Tenant
from app.models.visit import CartItem, Visit
from app.schemas.guest_menu import GuestCartOut
from tests.conftest import make_settings
from tests.db.factories import build_order, create_table, create_tenant, create_visit
from tests.db.guest_menu_data import category, dish, guest_ctx
from tests.doubles import FakeEventBus, FakeTaskScheduler, make_fake_container

pytestmark = pytest.mark.db

WAIT_TIMEOUT = 10.0


@dataclass(frozen=True)
class Venue:
    engine: AsyncEngine
    ctx: GuestContext  # стол 1 с открытым визитом
    neighbour: GuestContext  # стол 2 того же заведения с открытым визитом
    token: str  # QR-токен стола 1
    soup: uuid.UUID  # 4.50
    tea: uuid.UUID  # 2.00


@pytest.fixture
async def venue(migrated_database: str) -> AsyncIterator[Venue]:
    engine = create_async_engine(migrated_database, pool_size=10)
    tenant_ids: list[uuid.UUID] = []
    try:
        async with AsyncSession(engine, expire_on_commit=False) as setup:
            tenant = await create_tenant(setup, name="Гонка заказа")
            tenant_ids.append(tenant.id)
            contexts, tokens = [], []
            for name in ("Стол 1", "Стол 2"):
                table = await create_table(setup, tenant.id, name=name)
                contexts.append(guest_ctx(tenant, table, await create_visit(setup, tenant.id, table.id)))
                tokens.append(table.qr_token)
            cat = await category(setup, tenant.id, "Esas")
            soup = await dish(setup, tenant.id, cat.id, "Sorba", prices={"default": "4.50"})
            tea = await dish(setup, tenant.id, cat.id, "Cay", prices={"default": "2.00"})
            await setup.commit()
        yield Venue(engine, contexts[0], contexts[1], tokens[0], soup.id, tea.id)
    finally:
        async with engine.begin() as connection:
            await connection.execute(text("TRUNCATE order_events, order_items, orders"))
            for model in (CartItem, Visit, MenuItem, Category, Table, Tenant):
                column = model.id if model is Tenant else model.tenant_id
                await connection.execute(delete(model).where(column.in_(tenant_ids)))
        await engine.dispose()


# ---------------------------------------------------------------- помощники


class Actor:
    """Участник гонки: своё соединение, фоновая операция и её итог (результат или ``GuestError``)."""

    def __init__(self, session: AsyncSession, pid: int, task: asyncio.Task[Any]) -> None:
        self.session, self.pid, self._task = session, pid, task

    @property
    def done(self) -> bool:
        return self._task.done()

    async def outcome(self) -> Any:
        return await asyncio.wait_for(self._task, WAIT_TIMEOUT)


class Race:
    def __init__(self, engine: AsyncEngine, group: asyncio.TaskGroup) -> None:
        self.engine, self.group = engine, group

    async def start(self, operation: Callable[[AsyncSession], Awaitable[Any]]) -> Actor:
        """Запустить операцию на отдельном соединении."""
        session = AsyncSession(self.engine, expire_on_commit=False)
        pid = await _pid(session)

        async def run() -> Any:
            try:
                return await operation(session)
            except GuestError as exc:
                return exc
            finally:
                await session.close()

        return Actor(session, pid, self.group.create_task(run()))

    async def start_blocked(self, operation: Callable[[AsyncSession], Awaitable[Any]]) -> Actor:
        """Запустить операцию и дождаться, что PostgreSQL поставил её в ожидание блокировки."""
        actor = await self.start(operation)
        await self.wait_blocked(actor)
        return actor

    async def wait_blocked(self, actor: Actor) -> list[int]:
        """PID соединений, которые держат участника; ошибка, если он закончил, не дождавшись блокировки."""
        deadline = time.monotonic() + WAIT_TIMEOUT
        async with self.engine.connect() as connection:
            while time.monotonic() < deadline:
                assert not actor.done, f"операция не ждала блокировку: {await actor.outcome()!r}"
                blockers = await connection.scalar(select(func.pg_blocking_pids(actor.pid)))
                if blockers:
                    return list(blockers)
                await asyncio.sleep(0.01)
        raise AssertionError("ожидание блокировки не наступило")


@asynccontextmanager
async def _race(engine: AsyncEngine) -> AsyncIterator[Race]:
    """Группа участников: при падении теста незавершённые операции отменяются до уборки."""
    async with asyncio.TaskGroup() as group:
        yield Race(engine, group)


@asynccontextmanager
async def _holding(engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    """Соединение, которое держит блокировку; при выходе незафиксированное откатывается."""
    async with AsyncSession(engine, expire_on_commit=False) as session:
        yield session


async def _pid(session: AsyncSession) -> int:
    pid = await session.scalar(select(func.pg_backend_pid()))
    assert pid is not None
    return pid


def _submit(
    ctx: GuestContext, key: uuid.UUID, version: str
) -> Callable[[AsyncSession], Coroutine[Any, Any, SubmitResult]]:
    return lambda session: orders.submit_order(session, ctx, idempotency_key=key, cart_version=version)


def _add(ctx: GuestContext, item_id: uuid.UUID) -> Callable[[AsyncSession], Coroutine[Any, Any, GuestCartOut]]:
    return lambda session: cart.add_item(session, ctx, menu_item_id=item_id)


def _close(ctx: GuestContext) -> Callable[[AsyncSession], Coroutine[Any, Any, bool]]:
    async def close(session: AsyncSession) -> bool:
        closed = await visits.close_visit(
            session, tenant_id=ctx.tenant_id, visit_id=ctx.visit_id, closed_by=VisitClosedBy.STAFF
        )
        await session.commit()
        return closed

    return close


async def _run[T](engine: AsyncEngine, operation: Callable[[AsyncSession], Awaitable[T]]) -> T:
    async with AsyncSession(engine, expire_on_commit=False) as session:
        return await operation(session)


async def _counts(engine: AsyncEngine) -> tuple[int, int, int]:
    """Число заказов, строк и событий: в БД есть только заказы этого теста (уборка — ``TRUNCATE``)."""
    async with AsyncSession(engine) as session:
        result = [await session.scalar(select(func.count()).select_from(m)) for m in (Order, OrderItem, OrderEvent)]
    return result[0] or 0, result[1] or 0, result[2] or 0


async def _order_rows(engine: AsyncEngine) -> list[tuple[Any, ...]]:
    statement = select(Order.id, Order.visit_id, Order.idempotency_key, Order.total).order_by(Order.id)
    async with AsyncSession(engine) as session:
        return [tuple(row) for row in (await session.execute(statement)).all()]


async def _order_lines(engine: AsyncEngine, order_id: uuid.UUID) -> list[tuple[Any, ...]]:
    statement = (
        select(OrderItem.menu_item_id, OrderItem.qty, OrderItem.price_at_order)
        .where(OrderItem.order_id == order_id)
        .order_by(OrderItem.id)
    )
    async with AsyncSession(engine) as session:
        return [tuple(row) for row in (await session.execute(statement)).all()]


async def _cart_items(engine: AsyncEngine, ctx: GuestContext) -> list[tuple[uuid.UUID, int]]:
    statement = (
        select(CartItem.menu_item_id, CartItem.qty)
        .where(CartItem.tenant_id == ctx.tenant_id, CartItem.visit_id == ctx.visit_id)
        .order_by(CartItem.created_at, CartItem.id)
    )
    async with AsyncSession(engine) as session:
        return [(row.menu_item_id, row.qty) for row in (await session.execute(statement)).all()]


class HttpGuest:
    """Гость поверх ``create_app`` с настоящим ``Database``: у каждого запроса своё соединение из пула."""

    def __init__(self, client: AsyncClient, cookie: dict[str, str]) -> None:
        self._client, self._cookie = client, cookie

    async def add(self, item_id: uuid.UUID) -> Any:
        body = {"menu_item_id": str(item_id)}
        response = await self._client.post("/api/guest/v1/cart/items", json=body, headers=self._cookie)
        assert response.status_code == 200
        return response.json()

    async def submit(self, key: uuid.UUID, version: str) -> Response:
        body = {"idempotency_key": str(key), "cart_version": version}
        return await self._client.post("/api/guest/v1/orders", json=body, headers=self._cookie)


@asynccontextmanager
async def _http_guest(venue: Venue) -> AsyncIterator[HttpGuest]:
    settings = make_settings(database_url=venue.engine.url.render_as_string(hide_password=False))
    database = Database(settings)
    application = create_app(settings, registry=TaskRegistry())
    application.state.container = make_fake_container(settings, database=database)  # type: ignore[arg-type]
    try:
        async with AsyncClient(transport=ASGITransport(app=application), base_url="http://t") as client:
            entered = await client.post("/api/guest/v1/entry", json={"token": venue.token, "lang": "ru"})
            assert entered.status_code == 200
            yield HttpGuest(client, {"Cookie": f"{GUEST_COOKIE_NAME}={entered.cookies[GUEST_COOKIE_NAME]}"})
    finally:
        await database.stop()


async def _wait_app_blocked(engine: AsyncEngine, count: int) -> None:
    """Дождаться, что ``count`` соединений приложения ждут блокировку (движок теста имени приложения не задаёт)."""
    waiting = text(
        "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
        "AND application_name = :name AND cardinality(pg_blocking_pids(pid)) > 0"
    )
    deadline = time.monotonic() + WAIT_TIMEOUT
    async with engine.connect() as connection:
        while time.monotonic() < deadline:
            if await connection.scalar(waiting, {"name": SERVER_SETTINGS["application_name"]}) == count:
                return
            await connection.rollback()  # снимок pg_stat_activity живёт до конца транзакции
            await asyncio.sleep(0.01)
    raise AssertionError("запросы приложения не дошли до блокировки визита")


# ================================================================ двойное нажатие и два телефона


async def test_http_double_tap(venue: Venue) -> None:
    """E-1 (#104) через HTTP: два запроса с одним ключом на разных соединениях пула оба ждут блокировку визита —
    ответы 201 и 200 с одним и тем же заказом."""
    engine, key = venue.engine, uuid.uuid4()
    async with _http_guest(venue) as guest, asyncio.TaskGroup() as group, _holding(engine) as holder:
        version = (await guest.add(venue.soup))["version"]
        await cart.lock_open_visit(holder, venue.ctx)
        taps = [group.create_task(guest.submit(key, version)) for _ in range(2)]
        await _wait_app_blocked(engine, 2)
        await holder.rollback()
        responses = [await asyncio.wait_for(tap, WAIT_TIMEOUT) for tap in taps]

    assert sorted(response.status_code for response in responses) == [200, 201]
    assert responses[0].json() == responses[1].json()
    order_id = uuid.UUID(responses[0].json()["id"])
    assert await _order_rows(engine) == [(order_id, venue.ctx.visit_id, key, Decimal("4.50"))]
    assert await _counts(engine) == (1, 1, 1)
    assert await _cart_items(engine, venue.ctx) == []


async def test_same_key_in_parallel_creates_one_order(venue: Venue) -> None:
    """E-1 (#104): четыре одновременных запроса с одним ключом ждут блокировку визита — один ``created``,
    остальные получают тот же заказ; в БД один заказ и одно событие."""
    engine, ctx, key = venue.engine, venue.ctx, uuid.uuid4()
    shown = await _run(engine, _add(ctx, venue.soup))
    async with _race(engine) as race, _holding(engine) as holder:
        await cart.lock_open_visit(holder, ctx)
        actors = [await race.start_blocked(_submit(ctx, key, shown.version)) for _ in range(4)]
        assert await _counts(engine) == (0, 0, 0)
        await holder.rollback()
        results = [await actor.outcome() for actor in actors]

    assert sorted(result.created for result in results) == [False, False, False, True]
    assert all(result.order == results[0].order for result in results)
    assert await _order_rows(engine) == [(results[0].order.id, ctx.visit_id, key, Decimal("4.50"))]
    assert await _counts(engine) == (1, 1, 1)
    assert await _cart_items(engine, ctx) == []


async def test_two_phones_with_own_keys_create_one_order(venue: Venue) -> None:
    """E-2 (#108): два телефона отправляют одну корзину с разными ключами — один заказ, второй ``cart_empty``."""
    engine, ctx = venue.engine, venue.ctx
    keys = [uuid.uuid4(), uuid.uuid4()]
    shown = await _run(engine, _add(ctx, venue.soup))
    async with _race(engine) as race, _holding(engine) as holder:
        await cart.lock_open_visit(holder, ctx)
        actors = [await race.start_blocked(_submit(ctx, key, shown.version)) for key in keys]
        await holder.rollback()
        results = [await actor.outcome() for actor in actors]

    [created] = [r for r in results if isinstance(r, SubmitResult)]
    [refused] = [r for r in results if not isinstance(r, SubmitResult)]
    assert created.created and isinstance(refused, CartEmptyError)
    assert refused.cart.lines == []
    assert [row[0] for row in await _order_rows(engine)] == [created.order.id]
    assert await _counts(engine) == (1, 1, 1)


# ================================================================ один ключ из двух визитов


async def test_same_key_from_two_visits(venue: Venue) -> None:
    """E-22 (#112): блокировка визита разные визиты не упорядочивает. Первый запрос вставил заказ и ждёт на
    строках (позиция меню удерживается); второй ждёт на уникальном ключе именно его, а после COMMIT получает
    ``IdempotencyKeyConflictError``, не ``IntegrityError``. Корзина второго визита цела."""
    engine, key = venue.engine, uuid.uuid4()
    first_cart = await _run(engine, _add(venue.ctx, venue.soup))
    second_cart = await _run(engine, _add(venue.neighbour, venue.tea))
    async with _race(engine) as race, _holding(engine) as holder:
        # FOR UPDATE несовместим с KEY SHARE внешнего ключа order_items → menu_items.
        await holder.execute(select(MenuItem.id).where(MenuItem.id == venue.soup).with_for_update())
        first = await race.start_blocked(_submit(venue.ctx, key, first_cart.version))
        second = await race.start(_submit(venue.neighbour, key, second_cart.version))
        assert await race.wait_blocked(second) == [first.pid]
        await holder.rollback()
        created, refused = await first.outcome(), await second.outcome()

    assert created.created and isinstance(refused, IdempotencyKeyConflictError)
    assert await _order_rows(engine) == [(created.order.id, venue.ctx.visit_id, key, Decimal("4.50"))]
    assert await _counts(engine) == (1, 1, 1)
    assert await _cart_items(engine, venue.neighbour) == [(venue.tea, 1)]


async def test_same_key_after_other_visit_rolled_back(venue: Venue) -> None:
    """ADR-12.1: первая транзакция с этим ключом откатилась — ожидавший запрос другого визита создаёт заказ."""
    engine, key = venue.engine, uuid.uuid4()
    shown = await _run(engine, _add(venue.neighbour, venue.tea))
    async with _race(engine) as race, _holding(engine) as holder:
        holder.add(build_order(venue.ctx.tenant_id, venue.ctx.visit_id, idempotency_key=key))
        await holder.flush()
        waiting = await race.start_blocked(_submit(venue.neighbour, key, shown.version))
        await holder.rollback()
        result = await waiting.outcome()

    assert result.created
    assert await _order_rows(engine) == [(result.order.id, venue.neighbour.visit_id, key, Decimal("2.00"))]


# ================================================================ отправка и правка корзины


async def test_cart_edit_before_submit(venue: Venue) -> None:
    """E-3 (#105): правка встала в очередь раньше отправки — ``cart_changed`` с добавленной строкой, заказа нет;
    с новой версией и тем же ключом заказ создаётся."""
    engine, ctx, key = venue.engine, venue.ctx, uuid.uuid4()
    shown = await _run(engine, _add(ctx, venue.soup))
    async with _race(engine) as race, _holding(engine) as holder:
        await cart.lock_open_visit(holder, ctx)
        edit = await race.start_blocked(_add(ctx, venue.tea))
        submit = await race.start_blocked(_submit(ctx, key, shown.version))
        await holder.rollback()
        edited, refused = await edit.outcome(), await submit.outcome()

    assert isinstance(refused, CartChangedError)
    assert refused.cart == edited and refused.cart.total == Decimal("6.50")
    assert await _counts(engine) == (0, 0, 0)
    assert await _cart_items(engine, ctx) == [(venue.soup, 1), (venue.tea, 1)]
    assert (await _run(engine, _submit(ctx, key, refused.cart.version))).order.total == Decimal("6.50")


async def test_cart_edit_after_submit(venue: Venue) -> None:
    """E-3 (#103): правки ждут отправку — заказ только из показанных строк, новая строка остаётся в корзине для
    дозаказа, а правка уже отправленной строки — ``CartLineNotFoundError``."""
    engine, ctx = venue.engine, venue.ctx
    shown = await _run(engine, _add(ctx, venue.soup))
    line_id = shown.lines[0].id
    async with _race(engine) as race, _holding(engine) as holder:
        await cart.lock_open_visit(holder, ctx)
        submit = await race.start_blocked(_submit(ctx, uuid.uuid4(), shown.version))
        add = await race.start_blocked(_add(ctx, venue.soup))
        patch = await race.start_blocked(lambda session: cart.update_line(session, ctx, line_id, qty=5))
        await holder.rollback()
        result, added, patched = await submit.outcome(), await add.outcome(), await patch.outcome()

    assert result.created and isinstance(patched, CartLineNotFoundError)
    assert await _order_lines(engine, result.order.id) == [(venue.soup, 1, Decimal("4.50"))]
    assert [x.qty for x in added.lines] == [1] and added.lines[0].id != line_id
    assert await _cart_items(engine, ctx) == [(venue.soup, 1)]


# ================================================================ отправка и закрытие визита


async def test_close_before_submit(venue: Venue) -> None:
    """E-8 (#103): закрытие получило блокировку первым — ``VisitClosedError``, заказа в закрытом визите нет."""
    engine, ctx = venue.engine, venue.ctx
    shown = await _run(engine, _add(ctx, venue.soup))
    async with _race(engine) as race, _holding(engine) as holder:
        await cart.lock_open_visit(holder, ctx)
        close = await race.start_blocked(_close(ctx))
        submit = await race.start_blocked(_submit(ctx, uuid.uuid4(), shown.version))
        await holder.rollback()
        closed, refused = await close.outcome(), await submit.outcome()

    assert closed is True and isinstance(refused, VisitClosedError)
    assert await _counts(engine) == (0, 0, 0)
    assert await _cart_items(engine, ctx) == [(venue.soup, 1)]


async def test_http_visit_closed_after_session_check(venue: Venue) -> None:
    """E-6 (#103) через HTTP: сессия проверена при открытом визите, но закрытие встало в очередь на блокировку
    раньше отправки — 401 ``visit_closed`` даёт проверка под блокировкой; заказа нет, корзина цела."""
    engine, ctx = venue.engine, venue.ctx
    async with _http_guest(venue) as guest, _race(engine) as race, _holding(engine) as holder:
        version = (await guest.add(venue.soup))["version"]
        await cart.lock_open_visit(holder, ctx)
        close = await race.start_blocked(_close(ctx))
        submit = race.group.create_task(guest.submit(uuid.uuid4(), version))
        await _wait_app_blocked(engine, 1)  # запрос прошёл проверку сессии и дошёл до блокировки
        await holder.rollback()
        assert await close.outcome() is True
        response = await asyncio.wait_for(submit, WAIT_TIMEOUT)

    assert (response.status_code, response.json()) == (401, {"detail": {"code": "visit_closed"}})
    assert response.headers["cache-control"] == "no-store"
    assert await _counts(engine) == (0, 0, 0)
    assert await _cart_items(engine, ctx) == [(venue.soup, 1)]


async def test_submit_before_close(venue: Venue) -> None:
    """E-8 (#103): отправка получила блокировку первой — заказ создан в открытом визите, затем визит закрыт."""
    engine, ctx = venue.engine, venue.ctx
    shown = await _run(engine, _add(ctx, venue.soup))
    async with _race(engine) as race, _holding(engine) as holder:
        await cart.lock_open_visit(holder, ctx)
        submit = await race.start_blocked(_submit(ctx, uuid.uuid4(), shown.version))
        close = await race.start_blocked(_close(ctx))
        await holder.rollback()
        result, closed = await submit.outcome(), await close.outcome()

    assert result.created and closed is True
    assert await _counts(engine) == (1, 1, 1)
    async with AsyncSession(engine) as session:
        visit = (await session.execute(select(Visit).where(Visit.id == ctx.visit_id))).scalar_one()
        assert visit.status == "closed" and visit.closed_at >= visit.last_activity_at


# ================================================================ синхронизация меню во время транзакции


async def test_price_sync_during_submit(venue: Venue) -> None:
    """E-12 (#103): цена сменилась и зафиксирована после чтения корзины, до вставки строк — заказ целиком по
    подтверждённой цене: сумма, ``price_at_order`` и событие согласованы."""
    engine, ctx = venue.engine, venue.ctx
    shown = await _run(engine, _add(ctx, venue.soup))
    async with _race(engine) as race, _holding(engine) as holder:
        await holder.execute(select(MenuItem.id).where(MenuItem.id == venue.soup).with_for_update())
        submit = await race.start_blocked(_submit(ctx, uuid.uuid4(), shown.version))
        await holder.execute(
            update(MenuItemPrice).where(MenuItemPrice.menu_item_id == venue.soup).values(price=Decimal("9.99"))
        )
        await holder.commit()
        result = await submit.outcome()

    assert result.created and result.order.total == Decimal("4.50")
    assert await _order_lines(engine, result.order.id) == [(venue.soup, 1, Decimal("4.50"))]
    async with AsyncSession(engine) as session:
        assert (await session.scalar(select(OrderEvent.payload)))["total"] == "4.50"  # type: ignore[index]
    assert (await _run(engine, _add(ctx, venue.soup))).total == Decimal("9.99")


# ================================================================ AC-11: заказ без ИИ


async def test_ac11_order_is_committed_without_ai_or_events(venue: Venue, monkeypatch: pytest.MonkeyPatch) -> None:
    """AC-11 (#113): клиент модели недоступен (импорт завершается ошибкой); HTTP-отправка — 201, к моменту ответа
    заказ виден из другого соединения; публикаций в ``EventBus`` и фоновых задач нет."""
    monkeypatch.setitem(sys.modules, "anthropic", None)
    engine, settings = venue.engine, make_settings()
    bus, scheduler = FakeEventBus(), FakeTaskScheduler(TaskRegistry())
    application = create_app(settings, registry=TaskRegistry())
    application.state.container = make_fake_container(settings, bus=bus, scheduler=scheduler)
    seen_before_response: list[tuple[int, int, int]] = []

    async def session_override() -> AsyncIterator[AsyncSession]:
        async with AsyncSession(engine, expire_on_commit=False) as session:
            yield session

    real_submit = orders.submit_order

    async def observed_submit(*args: Any, **kwargs: Any) -> SubmitResult:
        result = await real_submit(*args, **kwargs)
        seen_before_response.append(await _counts(engine))  # сессия запроса ещё открыта
        return result

    monkeypatch.setattr(orders, "submit_order", observed_submit)
    application.dependency_overrides[get_session] = session_override
    async with AsyncClient(transport=ASGITransport(app=application), base_url="http://t") as client:
        entered = await client.post("/api/guest/v1/entry", json={"token": venue.token, "lang": "ru"})
        cookie = {"Cookie": f"{GUEST_COOKIE_NAME}={entered.cookies[GUEST_COOKIE_NAME]}"}
        added = await client.post(
            "/api/guest/v1/cart/items", json={"menu_item_id": str(venue.soup), "qty": 2}, headers=cookie
        )
        key = uuid.uuid4()
        response = await client.post(
            "/api/guest/v1/orders",
            json={"idempotency_key": str(key), "cart_version": added.json()["version"]},
            headers=cookie,
        )

    assert (response.status_code, response.json()["total"]) == (201, "9.00")
    assert seen_before_response == [(1, 1, 1)]
    assert await _order_rows(engine) == [(uuid.UUID(response.json()["id"]), venue.ctx.visit_id, key, Decimal("9.00"))]
    assert bus.published == [] and scheduler.jobs == {}


async def test_failed_transaction_leaves_nothing_committed(venue: Venue, monkeypatch: pytest.MonkeyPatch) -> None:
    """NFR-1: сбой на последнем шаге (обновление визита) — из другого соединения не видно ни заказа, ни очистки
    корзины; блокировка визита снята, повтор с тем же ключом создаёт заказ."""
    engine, ctx, key = venue.engine, venue.ctx, uuid.uuid4()
    shown = await _run(engine, _add(ctx, venue.soup))

    async def fail(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("сбой")

    with monkeypatch.context() as patch:
        patch.setattr(visits, "touch_visit", fail)
        with pytest.raises(RuntimeError, match="сбой"):
            await _run(engine, _submit(ctx, key, shown.version))
    assert await _counts(engine) == (0, 0, 0)
    assert await _cart_items(engine, ctx) == [(venue.soup, 1)]
    retried = await asyncio.wait_for(_run(engine, _submit(ctx, key, shown.version)), WAIT_TIMEOUT)
    assert retried.created


async def test_context_of_closed_visit_with_same_key(venue: Venue) -> None:
    """E-7: заказ сохранён, визит закрыт до повтора — ``VisitClosedError`` и на повтор, заказ остаётся."""
    engine, ctx, key = venue.engine, venue.ctx, uuid.uuid4()
    shown = await _run(engine, _add(ctx, venue.soup))
    created = await _run(engine, _submit(ctx, key, shown.version))
    assert await _run(engine, _close(ctx))
    with pytest.raises(VisitClosedError):
        await _run(engine, _submit(ctx, key, shown.version))
    assert [row[0] for row in await _order_rows(engine)] == [created.order.id]
