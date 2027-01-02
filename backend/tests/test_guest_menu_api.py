"""HTTP-слой меню и корзины гостя без БД (#88…#99; ADR-10.1, ADR-10.3, ADR-10.5; spec FR-1…FR-12).

Сервисы ``app.guest.menu`` и ``app.guest.cart`` подменяются, гость — ``dependency_overrides[current_guest]``.
Проверяются: маршруты и передача аргументов, доменная ошибка → HTTP-код и код ошибки (никогда 401, кроме
``visit_closed``), ``Cache-Control: no-store``, валидация тел (422, только JSON), rate-limit мутаций по
столу (429 + ``Retry-After``, fail-open, лимит из настроек заведения), 401 только из сессии, 503 при
недоступной БД, gzip. Сценарии с настоящей БД — ``tests/db/test_guest_menu.py``, ``tests/db/test_guest_cart.py``.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import AsyncIterator, Callable
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy.exc import OperationalError

from app.api import guest_menu as guest_menu_api
from app.api.deps import get_session
from app.api.errors import ErrorCode
from app.api.guest_auth import current_guest
from app.api.rate_limits import check_rate_limit
from app.core.ratelimit import RateLimiter, RateLimitResult
from app.core.scheduler import TaskRegistry
from app.guest import cart as cart_service
from app.guest import menu as menu_service
from app.guest.context import GuestContext
from app.guest.errors import (
    CartCommentTooLongError,
    CartLineNotFoundError,
    CartLinesLimitError,
    CartQtyLimitError,
    GuestError,
    MenuItemNotFoundError,
    MenuItemUnavailableError,
    VisitClosedError,
)
from app.guest.limits import CartLimits
from app.main import create_app
from app.models.enums import Lang
from app.schemas.guest_menu import (
    CartLineStatus,
    GuestCartLineOut,
    GuestCartOut,
    GuestCategoryOut,
    GuestDishOut,
    GuestMenuItemOut,
    GuestMenuResponse,
)
from tests.conftest import make_settings
from tests.doubles import FakeRateLimiter, make_fake_container

BASE = "/api/guest/v1"
MENU = f"{BASE}/menu"
CART = f"{BASE}/cart"
CART_ITEMS = f"{BASE}/cart/items"

TENANT_ID = uuid.UUID("01929a6e-0000-7000-8000-0000000000a1")
TABLE_ID = uuid.UUID("01929a6e-0000-7000-8000-0000000000b1")
VISIT_ID = uuid.UUID("01929a6e-0000-7000-8000-0000000000c1")
ITEM_ID = uuid.UUID("01929a6e-0000-7000-8000-0000000000d1")
LINE_ID = uuid.UUID("01929a6e-0000-7000-8000-0000000000e1")
CATEGORY_ID = uuid.UUID("01929a6e-0000-7000-8000-0000000000f1")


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


def _item(**overrides: Any) -> GuestMenuItemOut:
    values: dict[str, Any] = {
        "id": ITEM_ID,
        "name": "Чечевичный суп",
        "price": Decimal("4.50"),
        "is_available": True,
        "photo_url": None,
        "weight": None,
        "tags": [],
        "spice_level": None,
        "has_description": True,
    }
    values.update(overrides)
    return GuestMenuItemOut(**values)


def _menu(items: int = 1) -> GuestMenuResponse:
    return GuestMenuResponse(
        currency="AZN",
        lang=Lang.RU,
        categories=[
            GuestCategoryOut(
                id=CATEGORY_ID, name="Супы", items=[_item(id=uuid.uuid4(), name=f"Суп {n}") for n in range(items)]
            )
        ],
    )


def _cart() -> GuestCartOut:
    line = GuestCartLineOut(
        id=LINE_ID,
        menu_item_id=ITEM_ID,
        name="Чечевичный суп",
        qty=2,
        comment="без лука",
        status=CartLineStatus.OK,
        unit_price=Decimal("4.50"),
        line_total=Decimal("9.00"),
        price_changed=False,
    )
    return GuestCartOut(
        version="v1", currency="AZN", lines=[line], total=Decimal("9.00"), item_count=2, has_unavailable=False
    )


class Recorder:
    def __init__(self, result: Any = None, error: BaseException | None = None) -> None:
        self.result = result
        self.error = error
        self.calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    async def __call__(self, *args: Any, **kwargs: Any) -> Any:
        self.calls.append((args, kwargs))
        if self.error is not None:
            raise self.error
        return self.result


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


SESSION_SENTINEL = object()


def _build_app(
    *, ctx: GuestContext | None = None, limiter: RateLimiter | None = None, authenticated: bool = True
) -> FastAPI:
    settings = make_settings()
    application = create_app(settings, registry=TaskRegistry())
    application.state.container = make_fake_container(settings, rate_limiter=limiter)  # type: ignore[arg-type]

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
        transport = ASGITransport(app=_build_app(**kwargs))
        client = AsyncClient(transport=transport, base_url="http://testserver")
        clients.append(client)
        return client

    yield factory
    for client in clients:
        await client.aclose()


@pytest.fixture
def services(monkeypatch: pytest.MonkeyPatch) -> dict[str, Recorder]:
    recorders = {
        "list_menu": Recorder(_menu()),
        "get_dish": Recorder(
            GuestDishOut(
                **_item().model_dump(),
                category_id=CATEGORY_ID,
                description="Описание",
                ingredients=None,
                prep_minutes=15,
                allergens_verified=False,
                allergens=None,
            )
        ),
        "get_cart": Recorder(_cart()),
        "add_item": Recorder(_cart()),
        "update_line": Recorder(_cart()),
        "remove_line": Recorder(_cart()),
        "clear_cart": Recorder(_cart()),
    }
    for name in ("list_menu", "get_dish"):
        monkeypatch.setattr(menu_service, name, recorders[name])
    for name in ("get_cart", "add_item", "update_line", "remove_line", "clear_cart"):
        monkeypatch.setattr(cart_service, name, recorders[name])
    return recorders


def _assert_error(response: Response, status: int, code: str) -> None:
    assert response.status_code == status
    assert response.json() == {"detail": {"code": code}}
    assert response.headers["cache-control"] == "no-store"


MUTATIONS: list[tuple[str, str, dict[str, Any] | None, str]] = [
    ("POST", CART_ITEMS, {"menu_item_id": str(ITEM_ID)}, "add_item"),
    ("PATCH", f"{CART_ITEMS}/{LINE_ID}", {"qty": 2}, "update_line"),
    ("DELETE", f"{CART_ITEMS}/{LINE_ID}", None, "remove_line"),
    ("DELETE", CART, None, "clear_cart"),
]


async def _send(client: AsyncClient, method: str, path: str, body: dict[str, Any] | None) -> Response:
    return await client.request(method, path, json=body) if body is not None else await client.request(method, path)


# ================================================================ чтение


async def test_menu_passes_guest_context(
    make_client: Callable[..., AsyncClient], services: dict[str, Recorder]
) -> None:
    """AC-1 (HTTP): ``GET /menu`` → ``menu.list_menu(session, guest)``, ``no-store``, деньги строкой."""
    response = await make_client().get(MENU)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["currency"] == "AZN" and body["lang"] == "ru"
    assert body["categories"][0]["items"][0]["price"] == "4.50"
    [(args, kwargs)] = services["list_menu"].calls
    assert args == (SESSION_SENTINEL, _ctx()) and kwargs == {}
    for leaked in ("price_tier", "vip", "external_id", "visible_to_ai", str(TENANT_ID)):
        assert leaked not in response.text


async def test_dish_and_not_found(
    make_client: Callable[..., AsyncClient], services: dict[str, Recorder], monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC-2, AC-3: карточка; невидимая или чужая позиция — 404 ``menu_item_not_found``."""
    client = make_client()
    response = await client.get(f"{MENU}/items/{ITEM_ID}")
    assert response.status_code == 200
    assert response.json()["allergens"] is None and response.json()["allergens_verified"] is False
    assert services["get_dish"].calls[0][0] == (SESSION_SENTINEL, _ctx(), ITEM_ID)
    monkeypatch.setattr(menu_service, "get_dish", Recorder(error=MenuItemNotFoundError()))
    _assert_error(await client.get(f"{MENU}/items/{ITEM_ID}"), 404, "menu_item_not_found")


@pytest.mark.parametrize("path", [f"{MENU}/items/not-a-uuid", f"{CART_ITEMS}/123"])
async def test_path_id_must_be_uuid(
    make_client: Callable[..., AsyncClient], services: dict[str, Recorder], path: str
) -> None:
    """E-5: не UUID в пути — 422 валидации (с ``no-store``)."""
    method = "GET" if "menu" in path else "PATCH"
    response = await make_client().request(method, path, json={"qty": 1})
    assert response.status_code == 422
    assert response.headers["cache-control"] == "no-store"


async def test_cart_read(make_client: Callable[..., AsyncClient], services: dict[str, Recorder]) -> None:
    response = await make_client().get(CART)
    assert response.status_code == 200
    assert response.json()["total"] == "9.00"
    assert response.json()["lines"][0]["line_total"] == "9.00"
    assert "price_at_add" not in response.text
    assert services["get_cart"].calls[0][0] == (SESSION_SENTINEL, _ctx())


async def test_menu_response_is_gzipped(
    make_client: Callable[..., AsyncClient], monkeypatch: pytest.MonkeyPatch
) -> None:
    """NFR-1, ADR-10.6: ``GZipMiddleware(minimum_size=1024)`` — большое меню сжимается, малое — нет."""
    monkeypatch.setattr(menu_service, "list_menu", Recorder(_menu(items=50)))
    client = make_client()
    raw = await client.get(MENU, headers={"Accept-Encoding": "gzip"})
    assert raw.headers["content-encoding"] == "gzip"
    assert raw.headers["cache-control"] == "no-store"
    assert raw.json()["categories"][0]["items"][49]["name"] == "Суп 49"  # httpx распаковал
    monkeypatch.setattr(
        menu_service, "list_menu", Recorder(GuestMenuResponse(currency="AZN", lang=Lang.RU, categories=[]))
    )
    small = await client.get(MENU, headers={"Accept-Encoding": "gzip"})
    assert "content-encoding" not in small.headers


# ================================================================ мутации


async def test_add_item_arguments(make_client: Callable[..., AsyncClient], services: dict[str, Recorder]) -> None:
    """AC-5 (HTTP): тело → ``cart.add_item``; значения по умолчанию ``qty = 1``, ``comment = ""``; ответ 200."""
    client = make_client()
    response = await client.post(CART_ITEMS, json={"menu_item_id": str(ITEM_ID)})
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    await client.post(CART_ITEMS, json={"menu_item_id": str(ITEM_ID), "qty": 3, "comment": "без лука"})
    [(args1, kwargs1), (_, kwargs2)] = services["add_item"].calls
    assert args1 == (SESSION_SENTINEL, _ctx())
    assert kwargs1 == {"menu_item_id": ITEM_ID, "qty": 1, "comment": ""}
    assert kwargs2 == {"menu_item_id": ITEM_ID, "qty": 3, "comment": "без лука"}


async def test_update_and_delete_arguments(
    make_client: Callable[..., AsyncClient], services: dict[str, Recorder]
) -> None:
    client = make_client()
    assert (await client.patch(f"{CART_ITEMS}/{LINE_ID}", json={"qty": 1})).status_code == 200
    assert (await client.patch(f"{CART_ITEMS}/{LINE_ID}", json={"comment": " x ", "qty": None})).status_code == 200
    assert services["update_line"].calls == [
        ((SESSION_SENTINEL, _ctx(), LINE_ID), {"qty": 1, "comment": None}),
        ((SESSION_SENTINEL, _ctx(), LINE_ID), {"qty": None, "comment": " x "}),
    ]
    assert (await client.delete(f"{CART_ITEMS}/{LINE_ID}")).status_code == 200
    assert services["remove_line"].calls == [((SESSION_SENTINEL, _ctx(), LINE_ID), {})]
    assert (await client.delete(CART)).status_code == 200
    assert services["clear_cart"].calls == [((SESSION_SENTINEL, _ctx()), {})]


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"qty": 0},
        {"qty": -1},
        {"qty": 100},
        {"qty": 1.5},
        {"qty": 2.0},
        {"qty": True},
        {"qty": "2"},
        {"comment": "x" * 201},
        {"qty": 1, "tenant_id": str(TENANT_ID)},
        {"qty": None, "comment": None},
    ],
)
async def test_patch_body_validation(
    make_client: Callable[..., AsyncClient], services: dict[str, Recorder], body: dict[str, Any]
) -> None:
    """E-12, E-15: строгая валидация тела PATCH — 422, сервис не вызывается."""
    response = await make_client().patch(f"{CART_ITEMS}/{LINE_ID}", json=body)
    assert response.status_code == 422
    assert response.headers["cache-control"] == "no-store"
    assert services["update_line"].calls == []


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"menu_item_id": "not-a-uuid"},
        {"menu_item_id": str(ITEM_ID), "qty": 0},
        {"menu_item_id": str(ITEM_ID), "qty": True},
        {"menu_item_id": str(ITEM_ID), "comment": None},
        {"menu_item_id": str(ITEM_ID), "price": "0.01"},
        {"menu_item_id": str(ITEM_ID), "price_tier": "default"},
    ],
)
async def test_post_body_validation(
    make_client: Callable[..., AsyncClient], services: dict[str, Recorder], body: dict[str, Any]
) -> None:
    response = await make_client().post(CART_ITEMS, json=body)
    assert response.status_code == 422
    assert services["add_item"].calls == []


async def test_mutations_accept_only_json(
    make_client: Callable[..., AsyncClient], services: dict[str, Recorder]
) -> None:
    """CSRF (NFR-2, как #9): form и text — 422."""
    client = make_client()
    form = await client.post(CART_ITEMS, data={"menu_item_id": str(ITEM_ID)})
    text = await client.patch(f"{CART_ITEMS}/{LINE_ID}", content='{"qty": 2}', headers={"Content-Type": "text/plain"})
    assert (form.status_code, text.status_code) == (422, 422)
    assert services["add_item"].calls == [] and services["update_line"].calls == []


DOMAIN_CASES: list[tuple[GuestError, int, str]] = [
    (MenuItemNotFoundError(), 404, "menu_item_not_found"),
    (MenuItemUnavailableError(), 409, "menu_item_unavailable"),
    (CartLineNotFoundError(), 404, "cart_item_not_found"),
    (CartQtyLimitError(), 422, "cart_qty_limit"),
    (CartLinesLimitError(), 422, "cart_lines_limit"),
    (CartCommentTooLongError(), 422, "cart_comment_too_long"),
    (VisitClosedError(), 401, "visit_closed"),
]


@pytest.mark.parametrize(("method", "path", "body", "service"), MUTATIONS, ids=[m[3] for m in MUTATIONS])
@pytest.mark.parametrize(("error", "status", "code"), DOMAIN_CASES, ids=[c[2] for c in DOMAIN_CASES])
async def test_domain_errors_map_to_codes(
    make_client: Callable[..., AsyncClient],
    services: dict[str, Recorder],
    monkeypatch: pytest.MonkeyPatch,
    method: str,
    path: str,
    body: dict[str, Any] | None,
    service: str,
    error: GuestError,
    status: int,
    code: str,
) -> None:
    """E-10, ADR-10.3: доменная ошибка → 404/409/422; 401 — только ``visit_closed`` (закрытие под блокировкой)."""
    monkeypatch.setattr(cart_service, service, Recorder(error=error))
    _assert_error(await _send(make_client(), method, path, body), status, code)


def test_domain_error_table_never_maps_to_session_codes() -> None:
    """Замечание security #9: доменные ошибки не дают ``guest_session_*`` (иначе фронтенд повторит вход)."""
    for exc_type, (status, code) in guest_menu_api.DOMAIN_ERRORS.items():
        assert code not in {ErrorCode.GUEST_SESSION_REQUIRED, ErrorCode.GUEST_SESSION_INVALID}
        assert status != 401 or exc_type is VisitClosedError


def test_domain_error_unknown_exception_is_reraised() -> None:
    class Unexpected(GuestError):
        pass

    with pytest.raises(Unexpected):
        guest_menu_api.domain_error(Unexpected())


async def test_domain_error_log_has_code_without_comment(
    make_client: Callable[..., AsyncClient],
    services: dict[str, Recorder],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """E-23: в лог — код, без комментария гостя."""
    monkeypatch.setattr(cart_service, "add_item", Recorder(error=CartCommentTooLongError()))
    with caplog.at_level(logging.INFO, logger="app.api.guest_menu"):
        await make_client().post(CART_ITEMS, json={"menu_item_id": str(ITEM_ID), "comment": "секретный текст"})
    [record] = [r for r in caplog.records if r.name == "app.api.guest_menu"]
    assert record.code == "cart_comment_too_long"  # type: ignore[attr-defined]
    assert "секретный текст" not in caplog.text


# ================================================================ сессия и БД


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [("GET", MENU, None), ("GET", f"{MENU}/items/{ITEM_ID}", None), ("GET", CART, None)]
    + [(m, p, b) for m, p, b, _ in MUTATIONS],
)
async def test_without_session_401_from_current_guest(
    make_client: Callable[..., AsyncClient],
    services: dict[str, Recorder],
    method: str,
    path: str,
    body: dict[str, Any] | None,
) -> None:
    """FR-12: без cookie — 401 ``guest_session_required`` из ``current_guest`` (#9), сервис не вызывается."""
    limiter = ScriptedLimiter()
    response = await _send(make_client(authenticated=False, limiter=limiter), method, path, body)
    _assert_error(response, 401, "guest_session_required")
    assert all(not recorder.calls for recorder in services.values())
    assert limiter.keys == []


async def test_database_unavailable_is_try_again(
    make_client: Callable[..., AsyncClient], monkeypatch: pytest.MonkeyPatch
) -> None:
    """E-26: ошибка соединения с БД — 503 ``try_again`` (``GuestRoute`` #9)."""
    error = OperationalError("SELECT 1", {}, Exception("db.invalid down"))
    monkeypatch.setattr(menu_service, "list_menu", Recorder(error=error))
    monkeypatch.setattr(cart_service, "add_item", Recorder(error=error))
    client = make_client()
    for response in (await client.get(MENU), await client.post(CART_ITEMS, json={"menu_item_id": str(ITEM_ID)})):
        _assert_error(response, 503, "try_again")
        assert "db.invalid" not in response.text


def test_openapi_lists_guest_menu_routes() -> None:
    schema = _build_app().openapi()
    paths = schema["paths"]
    assert set(paths[f"{BASE}/menu"]) == {"get"}
    assert set(paths[f"{BASE}/menu/items/{{item_id}}"]) == {"get"}
    assert set(paths[f"{BASE}/cart"]) == {"get", "delete"}
    assert set(paths[f"{BASE}/cart/items"]) == {"post"}
    assert set(paths[f"{BASE}/cart/items/{{line_id}}"]) == {"patch", "delete"}
    assert "429" in paths[f"{BASE}/cart/items"]["post"]["responses"]


# ================================================================ rate-limit (#98)


@pytest.mark.parametrize(("method", "path", "body", "service"), MUTATIONS, ids=[m[3] for m in MUTATIONS])
async def test_cart_rate_limit_key_and_limit_from_tenant_settings(
    make_client: Callable[..., AsyncClient],
    services: dict[str, Recorder],
    method: str,
    path: str,
    body: dict[str, Any] | None,
    service: str,
) -> None:
    """ADR-10.5, E-20: ключ — стол (``guest_cart:table:<tenant>:<table>``), лимит — ``cart_limits`` заведения."""
    limiter = ScriptedLimiter()
    client = make_client(ctx=_ctx(CartLimits(rate_limit_per_min=7)), limiter=limiter)
    assert (await _send(client, method, path, body)).status_code == 200
    assert limiter.keys == [(f"guest_cart:table:{TENANT_ID}:{TABLE_ID}", 7, timedelta(seconds=60))]


@pytest.mark.parametrize(("method", "path", "body", "service"), MUTATIONS, ids=[m[3] for m in MUTATIONS])
async def test_cart_rate_limited(
    make_client: Callable[..., AsyncClient],
    services: dict[str, Recorder],
    method: str,
    path: str,
    body: dict[str, Any] | None,
    service: str,
) -> None:
    """AC-11: превышение — 429 ``rate_limited`` с ``Retry-After``, корзина не меняется (сервис не вызван)."""
    limiter = ScriptedLimiter(RateLimitResult(allowed=False, limit=60, remaining=0, retry_after=12.2))
    response = await _send(make_client(limiter=limiter), method, path, body)
    _assert_error(response, 429, "rate_limited")
    assert response.headers["retry-after"] == "13"
    assert services[service].calls == []


async def test_reads_are_not_rate_limited(
    make_client: Callable[..., AsyncClient], services: dict[str, Recorder]
) -> None:
    """AC-11: ``GET /menu``, ``GET /menu/items/{id}`` и ``GET /cart`` лимитом корзины не ограничиваются."""
    limiter = ScriptedLimiter(RateLimitResult(allowed=False, limit=1, remaining=0, retry_after=30.0))
    client = make_client(limiter=limiter)
    for path in (MENU, f"{MENU}/items/{ITEM_ID}", CART):
        assert (await client.get(path)).status_code == 200
    assert limiter.keys == []


async def test_rate_limit_counted_before_body_validation(
    make_client: Callable[..., AsyncClient], services: dict[str, Recorder]
) -> None:
    """Зависимость выполняется до валидации тела: невалидные запросы тоже считаются."""
    limiter = ScriptedLimiter()
    client = make_client(limiter=limiter)
    assert (await client.post(CART_ITEMS, json={})).status_code == 422
    assert len(limiter.keys) == 1


async def test_rate_limit_zero_disables(make_client: Callable[..., AsyncClient], services: dict[str, Recorder]) -> None:
    limiter = ScriptedLimiter(RateLimitResult(allowed=False, limit=1, remaining=0, retry_after=1.0))
    client = make_client(ctx=_ctx(CartLimits(rate_limit_per_min=0)), limiter=limiter)
    assert (await client.delete(CART)).status_code == 200
    assert limiter.keys == []


async def test_rate_limiter_failure_is_fail_open(
    make_client: Callable[..., AsyncClient], services: dict[str, Recorder], caplog: pytest.LogCaptureFixture
) -> None:
    """E-21: сбой лимитера — правка без лимита и WARNING с именами классов, без текста исключения."""
    error = ConnectionError("redis://:password@redis.invalid:6379")
    error.__cause__ = OSError("inner detail")
    client = make_client(limiter=ScriptedLimiter(error=error))
    with caplog.at_level(logging.WARNING, logger="app.api.rate_limits"):
        response = await client.post(CART_ITEMS, json={"menu_item_id": str(ITEM_ID)})
    assert response.status_code == 200
    [record] = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert "ConnectionError <- OSError" in record.getMessage()
    assert record.component == "rate_limiter"  # type: ignore[attr-defined]
    assert "password" not in caplog.text and "inner detail" not in caplog.text
    assert len(services["add_item"].calls) == 1


async def test_check_rate_limit_allowed_and_retry_after_minimum() -> None:
    from fastapi import HTTPException

    allowed = ScriptedLimiter()
    await check_rate_limit(allowed, "k:1", limit=5, window=timedelta(seconds=60), log_message="m")
    assert allowed.keys == [("k:1", 5, timedelta(seconds=60))]

    denied = ScriptedLimiter(RateLimitResult(allowed=False, limit=5, remaining=0, retry_after=0.0))
    with pytest.raises(HTTPException) as info:
        await check_rate_limit(denied, "k:1", limit=5, window=timedelta(seconds=60), log_message="m")
    assert info.value.status_code == 429
    assert info.value.headers == {"Cache-Control": "no-store", "Retry-After": "1"}
    assert info.value.detail == {"code": "rate_limited"}


# ================================================================ G5 (tester): недостающие проверки spec


async def test_delete_line_id_must_be_uuid(
    make_client: Callable[..., AsyncClient], services: dict[str, Recorder]
) -> None:
    """E-5 (DELETE): ``line_id`` не UUID — 422 валидации пути, сервис не вызывается."""
    response = await make_client().delete(f"{CART_ITEMS}/not-a-uuid")
    assert response.status_code == 422
    assert response.headers["cache-control"] == "no-store"
    assert services["remove_line"].calls == []


@pytest.mark.parametrize("comment", ["x" * 201, " " * 201, "​" * 201])
@pytest.mark.parametrize("method", ["POST", "PATCH"])
async def test_comment_over_200_before_normalization_is_422(
    make_client: Callable[..., AsyncClient], services: dict[str, Recorder], method: str, comment: str
) -> None:
    """E-15: комментарий длиннее 200 символов до нормализации (в том числе из одних пробелов или
    zero-width) — 422 валидации тела в ``POST`` и ``PATCH``, сервис не вызывается."""
    if method == "POST":
        response = await make_client().post(CART_ITEMS, json={"menu_item_id": str(ITEM_ID), "comment": comment})
    else:
        response = await make_client().patch(f"{CART_ITEMS}/{LINE_ID}", json={"comment": comment})
    assert response.status_code == 422
    assert services["add_item"].calls == [] and services["update_line"].calls == []


async def test_comment_of_200_chars_is_accepted(
    make_client: Callable[..., AsyncClient], services: dict[str, Recorder]
) -> None:
    """E-15 (граница): ровно 200 символов — тело валидно, сервис получает комментарий как есть."""
    comment = "я" * 200
    response = await make_client().post(CART_ITEMS, json={"menu_item_id": str(ITEM_ID), "comment": comment})
    assert response.status_code == 200
    assert services["add_item"].calls[0][1]["comment"] == comment


@pytest.mark.parametrize("qty", [1, 99])
async def test_qty_bounds_are_accepted(
    make_client: Callable[..., AsyncClient], services: dict[str, Recorder], qty: int
) -> None:
    """FR-5, NFR-2: ``qty`` 1…99 включительно — валидно для ``POST`` и ``PATCH`` (лимит заведения проверяет
    сервис)."""
    client = make_client()
    assert (await client.post(CART_ITEMS, json={"menu_item_id": str(ITEM_ID), "qty": qty})).status_code == 200
    assert (await client.patch(f"{CART_ITEMS}/{LINE_ID}", json={"qty": qty})).status_code == 200
    assert services["add_item"].calls[0][1]["qty"] == qty
    assert services["update_line"].calls[0][1]["qty"] == qty


async def test_dish_response_has_no_internal_fields(
    make_client: Callable[..., AsyncClient], services: dict[str, Recorder]
) -> None:
    """E-23 (карточка): в ответе нет ``price_tier``, ``external_id``, ``price_at_add``, ``visible_to_ai``;
    ``Cache-Control: no-store``; деньги строкой."""
    response = await make_client().get(f"{MENU}/items/{ITEM_ID}")
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["price"] == "4.50"
    for leaked in ("price_tier", "external_id", "price_at_add", "visible_to_ai", "pos_name", str(TENANT_ID)):
        assert leaked not in response.text


def test_cart_service_has_no_rate_limiter_and_no_order_submit() -> None:
    """E-20, FR-13, AI-1: сервис корзины (его вызовет бот #11) не обращается к ``RateLimiter`` — HTTP-лимит
    стола правки бота не считают; функции отправки заказа в сервисе нет."""
    import inspect

    source = inspect.getsource(cart_service)
    assert "ratelimit" not in source.lower() and "RateLimiter" not in source
    public = {name for name in cart_service.__all__ if callable(getattr(cart_service, name))}
    assert not {name for name in public if "order" in name.lower() or "submit" in name.lower()}
