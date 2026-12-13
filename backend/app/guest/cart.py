"""Корзина визита гостя (#10, ADR-10.2, ADR-10.4, ADR-10.5).

Корзина — строки ``cart_items`` открытого визита; она общая для всех устройств стола и функций ИИ #11.
Модуль пишет только ``cart_items`` (и ``visits.last_activity_at`` через ``touch_visit``): функции отправки
заказа здесь нет, импорт ``app.models.order`` запрещён (``tests/test_import_boundaries.py``).

Мутация — одна транзакция (DEC-007, коммитит сервис):

1. ``lock_open_visit`` — ``SELECT … FOR UPDATE`` строки визита со ``status = 'open'``; нет — ``VisitClosedError``;
2. проверки лимитов ``ctx.cart_limits`` (``CartLimits`` из настроек заведения, DEC-018) и запись
   (UPSERT по ``UNIQUE (tenant_id, visit_id, menu_item_id, comment)``);
3. ``visits.touch_visit`` (автозакрытие #23);
4. ``_load_cart`` — корзина в той же транзакции, затем ``COMMIT``.

Итоги считаются по текущему меню и тарифу стола; ``price_at_add``/``price_tier`` обновляются при
добавлении и любой правке строки гостем (ADR-10.2). Внутри транзакции — только короткие запросы,
без вызовов ИИ и внешних систем (риск R-2 arch).
"""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.guest.context import GuestContext
from app.guest.limits import CartLimits
from app.schemas.guest_menu import GuestCartOut


def normalize_comment(raw: str) -> str:
    """Нормализация комментария — ключ слияния строк (ADR-10.5, AI-3): Unicode NFC; удаление управляющих
    символов (категория Cc) и символов форматирования (Cf, в том числе bidi); любые пробельные
    последовательности — один пробел; ``strip``. Регистр не меняется (решение владельца по вопросу 4 arch, DEC-018).
    Пустой результат — ``""``."""
    raise NotImplementedError


async def lock_open_visit(session: AsyncSession, ctx: GuestContext) -> None:
    """``SELECT id FROM visits WHERE tenant_id = ctx.tenant_id AND id = ctx.visit_id AND status = 'open'
    FOR UPDATE`` (ADR-10.4). Нет строки — ``VisitClosedError``. Используют мутации корзины и
    оформление заказа #12 (та же блокировка перед чтением корзины)."""
    raise NotImplementedError


async def get_cart(session: AsyncSession, ctx: GuestContext) -> GuestCartOut:
    """Корзина визита без блокировки и без продления визита (``GET /cart``, функция ИИ ``cart_view``)."""
    raise NotImplementedError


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
    raise NotImplementedError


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
    строка удаляется. ``price_at_add``/``price_tier`` обновляются до текущей цены, если позиция видима."""
    raise NotImplementedError


async def remove_line(session: AsyncSession, ctx: GuestContext, line_id: uuid.UUID) -> GuestCartOut:
    """Удаление строки под ``lock_open_visit``; идемпотентно — строки нет, вернуть текущую корзину."""
    raise NotImplementedError


async def clear_cart(session: AsyncSession, ctx: GuestContext) -> GuestCartOut:
    """Удаление всех строк визита под ``lock_open_visit``; ответ — пустая корзина."""
    raise NotImplementedError


async def _load_cart(session: AsyncSession, ctx: GuestContext) -> GuestCartOut:
    """Один SELECT: ``cart_items`` ⟕ ``menu_items`` ⟕ ``categories`` ⟕ цена по тарифу ⟕ цена ``default``
    ⟕ ``menu_item_meta`` по ``(tenant_id, visit_id)``, ``ORDER BY created_at, id``. Статус строки:
    невидима или без цены — ``not_in_menu``, стоп-лист — ``unavailable``, иначе ``ok``; ``price_changed =
    unit_price != price_at_add``; ``total``/``item_count`` — по строкам ``ok``."""
    raise NotImplementedError


__all__ = [
    "CartLimits",
    "add_item",
    "clear_cart",
    "get_cart",
    "lock_open_visit",
    "normalize_comment",
    "remove_line",
    "update_line",
]
