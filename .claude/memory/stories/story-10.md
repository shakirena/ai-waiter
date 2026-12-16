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

**Роли:** гость (сессия #9), ИИ-официант #11 (сервис без HTTP), админ — косвенно (стоп-лист, флаги, лимиты корзины в `tenants.settings["cart"]`).

**Ограничения (вне scope):** tools Claude и промпт (#11); `POST /orders`, INT-3, запрет отправки при `has_unavailable` (#12); экран (#13); `/media/*` (#28); правка лимитов корзины из админки (#21/#29); общий IP-лимит (#26); мгновенное обновление корзины на всех телефонах — #13 (Q-2).

**Зависимости:** #9 (влит), #7, #8. Внутри: #88 → (#89, #90) → (#91, #92, #94, #96, #98, #100, #101) → (#93, #95, #97, #99).

**Открытые вопросы к пользователю:** Q-1 (лимиты env vs настройки заведения + значения по умолчанию), Q-2 (живая синхронизация корзины), Q-4 (регистр комментария), Q-6 (`visible_to_ai` в корзине), Q-8 (строки стоп-листа в корзине — не удалять автоматически).

**Решения владельца (2026-12-13) — вопросы закрыты, spec обновлён (раздел «Решения владельца»):**
- Q-1: лимиты корзины — в настройках заведения `tenants.settings["cart"]` = `{"max_qty": 20, "max_lines": 30, "comment_max": 200, "rate_limit_per_min": 60}` (по умолчанию); env-переменных для лимитов нет. Проверка — `CartSettings` (app/schemas/tenant_settings.py); нет ключа — дефолт, невалидный ключ или `cart` не объект — дефолт + WARNING (tenant_id и имена ключей, без значений) — E-27…E-29. Лимиты — `GuestContext.cart_limits` (`CartLimits`, app/guest/limits.py), читаются в `current_guest` из уже загруженной строки tenants; сервисы корзины берут `ctx.cart_limits`, ИИ #11 — тот же контекст; изменение действует со следующего запроса (E-30). Rate-limit #98 — `rate_limit_per_min` за 60 с по столу. Правка из админки — #21/#29. AC-10/AC-11 — Given через `tenants.settings.cart.*`; тела #97, #98 обновлены.
- Q-2: в #10 экран перечитывает `GET /cart`; мгновенное обновление на всех телефонах стола — критерий #13 (EventBus, single и scaled; правки бота #11 тоже).
- Q-3: `GZipMiddleware(minimum_size=1024)` в `create_app` — #88 (уже в Technical Notes #88).
- Q-4 (регистр учитывается), Q-6, Q-7, Q-8 — по рекомендациям; Q-5 — `/media/*` в #28.
- Отступления от ТЗ приняты: описание блюда только в карточке; лимит по IP (NFR-4) — #26.

## 🏗️ Архитектура (architect; раздел восстановлен analysis-lead на G2)

**ADR:** 10.1 — сервисы `app/guest/menu.py`, `app/guest/cart.py` с `GuestContext` (перенесён в `app/guest/context.py`, реэкспорт в `app/api/guest_auth.py`) — одни функции для HTTP и ИИ #11 (DEC-017); 10.2 — цена `COALESCE(тариф стола, default)` в запросе, итог корзины по текущему меню, `price_changed`; 10.3 — скрытое → 404, стоп-лист виден с `is_available:false`, добавление → 409, рост qty строки скрытой/стоп-листа → 409; 10.4 — `SELECT … FOR UPDATE` строки открытого визита + UPSERT по `UNIQUE (tenant_id, visit_id, menu_item_id, comment)`; 10.5 — лимиты из `tenants.settings["cart"]` (`CartSettings`, `GuestContext.cart_limits`, DEC-018), rate-limit мутаций по столу через `RateLimiter`, fail-open; 10.6 — `GET /menu` краткими карточками, описание/аллергены в `GET /menu/items/{id}`.
**Миграции нет.** API: `/api/guest/v1/menu`, `/menu/items/{id}`, `/cart`, `/cart/items`, `/cart/items/{line_id}` (GuestRoute, no-store).
**Стабы:** app/guest/{context,menu,cart,errors}.py, app/schemas/guest_menu.py (схемы полностью), app/api/{guest_menu,rate_limits,errors}.py, core/config.py, .env.example, tests/test_import_boundaries.py, frontend/src/api/{types,client}.ts. Роутер в main.py не подключён — задача developer; вход #9 перевести на `rate_limits.check_rate_limit`. `current_guest` заполняет `cart_limits`; GZipMiddleware в `create_app` — в #10 (#88, DEC-018). Стабы лимитов: app/guest/limits.py, app/schemas/tenant_settings.py. Живое обновление корзины — #13 через EventBus (DEC-019).

---

## 💻 Реализация (developer)

**Branch:** feature/10-guest-menu-cart (коммиты 45a7b4e, e7a7172, 96854ae, f85afcd). Миграции нет, переменных окружения нет.
**Новые файлы:**
- backend/tests/test_guest_cart_limits.py, test_guest_cart_comment.py, test_guest_menu_helpers.py, test_guest_menu_api.py
- backend/tests/db/guest_menu_data.py (построители меню и `guest_ctx`), db/test_guest_menu.py, db/test_guest_cart.py

**Изменённые файлы (реализация стабов):**
- backend/app/guest/{limits,menu,cart}.py — разбор `tenants.settings["cart"]`; меню (один SELECT, `COALESCE(тариф, default)`, `for_ai`, поиск ILIKE с экранированием); корзина (`lock_open_visit` FOR UPDATE, UPSERT со слиянием, слияние по комментарию, статусы строк); общая транзакция мутации `_mutate` (lock → изменение → `touch_visit` → `_load_cart` → COMMIT, ошибка → ROLLBACK)
- backend/app/api/{guest_menu,rate_limits,guest,guest_auth}.py — 7 маршрутов, `domain_error`, rate-limit по столу; вход #9 через `check_rate_limit` (`_exception_chain_names` в guest.py — алиас для тестов #9); `current_guest` заполняет `cart_limits`
- backend/app/main.py — `include_router(guest_menu.router)`, `GZipMiddleware(minimum_size=1024)`
- backend/app/schemas/guest_menu.py (`__all__`), frontend/src/api/{client,types,client.test}.ts

**Решения реализации:** `qty` > `max_qty` в PATCH отклоняется всегда (в т. ч. уменьшение строки сверх сниженного лимита — E-30, вопрос в отчёте); правка без роста `qty` скрытой позиции не трогает `price_at_add`; `has_description` и `localized_text` считают строку из пробелов отсутствующей; позиция без цены — WARNING в `list_menu`/`get_dish`/`resolve_orderable_item`, в `search_menu` отсекается в SQL (из-за `limit`).
**Тесты db** требуют `TEST_DATABASE_URL` (в worktree нет `.env` — передавать переменной окружения).

**Build:** ruff OK · pytest 2214 passed, 3 skipped (Redis) · frontend lint/typecheck OK, vitest 156 passed, build OK

## 🔒 Security Review (2026-12-16)

- **Verdict:** PASS (`security:passed` на #10, #88–#101); комментарий https://github.com/shakirena/ai-waiter/issues/10#issuecomment-7760583137
- **Scope:** `git diff main...aac9e6b` — app/guest/{limits,menu,cart,context,errors}.py, app/api/{guest_menu,rate_limits,guest,guest_auth,errors}.py, app/main.py, app/schemas/{guest_menu,tenant_settings}.py, frontend/src/api/{client,types}.ts
- **Findings:** CRITICAL 0, HIGH 0, MEDIUM 0, LOW 2, INFO 3
- LOW: глобальный GZip — латентный BREACH для будущих ручек с секретами в теле (/staff, /integration); чтения меню/корзины без лимита (отложено в #26).
- INFO: лимит корзины на стол (по дизайну); элементы tags_all/exclude_allergens без max_length (учесть в #11); изменился текст INFO-лога отказа входа.
- Заметки: изоляция tenant/visit через `_visit_lines` и составные ключи; мутации под `FOR UPDATE` визита; ILIKE экранирован; аллергены только при `allergens_verified`; cookie SameSite=Strict.
