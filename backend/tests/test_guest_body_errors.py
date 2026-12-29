"""#117, LOW-1 (security review #12): тела ``POST /orders``, на которых ``GuestRoute`` отвечает 500 вместо 422.

Стандартный обработчик FastAPI возвращает в ``detail[].input`` присланное значение. ``NaN``, бесконечность и
одиночный суррогат не записываются в JSON/UTF-8, поэтому ответ 422 не формируется. E-26 и E-27 spec #12 обещают
422. Причина — общий ``app/api/guest.py`` (код до #12), затронуты все гостевые маршруты с телом.

Ожидание по spec записано строгим ``xfail``: после исправления тест станет XPASS и упадёт — пометку нужно снять.
Вторая половина E-26 («ничего не записано») выполняется и проверяется обычным тестом.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient

from app.guest import orders as orders_service
from tests.test_guest_orders_api import KEY, ORDERS, VERSION, Service, _build_app

JSON = "application/json"
SURROGATE = r'"\ud800"'


def _body(key: str = f'"{KEY}"', version: str = f'"{VERSION}"', extra: str = "") -> bytes:
    """JSON собирается строкой: ``json.dumps`` и ``json=`` httpx такие значения не отправят."""
    return f'{{"idempotency_key": {key}, "cart_version": {version}{extra}}}'.encode()


UNSERIALIZABLE = [
    pytest.param(_body(key="NaN"), JSON, id="ключ NaN"),
    pytest.param(_body(key="-Infinity"), JSON, id="ключ -Infinity"),
    pytest.param(_body(key="1e999"), JSON, id="ключ 1e999"),
    pytest.param(_body(key=SURROGATE), JSON, id="ключ — одиночный суррогат"),
    pytest.param(_body(version="NaN"), JSON, id="версия NaN"),
    pytest.param(_body(version="1e999"), JSON, id="версия 1e999"),
    pytest.param(_body(version=SURROGATE), JSON, id="версия — одиночный суррогат"),
    pytest.param(_body(extra=', "total": NaN'), JSON, id="лишнее поле NaN"),
    pytest.param(_body(extra=', "items": [{"price": 1e999}]'), JSON, id="лишнее поле с вложенным 1e999"),
    pytest.param(_body(extra=f', "total": {SURROGATE}'), JSON, id="лишнее поле — суррогат"),
    pytest.param(_body(extra=f", {SURROGATE}: 1"), JSON, id="имя лишнего поля — суррогат"),
    pytest.param(b"NaN", JSON, id="тело NaN"),
    pytest.param(SURROGATE.encode(), JSON, id="тело — суррогат"),
    pytest.param(b"\xff", "text/plain", id="не JSON и не UTF-8"),
]


@pytest.fixture
def service(monkeypatch: pytest.MonkeyPatch) -> Service:
    replacement = Service()
    monkeypatch.setattr(orders_service, "submit_order", replacement)
    return replacement


@pytest.fixture
async def client(service: Service) -> AsyncIterator[AsyncClient]:
    """Клиент видит 500, как настоящий сервер, а не исключение приложения."""
    transport = ASGITransport(app=_build_app(), raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://testserver") as http:
        yield http


@pytest.mark.parametrize(("content", "content_type"), UNSERIALIZABLE)
async def test_unserializable_body_never_reaches_service(
    client: AsyncClient, service: Service, content: bytes, content_type: str
) -> None:
    """E-26: заказ не создаётся, присланное значение и traceback в ответ не попадают."""
    response = await client.post(ORDERS, content=content, headers={"Content-Type": content_type})
    assert response.status_code >= 400
    assert service.calls == []
    assert "Traceback" not in response.text


@pytest.mark.xfail(strict=True, reason="#117 (LOW-1 security review #12): GuestRoute отвечает 500 вместо 422")
@pytest.mark.parametrize(("content", "content_type"), UNSERIALIZABLE)
async def test_unserializable_body_is_422(client: AsyncClient, content: bytes, content_type: str) -> None:
    """E-26, E-27: некорректное тело — 422 с ``no-store``."""
    response = await client.post(ORDERS, content=content, headers={"Content-Type": content_type})
    assert response.status_code == 422
    assert response.headers["cache-control"] == "no-store"
