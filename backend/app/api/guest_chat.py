"""Чат гостя с ИИ ``/api/guest/v1/chat/messages`` (#11, ``docs/arch/feature-11-ai-chat.md``; ТЗ FR-4, NFR-1).

- ``POST`` — сообщение гостя, ответ — поток SSE;
- ``GET`` — общий диалог стола; работает и без ключа API.

Порядок отказов ``POST``: 401 сессии → 429 ``rate_limited`` → 422 тела → 503 ``chat_unavailable`` → 422
``chat_message_empty``/``chat_message_too_long`` → 401 ``visit_closed`` → 409 ``chat_message_conflict`` →
409 ``chat_busy`` → 429 ``chat_limit_reached``. После начала потока ошибки — только событие ``error``.

Стаб: роутер в ``create_app`` не подключён, маршрутов в приложении нет.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Annotated, Final

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import StreamingResponse

from app.ai.runner import ChatTurnRunner
from app.api.deps import SessionDep, get_rate_limiter
from app.api.errors import ApiErrorBody, ErrorCode
from app.api.guest import GuestRoute
from app.api.guest_auth import CurrentGuest, CurrentGuestView
from app.core.ratelimit import RateLimiter
from app.guest.chat import TurnOutcome
from app.guest.errors import (
    ChatBusyError,
    ChatLimitReachedError,
    ChatMessageConflictError,
    ChatMessageEmptyError,
    ChatMessageTooLongError,
    GuestError,
    VisitClosedError,
)
from app.schemas.guest_chat import ChatEvent, ChatHistoryResponse, ChatMessageRequest

router = APIRouter(prefix="/api/guest/v1", tags=["guest"], route_class=GuestRoute)

CHAT_RATE_SCOPE: Final = "guest_chat"
CHAT_RATE_WINDOW: Final = timedelta(hours=1)
SSE_PING_SEC: Final = 15.0
SSE_HEADERS: Final = {"Cache-Control": "no-store", "X-Accel-Buffering": "no"}

RateLimiterDep = Annotated[RateLimiter, Depends(get_rate_limiter)]

# Доменное исключение → (HTTP-статус, код ошибки); таблица — app/guest/errors.py.
DOMAIN_ERRORS: Final[dict[type[GuestError], tuple[int, ErrorCode]]] = {
    VisitClosedError: (status.HTTP_401_UNAUTHORIZED, ErrorCode.VISIT_CLOSED),
    ChatMessageEmptyError: (status.HTTP_422_UNPROCESSABLE_CONTENT, ErrorCode.CHAT_MESSAGE_EMPTY),
    ChatMessageTooLongError: (status.HTTP_422_UNPROCESSABLE_CONTENT, ErrorCode.CHAT_MESSAGE_TOO_LONG),
    ChatMessageConflictError: (status.HTTP_409_CONFLICT, ErrorCode.CHAT_MESSAGE_CONFLICT),
    ChatBusyError: (status.HTTP_409_CONFLICT, ErrorCode.CHAT_BUSY),
    ChatLimitReachedError: (status.HTTP_429_TOO_MANY_REQUESTS, ErrorCode.CHAT_LIMIT_REACHED),
}


def get_chat_runner(request: Request) -> ChatTurnRunner:
    """``request.app.state.chat_runner`` — его создаёт lifespan после ``start_container``."""
    raise NotImplementedError


ChatRunnerDep = Annotated[ChatTurnRunner, Depends(get_chat_runner)]


async def enforce_chat_rate_limit(guest: CurrentGuest, limiter: RateLimiterDep) -> None:
    """Сообщений со стола в час: ``rate_key(CHAT_RATE_SCOPE, "table", tenant_id, table_id)``, лимит —
    ``guest.chat_limits.msg_per_table_hour`` (0 — без лимита), окно ``CHAT_RATE_WINDOW``, fail-open.
    Повторы ``message_id`` тоже считаются."""
    raise NotImplementedError


def encode_event(event: ChatEvent) -> bytes:
    """``event: <имя>\\ndata: <JSON одной строкой>\\n\\n`` в UTF-8. Переводы строк внутри JSON экранированы."""
    raise NotImplementedError


def sse_body(events: AsyncIterator[ChatEvent]) -> AsyncIterator[bytes]:
    """События в байтах SSE; ``: ping`` каждые ``SSE_PING_SEC`` тишины. Исключений не бросает: заголовки уже
    отправлены, ``GuestRoute`` их не обработает."""
    raise NotImplementedError


def replay_events(outcome: TurnOutcome) -> AsyncIterator[ChatEvent]:
    """Повтор завершённого ``message_id`` без модели: ``start(replayed=true)``, затем ``delta`` со всем текстом и
    ``done`` либо ``error`` с сохранённым кодом. ``cart`` и ``hint`` не повторяются."""
    raise NotImplementedError


@router.post(
    "/chat/messages",
    response_class=StreamingResponse,
    description="Сообщение гостя ИИ-официанту; ответ — поток событий SSE.",
    dependencies=[Depends(enforce_chat_rate_limit)],
    # 422 не переопределяется моделью: иначе OpenAPI потеряет схему ошибки валидации тела (как #9, #10, #12);
    # 422 chat_message_* имеют тело ApiErrorBody.
    responses={
        status.HTTP_200_OK: {
            "content": {"text/event-stream": {}},
            "description": "start, status, delta, reset, cart, hint; последним — done или error",
        },
        status.HTTP_401_UNAUTHORIZED: {
            "model": ApiErrorBody,
            "description": "guest_session_required | guest_session_invalid | visit_closed",
        },
        status.HTTP_409_CONFLICT: {"model": ApiErrorBody, "description": "chat_busy | chat_message_conflict"},
        status.HTTP_429_TOO_MANY_REQUESTS: {
            "model": ApiErrorBody,
            "description": "rate_limited (+ Retry-After) | chat_limit_reached",
        },
        status.HTTP_503_SERVICE_UNAVAILABLE: {"model": ApiErrorBody, "description": "chat_unavailable | try_again"},
    },
)
async def send_chat_message(
    body: ChatMessageRequest,
    guest: CurrentGuest,
    view: CurrentGuestView,
    session: SessionDep,
    runner: ChatRunnerDep,
) -> StreamingResponse:
    """``chat.begin_turn`` → ``runner.start`` или ``replay_events`` → ``await session.close()`` → поток.

    ``runner.start`` идёт сразу за ``begin_turn``, без ``await`` между ними: отмена запроса в этой точке оставила бы
    ход ``running`` без задачи.

    Закрыть сессию обязательно здесь: FastAPI закрывает yield-зависимости после отправки всего потока, и
    соединение из пула было бы занято весь ответ (ADR-11.1). ``view`` нужен ради ``tenant.name``."""
    raise NotImplementedError


@router.get(
    "/chat/messages",
    response_model=ChatHistoryResponse,
    description="Общий диалог стола с ИИ-официантом: последние сообщения по порядку.",
    responses={
        status.HTTP_401_UNAUTHORIZED: {
            "model": ApiErrorBody,
            "description": "guest_session_required | guest_session_invalid | visit_closed",
        },
        status.HTTP_503_SERVICE_UNAVAILABLE: {"model": ApiErrorBody, "description": "try_again"},
    },
)
async def read_chat_history(guest: CurrentGuest, session: SessionDep, runner: ChatRunnerDep) -> ChatHistoryResponse:
    """``chat.list_history(session, guest, available=runner.available)``. Визит не продлевается."""
    raise NotImplementedError


__all__ = ["DOMAIN_ERRORS", "router"]
