# Story #10: API меню и корзины для гостя (stories #88–#101)

*Каждый агент дописывает свой раздел — не перезаписывает чужие.*

**Spec:** docs/specs/feature-10-guest-menu-cart.md · **Arch:** docs/arch/feature-10-guest-menu-cart.md (ADR-10.1…10.6)

---

## 📋 Задача (analyst)

**AC:** 14 stories, по одному G/W/T (AC-1…AC-14 spec). Ключевые:
- #88 — Given стол `vip`, у позиции цены default/vip When `GET /api/guest/v1/menu` Then цена по тарифу, без цены тарифа — `default`, без `price_tier`/`external_id`.
- #90 — Given строка супа qty 1 When `POST /cart/items` qty 2 Then одна строка qty 3, полная корзина, `last_activity_at` обновлён.
- #96 — Given цена изменилась / стоп-лист / скрыта When `GET /cart` Then статусы `ok`/`unavailable`/`not_in_menu`, `price_changed`, `total` только по `ok`.
- #100 — `search_menu(..., for_ai=True)` без HTTP: `visible_to_ai=false`, непроверенные аллергены при фильтре, цена выше `max_price` исключены.

**Роли:** гость (сессия #9), ИИ-официант #11 (сервис без HTTP), админ — косвенно (стоп-лист, флаги, лимиты в env).

**Ограничения (вне scope):** tools Claude и промпт (#11); `POST /orders`, INT-3, запрет отправки при `has_unavailable` (#12); экран (#13); `/media/*` (#28); лимиты в `tenants.settings` (#21/#29); общий IP-лимит (#26); живое обновление корзины (Q-2).

**Зависимости:** #9 (влит), #7, #8. Внутри: #88 → (#89, #90) → (#91, #92, #94, #96, #98, #100, #101) → (#93, #95, #97, #99).

**Открытые вопросы к пользователю:** Q-1 (лимиты env vs настройки заведения + значения по умолчанию), Q-2 (живая синхронизация корзины), Q-4 (регистр комментария), Q-6 (`visible_to_ai` в корзине), Q-8 (строки стоп-листа в корзине — не удалять автоматически).

## 🏗️ Архитектура (architect; раздел восстановлен analysis-lead на G2)

**ADR:** 10.1 — сервисы `app/guest/menu.py`, `app/guest/cart.py` с `GuestContext` (перенесён в `app/guest/context.py`, реэкспорт в `app/api/guest_auth.py`) — одни функции для HTTP и ИИ #11 (DEC-017); 10.2 — цена `COALESCE(тариф стола, default)` в запросе, итог корзины по текущему меню, `price_changed`; 10.3 — скрытое → 404, стоп-лист виден с `is_available:false`, добавление → 409, рост qty строки скрытой/стоп-листа → 409; 10.4 — `SELECT … FOR UPDATE` строки открытого визита + UPSERT по `UNIQUE (tenant_id, visit_id, menu_item_id, comment)`; 10.5 — лимиты `GUEST_CART_*` (env), rate-limit мутаций по столу через `RateLimiter`, fail-open; 10.6 — `GET /menu` краткими карточками, описание/аллергены в `GET /menu/items/{id}`.
**Миграции нет.** API: `/api/guest/v1/menu`, `/menu/items/{id}`, `/cart`, `/cart/items`, `/cart/items/{line_id}` (GuestRoute, no-store).
**Стабы:** app/guest/{context,menu,cart,errors}.py, app/schemas/guest_menu.py (схемы полностью), app/api/{guest_menu,rate_limits,errors}.py, core/config.py, .env.example, tests/test_import_boundaries.py, frontend/src/api/{types,client}.ts. Роутер в main.py не подключён — задача developer; вход #9 перевести на `rate_limits.check_rate_limit`. GZipMiddleware не добавлен (Q-3).
