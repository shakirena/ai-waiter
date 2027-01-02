"""Схемы меню и корзины гостя ``/api/guest/v1`` (#10, arch «API Contracts», ADR-10.1…10.6).

Те же модели возвращают сервисы ``app.guest.menu`` и ``app.guest.cart``: функции ИИ #11 сериализуют их
``model_dump(mode="json")`` (деньги — строки ``"12.50"``, DEC-013). Гостю не отдаются ``price_tier``,
``price_at_add``, ``external_id``, ``visible_to_ai``, ``tenant_id``; ``pos_name`` — только как запасное имя.
Модуль не зависит от FastAPI и ``app.api`` (``tests/test_import_boundaries.py``).
"""

from __future__ import annotations

import uuid
from enum import StrEnum
from typing import Annotated, Final, Self

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, model_validator

from app.models.enums import Lang, WeightUnit
from app.models.visit import COMMENT_MAX, QTY_MAX, QTY_MIN
from app.schemas.money import MoneyStr

# Поиск меню функцией ИИ search_menu (#11, arch «ИИ»): длина подстроки и число результатов.
SEARCH_QUERY_MAX: Final = 100
SEARCH_LIMIT_MAX: Final = 20
SEARCH_FILTER_ITEMS_MAX: Final = 20
# Количество в теле запроса: int без bool/float (Security arch: StrictInt), абсолютные границы БД.
CartQty = Annotated[StrictInt, Field(ge=QTY_MIN, le=QTY_MAX)]
# Комментарий до нормализации: абсолютная граница БД; настраиваемый лимит проверяет сервис (ADR-10.5).
CartComment = Annotated[str, Field(max_length=COMMENT_MAX)]
# Количество веса без лишних нулей: "250", "0.5" (ADR-10.6), не float.
WEIGHT_AMOUNT_PATTERN: Final = r"^[0-9]+(\.[0-9]+)?$"


# ---------------------------------------------------------------- меню


class WeightOut(BaseModel):
    """Вес или объём порции: ``{"amount": "250", "unit": "g"}``."""

    amount: str = Field(pattern=WEIGHT_AMOUNT_PATTERN)
    unit: WeightUnit


class AllergenOut(BaseModel):
    """Аллерген позиции на языке гостя (``allergens.name_<lang>``)."""

    code: str
    name: str


class GuestMenuItemOut(BaseModel):
    """Краткая карточка позиции в списке меню (ADR-10.6). ``price`` — по тарифу стола, при отсутствии —
    ``default`` (ADR-10.2). ``is_available = false`` — стоп-лист: позиция видна, но не добавляется."""

    id: uuid.UUID
    name: str  # menu_item_meta.name_<lang> → menu_items.pos_name
    price: MoneyStr
    is_available: bool
    photo_url: str | None  # "/media/<photo_path>" (раздача — #28, открытый вопрос 5)
    weight: WeightOut | None
    tags: list[str]
    spice_level: int | None  # 0…3
    has_description: bool  # есть описание или состав — карточка GET /menu/items/{id} содержательна


class GuestCategoryOut(BaseModel):
    """Категория с хотя бы одной видимой позицией (пустые не отдаются, ADR-10.3)."""

    id: uuid.UUID
    name: str  # categories.name_<lang> → categories.pos_name
    items: list[GuestMenuItemOut]


class GuestMenuResponse(BaseModel):
    """``GET /menu``: категории по ``sort_key, id``, позиции внутри — по ``sort_key, id``."""

    currency: str  # tenants.currency, ISO 4217
    lang: Lang  # язык текстов ответа — язык устройства из сессии
    categories: list[GuestCategoryOut]


class GuestDishOut(GuestMenuItemOut):
    """``GET /menu/items/{id}``: краткая карточка, описание, состав и аллергены (AI-2).

    ``allergens`` — список только при ``allergens_verified = true`` (пустой — «аллергенов нет»);
    без флага — ``None`` («неизвестно»), даже если связи с аллергенами есть."""

    category_id: uuid.UUID
    description: str | None  # <lang> → другой язык → None
    ingredients: str | None  # <lang> → другой язык → None
    prep_minutes: int | None
    allergens_verified: bool
    allergens: list[AllergenOut] | None

    @model_validator(mode="after")
    def _allergens_only_when_verified(self) -> Self:
        if not self.allergens_verified and self.allergens is not None:
            raise ValueError("allergens отдаются только при allergens_verified = true")
        return self


class MenuSearchQuery(BaseModel):
    """Параметры поиска функции ИИ ``search_menu`` (#11 → ``app.guest.menu.search_menu``).

    ``query`` — подстрока имени, описания или состава на любом языке (ILIKE с экранированием);
    ``exclude_allergens`` — коды аллергенов: при непустом фильтре остаются только позиции с
    ``allergens_verified = true`` без этих аллергенов (AI-2). Деньги ``max_price`` — строкой (DEC-013)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    query: str | None = Field(default=None, min_length=1, max_length=SEARCH_QUERY_MAX)
    category_id: uuid.UUID | None = None
    max_price: MoneyStr | None = None
    tags_all: list[str] = Field(default_factory=list, max_length=SEARCH_FILTER_ITEMS_MAX)
    exclude_allergens: list[str] = Field(default_factory=list, max_length=SEARCH_FILTER_ITEMS_MAX)
    only_available: StrictBool = True
    limit: StrictInt = Field(default=10, ge=1, le=SEARCH_LIMIT_MAX)


# ---------------------------------------------------------------- корзина


class CartLineStatus(StrEnum):
    """Состояние строки корзины относительно текущего меню (ADR-10.3)."""

    OK = "ok"
    UNAVAILABLE = "unavailable"  # стоп-лист: цена видна, в total не входит
    NOT_IN_MENU = "not_in_menu"  # скрыта или без цены: цены нет, в total не входит


class GuestCartLineOut(BaseModel):
    """Строка корзины. ``unit_price``/``line_total`` — по текущему меню и тарифу стола (ADR-10.2);
    ``price_changed`` — текущая цена отличается от ``cart_items.price_at_add``."""

    id: uuid.UUID
    menu_item_id: uuid.UUID
    name: str
    qty: int
    comment: str  # нормализованный; "" — без комментария
    status: CartLineStatus
    unit_price: MoneyStr | None  # None при not_in_menu
    line_total: MoneyStr | None  # unit_price × qty; None при not_in_menu
    price_changed: bool

    @model_validator(mode="after")
    def _prices_match_status(self) -> Self:
        has_prices = self.unit_price is not None and self.line_total is not None
        if has_prices != (self.status is not CartLineStatus.NOT_IN_MENU):
            raise ValueError("unit_price и line_total заданы ровно для строк со status ok/unavailable")
        return self


class GuestCartOut(BaseModel):
    """Корзина визита (``GET /cart`` и ответы всех мутаций), строки — по ``created_at``.

    ``total`` и ``item_count`` — по строкам со ``status = ok``; ``has_unavailable`` — есть строки
    ``unavailable``/``not_in_menu`` (заказ #12 с ними не отправится); ``version`` — отпечаток состава и цен:
    клиент возвращает его в ``cart_version`` при отправке заказа (ADR-12.2). Значения по умолчанию нет:
    пропуск версии — ошибка."""

    version: str
    currency: str
    lines: list[GuestCartLineOut]
    total: MoneyStr
    item_count: int
    has_unavailable: bool


class CartAddRequest(BaseModel):
    """Тело ``POST /cart/items``. Совпадение позиции и нормализованного комментария с существующей
    строкой увеличивает её ``qty`` (ADR-10.4)."""

    model_config = ConfigDict(extra="forbid")

    menu_item_id: uuid.UUID
    qty: CartQty = 1
    comment: CartComment = ""


class CartUpdateRequest(BaseModel):
    """Тело ``PATCH /cart/items/{line_id}``: новое ``qty`` (не дельта — повтор идемпотентен) и/или
    комментарий. Хотя бы одно поле; ``null`` равносилен отсутствию поля; ``qty: 0`` — 422 (удаление —
    ``DELETE``)."""

    model_config = ConfigDict(extra="forbid")

    qty: CartQty | None = None
    comment: CartComment | None = None

    @model_validator(mode="after")
    def _at_least_one_field(self) -> Self:
        if self.qty is None and self.comment is None:
            raise ValueError("нужно указать qty или comment")
        return self


__all__ = [
    "SEARCH_FILTER_ITEMS_MAX",
    "SEARCH_LIMIT_MAX",
    "SEARCH_QUERY_MAX",
    "WEIGHT_AMOUNT_PATTERN",
    "AllergenOut",
    "CartAddRequest",
    "CartComment",
    "CartLineStatus",
    "CartQty",
    "CartUpdateRequest",
    "GuestCartLineOut",
    "GuestCartOut",
    "GuestCategoryOut",
    "GuestDishOut",
    "GuestMenuItemOut",
    "GuestMenuResponse",
    "MenuSearchQuery",
    "WeightOut",
]
