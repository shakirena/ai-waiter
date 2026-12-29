"""HTTP-слой отправки заказа без БД (#103…#113; ADR-12.1, 12.3, 12.7; spec «Порядок проверок»).

Сервис ``app.guest.orders.submit_order`` подменяется, гость — ``dependency_overrides[current_guest]``.
Проверяются: 201/200, код и тело каждой ошибки (с ``cart`` и без), ``no-store``, порядок 401 → 429 → 422,
отдельный счётчик частоты, отсутствие комментариев и ключа в логе. С настоящей БД —
``tests/db/test_guest_orders.py`` и ``tests/db/test_guest_orders_races.py``.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy.exc import OperationalError

from app.api import guest_orders as guest_orders_api
from app.api.deps import get_session
from app.api.errors import ErrorCode
from app.api.guest_auth import current_guest
from app.core.log import JsonFormatter
from app.core.ratelimit import RateLimiter, RateLimitResult
from app.core.scheduler import TaskRegistry
from app.guest import orders as orders_service
from app.guest.context import GuestContext
from app.guest.errors import (
    CartChangedError,
    CartEmptyError,
    CartHasUnavailableError,
    GuestError,
    IdempotencyKeyConflictError,
    OrderTotalLimitError,
    VisitClosedError,
)
from app.guest.limits import CartLimits
from app.guest.orders import SubmitResult
from app.main import create_app
from app.models.enums import Lang, OrderStatus
from app.schemas.guest_menu import CartLineStatus, GuestCartLineOut, GuestCartOut
from app.schemas.guest_orders import GuestOrderItemOut, GuestOrderOut
from tests.conftest import make_settings
from tests.doubles import FakeEventBus, FakeRateLimiter, make_fake_container

ORDERS = "/api/guest/v1/orders"

TENANT_ID = uuid.UUID("01929a6e-0000-7000-8000-0000000000a1")
TABLE_ID = uuid.UUID("01929a6e-0000-7000-8000-0000000000b1")
VISIT_ID = uuid.UUID("01929a6e-0000-7000-8000-0000000000c1")
ITEM_ID = uuid.UUID("01929a6e-0000-7000-8000-0000000000d1")
LINE_ID = uuid.UUID("01929a6e-0000-7000-8000-0000000000e1")
ORDER_ID = uuid.UUID("01929a6e-0000-7000-8000-0000000000f1")
KEY = uuid.UUID("3f1c0b7e-1111-4222-8333-444455556666")
VERSION = "0123456789abcdef0123456789abcdef"
SECRET_COMMENT = "секретный комментарий гостя"

BODY = {"idempotency_key": str(KEY), "cart_version": VERSION}
SESSION_SENTINEL = object()


def _ctx(limits: CartLimits | None = None) -> GuestContext:
    return GuestContext(
        tenant_id=TENANT_ID,
        table_id=TABLE_ID,
        visit_id=VISIT_ID,
        lang=Lang.RU,
        price_tier="vip",
        languages=(Lang.AZ, Lang.RU),
        currency="AZN",
        cart_limits=limits or CartLimits(),
    )


def _cart() -> GuestCartOut:
    line = GuestCartLineOut(
        id=LINE_ID,
        menu_item_id=ITEM_ID,
        name="Суп",
        qty=2,
        comment=SECRET_COMMENT,
        status=CartLineStatus.OK,
        unit_price=Decimal("5.00"),
        line_total=Decimal("10.00"),
        price_changed=True,
    )
    return GuestCartOut(
        version=VERSION, currency="AZN", lines=[line], total=Decimal("10.00"), item_count=2, has_unavailable=False
    )


def _order() -> GuestOrderOut:
    item = GuestOrderItemOut(
        id=LINE_ID,
        menu_item_id=ITEM_ID,
        name="Суп",
        qty=2,
        comment=SECRET_COMMENT,
        unit_price=Decimal("4.5"),
        line_total=Decimal("9"),
    )
    return GuestOrderOut(
        id=ORDER_ID,
        status=OrderStatus.SUBMITTED,
        currency="AZN",
        total=Decimal("9"),
        item_count=2,
        created_at=datetime(2026, 12, 24, 12, tzinfo=UTC),
        items=[item],
    )


class Service:
    """Подмена ``orders.submit_order``: результат или ошибка и журнал вызовов."""

    def __init__(self) -> None:
        self.created = True
        self.error: BaseException | None = None
        self.calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    async def __call__(self, *args: Any, **kwargs: Any) -> SubmitResult:
        self.calls.append((args, kwargs))
        if self.error is not None:
            raise self.error
        return SubmitResult(order=_order(), created=self.created)


class ScriptedLimiter(FakeRateLimiter):
    def __init__(self, result: RateLimitResult | None = None, error: Exception | None = None) -> None:
        super().__init__()
        self.result = result
        self.error = error
        self.keys: list[tuple[str, int, timedelta]] = []

    async def hit(self, key: str, *, limit: int, window: timedelta) -> RateLimitResult:
        self.keys.append((key, limit, window))
        if self.error is not None:
            raise self.error
        return self.result or RateLimitResult(allowed=True, limit=limit, remaining=limit - 1, retry_after=0.0)


DENIED = RateLimitResult(allowed=False, limit=60, remaining=0, retry_after=12.2)


def _build_app(
    *,
    ctx: GuestContext | None = None,
    limiter: RateLimiter | None = None,
    bus: FakeEventBus | None = None,
    authenticated: bool = True,
) -> FastAPI:
    settings = make_settings()
    application = create_app(settings, registry=TaskRegistry())
    application.state.container = make_fake_container(settings, rate_limiter=limiter, bus=bus)  # type: ignore[arg-type]

    async def session_override() -> AsyncIterator[Any]:
        yield SESSION_SENTINEL

    application.dependency_overrides[get_session] = session_override
    if authenticated:
        guest = ctx or _ctx()
        application.dependency_overrides[current_guest] = lambda: guest
    return application


@pytest.fixture
async def make_client() -> AsyncIterator[Callable[..., AsyncClient]]:
    clients: list[AsyncClient] = []

    def factory(**kwargs: Any) -> AsyncClient:
        client = AsyncClient(transport=ASGITransport(app=_build_app(**kwargs)), base_url="http://testserver")
        clients.append(client)
        return client

    yield factory
    for client in clients:
        await client.aclose()


@pytest.fixture
def service(monkeypatch: pytest.MonkeyPatch) -> Service:
    replacement = Service()
    monkeypatch.setattr(orders_service, "submit_order", replacement)
    return replacement


def _assert_error(response: Response, status: int, code: str) -> None:
    assert response.status_code == status
    assert response.json() == {"detail": {"code": code}}
    assert response.headers["cache-control"] == "no-store"


# ================================================================ 201 / 200


async def test_created_order_is_201(make_client: Callable[..., AsyncClient], service: Service) -> None:
    """AC-1 (HTTP): 201, ``no-store``, деньги строкой; сервис получает гостя из сессии, ключ и версию."""
    response = await make_client().post(ORDERS, json=BODY)
    assert response.status_code == 201
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {
        "id": str(ORDER_ID),
        "status": "submitted",
        "currency": "AZN",
        "total": "9.00",
        "item_count": 2,
        "created_at": "2026-12-24T12:00:00Z",
        "items": [
            {
                "id": str(LINE_ID),
                "menu_item_id": str(ITEM_ID),
                "name": "Суп",
                "qty": 2,
                "comment": SECRET_COMMENT,
                "unit_price": "4.50",
                "line_total": "9.00",
            }
        ],
    }
    assert service.calls == [((SESSION_SENTINEL, _ctx()), {"idempotency_key": KEY, "cart_version": VERSION})]


async def test_repeated_key_is_200_with_same_body(make_client: Callable[..., AsyncClient], service: Service) -> None:
    """AC-2 (HTTP): повтор ключа (``created = False``) — 200 с тем же телом, что и 201."""
    client = make_client()
    created = await client.post(ORDERS, json=BODY)
    service.created = False
    repeated = await client.post(ORDERS, json=BODY)
    assert (created.status_code, repeated.status_code) == (201, 200)
    assert repeated.json() == created.json()
    assert repeated.headers["cache-control"] == "no-store"


async def test_router_does_not_publish_events(make_client: Callable[..., AsyncClient], service: Service) -> None:
    """AC-11 (HTTP): события — вне объёма #12 (DEC-019, DEC-023)."""
    bus = FakeEventBus()
    assert (await make_client(bus=bus).post(ORDERS, json=BODY)).status_code == 201
    assert bus.published == []


# ================================================================ ошибки


@pytest.mark.parametrize(
    ("error_type", "code"),
    [
        (CartEmptyError, "cart_empty"),
        (CartHasUnavailableError, "cart_has_unavailable"),
        (CartChangedError, "cart_changed"),
    ],
)
async def test_cart_errors_carry_actual_cart(
    make_client: Callable[..., AsyncClient],
    service: Service,
    error_type: type[CartEmptyError | CartHasUnavailableError | CartChangedError],
    code: str,
) -> None:
    """AC-3, AC-5, AC-6 (HTTP): 409 ``{"detail": {"code", "cart"}}`` — корзина с версией для новой попытки."""
    service.error = error_type(_cart())
    response = await make_client().post(ORDERS, json=BODY)
    assert response.status_code == 409
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {"detail": {"code": code, "cart": _cart().model_dump(mode="json")}}
    assert response.json()["detail"]["cart"]["total"] == "10.00"


@pytest.mark.parametrize(
    ("error", "status", "code"),
    [
        (VisitClosedError(), 401, "visit_closed"),
        (IdempotencyKeyConflictError(), 409, "idempotency_key_conflict"),
        (OrderTotalLimitError(), 422, "order_total_limit"),
    ],
    ids=["visit_closed", "idempotency_key_conflict", "order_total_limit"],
)
async def test_errors_without_cart(
    make_client: Callable[..., AsyncClient], service: Service, error: GuestError, status: int, code: str
) -> None:
    """AC-8, AC-10, E-6 (HTTP): в теле только ``code``."""
    service.error = error
    _assert_error(await make_client().post(ORDERS, json=BODY), status, code)


def test_error_table_never_maps_to_session_codes() -> None:
    for exc_type, (status, code) in guest_orders_api.DOMAIN_ERRORS.items():
        assert code not in {ErrorCode.GUEST_SESSION_REQUIRED, ErrorCode.GUEST_SESSION_INVALID}
        assert status != 401 or exc_type is VisitClosedError


def test_unknown_domain_error_is_reraised() -> None:
    class Unexpected(GuestError):
        pass

    with pytest.raises(Unexpected):
        guest_orders_api.order_error(Unexpected())


async def test_database_unavailable_is_try_again(make_client: Callable[..., AsyncClient], service: Service) -> None:
    """E-4: БД недоступна — 503 ``try_again``; клиент повторяет с тем же ключом."""
    service.error = OperationalError("INSERT", {}, Exception("db.invalid down"))
    response = await make_client().post(ORDERS, json=BODY)
    _assert_error(response, 503, "try_again")


# ================================================================ лог (NFR-3 spec)


def _log_text(caplog: pytest.LogCaptureFixture) -> str:
    """Всё, что попало бы в JSON-лог, включая поля ``extra`` (без ASCII-экранирования)."""
    formatter = JsonFormatter()
    lines = [formatter.format(record) for record in caplog.records if record.name.startswith("app.")]
    return "\n".join(lines).encode("ascii").decode("unicode_escape")


@pytest.mark.parametrize(
    "error",
    [None, CartChangedError(_cart()), CartHasUnavailableError(_cart()), IdempotencyKeyConflictError()],
    ids=["создан", "cart_changed", "cart_has_unavailable", "конфликт ключа"],
)
async def test_log_has_no_cart_comment_or_key(
    make_client: Callable[..., AsyncClient],
    service: Service,
    caplog: pytest.LogCaptureFixture,
    error: GuestError | None,
) -> None:
    """При создании в логе — UUID заказа, при отказе — код; корзины, комментария и ключа нет."""
    service.error = error
    with caplog.at_level(logging.DEBUG, logger="app"):
        await make_client().post(ORDERS, json=BODY)
    text = _log_text(caplog)
    [record] = [r for r in caplog.records if r.name == "app.api.guest_orders"]
    if error is None:
        assert record.order_id == str(ORDER_ID)  # type: ignore[attr-defined]
    else:
        assert record.code == guest_orders_api.DOMAIN_ERRORS[type(error)][1].value  # type: ignore[attr-defined]
    for leaked in (SECRET_COMMENT, str(KEY), KEY.hex, VERSION, "Суп"):
        assert leaked not in text


def test_cart_error_text_has_no_cart() -> None:
    """DEC-022: корзина — атрибут исключения, а не аргумент: в текст и ``repr`` она не попадает."""
    error = CartChangedError(_cart())
    assert (str(error), repr(error), error.args) == ("", "CartChangedError()", ())


# ================================================================ тело запроса


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"idempotency_key": str(KEY)},
        {"cart_version": VERSION},
        {**BODY, "idempotency_key": "not-a-uuid"},
        {**BODY, "idempotency_key": None},
        {**BODY, "cart_version": ""},
        {**BODY, "cart_version": "x" * 65},
        {**BODY, "cart_version": None},
        {**BODY, "total": "0.01"},
        {**BODY, "items": []},
        {**BODY, "table_id": str(TABLE_ID)},
        {**BODY, "visit_id": str(VISIT_ID)},
    ],
)
async def test_body_validation(make_client: Callable[..., AsyncClient], service: Service, body: dict[str, Any]) -> None:
    """E-26, E-27: неверный ключ, нет версии, лишние поля (сумма, строки, стол) — 422, сервис не вызван."""
    response = await make_client().post(ORDERS, json=body)
    assert response.status_code == 422
    assert isinstance(response.json()["detail"], list)
    assert response.headers["cache-control"] == "no-store"
    assert service.calls == []


@pytest.mark.parametrize("version", ["x", "любая строка", "y" * 64])
async def test_any_short_version_reaches_service(
    make_client: Callable[..., AsyncClient], service: Service, version: str
) -> None:
    """E-27: непустая строка до 64 символов — не ошибка валидации, её сравнивает сервис."""
    assert (await make_client().post(ORDERS, json={**BODY, "cart_version": version})).status_code == 201
    assert service.calls[0][1]["cart_version"] == version


async def test_only_json_body(make_client: Callable[..., AsyncClient], service: Service) -> None:
    """CSRF (как #9): form и text — 422."""
    client = make_client()
    form = await client.post(ORDERS, data=BODY)
    text = await client.post(ORDERS, content=f'{{"idempotency_key": "{KEY}"}}', headers={"Content-Type": "text/plain"})
    assert (form.status_code, text.status_code) == (422, 422)
    assert service.calls == []


# ================================================================ порядок отказов и лимит частоты


async def test_order_of_checks_session_then_limit_then_body(
    make_client: Callable[..., AsyncClient], service: Service
) -> None:
    """Порядок: 401 (счётчик не тронут) → 429 → 422 валидации полей."""
    denied = ScriptedLimiter(DENIED)
    _assert_error(
        await make_client(authenticated=False, limiter=denied).post(ORDERS, json={}), 401, "guest_session_required"
    )
    assert denied.keys == []
    _assert_error(await make_client(limiter=denied).post(ORDERS, json={}), 429, "rate_limited")
    allowed = ScriptedLimiter()
    assert (await make_client(limiter=allowed).post(ORDERS, json={})).status_code == 422
    assert len(allowed.keys) == 1
    assert service.calls == []


async def test_malformed_json_is_422_before_limit(make_client: Callable[..., AsyncClient], service: Service) -> None:
    """Исключение spec: синтаксически битый JSON — 422 до сессии и лимита, счётчик не растёт."""
    limiter = ScriptedLimiter(DENIED)
    response = await make_client(limiter=limiter).post(
        ORDERS, content="{", headers={"Content-Type": "application/json"}
    )
    assert response.status_code == 422
    assert response.headers["cache-control"] == "no-store"
    assert limiter.keys == [] and service.calls == []


async def test_rate_limit_has_own_counter_and_tenant_limit(
    make_client: Callable[..., AsyncClient], service: Service
) -> None:
    """AC-9 (HTTP): ключ ``guest_order`` по столу — не счётчик корзины; число — ``cart.rate_limit_per_min``."""
    limiter = ScriptedLimiter()
    client = make_client(ctx=_ctx(CartLimits(rate_limit_per_min=7)), limiter=limiter)
    assert (await client.post(ORDERS, json=BODY)).status_code == 201
    assert limiter.keys == [(f"guest_order:table:{TENANT_ID}:{TABLE_ID}", 7, timedelta(seconds=60))]


async def test_rate_limited(make_client: Callable[..., AsyncClient], service: Service) -> None:
    """AC-9 (HTTP): превышение — 429 с ``Retry-After``, сервис не вызван."""
    response = await make_client(limiter=ScriptedLimiter(DENIED)).post(ORDERS, json=BODY)
    _assert_error(response, 429, "rate_limited")
    assert response.headers["retry-after"] == "13"
    assert service.calls == []


async def test_zero_limit_disables_counter(make_client: Callable[..., AsyncClient], service: Service) -> None:
    """E-28: лимит заведения 0 — без лимита."""
    limiter = ScriptedLimiter(DENIED)
    client = make_client(ctx=_ctx(CartLimits(rate_limit_per_min=0)), limiter=limiter)
    assert (await client.post(ORDERS, json=BODY)).status_code == 201
    assert limiter.keys == []


async def test_limiter_failure_is_fail_open(
    make_client: Callable[..., AsyncClient], service: Service, caplog: pytest.LogCaptureFixture
) -> None:
    """E-28: сбой лимитера не теряет заказ; в WARNING — только имена классов."""
    client = make_client(limiter=ScriptedLimiter(error=ConnectionError("redis://:password@redis.invalid")))
    with caplog.at_level(logging.WARNING, logger="app.api.rate_limits"):
        assert (await client.post(ORDERS, json=BODY)).status_code == 201
    [record] = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert "ConnectionError" in record.getMessage() and "password" not in caplog.text


def test_openapi_describes_order_route() -> None:
    paths = _build_app().openapi()["paths"]
    assert set(paths[ORDERS]) == {"post"}
    assert {"200", "201", "401", "409", "422", "429", "503"} <= set(paths[ORDERS]["post"]["responses"])
