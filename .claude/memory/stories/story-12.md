# Story #12: Оформление заказа — идемпотентность и перепроверка цены (stories #103–#114)

*Каждый агент дописывает свой раздел — не перезаписывает чужие.*

**Spec:** docs/specs/feature-12-place-order.md · **Arch:** docs/arch/feature-12-place-order.md (ADR-12.1…12.7)

---

## 📋 Задача (analyst)

**AC:** 12 stories, по одному G/W/T; FR-n ↔ AC-n ↔ story по порядку (#103 — FR-1/AC-1 … #114 — FR-12/AC-12). Ключевые:
- #103 — Given корзина на 22.00 и её `version` When `POST /api/guest/v1/orders` `{idempotency_key, cart_version}` Then 201, заказ `submitted` со снимками цен, событие `created`, корзина пуста. Поле `GuestCartOut.version` входит в эту story.
- #104 — Given заказ с ключом K создан, ответ потерян When повтор с K Then 200, тот же заказ, корзина не тронута.
- #105 — Given цена изменилась после показа итога When отправка со старой версией Then 409 `cart_changed` с новой корзиной, ничего не записано.
- #106 — Given получен `cart_changed` When тот же ключ + новая версия Then 201 по новой сумме.
- #107 `cart_has_unavailable`, #108 `cart_empty`, #109 дозаказ, #110 `order_total_limit`, #111 rate-limit, #112 чужой ключ, #113 без ИИ, #114 `submitOrder()`.

**Роли:** гость (сессия #9, любой телефон стола); официант — косвенно (получает `submitted`); ИИ #11 — отправить заказ не может.

**Ограничения (вне scope):** `GET /orders` и статус гостю (FR-9 ТЗ), экран итога, жизненный цикл ключа, `guest.cart_changed` — #13; лента и решения официанта — #14/#20/#21; касса — #17; эскалация — #23; общий IP-лимит — #26; `GET /cart` 500 при сумме сверх предела (DEC-020).

**Зависимости:** #10 (влит), #9, #7. Внутри: #103 → (#104, #105, #109, #110, #111, #113) → (#106, #107, #108, #112, #114).

**Вопросы владельцу (закрыты 2026-12-29, приняты все рекомендации):** Q-1 совпавшая версия = подтверждение (да); Q-2 `GET /orders` — в #13; Q-3 сумма сверх предела → 422 (да); Q-4 лимит отправки = лимит корзины, отдельный счётчик (да); Q-5 заказ с недоступной строкой отклоняется целиком (да).

## 🏗️ Архитектура (architect)

**Решения:** DEC-021 (ключ и версия корзины), DEC-022 (данные рядом с `code` в ошибке), DEC-023 (единственная точка создания заказа, события после COMMIT).

**Миграции нет:** `orders`, `order_items`, `order_events` (0004) и `cart_items` (0003) достаточны.

**API:** `POST /api/guest/v1/orders` `{idempotency_key, cart_version}` → 201 создан / 200 повтор. 409 `cart_empty` | `cart_has_unavailable` | `cart_changed` (с `detail.cart`), 409 `idempotency_key_conflict`, 422 `order_total_limit`, 401, 429, 503.

**Транзакция:** `lock_open_visit` → поиск ключа → один SELECT корзины с текущими ценами → пусто → предел суммы → недоступные → версия → INSERT `orders` `ON CONFLICT DO NOTHING` → `order_items`, `order_events` → удаление строк корзины → `touch_visit` → COMMIT. Предел проверяется по сырым строкам до `GuestCartOut`.

**Developer:**
- `cart.py`: разделить `_load_cart` на `load_cart_lines` (сырые `CartLine`), `cart_total`, `cart_version`, `build_cart`, `delete_visit_lines`; `app.models.order` не импортировать.
- `GuestCartOut.version: str` (обязательное) и `GuestCart.version` в TS; поправить `test_guest_menu_api.py::_cart`, `test_guest_menu_helpers.py`, `client.test.ts::cartBody`.
- Реализовать стабы `app/guest/orders.py`, `app/api/guest_orders.py` (убрать `noqa: F401`), `submitOrder` и заполнение `ApiError.cart`; роутер подключить в `create_app` последним шагом.
- В версии цену форматировать `format_money`; в лог не писать корзину, комментарии и ключ.
- Гонки с настоящим COMMIT: уборка через `TRUNCATE order_events, order_items, orders` (только тестовая БД).

**Требования к #13:** ключ один на экран итога, хранится до 200/201, затем новый; версия — только от показанной корзины, без автоповтора с версией из 409; публикация `guest.cart_changed` из роутера после COMMIT при `created = True`.

---

## 💻 Реализация (developer)

**Branch:** dev/12-place-order (от feature/12-place-order)

**Новые файлы:**
- backend/tests/test_guest_cart_version.py, backend/tests/test_guest_orders_api.py
- backend/tests/db/test_guest_orders.py (AC-1…AC-10, граничные случаи), backend/tests/db/test_guest_orders_races.py (гонки и AC-11 с настоящим COMMIT)

**Изменённые файлы:**
- backend/app/guest/cart.py — `CartLine`, `load_cart_lines`, `cart_total`, `cart_item_count`, `cart_version`, `build_cart`, `has_unavailable`, `delete_visit_lines`; поведение корзины #10 прежнее
- backend/app/guest/orders.py, backend/app/api/guest_orders.py — стабы реализованы; роутер подключён в backend/app/main.py
- backend/app/schemas/guest_menu.py — обязательное `GuestCartOut.version`
- backend/app/db/session.py — `hide_parameters=True` у движка
- frontend/src/api/client.ts, types.ts — `submitOrder`, `ApiError.cart`, `GuestCart.version`
- существующие тесты: `version` в test_guest_menu_api.py::_cart, test_guest_menu_helpers.py, client.test.ts::cartBody; новый тест в test_db_session.py

**Важно для следующих stories:**
- `hide_parameters=True` — вне списка arch: обрыв БД в середине `INSERT` писал в WARNING (`describe_error`) параметры запроса, то есть комментарии гостя и ключ. Теперь в тексте ошибок SQLAlchemy во всём приложении параметров нет.
- Ошибка целостности PostgreSQL может нести значения в `DETAIL` — это `hide_parameters` не скрывает; в отправке заказа такой путь закрыт `ON CONFLICT`.
- `orders.created_at` — время начала транзакции (`now()`), а не получения блокировки: у ждавшего запроса оно может быть чуть раньше соседнего заказа. Порядок заказов — по `id`.
- Тесты гонок: `Race.start_blocked` ждёт `pg_blocking_pids`, то есть настоящее пересечение; годится для #14/#20/#21.

**Миграций, env и зависимостей нет.** Результаты проверок — в комментарии Developer Report в #12.

---

## 🔒 Security Review (2026-12-29)

**Verdict:** PASS · CRITICAL 0, HIGH 0, MEDIUM 0, LOW 2, INFO 4. Scope: `origin/main...c395b75`.

**Файлы:** backend/app/guest/{orders,cart,errors}.py, backend/app/api/{guest_orders,errors}.py, backend/app/schemas/{guest_orders,guest_menu}.py, backend/app/main.py, backend/app/db/session.py, frontend/src/api/{client,types}.ts и тесты.

- LOW-1 (код до #12): backend/app/api/guest.py:99 — 422 возвращает присланное значение; если его нельзя записать в JSON/UTF-8, ответ — 500. Исправление: 422 без `input`/`ctx` для всего `GuestRoute`.
- LOW-2: backend/app/db/session.py:223 — `hide_parameters` не скрывает значения, которые вписал в текст сам PostgreSQL/asyncpg (`DETAIL`, «invalid input»). В отправке заказа такого пути не найдено; учесть в #14/#17/#20.
- INFO: нет `lock_timeout` (cart.py:111); fail-open и 0 у лимита — по ADR-12.7, лимит по IP — #26; комментарий гостя — недоверенный текст для #14/#17/#20; `npm audit` — 2 HIGH `react-router` (SSR, было до #12).
- `hide_parameters=True` оправдан: при обрыве БД на `INSERT order_items` без него комментарий гостя попал в лог, с ним — нет.
- Проверено: 50 параллельных отправок — один заказ; обрыв БД на `INSERT` заказа, строк, события и `UPDATE visits` — следов нет, повтор тем же ключом даёт 201. Обрыв точно на `COMMIT` не воспроизводился, `pip-audit` не запускался (не установлен).
