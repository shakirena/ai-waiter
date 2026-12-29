"""Чистые помощники и схемы меню гостя без БД (#88, #89, #100; ADR-10.2, ADR-10.6; ТЗ AI-2, AI-3)."""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.guest.menu import MEDIA_URL_PREFIX, build_photo_url, escape_like, format_weight_amount, localized_text
from app.models.enums import Lang
from app.schemas.guest_menu import (
    SEARCH_LIMIT_MAX,
    CartAddRequest,
    CartLineStatus,
    CartUpdateRequest,
    GuestCartLineOut,
    GuestCartOut,
    GuestDishOut,
    MenuSearchQuery,
    WeightOut,
)

# ---------------------------------------------------------------- localized_text (E-3, E-4)


@pytest.mark.parametrize(
    ("lang", "az", "ru", "fallback", "expected"),
    [
        (Lang.RU, "Dolma", "Долма", False, "Долма"),
        (Lang.AZ, "Dolma", "Долма", False, "Dolma"),
        (Lang.RU, "Dolma", None, False, None),  # имя: вызывающий подставит pos_name
        (Lang.RU, "Dolma", "", False, None),
        (Lang.RU, "Dolma", "   ", False, None),
        (Lang.RU, "Dolma", None, True, "Dolma"),  # описание: другой язык
        (Lang.AZ, None, "Долма", True, "Долма"),
        (Lang.AZ, "", "  ", True, None),
        (Lang.AZ, None, None, True, None),
    ],
)
def test_localized_text(lang: Lang, az: str | None, ru: str | None, fallback: bool, expected: str | None) -> None:
    assert localized_text(lang, az, ru, fallback_other=fallback) == expected


# ---------------------------------------------------------------- build_photo_url, format_weight_amount


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        (None, None),
        ("", None),
        ("menu/soup.jpg", "/media/menu/soup.jpg"),
        ("menu/суп дня.jpg", "/media/menu/%D1%81%D1%83%D0%BF%20%D0%B4%D0%BD%D1%8F.jpg"),
        ("a?b#c.png", "/media/a%3Fb%23c.png"),
    ],
)
def test_build_photo_url(path: str | None, expected: str | None) -> None:
    assert build_photo_url(path) == expected
    if expected is not None:
        assert expected.startswith(MEDIA_URL_PREFIX)


@pytest.mark.parametrize(
    ("amount", "expected"),
    [
        (Decimal("250.00"), "250"),
        (Decimal("0.50"), "0.5"),
        (Decimal("1000.00"), "1000"),
        (Decimal("12.25"), "12.25"),
        (Decimal("100"), "100"),
        (Decimal("0.05"), "0.05"),
    ],
)
def test_format_weight_amount(amount: Decimal, expected: str) -> None:
    result = format_weight_amount(amount)
    assert result == expected
    WeightOut(amount=result, unit="g")  # проходит шаблон схемы — без экспоненты


# ---------------------------------------------------------------- escape_like (AI-3: строка — данные)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("суп", "суп"),
        ("100%", "100\\%"),
        ("a_b", "a\\_b"),
        ("c:\\x", "c:\\\\x"),
        ("\\%_", "\\\\\\%\\_"),
    ],
)
def test_escape_like(text: str, expected: str) -> None:
    assert escape_like(text) == expected


# ---------------------------------------------------------------- схемы


def test_search_query_validation() -> None:
    query = MenuSearchQuery(query="суп", max_price="6.00", exclude_allergens=["gluten"])
    assert query.max_price == Decimal("6.00")
    assert (query.limit, query.only_available) == (10, True)
    with pytest.raises(ValidationError):
        MenuSearchQuery(max_price=6.5)  # float для денег запрещён
    with pytest.raises(ValidationError):
        MenuSearchQuery(limit=SEARCH_LIMIT_MAX + 1)
    with pytest.raises(ValidationError):
        MenuSearchQuery(query="")
    with pytest.raises(ValidationError):
        MenuSearchQuery(unknown=1)  # type: ignore[call-arg]


def test_cart_requests_are_strict() -> None:
    """E-12: ``qty`` только целое 1…99 (не ``bool``, не float), ``extra="forbid"``, PATCH — хотя бы одно поле."""
    item = uuid.uuid4()
    assert CartAddRequest(menu_item_id=item).qty == 1
    for bad in (0, 100, True, 2.0, "2"):
        with pytest.raises(ValidationError):
            CartAddRequest(menu_item_id=item, qty=bad)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        CartAddRequest(menu_item_id=item, comment="x" * 201)
    with pytest.raises(ValidationError):
        CartAddRequest(menu_item_id=item, tenant_id=uuid.uuid4())  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        CartUpdateRequest()
    with pytest.raises(ValidationError):
        CartUpdateRequest(qty=None, comment=None)
    with pytest.raises(ValidationError):
        CartUpdateRequest(qty=0)
    assert CartUpdateRequest(comment="").comment == ""


def test_dish_allergens_only_when_verified() -> None:
    base = {
        "id": uuid.uuid4(),
        "name": "Суп",
        "price": "4.50",
        "is_available": True,
        "photo_url": None,
        "weight": None,
        "tags": [],
        "spice_level": None,
        "has_description": False,
        "category_id": uuid.uuid4(),
        "description": None,
        "ingredients": None,
        "prep_minutes": None,
    }
    with pytest.raises(ValidationError):
        GuestDishOut(**base, allergens_verified=False, allergens=[])
    assert GuestDishOut(**base, allergens_verified=True, allergens=[]).allergens == []
    dumped = GuestDishOut(**base, allergens_verified=False, allergens=None).model_dump(mode="json")
    assert dumped["price"] == "4.50" and dumped["allergens"] is None


def test_cart_line_prices_match_status() -> None:
    base = {"id": uuid.uuid4(), "menu_item_id": uuid.uuid4(), "name": "Суп", "qty": 2, "comment": ""}
    with pytest.raises(ValidationError):
        GuestCartLineOut(
            **base, status=CartLineStatus.NOT_IN_MENU, unit_price="1.00", line_total="2.00", price_changed=False
        )
    with pytest.raises(ValidationError):
        GuestCartLineOut(**base, status=CartLineStatus.OK, unit_price=None, line_total=None, price_changed=False)
    line = GuestCartLineOut(
        **base, status=CartLineStatus.OK, unit_price=Decimal("4.5"), line_total=Decimal("9"), price_changed=True
    )
    cart = GuestCartOut(
        version="v1", currency="AZN", lines=[line], total=Decimal("9"), item_count=2, has_unavailable=False
    )
    dumped = cart.model_dump(mode="json")
    assert dumped["total"] == "9.00"
    assert dumped["lines"][0]["unit_price"] == "4.50" and dumped["lines"][0]["line_total"] == "9.00"
    assert "price_at_add" not in dumped["lines"][0] and "price_tier" not in dumped["lines"][0]
