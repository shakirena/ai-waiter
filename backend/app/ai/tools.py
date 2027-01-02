"""Функции ИИ (#11, ADR-11.6, ADR-11.10; ТЗ AI-1, AI-2, AI-4).

Функции отправки заказа нет и быть не может: ``app.guest.orders`` пакету недоступен. ``tenant_id``, стол,
визит и цены в аргументах не принимаются — они берутся из ``GuestContext``; лишнее поле — ошибка аргументов.
Схемы заданы литералами, чтобы байты запроса не менялись (кэш префикса); их совпадение с Pydantic-моделями
проверяет тест. ``strict`` не используется.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated, Any, Final, Self

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, model_validator

from app.ai.chat_model import Block
from app.db.session import Database
from app.guest.chat import CART_MUTATION_TOOLS
from app.guest.context import GuestContext
from app.schemas.guest_chat import HintData, StatusKind
from app.schemas.guest_menu import (
    SEARCH_FILTER_ITEMS_MAX,
    SEARCH_LIMIT_MAX,
    SEARCH_QUERY_MAX,
    CartComment,
    CartQty,
    GuestCartOut,
)
from app.schemas.money import MoneyStr

GET_MENU_ITEMS_MAX: Final = 40
FILTER_ITEM_LENGTH_MAX: Final = 50
"""Длина одного тега или кода аллергена в ``search_menu`` (долг #10: ``MenuSearchQuery`` её не ограничивает)."""

FilterItem = Annotated[str, Field(min_length=1, max_length=FILTER_ITEM_LENGTH_MAX)]


class CallReason(StrEnum):
    """Причина вызова официанта (FR-8)."""

    CALL = "call"
    BILL = "bill"
    HELP = "help"


class ToolArgs(BaseModel):
    """Аргументы функции — недоверенный вывод модели."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class NoArgs(ToolArgs):
    """``cart_view``, ``request_review``."""


class GetMenuArgs(ToolArgs):
    category_id: uuid.UUID | None = None


class SearchMenuArgs(ToolArgs):
    """Переводится в ``MenuSearchQuery``; отличие — граница длины элементов списков."""

    query: str | None = Field(default=None, min_length=1, max_length=SEARCH_QUERY_MAX)
    category_id: uuid.UUID | None = None
    max_price: MoneyStr | None = None
    tags_all: list[FilterItem] = Field(default_factory=list, max_length=SEARCH_FILTER_ITEMS_MAX)
    exclude_allergens: list[FilterItem] = Field(default_factory=list, max_length=SEARCH_FILTER_ITEMS_MAX)
    only_available: StrictBool = True
    limit: StrictInt = Field(default=10, ge=1, le=SEARCH_LIMIT_MAX)


class GetDishArgs(ToolArgs):
    dish_id: uuid.UUID


class CartAddArgs(ToolArgs):
    dish_id: uuid.UUID
    qty: CartQty = 1
    comment: CartComment = ""


class CartUpdateArgs(ToolArgs):
    line_id: uuid.UUID
    qty: CartQty | None = None
    comment: CartComment | None = None

    @model_validator(mode="after")
    def _at_least_one_field(self) -> Self:
        if self.qty is None and self.comment is None:
            raise ValueError("нужно указать qty или comment")
        return self


class CartRemoveArgs(ToolArgs):
    line_id: uuid.UUID


class CallWaiterArgs(ToolArgs):
    reason: CallReason


@dataclass(frozen=True, slots=True)
class ToolSpec:
    """Функция, объявленная модели."""

    name: str
    description: str
    args: type[ToolArgs]
    properties: dict[str, Any]
    required: tuple[str, ...]
    status: StatusKind
    """Индикатор гостю в момент начала вызова (событие ``status``)."""

    def definition(self) -> Block:
        """``{"name", "description", "input_schema"}``; схема — object с ``additionalProperties: false``."""
        raise NotImplementedError


_UUID: Final[dict[str, Any]] = {"type": "string", "format": "uuid"}
_QTY: Final[dict[str, Any]] = {"type": "integer", "minimum": 1, "maximum": 99}
_COMMENT: Final[dict[str, Any]] = {"type": "string", "maxLength": 200}
_FILTER: Final[dict[str, Any]] = {
    "type": "array",
    "items": {"type": "string", "minLength": 1, "maxLength": FILTER_ITEM_LENGTH_MAX},
    "maxItems": SEARCH_FILTER_ITEMS_MAX,
}

# Порядок и текст входят в кэшируемый префикс: правка — вместе с PROMPT_VERSION.
TOOL_SPECS: Final[tuple[ToolSpec, ...]] = (
    ToolSpec(
        name="get_menu",
        description=(
            "Меню заведения. Без category_id — только список категорий, тегов и аллергенов, без блюд. "
            "С category_id — блюда категории с ценами и наличием."
        ),
        args=GetMenuArgs,
        properties={"category_id": _UUID},
        required=(),
        status=StatusKind.MENU,
    ),
    ToolSpec(
        name="search_menu",
        description=(
            "Поиск блюд по словам в названии, описании и составе и по фильтрам. tags_all и exclude_allergens — "
            "коды из get_menu. С exclude_allergens находятся только блюда с проверенными аллергенами."
        ),
        args=SearchMenuArgs,
        properties={
            "query": {"type": "string", "minLength": 1, "maxLength": SEARCH_QUERY_MAX},
            "category_id": _UUID,
            "max_price": {"type": "string", "description": 'Сумма строкой, например "12.50"'},
            "tags_all": _FILTER,
            "exclude_allergens": _FILTER,
            "only_available": {"type": "boolean"},
            "limit": {"type": "integer", "minimum": 1, "maximum": SEARCH_LIMIT_MAX},
        },
        required=(),
        status=StatusKind.MENU,
    ),
    ToolSpec(
        name="get_dish",
        description=(
            "Карточка блюда: описание, состав, аллергены. allergens_status = unknown значит, что аллергены "
            "не проверены и неизвестны."
        ),
        args=GetDishArgs,
        properties={"dish_id": _UUID},
        required=("dish_id",),
        status=StatusKind.MENU,
    ),
    ToolSpec(
        name="cart_view",
        description="Текущая корзина стола: строки, цены, сумма. Корзину меняют и другие гости за столом.",
        args=NoArgs,
        properties={},
        required=(),
        status=StatusKind.CART,
    ),
    ToolSpec(
        name="cart_add",
        description=(
            "Добавить блюдо в корзину по просьбе гостя. То же блюдо с тем же комментарием увеличивает количество. "
            "Заказ официанту это не отправляет."
        ),
        args=CartAddArgs,
        properties={"dish_id": _UUID, "qty": _QTY, "comment": _COMMENT},
        required=("dish_id",),
        status=StatusKind.CART,
    ),
    ToolSpec(
        name="cart_update",
        description="Изменить строку корзины: qty — новое количество, не прибавка; comment — новый комментарий.",
        args=CartUpdateArgs,
        properties={"line_id": _UUID, "qty": _QTY, "comment": _COMMENT},
        required=("line_id",),
        status=StatusKind.CART,
    ),
    ToolSpec(
        name="cart_remove",
        description="Удалить строку корзины.",
        args=CartRemoveArgs,
        properties={"line_id": _UUID},
        required=("line_id",),
        status=StatusKind.CART,
    ),
    ToolSpec(
        name="call_waiter",
        description=(
            "Гостю нужен официант: позвать, счёт или помощь. Если в ответе sent = false, вызов никому не "
            "отправлен: скажи гостю, как позвать официанта самому."
        ),
        args=CallWaiterArgs,
        properties={"reason": {"type": "string", "enum": [reason.value for reason in CallReason]}},
        required=("reason",),
        status=StatusKind.STAFF,
    ),
    ToolSpec(
        name="request_review",
        description="Гость хочет оставить отзыв. Если в ответе sent = false, отзыв не сохранён: скажи об этом гостю.",
        args=NoArgs,
        properties={},
        required=(),
        status=StatusKind.STAFF,
    ),
)


@dataclass(frozen=True, slots=True)
class ToolOutcome:
    """Результат одной функции."""

    content: str
    """JSON для ``tool_result``: ``ensure_ascii=False``, без ``version`` корзины, фото и служебных полей."""
    is_error: bool = False
    error_code: str | None = None  # для лога: invalid_arguments, unknown_tool, unknown_allergen, код DEC-015
    cart: GuestCartOut | None = None
    """Корзина после COMMIT мутации — событие ``cart`` гостю; у ``cart_view`` и при ошибке — ``None``."""
    hint: HintData | None = None


def tool_definitions() -> tuple[Block, ...]:
    """``tools`` запроса в порядке ``TOOL_SPECS``; один и тот же набор в каждом запросе."""
    raise NotImplementedError


def status_kind(name: str) -> StatusKind | None:
    """Индикатор по имени функции; неизвестное имя — ``None``, событие не отправляется."""
    raise NotImplementedError


async def execute_tool(database: Database, ctx: GuestContext, name: str, raw_args: object) -> ToolOutcome:
    """Проверить аргументы и выполнить функцию в собственной короткой сессии ``database.session()``.

    Вызывающий не держит в это время ни сессии, ни блокировки: мутация корзины сама берёт ``lock_open_visit``.
    Меню — всегда ``for_ai=True``. Неизвестная функция, неверные аргументы (только имена полей, без значений) и
    ``GuestError`` меню и корзины → ``is_error`` с кодом. ``VisitClosedError`` и ошибки БД пробрасываются:
    они прерывают ход."""
    raise NotImplementedError


__all__ = [
    "CART_MUTATION_TOOLS",
    "FILTER_ITEM_LENGTH_MAX",
    "GET_MENU_ITEMS_MAX",
    "TOOL_SPECS",
    "CallReason",
    "ToolArgs",
    "ToolOutcome",
    "ToolSpec",
    "execute_tool",
    "status_kind",
    "tool_definitions",
]
