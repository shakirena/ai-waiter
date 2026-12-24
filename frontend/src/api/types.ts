// Типы ответов API. Соответствуют Pydantic-схемам backend: app/api/health.py (health),
// app/schemas/guest.py (вход гостя, #9), app/schemas/guest_menu.py (меню и корзина, #10).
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
  | "cart_comment_too_long";

// Тело ошибки /api/*: {"detail": {"code": "..."}}. 422 валидации тела — {"detail": [...]}.
export interface ApiErrorBody {
  detail: { code: ApiErrorCode };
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
