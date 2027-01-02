// Типы ответов API. Соответствуют Pydantic-схемам backend: app/api/health.py (health),
// app/schemas/guest.py (вход гостя, #9), app/schemas/guest_menu.py (меню и корзина, #10),
// app/schemas/guest_orders.py (отправка заказа, #12), app/schemas/guest_chat.py (чат, #11).
// Соглашения API: деньги — строка "12.50", время — ISO 8601 с зоной.

export type AppMode = "single" | "scaled";

export interface HealthResponse {
  status: "ok";
  mode: AppMode;
  version: string;
}

export type CheckStatus = "ok" | "fail" | "skipped";

export interface ReadinessResponse {
  status: "ready" | "not_ready";
  checks: Record<"database" | "redis", CheckStatus>;
}

// --- Гостевой API /api/guest/v1 (#9, docs/arch/feature-9-guest-qr-entry.md, backend/app/schemas/guest.py)

export type GuestLang = "az" | "ru";

export type TableType = "table" | "cabin";

export interface GuestTenant {
  name: string;
  languages: GuestLang[];
  default_lang: GuestLang;
  currency: string;
}

export interface GuestTable {
  name: string;
  type: TableType;
}

export interface GuestVisit {
  id: string;
  opened_at: string;
}

export interface GuestSessionResponse {
  tenant: GuestTenant;
  table: GuestTable;
  visit: GuestVisit;
  lang: GuestLang;
}

export interface GuestEntryResponse extends Omit<
  GuestSessionResponse,
  "visit"
> {
  visit: GuestVisit & { is_new: boolean };
}

// Коды ошибок API (ADR-9.6); текст фронтенд локализует по коду.
export type ApiErrorCode =
  | "qr_invalid"
  | "table_inactive"
  | "rate_limited"
  | "try_again"
  | "guest_session_required"
  | "guest_session_invalid"
  | "visit_closed"
  | "lang_not_supported"
  // меню и корзина (#10, ADR-10.3, ADR-10.5)
  | "menu_item_not_found"
  | "menu_item_unavailable"
  | "cart_item_not_found"
  | "cart_qty_limit"
  | "cart_lines_limit"
  | "cart_comment_too_long"
  // отправка заказа (#12)
  | "cart_empty"
  | "cart_has_unavailable"
  | "cart_changed"
  | "idempotency_key_conflict"
  | "order_total_limit"
  // чат с ИИ (#11): отказ до начала потока; коды события error — ChatTurnErrorCode
  | "chat_unavailable"
  | "chat_message_empty"
  | "chat_message_too_long"
  | "chat_message_conflict"
  | "chat_busy"
  | "chat_limit_reached";

// Тело ошибки /api/*: {"detail": {"code": "..."}}. 422 валидации тела — {"detail": [...]}.
export interface ApiErrorBody {
  detail: { code: ApiErrorCode };
}

// Отказы POST /orders с актуальной корзиной: {"detail": {"code": "...", "cart": {...}}} (DEC-022).
export type CartErrorCode = Extract<
  ApiErrorCode,
  "cart_empty" | "cart_has_unavailable" | "cart_changed"
>;

export interface CartErrorBody {
  detail: { code: CartErrorCode; cart: GuestCart };
}

// --- Меню и корзина гостя /api/guest/v1 (#10, docs/arch/feature-10-guest-menu-cart.md,
// backend/app/schemas/guest_menu.py). Деньги — строка "12.50"; итоги считает сервер.

export type WeightUnit = "g" | "ml";

export interface GuestWeight {
  amount: string; // "250", "0.5" — строка без лишних нулей
  unit: WeightUnit;
}

export interface GuestAllergen {
  code: string;
  name: string;
}

// Краткая карточка позиции в списке меню.
export interface GuestMenuItem {
  id: string;
  name: string;
  price: string;
  is_available: boolean; // false — стоп-лист: показать, но не давать добавить
  photo_url: string | null;
  weight: GuestWeight | null;
  tags: string[];
  spice_level: number | null; // 0…3
  has_description: boolean;
}

export interface GuestCategory {
  id: string;
  name: string;
  items: GuestMenuItem[];
}

export interface GuestMenuResponse {
  currency: string;
  lang: GuestLang;
  categories: GuestCategory[];
}

// Карточка позиции GET /menu/items/{id}. allergens — только при allergens_verified (иначе null = «неизвестно»).
export interface GuestDish extends GuestMenuItem {
  category_id: string;
  description: string | null;
  ingredients: string | null;
  prep_minutes: number | null;
  allergens_verified: boolean;
  allergens: GuestAllergen[] | null;
}

export type CartLineStatus = "ok" | "unavailable" | "not_in_menu";

export interface GuestCartLine {
  id: string;
  menu_item_id: string;
  name: string;
  qty: number;
  comment: string;
  status: CartLineStatus;
  unit_price: string | null; // null при not_in_menu
  line_total: string | null; // null при not_in_menu
  price_changed: boolean;
}

export interface GuestCart {
  version: string; // отпечаток состава и цен — cart_version отправки заказа (#12)
  currency: string;
  lines: GuestCartLine[];
  total: string; // по строкам со status = "ok"
  item_count: number;
  has_unavailable: boolean;
}

export interface CartAddBody {
  menu_item_id: string;
  qty?: number; // 1…99, по умолчанию 1
  comment?: string; // до 200 символов
}

// Хотя бы одно поле; qty — новое количество (не дельта).
export type CartUpdateBody =
  { qty: number; comment?: string } | { qty?: number; comment: string };

// --- Отправка заказа POST /api/guest/v1/orders (#12, docs/arch/feature-12-place-order.md,
// backend/app/schemas/guest_orders.py)

export interface OrderSubmitBody {
  idempotency_key: string; // UUID: один на экран итога, тот же при повторах до 200/201
  cart_version: string; // version корзины, показанной гостю
}

export type OrderStatus =
  | "submitted"
  | "edited"
  | "confirmed"
  | "rejected"
  | "escalated"
  | "sent_to_pos"
  | "in_pos"
  | "pos_failed";

export interface GuestOrderItem {
  id: string;
  menu_item_id: string;
  name: string;
  qty: number;
  comment: string;
  unit_price: string;
  line_total: string;
}

export interface GuestOrder {
  id: string;
  status: OrderStatus;
  currency: string;
  total: string;
  item_count: number;
  created_at: string; // ISO 8601 с зоной
  items: GuestOrderItem[];
}

// --- Чат с ИИ /api/guest/v1/chat/messages (#11, docs/arch/feature-11-ai-chat.md,
// backend/app/schemas/guest_chat.py)

export interface ChatMessageBody {
  message_id: string; // UUID клиента: тот же при повторе, новый для новой попытки
  text: string;
}

export type ChatTurnErrorCode =
  | "chat_unavailable"
  | "chat_failed"
  | "chat_refused"
  | "chat_interrupted"
  | "visit_closed";

export interface ChatMessage {
  id: string; // у бота — answer_id события done
  message_id: string | null; // message_id клиента у сообщений гостя, null у бота
  role: "guest" | "assistant";
  text: string;
  created_at: string; // ISO 8601 с зоной
  status: "done" | "running" | "failed"; // у бота всегда done
  error_code: ChatTurnErrorCode | null;
}

// Общий диалог всех телефонов стола.
export interface ChatHistory {
  available: boolean;
  busy: boolean;
  messages: ChatMessage[];
}

// События потока POST. done или error — ровно одно и последнее; неизвестные события клиент пропускает.
export type ChatEvent =
  | { event: "start"; data: { message_id: string; replayed: boolean } }
  | { event: "status"; data: { kind: "thinking" | "menu" | "cart" | "staff" } }
  | { event: "delta"; data: { text: string } }
  | { event: "reset"; data: Record<string, never> } // убрать показанный текст текущего ответа
  | { event: "cart"; data: { cart: GuestCart } }
  | {
      event: "hint"; // система ничего не отправила: экран показывает, что сделать
      data: {
        kind: "call_waiter" | "review";
        reason: "call" | "bill" | "help" | null;
        sent: false;
      };
    }
  | { event: "done"; data: { message_id: string; answer_id: string; truncated: boolean } }
  | { event: "error"; data: { code: ChatTurnErrorCode; retryable: boolean; cart_changed: boolean } };
