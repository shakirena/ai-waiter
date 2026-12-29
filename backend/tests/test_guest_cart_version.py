"""Версия корзины и сборка ответа из сырых строк без БД (#103, #105, #110; ADR-12.2, ADR-12.5).

Версия — отпечаток того, что гость подтверждает при отправке заказа: она меняется вместе с составом и
суммой и не зависит от порядка строк, языка устройства и ``price_changed``.
"""

from __future__ import annotations

import uuid
from dataclasses import replace
from decimal import Decimal
from typing import Any

import pytest
from pydantic import ValidationError

from app.guest.cart import CART_VERSION_LENGTH, CartLine, build_cart, cart_item_count, cart_total, cart_version
from app.schemas.guest_menu import CartLineStatus, GuestCartOut
from app.schemas.guest_orders import CART_VERSION_MAX

LINE_A = uuid.UUID("01929a6e-0000-7000-8000-0000000000e1")
LINE_B = uuid.UUID("01929a6e-0000-7000-8000-0000000000e2")
ITEM_A = uuid.UUID("01929a6e-0000-7000-8000-0000000000d1")
ITEM_B = uuid.UUID("01929a6e-0000-7000-8000-0000000000d2")


def _line(**overrides: Any) -> CartLine:
    values: dict[str, Any] = {
        "id": LINE_A,
        "menu_item_id": ITEM_A,
        "pos_name": "Mercimek",
        "name": "Суп",
        "qty": 2,
        "comment": "без лука",
        "status": CartLineStatus.OK,
        "unit_price": Decimal("4.50"),
        "price_at_add": Decimal("4.50"),
    }
    values.update(overrides)
    return CartLine(**values)


TEA = _line(id=LINE_B, menu_item_id=ITEM_B, name="Чай", qty=1, comment="", unit_price=Decimal("2.00"))


def test_version_reference_value() -> None:
    """Эталон: случайная смена алгоритма видна в тесте (открытые экраны получили бы лишний ``cart_changed``)."""
    assert cart_version("AZN", [_line(), TEA]) == "ae070f2eddd292c9cae7b1138d0a704f"
    assert cart_version("AZN", []) == "6bfcf59ebcc5a98c0ed9ceb4cbf6cb70"


def test_version_is_short_hex_accepted_by_request_schema() -> None:
    version = cart_version("AZN", [_line()])
    assert len(version) == CART_VERSION_LENGTH <= CART_VERSION_MAX
    assert set(version) <= set("0123456789abcdef")


@pytest.mark.parametrize(
    "same",
    [
        [TEA, _line()],
        [_line(unit_price=Decimal("4.5")), TEA],
        [_line(name="Mərci şorbası", pos_name="Другое имя"), TEA],
        [_line(price_at_add=Decimal("4.00")), TEA],
    ],
    ids=["порядок строк", "4.5 и 4.50", "имя и язык", "price_changed"],
)
def test_version_ignores(same: list[CartLine]) -> None:
    """E-25, ADR-12.2: на версию не влияет то, что не меняет состав и сумму."""
    assert cart_version("AZN", same) == cart_version("AZN", [_line(), TEA])


@pytest.mark.parametrize(
    "changed",
    [
        [_line(qty=3), TEA],
        [_line(comment=""), TEA],
        [_line(status=CartLineStatus.UNAVAILABLE), TEA],
        [_line(status=CartLineStatus.NOT_IN_MENU, unit_price=None), TEA],
        [_line(unit_price=Decimal("4.51")), TEA],
        [_line(menu_item_id=ITEM_B), TEA],
        [_line(id=uuid.UUID(int=1)), TEA],
        [_line()],
        [],
    ],
    ids=["qty", "комментарий", "стоп-лист", "нет в меню", "цена", "позиция", "id строки", "состав", "пусто"],
)
def test_version_depends_on(changed: list[CartLine]) -> None:
    """FR-3: любое изменение состава, количества, комментария, статуса или цены меняет версию."""
    assert cart_version("AZN", changed) != cart_version("AZN", [_line(), TEA])


def test_version_depends_on_currency() -> None:
    assert cart_version("USD", [_line()]) != cart_version("AZN", [_line()])


def test_comment_cannot_imitate_other_fields() -> None:
    """Комментарий экранируется JSON: подобрать текст, совпадающий с другой корзиной, нельзя."""
    forged = _line(comment='без лука","ok","4.50"],["x')
    assert cart_version("AZN", [forged, TEA]) != cart_version("AZN", [_line(), TEA])


def test_build_cart_totals_and_version() -> None:
    """Итоги — по строкам ``ok``; недоступная строка с ценой остаётся в корзине, но не в сумме."""
    lines = [
        _line(price_at_add=Decimal("4.00")),
        replace(TEA, status=CartLineStatus.UNAVAILABLE),
        _line(id=uuid.UUID(int=3), status=CartLineStatus.NOT_IN_MENU, unit_price=None),
    ]
    cart = build_cart("AZN", lines)
    assert (cart.total, cart.item_count, cart.has_unavailable) == (Decimal("9.00"), 2, True)
    assert cart.version == cart_version("AZN", lines)
    assert [(x.line_total, x.price_changed) for x in cart.lines] == [
        (Decimal("9.00"), True),
        (Decimal("2.00"), True),
        (None, False),
    ]


def test_empty_cart_has_version_and_zero_total() -> None:
    dumped = build_cart("AZN", []).model_dump(mode="json")
    assert (dumped["lines"], dumped["total"], dumped["item_count"]) == ([], "0.00", 0)
    assert dumped["version"] == cart_version("AZN", [])


def test_raw_lines_are_not_limited_by_money_max() -> None:
    """ADR-12.5: сумма и версия считаются и сверх ``NUMERIC(10,2)``, хотя корзину с ней сериализовать нельзя."""
    lines = [_line(qty=20, unit_price=Decimal("6000000.00"))]
    assert cart_total(lines) == Decimal("120000000.00") and cart_item_count(lines) == 20
    assert len(cart_version("AZN", lines)) == CART_VERSION_LENGTH
    with pytest.raises(ValidationError):
        build_cart("AZN", lines)


def test_version_is_required_in_schema() -> None:
    """Пропуск версии — ошибка, а не значение по умолчанию."""
    with pytest.raises(ValidationError):
        GuestCartOut(currency="AZN", lines=[], total=Decimal("0.00"), item_count=0, has_unavailable=False)  # type: ignore[call-arg]
