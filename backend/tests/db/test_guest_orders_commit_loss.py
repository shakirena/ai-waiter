"""Обрыв соединения с PostgreSQL точно на ``COMMIT`` отправки заказа (#104; E-4 spec; ADR-12.1, ADR-12.3; NFR-3).

Между приложением (настоящий ``Database`` с пулом) и тестовой БД стоит TCP-прокси. Он разбирает протокол
PostgreSQL по сообщениям (тип + длина) и рвёт соединение на ``COMMIT`` той транзакции, в которой был
``INSERT INTO orders``: вход и правки корзины не затрагиваются. Два исхода, неразличимых для гостя:

- ``COMMIT`` до сервера не дошёл — заказа нет, повтор с тем же ключом создаёт его (201);
- сервер зафиксировал (прокси получил ``CommandComplete``), но ответ потерян — повтор возвращает заказ (200).

Состояние БД читается прямым соединением, минуя прокси, и только после завершения серверного процесса
оборванного соединения. Уборка — как в ``test_guest_orders_races.py`` (``TRUNCATE``, DEC-023).
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from decimal import Decimal
from enum import Enum, auto
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import delete, func, make_url, select, text
from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine

from app.api.guest_auth import GUEST_COOKIE_NAME
from app.core.log import JsonFormatter
from app.core.scheduler import TaskRegistry
from app.db.session import Database
from app.main import create_app
from app.models.menu import Category, MenuItem
from app.models.order import Order, OrderEvent, OrderItem
from app.models.tenant import Table, Tenant
from app.models.visit import CartItem, Visit
from tests.conftest import make_settings
from tests.db.factories import create_table, create_tenant, create_visit
from tests.db.guest_menu_data import category, dish
from tests.doubles import make_fake_container

pytestmark = pytest.mark.db

WAIT_TIMEOUT = 10.0
SECRET_COMMENT = "секретный комментарий гостя"


# ---------------------------------------------------------------- прокси


class Cut(Enum):
    BEFORE_SERVER = auto()  # COMMIT серверу не передан
    AFTER_SERVER = auto()  # сервер выполнил COMMIT, его ответ клиенту не передан


@dataclass
class _Link:
    """Одно соединение приложения с БД."""

    backend_pid: int | None = None
    has_order: bool = False  # в текущей транзакции был INSERT INTO orders
    swallow: bool = False  # COMMIT передан: ответы сервера клиенту больше не отдаются


async def _read_message(reader: asyncio.StreamReader) -> tuple[bytes, bytes]:
    """Сообщение протокола v3: тип (1 байт), длина (4 байта, включая себя), содержимое."""
    header = await reader.readexactly(5)
    return header[:1], await reader.readexactly(int.from_bytes(header[1:]) - 4)


def _packed(kind: bytes, payload: bytes) -> bytes:
    return kind + (len(payload) + 4).to_bytes(4) + payload


class PostgresProxy:
    """Прозрачный прокси; после ``arm`` один раз рвёт соединение на ``COMMIT`` транзакции с заказом."""

    def __init__(self, host: str, port: int) -> None:
        self._upstream = (host, port)
        self._server: asyncio.Server | None = None
        self._handlers: set[asyncio.Task[None]] = set()
        self._armed: Cut | None = None
        self.cut_pids: list[int | None] = []  # серверные процессы оборванных соединений

    async def start(self) -> int:
        self._server = await asyncio.start_server(self._serve, "127.0.0.1", 0)
        port: int = self._server.sockets[0].getsockname()[1]
        return port

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
        for handler in self._handlers:
            handler.cancel()
        await asyncio.gather(*self._handlers, return_exceptions=True)

    def arm(self, cut: Cut) -> None:
        self._armed = cut

    async def _serve(self, client: asyncio.StreamReader, to_client: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        assert task is not None
        self._handlers.add(task)
        to_server: asyncio.StreamWriter | None = None
        pumps: list[asyncio.Task[None]] = []
        try:
            server, to_server = await asyncio.open_connection(*self._upstream)
            size = await client.readexactly(4)  # StartupMessage — без байта типа
            to_server.write(size + await client.readexactly(int.from_bytes(size) - 4))
            link = _Link()
            pumps = [
                asyncio.create_task(self._from_client(client, to_server, link)),
                asyncio.create_task(self._from_server(server, to_client, link)),
            ]
            await asyncio.wait(pumps, return_when=asyncio.FIRST_COMPLETED)
        except (OSError, EOFError):
            pass  # одна из сторон закрыла соединение
        finally:
            for pump in pumps:
                pump.cancel()
            await asyncio.gather(*pumps, return_exceptions=True)
            for writer in (to_client, to_server):
                if writer is not None:
                    writer.transport.abort()
            self._handlers.discard(task)

    async def _from_client(self, client: asyncio.StreamReader, to_server: asyncio.StreamWriter, link: _Link) -> None:
        while True:
            kind, payload = await _read_message(client)
            if kind == b"P":  # Parse: имя запроса \0 текст \0 …
                link.has_order |= payload.split(b"\0", 2)[1].startswith(b"INSERT INTO orders ")
            elif kind == b"Q":  # простой запрос: им asyncpg управляет транзакцией
                query = payload.rstrip(b"\0")
                if query.startswith(b"BEGIN"):
                    link.has_order = False
                elif query == b"COMMIT;" and link.has_order and self._armed is not None:
                    cut, self._armed = self._armed, None
                    if cut is Cut.BEFORE_SERVER:
                        self.cut_pids.append(link.backend_pid)
                        return
                    link.swallow = True
            to_server.write(_packed(kind, payload))
            await to_server.drain()

    async def _from_server(self, server: asyncio.StreamReader, to_client: asyncio.StreamWriter, link: _Link) -> None:
        while True:
            kind, payload = await _read_message(server)
            if link.swallow:
                if (kind, payload) == (b"C", b"COMMIT\0"):  # CommandComplete: транзакция зафиксирована
                    self.cut_pids.append(link.backend_pid)
                    return
                continue
            if kind == b"K":  # BackendKeyData: pid, ключ отмены
                link.backend_pid = int.from_bytes(payload[:4])
            to_client.write(_packed(kind, payload))
            await to_client.drain()


# ---------------------------------------------------------------- стенд


@dataclass
class Stand:
    """Приложение поверх прокси, вошедший гость с непустой корзиной и прямое соединение с БД."""

    engine: AsyncEngine = field(repr=False)  # минуя прокси
    proxy: PostgresProxy = field(repr=False)
    proxy_url: URL = field(repr=False)
    client: AsyncClient
    cookie: dict[str, str]
    visit_id: uuid.UUID
    version: str

    async def submit(self, key: uuid.UUID) -> Response:
        body = {"idempotency_key": str(key), "cart_version": self.version}
        return await self.client.post("/api/guest/v1/orders", json=body, headers=self.cookie)

    async def cart(self) -> Any:
        response = await self.client.get("/api/guest/v1/cart", headers=self.cookie)
        assert response.status_code == 200
        return response.json()

    async def cut_backend_finished(self) -> None:
        """Дождаться завершения серверного процесса оборванного соединения: исход транзакции окончателен."""
        [pid] = self.proxy.cut_pids
        assert pid is not None
        deadline = time.monotonic() + WAIT_TIMEOUT
        async with self.engine.connect() as connection:
            while time.monotonic() < deadline:
                alive = await connection.scalar(
                    text("SELECT count(*) FROM pg_stat_activity WHERE pid = :pid"), {"pid": pid}
                )
                if not alive:
                    return
                await connection.rollback()  # снимок pg_stat_activity обновляется с новой транзакцией
                await asyncio.sleep(0.01)
        raise AssertionError("серверный процесс оборванного соединения не завершился")

    async def database_state(self) -> tuple[list[tuple[Any, ...]], int, int, int]:
        """Заказы, число строк заказов, событий и строк корзины визита (заказы в БД — только этого теста)."""
        async with AsyncSession(self.engine) as session:
            rows = await session.execute(select(Order.id, Order.visit_id, Order.idempotency_key, Order.total))
            counts = [
                await session.scalar(select(func.count()).select_from(model)) for model in (OrderItem, OrderEvent)
            ]
            in_cart = await session.scalar(
                select(func.count()).select_from(CartItem).where(CartItem.visit_id == self.visit_id)
            )
        return [tuple(row) for row in rows.all()], counts[0] or 0, counts[1] or 0, in_cart or 0


@pytest.fixture
async def stand(migrated_database: str) -> AsyncIterator[Stand]:
    direct_url = make_url(migrated_database)
    engine = create_async_engine(direct_url)
    proxy = PostgresProxy(direct_url.host or "localhost", direct_url.port or 5432)
    tenant_ids: list[uuid.UUID] = []
    database: Database | None = None
    try:
        async with AsyncSession(engine, expire_on_commit=False) as setup:
            tenant = await create_tenant(setup, name="Обрыв на COMMIT")
            tenant_ids.append(tenant.id)
            table = await create_table(setup, tenant.id, name="Стол 1")
            visit = await create_visit(setup, tenant.id, table.id)
            cat = await category(setup, tenant.id, "Esas")
            soup = await dish(setup, tenant.id, cat.id, "Sorba", prices={"default": "4.50"})
            await setup.commit()

        # Без TLS: прокси должен видеть сообщения протокола.
        proxy_url = direct_url.set(host="127.0.0.1", port=await proxy.start(), query={"ssl": "disable"})
        settings = make_settings(database_url=proxy_url.render_as_string(hide_password=False))
        database = Database(settings)
        application = create_app(settings, registry=TaskRegistry())
        application.state.container = make_fake_container(settings, database=database)  # type: ignore[arg-type]
        async with AsyncClient(transport=ASGITransport(app=application), base_url="http://t") as client:
            entered = await client.post("/api/guest/v1/entry", json={"token": table.qr_token, "lang": "ru"})
            assert entered.status_code == 200
            cookie = {"Cookie": f"{GUEST_COOKIE_NAME}={entered.cookies[GUEST_COOKIE_NAME]}"}
            line = {"menu_item_id": str(soup.id), "qty": 2, "comment": SECRET_COMMENT}
            added = await client.post("/api/guest/v1/cart/items", json=line, headers=cookie)
            assert added.status_code == 200
            yield Stand(engine, proxy, proxy_url, client, cookie, visit.id, added.json()["version"])
    finally:
        if database is not None:
            await database.stop()
        await proxy.stop()
        async with engine.begin() as connection:
            await connection.execute(text("TRUNCATE order_events, order_items, orders"))
            for model in (CartItem, Visit, MenuItem, Category, Table, Tenant):
                column = model.id if model is Tenant else model.tenant_id
                await connection.execute(delete(model).where(column.in_(tenant_ids)))
        await engine.dispose()


def _assert_try_again(response: Response) -> None:
    assert (response.status_code, response.json()) == (503, {"detail": {"code": "try_again"}})
    assert response.headers["cache-control"] == "no-store"


def _assert_log_is_clean(caplog: pytest.LogCaptureFixture, url: URL, key: uuid.UUID) -> None:
    """Один WARNING гостевого API; ни в нём, ни в логах библиотек нет комментария, ключа и деталей подключения."""
    records = [record for record in caplog.records if record.levelno >= logging.WARNING]
    [warning] = [record for record in records if record.name == "app.api.guest"]
    assert (warning.levelno, warning.code) == (logging.WARNING, "try_again")  # type: ignore[attr-defined]
    formatter = JsonFormatter()
    logged = "\n".join(formatter.format(record) for record in records).encode("ascii").decode("unicode_escape")
    secrets = {
        "комментарий": SECRET_COMMENT,
        "ключ": str(key),
        "ключ (hex)": key.hex,
        "хост": url.host,
        "порт": str(url.port),
        "пользователь": url.username,
        "пароль": url.password,
        "база": url.database,
    }
    # Сравниваются имена, а не значения: пароль тестовой БД не должен попасть в отчёт pytest.
    leaked = [
        name for name, value in secrets.items() if value and re.search(rf"(?<!\w){re.escape(value)}(?!\w)", logged)
    ]
    assert leaked == []


# ================================================================ E-4


async def test_connection_lost_before_commit_reaches_server(stand: Stand, caplog: pytest.LogCaptureFixture) -> None:
    """E-4 (#104): ``COMMIT`` не дошёл до сервера — 503 ``try_again``, в БД ничего нет, корзина цела; повтор с тем
    же ключом и версией создаёт заказ (201)."""
    key = uuid.uuid4()
    stand.proxy.arm(Cut.BEFORE_SERVER)
    with caplog.at_level(logging.WARNING):
        lost = await stand.submit(key)

    _assert_try_again(lost)
    _assert_log_is_clean(caplog, stand.proxy_url, key)
    await stand.cut_backend_finished()
    assert await stand.database_state() == ([], 0, 0, 1)
    assert (await stand.cart())["version"] == stand.version

    repeated = await stand.submit(key)

    assert (repeated.status_code, repeated.json()["total"]) == (201, "9.00")
    order = (uuid.UUID(repeated.json()["id"]), stand.visit_id, key, Decimal("9.00"))
    assert await stand.database_state() == ([order], 1, 1, 0)
    assert (await stand.cart())["lines"] == []


async def test_connection_lost_after_server_committed(stand: Stand, caplog: pytest.LogCaptureFixture) -> None:
    """E-4 (#104): сервер зафиксировал заказ, ответ на ``COMMIT`` потерян — гость видит те же 503 ``try_again``;
    повтор с тем же ключом и версией возвращает этот заказ (200), второго нет."""
    key = uuid.uuid4()
    stand.proxy.arm(Cut.AFTER_SERVER)
    with caplog.at_level(logging.WARNING):
        lost = await stand.submit(key)

    _assert_try_again(lost)
    _assert_log_is_clean(caplog, stand.proxy_url, key)
    await stand.cut_backend_finished()
    committed = await stand.database_state()
    [order] = committed[0]
    assert order[1:] == (stand.visit_id, key, Decimal("9.00"))
    assert committed[1:] == (1, 1, 0)

    repeated = await stand.submit(key)

    assert (repeated.status_code, repeated.json()["id"]) == (200, str(order[0]))
    assert [(x["qty"], x["line_total"], x["comment"]) for x in repeated.json()["items"]] == [
        (2, "9.00", SECRET_COMMENT)
    ]
    assert await stand.database_state() == committed
    assert (await stand.cart())["lines"] == []
