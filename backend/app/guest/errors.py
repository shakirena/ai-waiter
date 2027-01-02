"""Доменные исключения гостя (#9, #10, #11, #12). HTTP-коды и тело ошибки назначают ``app/api/guest.py`` (ADR-9.6),
``app/api/guest_menu.py`` (ADR-10.1), ``app/api/guest_orders.py`` (#12) и ``app/api/guest_chat.py`` (#11);
функции ИИ #11 переводят ошибки меню и корзины в ``tool_result`` с ``is_error``.

В текстах исключений нет токена, cookie, названий заведения и стола: они не должны попасть в лог
или ответ. Соответствие исключение → ответ API:

| Исключение | Ответ |
|---|---|
| ``QrInvalidError`` | 404 ``qr_invalid`` (неизвестный, перевыпущенный, неверный по формату, демо в prod) |
| ``TableInactiveError`` | 403 ``table_inactive`` |
| ``VisitOpenConflictError`` | 503 ``try_again`` |
| ``GuestSessionInvalidError`` | 401 ``guest_session_invalid`` |
| ``VisitClosedError`` | 401 ``visit_closed`` |
| ``LangNotSupportedError`` | 422 ``lang_not_supported`` |
| ``TableNotFoundError`` | — (вызывающий #27 решает сам; гостевой API её не получает) |
| ``MenuItemNotFoundError`` | 404 ``menu_item_not_found`` (#10, ADR-10.3) |
| ``MenuItemUnavailableError`` | 409 ``menu_item_unavailable`` |
| ``CartLineNotFoundError`` | 404 ``cart_item_not_found`` |
| ``CartQtyLimitError`` | 422 ``cart_qty_limit`` |
| ``CartLinesLimitError`` | 422 ``cart_lines_limit`` |
| ``CartCommentTooLongError`` | 422 ``cart_comment_too_long`` |
| ``CartEmptyError`` | 409 ``cart_empty`` + ``cart`` (#12) |
| ``CartHasUnavailableError`` | 409 ``cart_has_unavailable`` + ``cart`` |
| ``CartChangedError`` | 409 ``cart_changed`` + ``cart`` |
| ``IdempotencyKeyConflictError`` | 409 ``idempotency_key_conflict`` |
| ``OrderTotalLimitError`` | 422 ``order_total_limit`` |
| ``ChatMessageEmptyError`` | 422 ``chat_message_empty`` (#11) |
| ``ChatMessageTooLongError`` | 422 ``chat_message_too_long`` |
| ``ChatMessageConflictError`` | 409 ``chat_message_conflict`` |
| ``ChatBusyError`` | 409 ``chat_busy`` |
| ``ChatLimitReachedError`` | 429 ``chat_limit_reached`` без ``Retry-After`` |
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.schemas.guest_menu import GuestCartOut


class GuestError(Exception):
    """Базовое исключение сервисов гостя."""


class QrInvalidError(GuestError):
    """Токен не найден, не соответствует ``QR_TOKEN_PATTERN`` или (при ``reject_demo``) принадлежит
    ``DEMO_TENANT_ID``. Причины снаружи неразличимы (ADR-9.6, FR-3/FR-4 spec)."""


class TableInactiveError(GuestError):
    """Токен найден, но ``tables.is_active = false`` (ADR-9.6)."""


class VisitOpenConflictError(GuestError):
    """Визит не удалось ни найти, ни открыть за ``OPEN_VISIT_ATTEMPTS`` попыток (ADR-9.3; практически недостижимо)."""


class TableNotFoundError(GuestError):
    """Перевыпуск токена: стола с таким ``tenant_id``/``id`` нет (ADR-9.5)."""


class GuestSessionInvalidError(GuestError):
    """Сессия подписана верно, но больше не действует: визит не найден по ``tid``/``vid``/``tbl``,
    токен стола перевыпущен (``tia``), стол отключён, демо-заведение в prod (ADR-9.2, spec FR-6)."""


class VisitClosedError(GuestError):
    """Визит сессии закрыт (FR-14a): официант, касса или таймаут (ADR-9.2)."""


class LangNotSupportedError(GuestError):
    """Язык допустим (``Lang``), но не входит в ``tenants.languages`` (ADR-9.4)."""


# ---------------------------------------------------------------- меню и корзина (#10)


class MenuItemNotFoundError(GuestError):
    """Позиции нет у гостя: не существует, другого заведения, скрыта (``is_hidden`` позиции или
    категории), без цены ни по тарифу стола, ни по ``default``; при ``for_ai`` — ещё и
    ``visible_to_ai = false``. Причины снаружи неразличимы (ADR-10.3, NFR-4)."""


class MenuItemUnavailableError(GuestError):
    """Позиция в стоп-листе (``is_available = false``): добавить или увеличить количество нельзя (ADR-10.3)."""


class CartLineNotFoundError(GuestError):
    """Строки корзины нет в визите гостя (удалена, слита, чужой визит или заведение) (ADR-10.3)."""


class CartQtyLimitError(GuestError):
    """Количество строки после операции больше ``CartLimits.max_qty`` (ADR-10.4, ADR-10.5)."""


class CartLinesLimitError(GuestError):
    """Новая строка превысила бы ``CartLimits.max_lines`` строк в корзине визита (ADR-10.5)."""


class CartCommentTooLongError(GuestError):
    """Комментарий после нормализации длиннее ``CartLimits.comment_max`` (ADR-10.5)."""


# ---------------------------------------------------------------- отправка заказа (#12)


class OrderCartError(GuestError):
    """Заказ не создан из-за состояния корзины; ``cart`` — актуальная корзина для тела 409 (ADR-12.3).

    Корзина содержит комментарии гостя, поэтому в аргументы (текст) исключения и в лог не попадает."""

    def __init__(self, cart: GuestCartOut) -> None:
        super().__init__()
        self.cart = cart


class CartEmptyError(OrderCartError):
    """В корзине визита нет строк, в том числе когда её уже отправил другой телефон стола."""


class CartHasUnavailableError(OrderCartError):
    """Есть строки ``unavailable``/``not_in_menu``: частичный заказ не создаётся, строки не удаляются."""


class CartChangedError(OrderCartError):
    """``cart_version`` не совпала: гость видел другую корзину или сумму (INT-3, ADR-12.2)."""


class IdempotencyKeyConflictError(GuestError):
    """Ключ занят заказом другого визита этого заведения (ADR-12.1). Данных чужого заказа не несёт."""


class OrderTotalLimitError(GuestError):
    """Сумма заказа или строки больше ``MONEY_MAX`` (``NUMERIC(10,2)``). Корзины нет: её нельзя
    сериализовать (ADR-12.5)."""


# ---------------------------------------------------------------- чат с ИИ (#11)


class ChatMessageEmptyError(GuestError):
    """После нормализации в сообщении не осталось текста."""


class ChatMessageTooLongError(GuestError):
    """Сообщение после нормализации длиннее ``msg_max_chars`` заведения."""


class ChatMessageConflictError(GuestError):
    """``message_id`` уже занят в этом визите сообщением с другим текстом."""


class ChatBusyError(GuestError):
    """За столом уже выполняется ход диалога, в том числе этот же ``message_id``; очереди нет."""


class ChatLimitReachedError(GuestError):
    """Исчерпаны сообщения или бюджет ИИ на визит. Что именно — только в логе."""
