import type {
  ApiErrorCode,
  CartAddBody,
  CartErrorCode,
  CartUpdateBody,
  ChatEvent,
  ChatHistory,
  ChatMessageBody,
  GuestCart,
  GuestDish,
  GuestEntryResponse,
  GuestLang,
  GuestMenuResponse,
  GuestOrder,
  GuestSessionResponse,
  HealthResponse,
  OrderSubmitBody,
} from "./types";

// Все запросы — относительные пути (same-origin, ADR-3): без адресов и CORS.

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    message: string,
    // Код из тела {"detail": {"code": "..."}} (ADR-9.6, #9); null — тела с кодом нет (в т. ч. 422 валидации).
    public readonly code: ApiErrorCode | null = null,
    // Актуальная корзина из detail.cart: только коды CartErrorCode отправки заказа (#12, DEC-022).
    public readonly cart: GuestCart | null = null,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

// Известные коды ошибок API. Record по ApiErrorCode — компилятор требует перечислить все коды,
// поэтому новый код в types.ts без правки здесь не соберётся.
const KNOWN_ERROR_CODES: Record<ApiErrorCode, true> = {
  qr_invalid: true,
  table_inactive: true,
  rate_limited: true,
  try_again: true,
  guest_session_required: true,
  guest_session_invalid: true,
  visit_closed: true,
  lang_not_supported: true,
  menu_item_not_found: true,
  menu_item_unavailable: true,
  cart_item_not_found: true,
  cart_qty_limit: true,
  cart_lines_limit: true,
  cart_comment_too_long: true,
  cart_empty: true,
  cart_has_unavailable: true,
  cart_changed: true,
  idempotency_key_conflict: true,
  order_total_limit: true,
  chat_unavailable: true,
  chat_message_empty: true,
  chat_message_too_long: true,
  chat_message_conflict: true,
  chat_busy: true,
  chat_limit_reached: true,
};

function isApiErrorCode(value: unknown): value is ApiErrorCode {
  return typeof value === "string" && Object.hasOwn(KNOWN_ERROR_CODES, value);
}

// Коды, с которыми сервер всегда присылает detail.cart (DEC-022).
const CART_ERROR_CODES: Record<CartErrorCode, true> = {
  cart_empty: true,
  cart_has_unavailable: true,
  cart_changed: true,
};

function isJsonObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

interface ErrorDetail {
  code: ApiErrorCode | null;
  cart: GuestCart | null;
}

/** Код (DEC-015) и корзина (DEC-022) из тела `{"detail": {"code": "...", "cart": {...}}}`; чего нет — null. */
async function readErrorDetail(response: Response): Promise<ErrorDetail> {
  const none: ErrorDetail = { code: null, cart: null };
  let body: unknown;
  try {
    body = await response.json();
  } catch {
    return none;
  }
  if (!isJsonObject(body) || !isJsonObject(body.detail)) return none;
  const { code, cart } = body.detail;
  if (!isApiErrorCode(code)) return none;
  const hasCart = Object.hasOwn(CART_ERROR_CODES, code) && isJsonObject(cart);
  return { code, cart: hasCart ? (cart as unknown as GuestCart) : null };
}

interface RequestOptions {
  body?: unknown;
  signal?: AbortSignal;
}

type HttpMethod = "GET" | "POST" | "PUT" | "PATCH" | "DELETE";

async function requestJson<T>(
  method: HttpMethod,
  path: string,
  options: RequestOptions = {},
): Promise<T> {
  const { body, signal } = options;
  const init: RequestInit = {
    method,
    headers: { Accept: "application/json" },
    signal,
  };
  if (body !== undefined) {
    // Изменяющие запросы гостя принимают только JSON-тело (NFR-5 spec #9).
    init.headers = {
      Accept: "application/json",
      "Content-Type": "application/json",
    };
    init.body = JSON.stringify(body);
  }
  const response = await fetch(path, init);
  if (!response.ok) {
    const { code, cart } = await readErrorDetail(response);
    throw new ApiError(
      response.status,
      `Запрос ${path} завершился с кодом ${response.status}`,
      code,
      cart,
    );
  }
  return (await response.json()) as T;
}

/** Liveness-проверка backend-а: `GET /health`. */
export function getHealth(signal?: AbortSignal): Promise<HealthResponse> {
  return requestJson<HealthResponse>("GET", "/health", { signal });
}

// --- Гостевой API /api/guest/v1 (#9). Cookie сессии HttpOnly ставит сервер (same-origin fetch
// отправляет её сам, credentials: "same-origin" по умолчанию). Ошибка — ApiError с code из тела.

/**
 * Вход по QR-токену: `POST /api/guest/v1/entry` с телом `{token, lang}` (ADR-9.1).
 * `lang` — явный выбор устройства из localStorage или null.
 */
export function enterTable(
  token: string,
  lang: GuestLang | null,
  signal?: AbortSignal,
): Promise<GuestEntryResponse> {
  return requestJson<GuestEntryResponse>("POST", "/api/guest/v1/entry", {
    body: { token, lang },
    signal,
  });
}

/** Данные действующей сессии: `GET /api/guest/v1/session` (401 — см. ApiError.code). */
export function getGuestSession(
  signal?: AbortSignal,
): Promise<GuestSessionResponse> {
  return requestJson<GuestSessionResponse>("GET", "/api/guest/v1/session", {
    signal,
  });
}

/** Смена языка устройства: `PUT /api/guest/v1/session/lang` с телом `{lang}` (ADR-9.4). */
export function setGuestLang(
  lang: GuestLang,
  signal?: AbortSignal,
): Promise<GuestSessionResponse> {
  return requestJson<GuestSessionResponse>(
    "PUT",
    "/api/guest/v1/session/lang",
    { body: { lang }, signal },
  );
}

// --- Меню и корзина гостя /api/guest/v1 (#10). Мутации корзины возвращают всю корзину;
// 401 visit_closed — визит закрыт, тихий повторный вход не делается (#9).

const GUEST_API = "/api/guest/v1";

/** Меню по категориям с ценами по тарифу стола: `GET /api/guest/v1/menu`. */
export function getMenu(signal?: AbortSignal): Promise<GuestMenuResponse> {
  return requestJson<GuestMenuResponse>("GET", `${GUEST_API}/menu`, { signal });
}

/** Карточка позиции: `GET /api/guest/v1/menu/items/{itemId}` (404 menu_item_not_found). */
export function getDish(
  itemId: string,
  signal?: AbortSignal,
): Promise<GuestDish> {
  return requestJson<GuestDish>(
    "GET",
    `${GUEST_API}/menu/items/${encodeURIComponent(itemId)}`,
    { signal },
  );
}

/** Корзина визита: `GET /api/guest/v1/cart`. */
export function getCart(signal?: AbortSignal): Promise<GuestCart> {
  return requestJson<GuestCart>("GET", `${GUEST_API}/cart`, { signal });
}

/** Добавить позицию: `POST /api/guest/v1/cart/items` (409 menu_item_unavailable, 422 cart_*). */
export function addCartItem(
  body: CartAddBody,
  signal?: AbortSignal,
): Promise<GuestCart> {
  return requestJson<GuestCart>("POST", `${GUEST_API}/cart/items`, {
    body,
    signal,
  });
}

/** Изменить строку: `PATCH /api/guest/v1/cart/items/{lineId}` (404 cart_item_not_found). */
export function updateCartLine(
  lineId: string,
  body: CartUpdateBody,
  signal?: AbortSignal,
): Promise<GuestCart> {
  return requestJson<GuestCart>(
    "PATCH",
    `${GUEST_API}/cart/items/${encodeURIComponent(lineId)}`,
    { body, signal },
  );
}

/** Удалить строку: `DELETE /api/guest/v1/cart/items/{lineId}` (повторное удаление — 200). */
export function removeCartLine(
  lineId: string,
  signal?: AbortSignal,
): Promise<GuestCart> {
  return requestJson<GuestCart>(
    "DELETE",
    `${GUEST_API}/cart/items/${encodeURIComponent(lineId)}`,
    { signal },
  );
}

/** Очистить корзину: `DELETE /api/guest/v1/cart`. */
export function clearCart(signal?: AbortSignal): Promise<GuestCart> {
  return requestJson<GuestCart>("DELETE", `${GUEST_API}/cart`, { signal });
}

// --- Отправка заказа (#12)

/**
 * Отправить корзину официанту: `POST /api/guest/v1/orders`. Повтор с тем же `idempotency_key` возвращает
 * тот же заказ. 409 cart_empty | cart_has_unavailable | cart_changed — актуальная корзина в `ApiError.cart`.
 */
export function submitOrder(
  body: OrderSubmitBody,
  signal?: AbortSignal,
): Promise<GuestOrder> {
  return requestJson<GuestOrder>("POST", `${GUEST_API}/orders`, {
    body,
    signal,
  });
}

// --- Чат с ИИ (#11)

/** Поток чата закончился без `done` и `error`: ход на сервере продолжается, итог — в `getChatHistory`. */
export class ChatStreamInterruptedError extends Error {
  constructor() {
    super("Поток чата оборвался до завершающего события");
    this.name = "ChatStreamInterruptedError";
  }
}

/**
 * Сообщение ИИ-официанту: `POST /api/guest/v1/chat/messages`, ответ — события SSE поверх `fetch`
 * (`EventSource` не умеет POST). Отказ до потока — `ApiError`; поток без завершающего события —
 * `ChatStreamInterruptedError`. Отмена `signal` закрывает чтение, но не ход на сервере.
 */
export function sendChatMessage(
  body: ChatMessageBody,
  signal?: AbortSignal,
): AsyncGenerator<ChatEvent> {
  void body;
  void signal;
  throw new Error("not implemented");
}

/** Общий диалог стола: `GET /api/guest/v1/chat/messages`. Работает и при недоступном чате. */
export function getChatHistory(signal?: AbortSignal): Promise<ChatHistory> {
  void signal;
  throw new Error("not implemented");
}
