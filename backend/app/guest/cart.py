"""Корзина визита гостя (#10, ADR-10.2, ADR-10.4, ADR-10.5).

Корзина — строки ``cart_items`` открытого визита; она общая для всех устройств стола и функций ИИ #11.
Модуль пишет только ``cart_items`` (и ``visits.last_activity_at`` через ``touch_visit``): функции отправки
заказа здесь нет (она в ``app.guest.orders``, #12), импорт ``app.models.order`` запрещён
(``tests/test_import_boundaries.py``).

Мутация — одна транзакция (DEC-007, коммитит сервис):

1. ``lock_open_visit`` — ``SELECT … FOR UPDATE`` строки визита со ``status = 'open'``; нет — ``VisitClosedError``;
2. проверки лимитов ``ctx.cart_limits`` (``CartLimits`` из настроек заведения, DEC-018) и запись
   (UPSERT по ``UNIQUE (tenant_id, visit_id, menu_item_id, comment)``);
3. ``visits.touch_visit`` (автозакрытие #23);
4. ``_load_cart`` — корзина в той же транзакции, затем ``COMMIT``.

Строки читает ``load_cart_lines`` (сырые ``CartLine``), ответ собирает ``build_cart``; ``version`` — отпечаток
корзины, по которому отправка заказа узнаёт, какую сумму видел гость (#12, ADR-12.2). Общий код чтения,
версии и удаления строк использует ``app.guest.orders``, а не наоборот.

Итоги считаются по текущему меню и тарифу стола; ``price_at_add``/``price_tier`` обновляются при
добавлении и любой правке строки гостем (ADR-10.2). Внутри транзакции — только короткие запросы,
без вызовов ИИ и внешних систем (риск R-2 arch).
"""

from __future__ import annotations

import hashlib
import json
import unicodedata
import uuid
from collections.abc import Awaitable, Callable, Iterator, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Final

from sqlalchemy import and_, delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.db.ids import new_id
from app.guest import menu, visits
from app.guest.context import GuestContext
from app.guest.errors import (
    CartCommentTooLongError,
    CartLineNotFoundError,
    CartLinesLimitError,
    CartQtyLimitError,
    MenuItemNotFoundError,
    MenuItemUnavailableError,
    VisitClosedError,
)
from app.guest.limits import CartLimits
from app.models.enums import DEFAULT_PRICE_TIER, VisitStatus
from app.models.menu import Category, MenuItem, MenuItemMeta, MenuItemPrice
from app.models.visit import CartItem, Visit
from app.schemas.guest_menu import CartLineStatus, GuestCartLineOut, GuestCartOut
from app.schemas.money import format_money

# Символы, которые удаляются из комментария: управляющие (Cc) и форматирующие, в том числе bidi (Cf).
_REMOVED_CATEGORIES: Final = frozenset({"Cc", "Cf"})
_ZERO: Final = Decimal("0.00")
# Длина версии корзины: первые 128 бит sha256 в hex (ADR-12.2).
CART_VERSION_LENGTH: Final = 32


@dataclass(frozen=True, slots=True)
class CartLine:
    """Сырая строка корзины с текущей ценой. Деньги не ограничены ``MONEY_MAX``: после роста цены сумма
    строки может не помещаться в ``NUMERIC(10,2)`` (ADR-12.5)."""

    id: uuid.UUID
    menu_item_id: uuid.UUID
    pos_name: str  # кассовое название — снимок для order_items.name_snapshot
    name: str  # на языке гостя, запасное — pos_name
    qty: int
    comment: str
    status: CartLineStatus
    unit_price: Decimal | None  # None при not_in_menu
    price_at_add: Decimal

    @property
    def line_total(self) -> Decimal | None:
        return None if self.unit_price is None else self.unit_price * self.qty


def normalize_comment(raw: str) -> str:
    """Нормализация комментария — ключ слияния строк (ADR-10.5, AI-3): Unicode NFC; удаление управляющих
    символов (категория Cc) и символов форматирования (Cf, в том числе bidi); любые пробельные
    последовательности — один пробел; ``strip``. Регистр не меняется (решение владельца по вопросу 4 arch, DEC-018).
    Пустой результат — ``""``.

    Пробельные управляющие символы (``\\n``, ``\\t``) становятся пробелом, а не склеивают слова. NFC
    применяется и в конце: удаление символа форматирования может оставить несоставленную пару."""
    text = unicodedata.normalize("NFC", raw)
    kept = (
        " " if char.isspace() else char
        for char in text
        if char.isspace() or unicodedata.category(char) not in _REMOVED_CATEGORIES
    )
    return unicodedata.normalize("NFC", " ".join("".join(kept).split()))


async def lock_open_visit(session: AsyncSession, ctx: GuestContext) -> None:
    """``SELECT id FROM visits WHERE tenant_id = ctx.tenant_id AND id = ctx.visit_id AND status = 'open'
    FOR UPDATE`` (ADR-10.4). Нет строки — ``VisitClosedError``. Используют мутации корзины и
    оформление заказа #12 (та же блокировка перед чтением корзины)."""
    statement = (
        select(Visit.id)
        .where(Visit.tenant_id == ctx.tenant_id, Visit.id == ctx.visit_id, Visit.status == VisitStatus.OPEN.value)
        .with_for_update()
    )
    if (await session.execute(statement)).scalar_one_or_none() is None:
        raise VisitClosedError


async def get_cart(session: AsyncSession, ctx: GuestContext) -> GuestCartOut:
    """Корзина визита без блокировки и без продления визита (``GET /cart``, функция ИИ ``cart_view``)."""
    return await _load_cart(session, ctx)


async def add_item(
    session: AsyncSession,
    ctx: GuestContext,
    *,
    menu_item_id: uuid.UUID,
    qty: int = 1,
    comment: str = "",
) -> GuestCartOut:
    """Добавление позиции (последовательность «Добавление в корзину» arch).

    ``normalize_comment`` → длина ≤ ``ctx.cart_limits.comment_max`` (``CartCommentTooLongError``) → ``qty ≤
    ctx.cart_limits.max_qty`` (``CartQtyLimitError``) → ``lock_open_visit`` → ``menu.resolve_orderable_item``
    (``MenuItemNotFoundError``, ``MenuItemUnavailableError``) → строки с тем же ключом нет и строк уже
    ``max_lines`` — ``CartLinesLimitError`` → ``INSERT … ON CONFLICT DO UPDATE SET qty = qty + excluded.qty,
    price_at_add, price_tier, updated_at WHERE qty + excluded.qty <= max_qty RETURNING id`` (пусто —
    ``CartQtyLimitError``) → ``touch_visit`` → ``_load_cart`` → ``COMMIT``. При ошибке — ``ROLLBACK``,
    корзина не меняется."""
    limits = ctx.cart_limits
    comment = normalize_comment(comment)
    _check_comment(comment, limits)
    _check_qty(qty, limits)

    async def mutate() -> None:
        item = await menu.resolve_orderable_item(session, ctx, menu_item_id)
        same_key = select(CartItem.id).where(
            *_visit_lines(ctx), CartItem.menu_item_id == menu_item_id, CartItem.comment == comment
        )
        if (await session.execute(same_key)).scalar_one_or_none() is None:
            count = await session.scalar(select(func.count()).select_from(CartItem).where(*_visit_lines(ctx)))
            if (count or 0) >= limits.max_lines:
                raise CartLinesLimitError
        insert = pg_insert(CartItem).values(
            id=new_id(),
            tenant_id=ctx.tenant_id,
            visit_id=ctx.visit_id,
            menu_item_id=menu_item_id,
            qty=qty,
            comment=comment,
            price_tier=ctx.price_tier,
            price_at_add=item.price,
        )
        upsert = insert.on_conflict_do_update(
            index_elements=[CartItem.tenant_id, CartItem.visit_id, CartItem.menu_item_id, CartItem.comment],
            set_={
                "qty": CartItem.qty + insert.excluded.qty,
                "price_at_add": insert.excluded.price_at_add,
                "price_tier": insert.excluded.price_tier,
                "updated_at": func.now(),
            },
            where=CartItem.qty + insert.excluded.qty <= limits.max_qty,
        ).returning(CartItem.id)
        if (await session.execute(upsert)).scalar_one_or_none() is None:
            raise CartQtyLimitError

    return await _mutate(session, ctx, mutate)


async def update_line(
    session: AsyncSession,
    ctx: GuestContext,
    line_id: uuid.UUID,
    *,
    qty: int | None = None,
    comment: str | None = None,
) -> GuestCartOut:
    """Новое количество и/или комментарий строки (ADR-10.3, ADR-10.4).

    Под ``lock_open_visit``: строки нет в визите — ``CartLineNotFoundError``; позиция стала невидимой или
    попала в стоп-лист — рост ``qty`` запрещён (``MenuItemUnavailableError``), уменьшение и правка
    комментария разрешены. Комментарий, совпавший после нормализации с комментарием другой строки той же
    позиции, сливает строки: ``qty`` суммируется (≤ ``max_qty``, иначе ``CartQtyLimitError``), правимая
    строка удаляется. ``price_at_add``/``price_tier`` обновляются до текущей цены, если позиция видима.

    ``qty`` больше ``max_qty`` отклоняется всегда, в том числе уменьшение строки, которая уже лежит в корзине
    сверх сниженного лимита (E-30): такую строку гость уменьшает до лимита или удаляет."""
    limits = ctx.cart_limits
    new_comment = normalize_comment(comment) if comment is not None else None
    if new_comment is not None:
        _check_comment(new_comment, limits)
    if qty is not None:
        _check_qty(qty, limits)

    async def mutate() -> None:
        line = (
            await session.execute(
                select(CartItem.id, CartItem.menu_item_id, CartItem.qty, CartItem.comment).where(
                    *_visit_lines(ctx), CartItem.id == line_id
                )
            )
        ).one_or_none()
        if line is None:
            raise CartLineNotFoundError
        target_qty = line.qty if qty is None else qty
        target_comment = line.comment if new_comment is None else new_comment
        price = await _current_price(session, ctx, line.menu_item_id, growing=target_qty > line.qty)
        values: dict[str, Any] = {"updated_at": func.now()}
        if price is not None:
            values.update(price_at_add=price, price_tier=ctx.price_tier)

        other = None
        if target_comment != line.comment:
            other = (
                await session.execute(
                    select(CartItem.id, CartItem.qty).where(
                        *_visit_lines(ctx),
                        CartItem.menu_item_id == line.menu_item_id,
                        CartItem.comment == target_comment,
                        CartItem.id != line.id,
                    )
                )
            ).one_or_none()
        if other is None:
            await session.execute(
                update(CartItem)
                .where(*_visit_lines(ctx), CartItem.id == line.id)
                .values(qty=target_qty, comment=target_comment, **values)
            )
            return
        merged_qty = other.qty + target_qty
        if merged_qty > limits.max_qty:
            raise CartQtyLimitError
        await session.execute(delete(CartItem).where(*_visit_lines(ctx), CartItem.id == line.id))
        await session.execute(
            update(CartItem).where(*_visit_lines(ctx), CartItem.id == other.id).values(qty=merged_qty, **values)
        )

    return await _mutate(session, ctx, mutate)


async def remove_line(session: AsyncSession, ctx: GuestContext, line_id: uuid.UUID) -> GuestCartOut:
    """Удаление строки под ``lock_open_visit``; идемпотентно — строки нет, вернуть текущую корзину."""

    async def mutate() -> None:
        await session.execute(delete(CartItem).where(*_visit_lines(ctx), CartItem.id == line_id))

    return await _mutate(session, ctx, mutate)


async def clear_cart(session: AsyncSession, ctx: GuestContext) -> GuestCartOut:
    """Удаление всех строк визита под ``lock_open_visit``; ответ — пустая корзина."""

    async def mutate() -> None:
        await delete_visit_lines(session, ctx)

    return await _mutate(session, ctx, mutate)


async def load_cart_lines(session: AsyncSession, ctx: GuestContext) -> list[CartLine]:
    """Один SELECT: ``cart_items`` ⟕ ``menu_items`` ⟕ ``categories`` ⟕ цена по тарифу ⟕ цена ``default``
    ⟕ ``menu_item_meta`` по ``(tenant_id, visit_id)``, ``ORDER BY created_at, id``. Статус строки:
    невидима или без цены — ``not_in_menu``, стоп-лист — ``unavailable``, иначе ``ok``.

    Отправка заказа (#12) берёт из этих строк и версию, и сумму, и цены заказа (ADR-12.4)."""
    p_tier = aliased(MenuItemPrice, name="p_tier")
    p_default = aliased(MenuItemPrice, name="p_default")
    statement = (
        select(
            CartItem.id,
            CartItem.menu_item_id,
            CartItem.qty,
            CartItem.comment,
            CartItem.price_at_add,
            MenuItem.pos_name,
            MenuItem.is_available,
            (MenuItem.is_hidden | Category.is_hidden).label("is_hidden"),
            func.coalesce(p_tier.price, p_default.price).label("price"),
            MenuItemMeta.name_az,
            MenuItemMeta.name_ru,
        )
        .select_from(CartItem)
        .join(MenuItem, and_(MenuItem.tenant_id == CartItem.tenant_id, MenuItem.id == CartItem.menu_item_id))
        .join(Category, and_(Category.tenant_id == MenuItem.tenant_id, Category.id == MenuItem.category_id))
        .outerjoin(
            p_tier,
            and_(
                p_tier.tenant_id == MenuItem.tenant_id,
                p_tier.menu_item_id == MenuItem.id,
                p_tier.price_tier == ctx.price_tier,
            ),
        )
        .outerjoin(
            p_default,
            and_(
                p_default.tenant_id == MenuItem.tenant_id,
                p_default.menu_item_id == MenuItem.id,
                p_default.price_tier == DEFAULT_PRICE_TIER,
            ),
        )
        .outerjoin(
            MenuItemMeta,
            and_(MenuItemMeta.tenant_id == MenuItem.tenant_id, MenuItemMeta.menu_item_id == MenuItem.id),
        )
        .where(*_visit_lines(ctx))
        .order_by(CartItem.created_at, CartItem.id)
    )
    lines: list[CartLine] = []
    for row in (await session.execute(statement)).all():
        if row.is_hidden or row.price is None:
            status, unit_price = CartLineStatus.NOT_IN_MENU, None
        else:
            status = CartLineStatus.OK if row.is_available else CartLineStatus.UNAVAILABLE
            unit_price = row.price
        lines.append(
            CartLine(
                id=row.id,
                menu_item_id=row.menu_item_id,
                pos_name=row.pos_name,
                name=menu.localized_text(ctx.lang, row.name_az, row.name_ru, fallback_other=False) or row.pos_name,
                qty=row.qty,
                comment=row.comment,
                status=status,
                unit_price=unit_price,
                price_at_add=row.price_at_add,
            )
        )
    return lines


def cart_total(lines: Sequence[CartLine]) -> Decimal:
    """Сумма строк ``ok`` без ограничения ``MONEY_MAX``: предел суммы заказа проверяет ``orders`` (ADR-12.5)."""
    return sum((line.line_total for line in _ok_lines(lines) if line.line_total is not None), _ZERO)


def cart_item_count(lines: Sequence[CartLine]) -> int:
    """Сумма ``qty`` строк ``ok``."""
    return sum(line.qty for line in _ok_lines(lines))


def cart_version(currency: str, lines: Sequence[CartLine]) -> str:
    """Отпечаток состава и цен корзины (ADR-12.2): 32 hex-символа sha256. Не секрет и не подпись.

    Входят валюта и у каждой строки ``id``, позиция, ``qty``, комментарий, статус и текущая цена; порядок
    строк не важен. Имени нет (у телефонов одного стола разный язык), ``price_changed`` тоже: сумму он не
    меняет. Новое поле корзины, влияющее на сумму или состав, обязано войти в версию (DEC-021)."""
    payload = {
        "currency": currency,
        "lines": [
            [
                str(line.id),
                str(line.menu_item_id),
                line.qty,
                line.comment,
                line.status.value,
                None if line.unit_price is None else format_money(line.unit_price),
            ]
            for line in sorted(lines, key=lambda line: line.id)
        ],
    }
    raw = json.dumps(payload, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")
    return hashlib.sha256(raw).hexdigest()[:CART_VERSION_LENGTH]


def build_cart(currency: str, lines: Sequence[CartLine]) -> GuestCartOut:
    """Корзина для ответа из сырых строк: ``total``/``item_count`` — по строкам ``ok``, ``price_changed =
    unit_price != price_at_add``, ``version`` — ``cart_version``. Сумма больше ``MONEY_MAX`` не
    сериализуется (DEC-020)."""
    return GuestCartOut(
        version=cart_version(currency, lines),
        currency=currency,
        lines=[
            GuestCartLineOut(
                id=line.id,
                menu_item_id=line.menu_item_id,
                name=line.name,
                qty=line.qty,
                comment=line.comment,
                status=line.status,
                unit_price=line.unit_price,
                line_total=line.line_total,
                price_changed=line.unit_price is not None and line.unit_price != line.price_at_add,
            )
            for line in lines
        ],
        total=cart_total(lines),
        item_count=cart_item_count(lines),
        has_unavailable=has_unavailable(lines),
    )


def has_unavailable(lines: Sequence[CartLine]) -> bool:
    """Есть строки ``unavailable``/``not_in_menu``: заказ с ними не отправится."""
    return any(line.status is not CartLineStatus.OK for line in lines)


async def delete_visit_lines(session: AsyncSession, ctx: GuestContext) -> None:
    """Удаление всех строк корзины визита (``clear_cart``, отправка заказа #12). Вызывается под
    ``lock_open_visit``; коммитит вызывающий."""
    await session.execute(delete(CartItem).where(*_visit_lines(ctx)))


async def _load_cart(session: AsyncSession, ctx: GuestContext) -> GuestCartOut:
    """Корзина визита одним SELECT: ``load_cart_lines`` → ``build_cart``."""
    return build_cart(ctx.currency, await load_cart_lines(session, ctx))


def _ok_lines(lines: Sequence[CartLine]) -> Iterator[CartLine]:
    return (line for line in lines if line.status is CartLineStatus.OK)


def _visit_lines(ctx: GuestContext) -> tuple[Any, ...]:
    """Условие «строки корзины визита гостя»: ``tenant_id`` и ``visit_id`` из контекста (NFR-4)."""
    return (CartItem.tenant_id == ctx.tenant_id, CartItem.visit_id == ctx.visit_id)


def _check_comment(comment: str, limits: CartLimits) -> None:
    if len(comment) > limits.comment_max:
        raise CartCommentTooLongError


def _check_qty(qty: int, limits: CartLimits) -> None:
    if qty > limits.max_qty:
        raise CartQtyLimitError


async def _current_price(
    session: AsyncSession, ctx: GuestContext, menu_item_id: uuid.UUID, *, growing: bool
) -> Decimal | None:
    """Цена для ``price_at_add`` при правке строки (ADR-10.2, ADR-10.3).

    Рост ``qty`` — только для видимой позиции не из стоп-листа: иначе ``MenuItemUnavailableError``
    (строка существует, поэтому не 404). Без роста — текущая цена видимой позиции (в том числе из
    стоп-листа) или ``None``, если позиция скрыта или без цены: запомненная цена остаётся прежней."""
    try:
        item = await menu.resolve_orderable_item(session, ctx, menu_item_id, require_available=growing)
    except MenuItemNotFoundError:
        if growing:
            raise MenuItemUnavailableError from None
        return None
    return item.price


async def _mutate(session: AsyncSession, ctx: GuestContext, change: Callable[[], Awaitable[None]]) -> GuestCartOut:
    """Общая транзакция мутации (ADR-10.4): ``lock_open_visit`` → ``change`` → ``touch_visit`` →
    ``_load_cart`` → ``COMMIT``; исключение — ``ROLLBACK`` (блокировка визита снимается сразу; отмену
    задачи откатывает закрытие сессии)."""
    try:
        await lock_open_visit(session, ctx)
        await change()
        await visits.touch_visit(session, tenant_id=ctx.tenant_id, visit_id=ctx.visit_id)
        cart = await _load_cart(session, ctx)
    except Exception:
        await session.rollback()
        raise
    await session.commit()
    return cart


__all__ = [
    "CART_VERSION_LENGTH",
    "CartLimits",
    "CartLine",
    "add_item",
    "build_cart",
    "cart_item_count",
    "cart_total",
    "cart_version",
    "clear_cart",
    "delete_visit_lines",
    "get_cart",
    "has_unavailable",
    "load_cart_lines",
    "lock_open_visit",
    "normalize_comment",
    "remove_line",
    "update_line",
]
