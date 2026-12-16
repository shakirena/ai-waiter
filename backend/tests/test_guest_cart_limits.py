"""Лимиты корзины из ``tenants.settings["cart"]`` (#97, ADR-10.5, DEC-018; spec FR-10, E-27…E-30).

``cart_limits_from_tenant_settings`` не бросает исключений: отсутствующий ключ — значение по умолчанию
без записи в лог, невалидный — значение по умолчанию для этого ключа и WARNING с ``tenant_id`` и
именами ключей (без значений), раздел не объект — все значения по умолчанию и WARNING.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any

import pytest

from app.api.guest_auth import current_guest
from app.guest.context import GuestContext
from app.guest.entry import GuestVisitView
from app.guest.limits import DEFAULT_CART_LIMITS, CartLimits, cart_limits_from_tenant_settings
from app.guest.session import issue_claims
from app.models.enums import Lang
from app.models.tenant import Table, Tenant
from app.models.visit import Visit
from app.schemas.tenant_settings import CartSettings

TENANT_ID = uuid.UUID("01929a6e-0000-7000-8000-0000000000a1")
LOGGER = "app.guest.limits"


def _limits(raw: Any) -> CartLimits:
    return cart_limits_from_tenant_settings(raw, tenant_id=TENANT_ID)


def _warnings(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.name == LOGGER and r.levelno == logging.WARNING]


def test_defaults_match_owner_decision() -> None:
    """Решение владельца 2026-12-13: 20 / 30 / 200 / 60."""
    assert DEFAULT_CART_LIMITS == CartLimits(max_qty=20, max_lines=30, comment_max=200, rate_limit_per_min=60)
    assert CartSettings() == CartSettings(max_qty=20, max_lines=30, comment_max=200, rate_limit_per_min=60)


@pytest.mark.parametrize("raw", [None, {}, {"other": {"x": 1}}, {"cart": {}}])
def test_missing_section_or_keys_give_defaults_without_warning(raw: Any, caplog: pytest.LogCaptureFixture) -> None:
    """E-27: нет раздела или ключей — значения по умолчанию, лог пуст."""
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        assert _limits(raw) == DEFAULT_CART_LIMITS
    assert _warnings(caplog) == []


def test_partial_section_overrides_only_given_keys(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        limits = _limits({"cart": {"max_qty": 10, "rate_limit_per_min": 30}})
    assert limits == CartLimits(max_qty=10, max_lines=30, comment_max=200, rate_limit_per_min=30)
    assert _warnings(caplog) == []


def test_all_keys_and_bounds_are_accepted() -> None:
    assert _limits({"cart": {"max_qty": 99, "max_lines": 100, "comment_max": 0, "rate_limit_per_min": 0}}) == (
        CartLimits(max_qty=99, max_lines=100, comment_max=0, rate_limit_per_min=0)
    )
    assert _limits({"cart": {"max_qty": 1, "max_lines": 1, "comment_max": 200, "rate_limit_per_min": 100000}}) == (
        CartLimits(max_qty=1, max_lines=1, comment_max=200, rate_limit_per_min=100000)
    )


def test_unknown_keys_are_ignored(caplog: pytest.LogCaptureFixture) -> None:
    """Ключи будущих версий админки не ломают разбор и не дают WARNING."""
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        assert _limits({"cart": {"max_qty": 5, "future_key": "x"}}).max_qty == 5
    assert _warnings(caplog) == []


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("max_qty", 0),
        ("max_qty", 100),
        ("max_qty", True),
        ("max_qty", 5.0),
        ("max_qty", "5"),
        ("max_lines", 0),
        ("max_lines", 101),
        ("comment_max", -1),
        ("comment_max", 201),
        ("rate_limit_per_min", -1),
        ("rate_limit_per_min", None),
        ("rate_limit_per_min", [60]),
    ],
)
def test_invalid_key_falls_back_to_default_for_that_key(key: str, value: Any, caplog: pytest.LogCaptureFixture) -> None:
    """E-28: невалидный ключ — значение по умолчанию только для него, остальные действуют; WARNING
    с ``tenant_id`` и именем ключа, без значения."""
    other = "max_lines" if key != "max_lines" else "max_qty"
    raw = {"cart": {key: value, other: 7}}
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        limits = _limits(raw)
    assert getattr(limits, key) == getattr(DEFAULT_CART_LIMITS, key)
    assert getattr(limits, other) == 7
    [record] = _warnings(caplog)
    assert record.tenant_id == str(TENANT_ID)  # type: ignore[attr-defined]
    assert record.keys == [key]  # type: ignore[attr-defined]
    assert key in record.getMessage()


def test_several_invalid_keys_are_listed_in_one_warning(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        limits = _limits({"cart": {"max_qty": 1000, "comment_max": "secret-value", "max_lines": 3}})
    assert limits == CartLimits(max_qty=20, max_lines=3, comment_max=200, rate_limit_per_min=60)
    [record] = _warnings(caplog)
    assert record.keys == ["max_qty", "comment_max"]  # type: ignore[attr-defined]
    assert "secret-value" not in caplog.text and "1000" not in caplog.text


@pytest.mark.parametrize("section", ["20", 20, [1, 2], None, True])
def test_section_not_object_gives_all_defaults_with_warning(section: Any, caplog: pytest.LogCaptureFixture) -> None:
    """E-29: ``settings["cart"]`` не объект (в том числе ``null``) — все значения по умолчанию и WARNING."""
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        assert _limits({"cart": section}) == DEFAULT_CART_LIMITS
    [record] = _warnings(caplog)
    assert record.tenant_id == str(TENANT_ID)  # type: ignore[attr-defined]


def test_context_default_limits() -> None:
    """Конструктор ``GuestContext`` без ``cart_limits`` (тесты и вызовы #9) — значения по умолчанию."""
    ctx = GuestContext(
        tenant_id=TENANT_ID,
        table_id=uuid.uuid4(),
        visit_id=uuid.uuid4(),
        lang=Lang.RU,
        price_tier="default",
        languages=(Lang.AZ, Lang.RU),
        currency="AZN",
    )
    assert ctx.cart_limits == DEFAULT_CART_LIMITS


async def test_current_guest_builds_limits_from_loaded_tenant_row() -> None:
    """ADR-10.5: ``current_guest`` строит ``cart_limits`` из уже загруженной строки ``tenants`` (E-30:
    новое значение действует со следующего запроса — кеша нет)."""
    from datetime import UTC, datetime

    table_id, visit_id = uuid.uuid4(), uuid.uuid4()
    issued = datetime(2026, 11, 1, tzinfo=UTC)
    tenant = Tenant(
        id=TENANT_ID,
        name="Кафе",
        languages=["az", "ru"],
        currency="AZN",
        settings={"cart": {"max_qty": 5, "rate_limit_per_min": 0}},
    )
    table = Table(id=table_id, tenant_id=TENANT_ID, name="Стол", price_tier="vip", qr_token="x", token_issued_at=issued)
    visit = Visit(id=visit_id, tenant_id=TENANT_ID, table_id=table_id, status="open", lang="ru")
    claims = issue_claims(
        tenant_id=TENANT_ID, table_id=table_id, visit_id=visit_id, token_issued_at=issued, lang=Lang.RU
    )
    ctx = await current_guest(GuestVisitView(tenant=tenant, table=table, visit=visit, claims=claims))
    assert ctx.cart_limits == CartLimits(max_qty=5, max_lines=30, comment_max=200, rate_limit_per_min=0)
    assert (ctx.price_tier, ctx.currency, ctx.languages) == ("vip", "AZN", (Lang.AZ, Lang.RU))

    tenant.settings = {"cart": {"max_qty": 7}}
    ctx = await current_guest(GuestVisitView(tenant=tenant, table=table, visit=visit, claims=claims))
    assert ctx.cart_limits.max_qty == 7
