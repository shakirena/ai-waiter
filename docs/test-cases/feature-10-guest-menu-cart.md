# Test Cases: Feature #10 — API меню и корзины для гостя

**Feature:** #10 (stories #88–#101, AC-1…AC-14)
**Spec:** docs/specs/feature-10-guest-menu-cart.md (FR-1…FR-14, NFR-1…NFR-6, E-1…E-30, D-1…D-3, Q-1…Q-8)
**Arch:** docs/arch/feature-10-guest-menu-cart.md (ADR-10.1…10.6, «API Contracts», раздел «Реализация (после G4, 2026-12-16)»)
**Решения:** DEC-018 (лимиты корзины в `tenants.settings["cart"]`), DEC-019 (живое обновление корзины — #13), DEC-020 (секреты не в теле сжатого ответа; E-30; переполнение суммы)
**Story memory:** .claude/memory/stories/story-10.md
**Created:** 2026-12-16

Обозначения: **Авто** — тест выполняется автоматически: backend — пути относительно `backend/` (`tests/db/` — маркер `db`, нужен PostgreSQL), frontend — относительно `frontend/` (Vitest), имя теста — `файл::функция` (pytest, `[…]` — параметры) или `файл::«describe › it»` (Vitest); **Ручной** — шаги вручную; **Статическая** — проверка чтением кода. Пометка «(G5)» — тест дописан в G5 (tester, qa-lead).

**Статус прогона** — на 2026-12-16 (test-case-writer, локально Windows, PostgreSQL 16, ветка `feature/10-guest-menu-cart`, HEAD c236140 + незакоммиченные тесты tester'а G5): backend `pytest tests/test_guest_menu_api.py tests/test_guest_menu_helpers.py tests/test_guest_cart_limits.py tests/test_guest_cart_comment.py tests/test_import_boundaries.py tests/db/test_guest_menu.py tests/db/test_guest_cart.py` — **237 passed** за 15 с (db-тесты выполнялись, не пропущены); frontend `vitest run src/api/client.test.ts` — **39 passed**, `npm run typecheck` — OK. Полный прогон с покрытием — за qa-lead. Ручные TC (TC-88-008, TC-88-009, TC-98-005) — **НЕ ВЫПОЛНЕН, отложен на G6**, G5 не блокируют.

Решения, от которых зависят ожидаемые результаты:
- **D-1 / ADR-10.2:** цена — по тарифу стола (`ctx.price_tier`), при её отсутствии — `default`; нет ни той, ни другой — позиция невидима (как скрытая) + WARNING. `cart_items.price_tier` — всегда тариф стола, даже если цена взята из `default`.
- **ADR-10.3:** скрытая позиция (или её категория, или без цены) — 404 `menu_item_not_found`, неотличимо от несуществующей; стоп-лист — виден с `is_available: false`, добавление 409 `menu_item_unavailable`.
- **Q-4:** регистр комментария значим: «Без лука» и «без лука» — разные строки.
- **E-30 (DEC-020, решение владельца 2026-12-16):** при снижении лимитов во время визита строки корзины не трогаются; `PATCH` с `qty` больше нового `max_qty` — **всегда 422 `cart_qty_limit`, даже при уменьшении** (строку `qty = 18` при новом `max_qty = 10` нельзя уменьшить до 12 — только до ≤ 10 или удалить). Это ожидаемое поведение, не дефект.
- **Переполнение суммы (DEC-020):** `line_total`/`total` > 99 999 999,99 дают 500 — **известное ограничение**, не исправляется (TC-96-004).
- **DEC-020 / Q-3:** `GZipMiddleware(minimum_size=1024)` сжимает все ответы приложения; в теле гостевых ответов меню и корзины секретов нет (cookie сессии — только в заголовке `Set-Cookie` входа #9).

Особенности реализации (arch «Реализация»), учтённые в ожиданиях:
1. Строка только из пробелов — отсутствие текста (`localized_text`, `has_description`): имя — из `pos_name`, описание — с другого языка или `null`.
2. WARNING для позиции без цены пишут `list_menu`, `get_dish`, `resolve_orderable_item`; `search_menu` отсекает такие позиции в SQL без WARNING.
3. Правка строки **скрытой** позиции без роста `qty` не меняет `price_at_add`/`price_tier`; строка позиции **из стоп-листа** — запоминает текущую цену.
4. `DELETE /cart/items/{line_id}` несуществующей строки и `DELETE /cart` пустой корзины проходят общую транзакцию `_mutate` и обновляют `visits.last_activity_at` своего визита; ответ 200 с текущей корзиной.
5. Слияние при смене комментария строки скрытой позиции или позиции из стоп-листа разрешено (проверяется только `max_qty`); статус строки остаётся `unavailable`/`not_in_menu`.
6. Rate-limit корзины — зависимость маршрута: проверяется после сессии и **до валидации тела** (невалидные запросы тоже считаются); `rate_limit_per_min = 0` — без лимита.
7. `domain_error` пишет INFO «Операция гостя отклонена» только с `code`; исключение вне `DOMAIN_ERRORS` пробрасывается (500).

Общее предусловие для db-тестов: применены миграции; фикстуры: заведение «Кафе А» (языки `["az","ru"]`, валюта AZN), стол «VIP 1» с `price_tier = "vip"`, открытый визит; меню корзины (`tests/db/test_guest_cart.py::Menu`): `soup` (default 4.00 / vip 4.50, `name_ru` «Суп»), `tea` (default 2.00), `dolma` (стоп-лист, 6.00). Построители — `tests/db/guest_menu_data.py` (`category`, `dish`, `set_price`, `guest_ctx`).

---

## TC-88-001: Меню по тарифу стола `vip` с fallback на `default`, порядок `sort_key`, `no-store`, без внутренних полей (AC-1)

**Priority:** Critical
**Type:** Functional / Security
**AC:** AC-1; FR-1, E-1, D-1, ADR-10.2, ADR-10.6
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_menu.py::test_menu_prices_by_table_tier_with_default_fallback`, `::test_menu_default_tier_table`, `::test_menu_order_by_sort_key_then_id`; `tests/test_guest_menu_api.py::test_menu_passes_guest_context`, `::test_openapi_lists_guest_menu_routes`; сквозной HTTP — `tests/db/test_guest_cart.py::test_http_menu_and_cart_flow_with_tenant_limits`.
**Статус прогона:** PASS

### Preconditions
- Гость с действующей сессией за столом с тарифом `vip`.
- «Шашлык»: `default` 8.00, `vip` 10.00; «Чай»: только `default` 2.00; две видимые категории с разными `sort_key`.

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | `GET /api/guest/v1/menu` | 200, `Cache-Control: no-store`; тело `{currency: "AZN", lang, categories[]}` |
| 2 | Найти «Шашлык» и «Чай» | `price = "10.00"` и `"2.00"` (строки с двумя знаками) |
| 3 | Проверить порядок | Категории по `sort_key` (побайтно, `COLLATE "C"`), затем `id`; позиции внутри — так же |
| 4 | Просмотреть текст ответа | Нет `price_tier`, `vip`, `external_id`, `visible_to_ai`, `tenant_id` |
| 5 | Стол с тарифом `default` | Цены `default` |
| 6 | `GET /openapi.json` | `/menu` — GET; `/menu/items/{item_id}` — GET; `/cart` — GET, DELETE; `/cart/items` — POST (в ответах есть 429); `/cart/items/{line_id}` — PATCH, DELETE |

---

## TC-88-002: Названия на языке сессии, иначе `pos_name` (E-3)

**Priority:** High
**Type:** Functional
**AC:** FR-1, E-3; arch «Реализация» п. 2
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_menu.py::test_menu_language_and_fallback_to_pos_name`, `::test_category_name_falls_back_to_pos_name` (G5); `tests/test_guest_menu_helpers.py::test_localized_text[*]`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Позиция с `meta.name_az = "Mərcimək şorbası"`, `name_ru = ""`; категория с `name_az`/`name_ru`; `GET /menu` с сессией `ru` | Категория — `name_ru`; позиция — `pos_name` (пустой `name_ru`) |
| 2 | То же с сессией `az` | Категория и позиция — `name_az` |
| 3 | Категория без `name_<lang>` или с названием из одних пробелов | `pos_name`; название на другом языке **не** берётся |

---

## TC-88-003: Краткая карточка позиции в списке меню (ADR-10.6)

**Priority:** Medium
**Type:** Functional
**AC:** FR-1, ADR-10.6
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_menu.py::test_menu_card_fields`; `tests/test_guest_menu_helpers.py::test_build_photo_url[*]`, `::test_format_weight_amount[*]`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | `GET /menu`, позиция с фото, весом, тегами, остротой и описанием | Поля `id, name, price, is_available, photo_url, weight, tags, spice_level, has_description`; описания, состава и аллергенов в списке нет |
| 2 | `photo_path = "menu/суп дня.jpg"`, `"a?b#c.png"`, пустой | `photo_url` = `/media/` + URL-кодированный путь; пустой — `null` |
| 3 | Вес 250, 0.5, 1000.000, 12.25 | `weight.amount` — строка без лишних нулей (`"250"`, `"0.5"`, `"1000"`, `"12.25"`), не float |
| 4 | Описание только из пробелов | `has_description: false` |

---

## TC-88-004: Чтение меню, карточки и поиск не продлевают визит (FR-1)

**Priority:** Medium
**Type:** Functional
**AC:** FR-1, ADR-10.1
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_menu.py::test_menu_reads_do_not_extend_visit` (G5); для корзины — `tests/db/test_guest_cart.py::test_cart_totals_and_statuses` (шаг `get_cart`).
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Состарить `visits.last_activity_at`; вызвать `list_menu`, `get_dish`, `search_menu`, `get_cart` | `last_activity_at` не изменился |

---

## TC-88-005: Сжатие ответов GZip; секретов в теле гостевых ответов нет (NFR-1, Q-3, DEC-020)

**Priority:** High
**Type:** Functional / Security
**AC:** NFR-1, Q-3, DEC-020; ADR-10.6
**E2E Automated:** No
**Автоматизация:** Авто — `tests/test_guest_menu_api.py::test_menu_response_is_gzipped`; отсутствие внутренних данных в теле — `::test_menu_passes_guest_context`, `::test_cart_read`, `::test_dish_response_has_no_internal_fields` (G5), `tests/db/test_guest_cart.py::test_http_menu_and_cart_flow_with_tenant_limits`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | `GET /menu` (50 позиций, ответ > 1024 байт) с `Accept-Encoding: gzip` | `Content-Encoding: gzip`, `Cache-Control: no-store` сохраняется; тело распаковывается в корректный JSON |
| 2 | `GET /menu` пустого меню (< 1024 байт) | Без `Content-Encoding` |
| 3 | Просмотреть тела `GET /menu`, `/menu/items/{id}`, `/cart` и ответов мутаций | Нет секретов (токенов, ключей, значения cookie `aiw_guest`), `tenant_id`, `price_tier`, `price_at_add`, `external_id` |

### Notes
DEC-020: GZip глобальный, поэтому для будущих ответов `/staff`, `/admin`, `/integration/v1` действует правило «секреты не в теле сжатого ответа» (латентный BREACH, LOW из security review #10). Для гостевого API меню и корзины правило выполнено: тела содержат только данные меню и корзины.

---

## TC-88-006: 2000 позиций — один SQL-запрос `list_menu` и < 500 мс на CI (NFR-1)

**Priority:** High
**Type:** Performance
**AC:** NFR-1, ADR-10.6, arch «Производительность»
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_menu.py::test_list_menu_2000_items_single_query`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | 2000 позиций в 20 категориях; счётчик `before_cursor_execute`; вызвать `list_menu` | Ровно 1 SQL-запрос (без N+1); время < 500 мс; 20 категорий по 100 позиций |

---

## TC-88-007: БД недоступна — 503 `try_again` с `no-store` (E-26)

**Priority:** High
**Type:** Negative
**AC:** E-26; `GuestRoute` #9
**E2E Automated:** No
**Автоматизация:** Авто — `tests/test_guest_menu_api.py::test_database_unavailable_is_try_again`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Сервис меню бросает `OperationalError`; `GET /menu` | 503 `{"detail": {"code": "try_again"}}`, `Cache-Control: no-store`, без адреса БД в теле |

---

## TC-88-008: Ручной — замер `GET /menu` на сервере: время и объём ответа (NFR-1)

**Priority:** Medium
**Type:** Performance (Ручной)
**AC:** NFR-1 (ориентир < 100 мс на сервере), ТЗ NFR-2 (слабая сеть), R-1
**E2E Automated:** No
**Автоматизация:** Ручной.
**Статус прогона:** НЕ ВЫПОЛНЕН, отложен на G6

### Preconditions
- Целевой сервер (режим `single` на Windows Server заведения и/или `scaled` на VPS), PostgreSQL 16; меню ~2000 позиций в 20 категориях (импорт #8), гость вошёл по QR (cookie `aiw_guest`).
- Замер — с хоста сервера (`127.0.0.1`), чтобы исключить сеть; второй замер — с телефона через мобильную сеть.

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Прогрев: 20 × `GET /api/guest/v1/menu` с cookie | 200 |
| 2 | 200 последовательных `GET /menu` с `Accept-Encoding: gzip`, посчитать p50/p95/p99 | **p95 < 100 мс** (ориентир arch) |
| 3 | Размер ответа без сжатия и со сжатием | ~0,5 МБ без сжатия; со сжатием ~60–90 КБ |
| 4 | Открыть меню с телефона в мобильной сети 3G/слабый LTE (DevTools throttling «Slow 4G» допустимо) | Ответ получен, время загрузки зафиксировано |

### Notes
Зафиксировать: ОС, CPU, режим, версию PostgreSQL, p50/p95/p99, размеры. Превышение ориентира — повод для ETag (Q-3, по замерам пилота), G5 не блокирует.

---

## TC-88-009: Ручной — меню и корзина на данных пилота (касса restoran): цены VIP, названия AZ/RU, скрытые и стоп-лист

**Priority:** Medium
**Type:** Functional (Ручной)
**AC:** AC-1, AC-3, AC-4, AC-9; FR-15 ТЗ, D-1, ТЗ приложение A.2
**E2E Automated:** No
**Автоматизация:** Ручной.
**Статус прогона:** НЕ ВЫПОЛНЕН, отложен на G6

### Preconditions
- Целевой сервер, меню пилота импортировано (#8, экспорт restoran #67); есть обычный стол и стол с тарифом VIP; в кассе есть позиция с `price_vip > 0` и позиция без `price_vip`.

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Войти по QR обычного стола, `GET /menu` | Цены совпадают с `menu.price` кассы |
| 2 | Войти по QR VIP-стола, `GET /menu` | Цены — `price_vip`; у позиции без `price_vip` — обычная цена |
| 3 | Переключить язык `PUT /session/lang` az ↔ ru, перечитать меню | Названия категорий и блюд на выбранном языке; без перевода — название из кассы; азербайджанские названия читаемы (проверяет носитель языка / администратор) |
| 4 | Скрыть позицию в кассе (удалить из выгрузки) и повторить синхронизацию | Позиции нет в меню; её `id` — 404 `menu_item_not_found`; строка в корзине — `not_in_menu` |
| 5 | Поставить позицию в стоп-лист | В меню с `is_available: false`; добавление — 409 |
| 6 | Добавить позиции, изменить количество и комментарий, удалить, очистить корзину | Итог корзины совпадает с ручным расчётом по ценам кассы |

---

## TC-89-001: Карточка блюда — аллергены без флага неизвестны: `allergens: null` (AC-2)

**Priority:** Critical
**Type:** Functional / Safety
**AC:** AC-2; FR-2, ТЗ AI-2, FR-16a
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_menu.py::test_dish_card_allergens_unknown_without_flag`; `tests/test_guest_menu_api.py::test_dish_and_not_found`; инвариант схемы — `tests/test_guest_menu_helpers.py::test_dish_allergens_only_when_verified`.
**Статус прогона:** PASS

### Preconditions
- Видимое блюдо с описанием и составом на языке сессии, привязан аллерген «глютен», `allergens_verified = false`.

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | `GET /api/guest/v1/menu/items/{id}` | 200; краткая карточка с ценой по тарифу стола + `category_id`, `description`, `ingredients`, `prep_minutes`, `allergens_verified: false`, `allergens: null` |
| 2 | Проверить тело | Привязанный аллерген не отдаётся |
| 3 | Построить `GuestDishOut` с `allergens = []` и `allergens_verified = false` | Ошибка валидации схемы (список только при флаге) |

---

## TC-89-002: Проверенные аллергены — список на языке сессии; пустой список — «аллергенов нет» (AI-2)

**Priority:** High
**Type:** Functional
**AC:** FR-2, ТЗ AI-2
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_menu.py::test_dish_card_verified_allergens_localized_and_ordered`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Блюдо с `allergens_verified = true` и аллергенами «Молоко» (`sort_order` 20) и «Яйца» (10); сессия `ru` | `allergens = [{code: "eggs", name: "Яйца"}, {code: "milk", name: "Молоко"}]` — по `sort_order, code`, на языке сессии |
| 2 | Блюдо с `allergens_verified = true` без связей | `allergens: []` |

---

## TC-89-003: Описание и состав — язык сессии → другой язык → `null` (E-4)

**Priority:** Medium
**Type:** Functional
**AC:** FR-2, E-4; arch «Реализация» п. 2
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_menu.py::test_dish_text_fallback_to_other_language`; `tests/test_guest_menu_helpers.py::test_localized_text[*]`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | `description_az = "Təsvir"`, `ingredients_ru = "Состав"`; карточка в `ru` | `description = "Təsvir"` (другой язык), `ingredients = "Состав"` |
| 2 | Тексты нет ни на одном языке (или только пробелы) | `null` |

---

## TC-89-004: Цена в карточке — по тарифу стола, без неё — `default` (E-1)

**Priority:** High
**Type:** Functional
**AC:** E-1, D-1
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_menu.py::test_dish_card_price_default_fallback_for_vip_table` (G5).
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Стол `vip`, у позиции только `default` 3.00; `get_dish` | `price = 3.00` |
| 2 | Добавить цену `vip` 3.50; `get_dish` | `price = 3.50` |

---

## TC-89-005: `item_id` / `line_id` не UUID — 422 валидации пути (E-5)

**Priority:** Medium
**Type:** Negative
**AC:** E-5, NFR-2
**E2E Automated:** No
**Автоматизация:** Авто — `tests/test_guest_menu_api.py::test_path_id_must_be_uuid[*]`, `::test_delete_line_id_must_be_uuid` (G5).
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | `GET /menu/items/not-a-uuid` | 422, `Cache-Control: no-store` |
| 2 | `PATCH /cart/items/123`, `DELETE /cart/items/123` | 422, сервис не вызывается |

---

## TC-89-006: Ответ карточки без внутренних полей (E-23)

**Priority:** High
**Type:** Security
**AC:** E-23, NFR-2
**E2E Automated:** No
**Автоматизация:** Авто — `tests/test_guest_menu_api.py::test_dish_response_has_no_internal_fields` (G5).
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | `GET /menu/items/{id}` | 200, `no-store`; деньги строкой; нет `price_tier`, `external_id`, `price_at_add`, `visible_to_ai` |

---

## TC-90-001: Добавление со слиянием одинаковой позиции (AC-5)

**Priority:** Critical
**Type:** Functional
**AC:** AC-5; FR-4, ADR-10.4
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_cart.py::test_add_merges_same_item_and_comment`, `::test_http_menu_and_cart_flow_with_tenant_limits`; `tests/test_guest_menu_api.py::test_add_item_arguments`.
**Статус прогона:** PASS

### Preconditions
- В корзине открытого визита строка «Суп» `qty = 1` без комментария (добавлена с другого устройства).

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | `POST /api/guest/v1/cart/items` `{"menu_item_id": <суп>, "qty": 2}` | 200, `no-store`; полная корзина `GuestCartOut` с одной строкой супа `qty = 3`, `unit_price = "4.50"` (тариф `vip`), `line_total = "13.50"`, `price_changed: false` |
| 2 | Проверить итог | `total = "13.50"`, `item_count = 3`, `has_unavailable: false`, `currency = "AZN"` |
| 3 | Проверить БД | Одна строка: `qty = 3`, `price_at_add = 4.50`, `price_tier = "vip"`; `visits.last_activity_at` обновлён |
| 4 | `POST` только с `menu_item_id` | Сервис получает `qty = 1`, `comment = ""` |

---

## TC-90-002: Другой комментарий — новая строка; регистр значим; `price_tier` — тариф стола (FR-4, Q-4)

**Priority:** High
**Type:** Functional
**AC:** FR-4, FR-6, Q-4, E-1
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_cart.py::test_add_with_different_comment_creates_line`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Добавить суп с «без лука», затем с `"  без\t‮лука "`, затем с «Без лука», затем чай | Строки `("без лука", 2)`, `("Без лука", 1)`, чай `("", 1)` — нормализованный комментарий сливается, другой регистр — отдельная строка |
| 2 | Проверить строку чая в БД | `price_at_add = 2.00` (цена `default`), `price_tier = "vip"` (тариф стола) |
| 3 | Проверить итог | `total = 4.50 × 3 + 2.00` |

---

## TC-90-003: Параллельные добавления одной позиции — одна строка, сумма `qty`, без 500 (E-8)

**Priority:** Critical
**Type:** Concurrency
**AC:** E-8, NFR-4, ADR-10.4
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_cart.py::test_concurrent_adds_sum_quantity`, `::test_mutation_waits_for_visit_lock`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Шесть соединений одновременно добавляют суп с `qty` 1…6 (`max_qty = 99`) | Одна строка `qty = 21`; ни одного `IntegrityError` / 500 |
| 2 | Первая транзакция держит `lock_open_visit` и вставила строку `qty = 2`; вторая вызывает `add_item(qty=3)` | Вторая ждёт (через 0,5 с не завершена); после `COMMIT` первой — строка `qty = 5` |

---

## TC-90-004: Визит закрыт между проверкой сессии и правкой — 401 `visit_closed`, корзина не меняется (E-9)

**Priority:** Critical
**Type:** Negative / Concurrency
**AC:** E-9, FR-4, NFR-4, ADR-10.4
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_cart.py::test_closed_visit_rejects_mutations_under_lock`; `tests/test_guest_menu_api.py::test_domain_errors_map_to_codes[visit_closed-*]`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | В корзине строка супа; закрыть визит `close_visit` | — |
| 2 | Вызвать с прежним контекстом `add_item`, `update_line`, `remove_line`, `clear_cart` | Каждый — `VisitClosedError`; HTTP — 401 `visit_closed` |
| 3 | Проверить БД | Строка супа без изменений |

---

## TC-90-005: Валидация тела `POST /cart/items`: только JSON, `extra="forbid"`, строгие типы (NFR-2)

**Priority:** High
**Type:** Security / Negative
**AC:** NFR-2, FR-4; ADR-10.5
**E2E Automated:** No
**Автоматизация:** Авто — `tests/test_guest_menu_api.py::test_post_body_validation[*]`, `::test_mutations_accept_only_json`, `::test_qty_bounds_are_accepted` (G5); `tests/test_guest_menu_helpers.py::test_cart_requests_are_strict`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | `POST` с телами `{}`, `menu_item_id: "not-a-uuid"`, `qty: 0`, `qty: true`, `comment: null`, лишние `price`, `price_tier` | 422; сервис не вызывается (цена и тариф от клиента не принимаются) |
| 2 | `POST` form-data; `PATCH` `text/plain` с JSON внутри | 422 (CSRF, как #9) |
| 3 | `qty = 1` и `qty = 99` в `POST` и `PATCH` | Тело валидно (лимит заведения проверяет сервис) |

---

## TC-91-001: Скрытая позиция недоступна — 404 неотличимо от несуществующей, нет в меню (AC-3)

**Priority:** Critical
**Type:** Functional / Security
**AC:** AC-3; FR-3, ТЗ INT-2, ADR-10.3
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_menu.py::test_hidden_and_priceless_items_are_invisible`; `tests/db/test_guest_cart.py::test_add_unknown_hidden_foreign_item_not_found`; `tests/test_guest_menu_api.py::test_dish_and_not_found`.
**Статус прогона:** PASS

### Preconditions
- «Окрошка» скрыта синхронизацией (`is_hidden = true`); гость знает её `id`.

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | `GET /menu` | «Окрошки» нет |
| 2 | `GET /menu/items/{id окрошки}` и `GET /menu/items/{случайный UUID}` | Оба — 404 `{"detail": {"code": "menu_item_not_found"}}`, одинаковые тела |
| 3 | `POST /cart/items` с окрошкой | 404 `menu_item_not_found`, корзина не меняется |
| 4 | Позиция видимой позиции в скрытой категории | Так же невидима, 404 |
| 5 | Проверить БД | Скрытая позиция не удалена (INT-2) |

---

## TC-91-002: Позиция без цены тарифа и без `default` — невидима, 404, WARNING (E-2)

**Priority:** High
**Type:** Negative
**AC:** E-2, D-1, ADR-10.2; arch «Реализация» п. 3
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_menu.py::test_hidden_and_priceless_items_are_invisible`, `::test_priceless_dish_card_and_order_log_warning` (G5); корзина — `tests/db/test_guest_cart.py::test_priceless_line_is_not_in_menu` (G5).
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Позиция без записей `menu_item_prices`; `GET /menu` | Позиции нет; WARNING с `tenant_id`/`menu_item_id` |
| 2 | `GET /menu/items/{id}`, `POST /cart/items` | 404 `menu_item_not_found`, неотличимо от несуществующей; WARNING из `get_dish` и `resolve_orderable_item` |
| 3 | `search_menu` | Позиция не находится, без WARNING (отсекается в SQL) |
| 4 | Цены пропали после добавления в корзину | Строка `not_in_menu`, без цены, вне `total`; повторное добавление — 404; рост `qty` — 409; уменьшение — можно |

---

## TC-91-003: Категории: стоп-лист целиком — показывается; скрытая, пустая, без видимых позиций — нет (E-6)

**Priority:** High
**Type:** Functional
**AC:** E-6, FR-3, ADR-10.3
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_menu.py::test_hidden_and_priceless_items_are_invisible`, `::test_category_of_priceless_or_ai_hidden_items_is_not_returned` (G5), `::test_stop_list_item_visible_but_not_orderable`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Категория, все позиции которой в стоп-листе | Показывается, позиции с `is_available: false` |
| 2 | Скрытая категория; категория без позиций; категория только со скрытыми позициями или позициями без цены | Не отдаются |
| 3 | `list_menu(for_ai=True)`, категория только с позициями `visible_to_ai = false` | Не отдаётся (экрану — отдаётся) |

---

## TC-92-001: Изменение количества — абсолютное значение, повтор идемпотентен (AC-6)

**Priority:** Critical
**Type:** Functional
**AC:** AC-6; FR-5
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_cart.py::test_update_qty_is_absolute_and_idempotent`, `::test_http_menu_and_cart_flow_with_tenant_limits`; `tests/test_guest_menu_api.py::test_update_and_delete_arguments`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Строка супа `qty = 3`; `PATCH /cart/items/{line_id}` `{"qty": 1}` | 200; `qty = 1`, `line_total = "4.50"`, `total = "4.50"`, `item_count = 1` |
| 2 | Повторить тот же `PATCH` | Тот же ответ |
| 3 | `PATCH` `{"comment": " x ", "qty": null}` | Сервис получает `qty = None` (не меняется), `comment = " x "` |

---

## TC-92-002: `PATCH` строки, которой нет (удалена с другого устройства) — 404 `cart_item_not_found` (E-11)

**Priority:** High
**Type:** Negative
**AC:** E-11, FR-5
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_cart.py::test_update_missing_or_foreign_line_not_found`, `::test_comment_change_merges_lines` (PATCH удалённой при слиянии строки); `tests/test_guest_menu_api.py::test_domain_errors_map_to_codes[cart_item_not_found-update_line]`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | `PATCH` случайного UUID строки | 404 `cart_item_not_found` |
| 2 | `PATCH` строки, удалённой слиянием | 404 `cart_item_not_found` |

---

## TC-92-003: `PATCH` с `qty` 0, отрицательным, > 99, дробным, `true`, строкой; пустое тело — 422 (E-12)

**Priority:** High
**Type:** Negative
**AC:** E-12, FR-5, NFR-2
**E2E Automated:** No
**Автоматизация:** Авто — `tests/test_guest_menu_api.py::test_patch_body_validation[body0…body10]`; frontend — `src/api/client.test.ts::«корзина гостя › 422 валидации тела (массив detail) → ApiError без кода»`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | `PATCH` телами `{}`, `{"qty": 0}`, `-1`, `100`, `1.5`, `2.0`, `true`, `"2"`, `{"qty": null, "comment": null}`, лишний `tenant_id` | 422 (стандартный `detail`-массив), `no-store`; сервис не вызывается |

---

## TC-92-004: Цена изменилась после добавления — `price_changed: true`; правка запоминает новую цену (E-17)

**Priority:** High
**Type:** Functional
**AC:** E-17, ADR-10.2, D-2
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_cart.py::test_update_refreshes_remembered_price`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Добавить суп (4.50), изменить цену `vip` на 5.00; `GET /cart` | `unit_price = "5.00"`, `price_changed: true` |
| 2 | `PATCH` `{"qty": 2}` | `price_changed: false`, `total = "10.00"`; в БД `price_at_add = 5.00`, `price_tier = "vip"` |

---

## TC-92-005: `qty` и комментарий в одном `PATCH`; лимиты применяются к правке

**Priority:** Medium
**Type:** Functional
**AC:** FR-5, FR-6, FR-10
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_cart.py::test_comment_and_qty_in_one_patch`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | `PATCH` `{"qty": 5, "comment": "\tострый "}` | Строка `qty = 5`, `comment = "острый"` |
| 2 | `comment_max = 2`, `PATCH` комментария «острый» | 422 `cart_comment_too_long` |
| 3 | `PATCH` `{"qty": 21}` при `max_qty = 20` | 422 `cart_qty_limit` |

---

## TC-93-001: Смена комментария, совпавшего с другой строкой той же позиции, — слияние (AC-7)

**Priority:** Critical
**Type:** Functional
**AC:** AC-7; FR-6, ADR-10.4 п. 4
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_cart.py::test_comment_change_merges_lines`, `::test_comment_merge_keeps_order_of_other_lines` (G5).
**Статус прогона:** PASS

### Preconditions
- В корзине: чай ×1; суп «без лука» ×1; суп без комментария ×2.

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | `PATCH /cart/items/{строка супа без комментария}` `{"comment": "  без   лука "}` | 200; строки: чай ×1, суп «без лука» ×3 |
| 2 | Проверить `id` | Оставшаяся строка супа — прежняя строка «без лука»; правимая удалена |
| 3 | Проверить порядок | Порядок остальных строк не изменился; итог пересчитан |

---

## TC-93-002: Нормализация комментария: NFC, управляющие и bidi-символы, пробелы (E-13)

**Priority:** High
**Type:** Functional / Security
**AC:** E-13, FR-6, ТЗ AI-3
**E2E Automated:** No
**Автоматизация:** Авто — `tests/test_guest_cart_comment.py::test_normalize_comment[*]`, `::test_result_is_nfc_after_removing_format_chars`, `::test_case_is_preserved_so_lines_differ`, `::test_idempotent`, `::test_no_control_or_format_chars_survive`; в корзине — `tests/db/test_guest_cart.py::test_add_with_different_comment_creates_line`, `::test_comment_limit`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Комментарий с `\t`, `\n`, U+202E (bidi), zero-width, повторными пробелами | Символы удалены, пробелы схлопнуты в один, края обрезаны; результат в NFC |
| 2 | Комментарий только из пробелов / zero-width | `""` — строка без комментария |
| 3 | «Без лука» | Регистр сохранён |
| 4 | Повторная нормализация результата | Не меняет его |

---

## TC-93-003: Слияние при смене комментария превышает `max_qty` — 422, обе строки без изменений (E-14)

**Priority:** High
**Type:** Negative
**AC:** E-14, FR-6, FR-10
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_cart.py::test_comment_merge_over_limit_changes_nothing`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Суп «a» ×15 и суп без комментария ×10 (`max_qty = 20`); `PATCH` второй строки `{"comment": "a"}` | 422 `cart_qty_limit`; обе строки в БД без изменений |

---

## TC-93-004: Комментарий длиннее 200 символов до нормализации — 422 валидации тела; ровно 200 — принимается (E-15)

**Priority:** Medium
**Type:** Negative
**AC:** E-15, NFR-2
**E2E Automated:** No
**Автоматизация:** Авто — `tests/test_guest_menu_api.py::test_comment_over_200_before_normalization_is_422` (G5), `::test_comment_of_200_chars_is_accepted` (G5), `::test_patch_body_validation[body8]`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | `POST` и `PATCH` с комментарием 201 символ (в том числе из пробелов или zero-width) | 422, сервис не вызывается |
| 2 | Комментарий ровно 200 символов | Тело валидно, сервис получает комментарий как есть |

---

## TC-93-005: Комментарий гостя не попадает в лог (AI-3, E-23)

**Priority:** High
**Type:** Security
**AC:** FR-6, E-23, NFR-2; arch «Реализация» п. 11
**E2E Automated:** No
**Автоматизация:** Авто — `tests/test_guest_menu_api.py::test_domain_error_log_has_code_without_comment`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | `POST /cart/items` с комментарием, сервис бросает `CartCommentTooLongError` | 422 `cart_comment_too_long`; INFO `app.api.guest_menu` «Операция гостя отклонена» с `code`, без текста комментария и `id` |

---

## TC-94-001: Идемпотентное удаление строки — 200 с текущей корзиной (AC-8, E-16)

**Priority:** Critical
**Type:** Functional
**AC:** AC-8, E-16; FR-7
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_cart.py::test_remove_is_idempotent_and_clear`, `::test_http_menu_and_cart_flow_with_tenant_limits`; `tests/test_guest_menu_api.py::test_update_and_delete_arguments`; frontend — `src/api/client.test.ts::«корзина гостя › removeCartLine: DELETE без тела; повторное удаление — 200 с корзиной»`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Две строки (суп, чай); `DELETE /cart/items/{чай}` | 200, корзина с супом |
| 2 | Повторить (строку уже удалили с другого телефона) | 200, тот же ответ, без ошибки |

---

## TC-94-002: Очистка корзины `DELETE /cart` — пустая корзина, `total = "0.00"`, визит продлевается (FR-7)

**Priority:** High
**Type:** Functional
**AC:** FR-7, ADR-10.1
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_cart.py::test_remove_is_idempotent_and_clear`, `::test_http_menu_and_cart_flow_with_tenant_limits`; frontend — `src/api/client.test.ts::«корзина гостя › clearCart: DELETE /api/guest/v1/cart»`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Состарить `last_activity_at`; `DELETE /cart` | 200: `lines = []`, `total = "0.00"`, `item_count = 0`, `has_unavailable: false`; строк в БД нет; `last_activity_at` обновлён |

---

## TC-94-003: `DELETE` несуществующей строки обновляет `last_activity_at` своего визита (arch «Реализация» п. 5)

**Priority:** Low
**Type:** Functional
**AC:** FR-7, E-16, E-22; arch «Реализация» п. 5
**E2E Automated:** No
**Автоматизация:** Статическая — `backend/app/guest/cart.py::remove_line` → `_mutate` (`lock_open_visit` → `DELETE … WHERE tenant_id, visit_id, id` → `visits.touch_visit` → `_load_cart` → `COMMIT`). Авто — `tests/db/test_guest_cart.py::test_remove_missing_line_and_clear_empty_cart_touch_visit` (G5, qa-lead): `DELETE` несуществующей строки и очистка пустой корзины обновляют `last_activity_at`.
**Статус прогона:** PASS (2026-12-16)

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Состарить `last_activity_at`; `DELETE /cart/items/{случайный UUID}` | 200 с текущей корзиной; данные корзины не меняются; `last_activity_at` своего визита обновлён |
| 2 | `DELETE /cart` пустой корзины | 200, пустая корзина; `last_activity_at` обновлён |

---

## TC-95-001: Позиция из стоп-листа видна, но не добавляется — 409 `menu_item_unavailable` (AC-4)

**Priority:** Critical
**Type:** Functional
**AC:** AC-4; FR-8, ТЗ FR-17, ADR-10.3
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_menu.py::test_stop_list_item_visible_but_not_orderable`; `tests/db/test_guest_cart.py::test_add_stop_list_item_unavailable`, `::test_http_menu_and_cart_flow_with_tenant_limits`; `tests/test_guest_menu_api.py::test_domain_errors_map_to_codes[menu_item_unavailable-*]`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | «Долма» `is_available = false`; `GET /menu`, `GET /menu/items/{долма}` | В меню и карточке с `is_available: false` |
| 2 | `POST /cart/items` с долмой | 409 `{"detail": {"code": "menu_item_unavailable"}}`; корзина не меняется |

---

## TC-95-002: Строка позиции, попавшей в стоп-лист после добавления: уменьшить, комментарий, удалить — можно; рост — 409 (E-7)

**Priority:** High
**Type:** Functional
**AC:** E-7, FR-8, Q-8
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_cart.py::test_stop_listed_line_can_shrink_comment_delete_not_grow`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Чай ×3 в корзине; поставить чай в стоп-лист; `PATCH` `{"qty": 4}` | 409 `menu_item_unavailable` |
| 2 | `PATCH` `{"qty": 2}` | 200; строка `qty = 2`, `status: "unavailable"`, `unit_price = "2.00"` (цена видна) |
| 3 | `PATCH` `{"comment": "потом"}` | 200, комментарий изменён |
| 4 | `DELETE` строки | 200, корзина пуста |

---

## TC-95-003: Строка позиции, скрытой после добавления: рост — 409; уменьшение, комментарий, удаление — можно; `price_at_add` прежний (E-7)

**Priority:** High
**Type:** Functional
**AC:** E-7, FR-8, ADR-10.3; arch «Реализация» п. 4
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_cart.py::test_hidden_line_keeps_remembered_price`, `::test_hidden_line_comment_change_and_delete` (G5), `::test_priceless_line_is_not_in_menu` (G5).
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Суп ×3; скрыть суп; `PATCH` `{"qty": 4}` | 409 `menu_item_unavailable` (не 404 — строка существует) |
| 2 | `PATCH` `{"qty": 1}` | 200; `status: "not_in_menu"`, `unit_price`/`line_total` — `null`; в БД `price_at_add = 4.50`, `price_tier = "vip"` без изменений |
| 3 | `PATCH` комментария; `DELETE` | 200; статус `not_in_menu`; удаление работает |

---

## TC-95-004: Смена комментария строки недоступной позиции сливает её с другой строкой той же позиции (arch «Реализация» п. 7, фиксация поведения)

**Priority:** Low
**Type:** Functional
**AC:** FR-6, FR-8; arch «Реализация» п. 7
**E2E Automated:** No
**Автоматизация:** Статическая — `backend/app/guest/cart.py::update_line` (при совпадении комментария проверяется только `merged_qty ≤ max_qty`; `_current_price` вызывается с `growing = target_qty > line.qty`, при слиянии без изменения `qty` рост не фиксируется). Авто — `tests/db/test_guest_cart.py::test_comment_change_merges_unavailable_lines_without_conflict` (G5, qa-lead): строки чая из стоп-листа 2 + 1 сливаются в `qty = 3` со статусом `unavailable` без 409; слияние сверх `max_qty` — `CartQtyLimitError`.
**Статус прогона:** PASS (2026-12-16)

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Суп «a» ×2 и суп без комментария ×3; поставить суп в стоп-лист; `PATCH` второй строки `{"comment": "a"}` | 200; одна строка «a» ×5 со `status: "unavailable"`, вне `total` |
| 2 | То же для скрытой позиции | 200; строка ×5 `not_in_menu` |
| 3 | Слияние даёт > `max_qty` | 422 `cart_qty_limit`, ничего не меняется |

### Notes
Поведение принято как следствие FR-8 (правка комментария разрешена); `qty` недоступной позиции в корзине растёт, но строка не входит в итог и заказ с ней не отправится (#12, `has_unavailable`). Если владелец решит запретить — TC меняется.

---

## TC-96-001: Итог корзины по текущим ценам со статусами строк (AC-9)

**Priority:** Critical
**Type:** Functional
**AC:** AC-9; FR-9, D-2, ADR-10.2
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_cart.py::test_cart_totals_and_statuses`; `tests/test_guest_menu_api.py::test_cart_read`.
**Статус прогона:** PASS

### Preconditions
- В корзине: «Суп» ×2 (добавлен по 4.50, касса изменила цену на 5.00); «Долма» (затем стоп-лист); «Окрошка» (затем скрыта).

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | `GET /api/guest/v1/cart` | «Суп»: `status: "ok"`, `unit_price = "5.00"`, `line_total = "10.00"`, `price_changed: true` |
| 2 | — | «Долма»: `status: "unavailable"`, `unit_price = "6.00"` |
| 3 | — | «Окрошка»: `status: "not_in_menu"`, `unit_price` и `line_total` — `null`, имя — `pos_name` |
| 4 | — | `total = "10.00"`, `item_count = 2` (только `ok`), `has_unavailable: true` |
| 5 | Проверить визит | `last_activity_at` не изменился (чтение не продлевает) |

---

## TC-96-002: Скрытая категория и позиция без цены — строки `not_in_menu`, итог 0 (FR-9, E-2)

**Priority:** High
**Type:** Functional
**AC:** FR-9, E-2, ADR-10.3
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_cart.py::test_hidden_category_and_missing_price_are_not_in_menu`, `::test_priceless_line_is_not_in_menu` (G5).
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Суп и чай в корзине; скрыть их категорию; `GET /cart` | Все строки `not_in_menu`; `total = "0.00"`, `item_count = 0` |
| 2 | У позиции пропали все цены | Строка `not_in_menu`, вне `total` |

---

## TC-96-003: Инварианты строки корзины и стабильный порядок строк (FR-9)

**Priority:** Medium
**Type:** Functional
**AC:** FR-9; arch «Уточнения при создании стабов»
**E2E Automated:** No
**Автоматизация:** Авто — `tests/test_guest_menu_helpers.py::test_cart_line_prices_match_status`; порядок — `tests/db/test_guest_cart.py::test_add_with_different_comment_creates_line`, `::test_comment_merge_keeps_order_of_other_lines` (G5).
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Построить `GuestCartLineOut` со `status = not_in_menu` и ценой / со `status = ok` без цены | Ошибка валидации схемы (цена задана ровно при `status ≠ not_in_menu`) |
| 2 | Добавить несколько строк, затем слить две | Порядок — по времени добавления (UUIDv7), после слияния не меняется |

---

## TC-96-004: Известное ограничение — сумма строки или корзины больше 99 999 999,99 даёт 500 (DEC-020)

**Priority:** Low
**Type:** Known limitation
**AC:** FR-9; arch «Реализация» п. 8; DEC-020
**E2E Automated:** No
**Автоматизация:** Статическая — `backend/app/schemas/guest_menu.py` (`line_total`, `total` — `MoneyStr`, ≤ 99 999 999.99); `GuestCartOut` строится в `cart._load_cart`, ошибка валидации не входит в `DOMAIN_ERRORS` и даёт 500. Автотест не требуется (решение владельца — не исправлять).
**Статус прогона:** Известное ограничение, не дефект (не выполнялся)

### Steps
| # | Action | Expected Result (фактическое поведение) |
|---|--------|----------------|
| 1 | Позиция с ценой ≥ 1 010 101,02, `qty = 99` (или несколько таких строк); `GET /cart` | 500 (ошибка валидации `MoneyStr`) |

### Notes
На реальных ценах недостижимо: цена `NUMERIC(10,2)`, а для переполнения нужна цена порядка миллиона при `qty = 99`. Решение владельца 2026-12-16 (DEC-020): не исправлять. Пересмотреть, если появятся заведения с такими ценами или лимит `max_qty` > 99.

---

## TC-97-001: Лимит количества `max_qty` при добавлении — 422 `cart_qty_limit`, `qty` прежний (AC-10)

**Priority:** Critical
**Type:** Negative
**AC:** AC-10; FR-10, ADR-10.4 п. 3
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_cart.py::test_qty_limit_on_add_and_merge`, `::test_http_menu_and_cart_flow_with_tenant_limits`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | `max_qty = 20`, чай ×18; `POST` `{"menu_item_id": <чай>, "qty": 5}` | 422 `cart_qty_limit`; в БД `qty = 18` |
| 2 | Новая строка `qty = 21` | 422 `cart_qty_limit` |
| 3 | `POST` чая `qty = 2` | 200, `qty = 20` |
| 4 | HTTP: `tenants.settings = {"cart": {"max_qty": 3}}`, суп ×2, ещё ×2 | 422 `{"detail": {"code": "cart_qty_limit"}}` |

---

## TC-97-002: Лимит строк `max_lines` — новая строка 422, слияние в существующую разрешено (E-18)

**Priority:** High
**Type:** Negative
**AC:** E-18, FR-10
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_cart.py::test_lines_limit_allows_merge`, `::test_http_foreign_ids_and_invalid_settings`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | `max_lines = 2`, в корзине суп и чай; добавить суп с комментарием «острый» | 422 `cart_lines_limit` |
| 2 | Добавить суп ×2 без комментария | 200, суп ×3 (слияние лимит строк не трогает) |
| 3 | HTTP: `max_lines = 1`, суп в корзине, `POST` чая | 422 `{"detail": {"code": "cart_lines_limit"}}` |

---

## TC-97-003: `comment_max` — длина после нормализации; 0 — комментарии запрещены (E-19)

**Priority:** High
**Type:** Negative
**AC:** E-19, FR-10
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_cart.py::test_comment_limit`, `::test_comment_limit_on_update` (G5).
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | `comment_max = 5`, комментарий `"  ab   c\n"` | 200, сохранён `"ab c"` (4 символа после нормализации) |
| 2 | Комментарий `"abcdef"` | 422 `cart_comment_too_long` |
| 3 | `comment_max = 0`, комментарий `"x"` в `POST` и `PATCH` | 422 `cart_comment_too_long` |
| 4 | `comment_max = 0`, комментарий из пробелов/zero-width | 200, комментарий `""` |

---

## TC-97-004: Настройки корзины: нет раздела или ключей — значения по умолчанию 20/30/200/60 без WARNING (E-27)

**Priority:** High
**Type:** Functional
**AC:** E-27, FR-10, Q-1, DEC-018
**E2E Automated:** No
**Автоматизация:** Авто — `tests/test_guest_cart_limits.py::test_defaults_match_owner_decision`, `::test_missing_section_or_keys_give_defaults_without_warning[*]`, `::test_partial_section_overrides_only_given_keys`, `::test_all_keys_and_bounds_are_accepted`, `::test_unknown_keys_are_ignored`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | `settings` = `None`, `{}`, `{"other": …}`, `{"cart": {}}` | `max_qty 20, max_lines 30, comment_max 200, rate_limit_per_min 60`; WARNING нет |
| 2 | `{"cart": {"max_qty": 10, "rate_limit_per_min": 30}}` | Заданные ключи применены, остальные — по умолчанию |
| 3 | Граничные значения: `max_qty` 1 и 99, `max_lines` 1 и 100, `comment_max` 0 и 200, `rate_limit_per_min` 0 | Приняты |
| 4 | Неизвестный ключ в `cart` | Игнорируется без WARNING |

---

## TC-97-005: Невалидное значение ключа — значение по умолчанию для этого ключа и WARNING без значений (E-28)

**Priority:** High
**Type:** Negative
**AC:** E-28, FR-10, R-5
**E2E Automated:** No
**Автоматизация:** Авто — `tests/test_guest_cart_limits.py::test_invalid_key_falls_back_to_default_for_that_key[*]`, `::test_several_invalid_keys_are_listed_in_one_warning`; HTTP — `tests/db/test_guest_cart.py::test_http_foreign_ids_and_invalid_settings`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Значения вне границ (`max_qty` 0, 100; `max_lines` 101; `comment_max` 201; `rate_limit_per_min` −1), не число, `true`, дробное | Для этого ключа — по умолчанию, остальные ключи действуют |
| 2 | Проверить лог | Один WARNING с `tenant_id` и именами ключей, без значений |
| 3 | HTTP: `{"cart": {"max_qty": "много", "max_lines": 1}}`; добавить суп ×20 | 200 (`max_qty` по умолчанию 20), `max_lines = 1` действует; не 500 |

---

## TC-97-006: `settings["cart"]` не объект — все значения по умолчанию и WARNING (E-29)

**Priority:** Medium
**Type:** Negative
**AC:** E-29, FR-10
**E2E Automated:** No
**Автоматизация:** Авто — `tests/test_guest_cart_limits.py::test_section_not_object_gives_all_defaults_with_warning[*]`; HTTP — `tests/db/test_guest_cart.py::test_http_cart_settings_not_object_uses_defaults` (G5).
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | `cart` = `"20"`, `20`, `[1, 2]`, `null`, `true` | Все значения по умолчанию; WARNING с `tenant_id` |
| 2 | HTTP: `cart` — строка; меню, добавление | Обычные ответы 200; `max_qty = 20` |

---

## TC-97-007: Лимиты читаются в `current_guest` из уже загруженной строки `tenants`; изменение — со следующего запроса (FR-10, E-30)

**Priority:** High
**Type:** Functional
**AC:** FR-10, E-30 (первая часть), ADR-10.5
**E2E Automated:** No
**Автоматизация:** Авто — `tests/test_guest_cart_limits.py::test_current_guest_builds_limits_from_loaded_tenant_row`, `::test_context_default_limits`; `tests/db/test_guest_cart.py::test_http_menu_and_cart_flow_with_tenant_limits`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | `current_guest` с загруженной строкой `tenants` (`settings.cart`) | `GuestContext.cart_limits` построен из неё, без дополнительного запроса; конструктор без `cart_limits` — `DEFAULT_CART_LIMITS` |
| 2 | HTTP: `max_qty = 3`, суп ×2, ещё ×2 → 422; поменять в БД `max_qty = 9`; повторить | Следующий запрос — 200, суп ×4 |

---

## TC-97-008: Лимиты снижены во время визита — строки не меняются; `PATCH` с `qty` > нового `max_qty` — 422 даже при уменьшении (E-30, DEC-020)

**Priority:** High
**Type:** Functional / Negative
**AC:** E-30; DEC-020 (решение владельца 2026-12-16); arch «Реализация» п. 6
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_cart.py::test_lowered_limit_applies_to_existing_line`, `::test_lowered_lines_limit_keeps_lines_blocks_new` (G5).
**Статус прогона:** PASS

### Preconditions
- Суп ×18 в корзине (`max_qty = 20`); затем `max_qty` снижен до 10.

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | `GET /cart` | Строка `qty = 18` не изменена |
| 2 | `POST` супа ×1 (рост) | 422 `cart_qty_limit` |
| 3 | `PATCH` `{"qty": 12}` (уменьшение, но выше нового лимита) | **422 `cart_qty_limit`** — ожидаемое поведение (DEC-020) |
| 4 | `PATCH` `{"comment": "x"}` без `qty` | 200, `qty = 18` |
| 5 | `PATCH` `{"qty": 10}` | 200, `qty = 10` |
| 6 | `max_lines` снижен ниже числа строк | Строки не удаляются; новая строка — 422 `cart_lines_limit`; слияние в существующую, уменьшение и удаление — можно |

### Notes
Spec E-30 говорит «рост и новые строки проверяются по новым значениям»; владелец 2026-12-16 (DEC-020) уточнил: `PATCH qty` > нового `max_qty` отклоняется всегда, в том числе при уменьшении. Строку сверх лимита можно уменьшить только до ≤ `max_qty` или удалить.

---

## TC-98-001: Rate-limit правок корзины по столу — 429 `rate_limited` с `Retry-After`; чтение не ограничено (AC-11)

**Priority:** Critical
**Type:** Security
**AC:** AC-11; FR-11, ТЗ NFR-4, ADR-10.5
**E2E Automated:** No
**Автоматизация:** Авто — `tests/test_guest_menu_api.py::test_cart_rate_limited[add_item|update_line|remove_line|clear_cart]`, `::test_reads_are_not_rate_limited`, `::test_check_rate_limit_allowed_and_retry_after_minimum`; HTTP с `InMemoryRateLimiter` — `tests/db/test_guest_cart.py::test_http_cart_rate_limit_per_table`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Лимитер отказывает; `POST`, `PATCH`, `DELETE` строки, `DELETE /cart` | 429 `{"detail": {"code": "rate_limited"}}`, `Retry-After` (целое ≥ 1, округление вверх), `no-store`; сервис не вызывается — корзина не меняется |
| 2 | При том же отказе `GET /menu`, `GET /menu/items/{id}`, `GET /cart` | 200 |
| 3 | HTTP: `rate_limit_per_min = 2`; телефон A и телефон B добавляют чай; телефон A — `DELETE /cart` | Третья правка — 429 с `Retry-After ≥ 1`; `GET /menu` — 200; `GET /cart` с телефона B — 200, чай ×2 |

---

## TC-98-002: Ключ лимита — стол, значение — из настроек заведения; 0 — выкл.; считается до валидации тела (E-20)

**Priority:** High
**Type:** Security
**AC:** E-20, FR-11, ADR-10.5; arch «Реализация» п. 10
**E2E Automated:** No
**Автоматизация:** Авто — `tests/test_guest_menu_api.py::test_cart_rate_limit_key_and_limit_from_tenant_settings[*]`, `::test_rate_limit_zero_disables`, `::test_rate_limit_counted_before_body_validation`; `tests/db/test_guest_cart.py::test_http_cart_rate_limit_per_table`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | `cart_limits.rate_limit_per_min = 7`; любая мутация | `limiter.hit("guest_cart:table:<tenant_id>:<table_id>", 7, window=60 s)` |
| 2 | `rate_limit_per_min = 0` | Лимитер не вызывается, правки проходят |
| 3 | Невалидное тело `POST` | 422, но попытка учтена лимитером |
| 4 | Два устройства одного стола | Общий счётчик |

---

## TC-98-003: Функции ИИ не проходят HTTP-лимит корзины; в сервисе нет отправки заказа (E-20, AI-1)

**Priority:** Medium
**Type:** Functional / Architecture
**AC:** E-20, FR-11, FR-13, ТЗ AI-1, AI-7
**E2E Automated:** No
**Автоматизация:** Авто — `tests/test_guest_menu_api.py::test_cart_service_has_no_rate_limiter_and_no_order_submit` (G5).
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Проверить модуль `app/guest/cart.py` | Не обращается к `RateLimiter`; функций отправки заказа нет |

---

## TC-98-004: Сбой `RateLimiter` — правка без лимита и WARNING (fail-open, E-21)

**Priority:** High
**Type:** Negative / Resilience
**AC:** E-21, FR-11
**E2E Automated:** No
**Автоматизация:** Авто — `tests/test_guest_menu_api.py::test_rate_limiter_failure_is_fail_open`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Лимитер бросает `ConnectionError("redis://:password@…")` с причиной `OSError`; `POST /cart/items` | 200, сервис вызван |
| 2 | Проверить лог | WARNING с именами классов исключений, без текста исключения и адреса/пароля Redis |

---

## TC-98-005: Ручной — rate-limit корзины в режиме `scaled` (Redis): общий счётчик процессов и fail-open при остановке Redis

**Priority:** Medium
**Type:** Security / Resilience (Ручной)
**AC:** AC-11, E-20, E-21, NFR-4, NFR-5
**E2E Automated:** No
**Автоматизация:** Ручной (тесты `scaled` с настоящим Redis для корзины отсутствуют; локально без `REDIS_URL` не выполняются).
**Статус прогона:** НЕ ВЫПОЛНЕН, отложен на G6

### Preconditions
- `docker compose -f deploy/docker-compose.yml up -d --build`, ≥ 2 реплики/воркера приложения; меню загружено; `tenants.settings = {"cart": {"rate_limit_per_min": 5}}`.

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Два «телефона» (две cookie одного стола) делают 5 правок корзины суммарно | Все 200 |
| 2 | Шестая правка | 429 `rate_limited`, `Retry-After`; `GET /cart` — 200 |
| 3 | Через 60 с повторить правку | 200 |
| 4 | Остановить контейнер Redis, выполнить правку | 200 (fail-open), WARNING в логе без адреса Redis |

---

## TC-99-001: Идентификаторы чужого заведения и закрытого визита — 404 неотличимо; `DELETE` — 200 без изменения чужих данных (AC-12, E-22)

**Priority:** Critical
**Type:** Security / RBAC
**AC:** AC-12, E-22; FR-12, ТЗ NFR-4
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_cart.py::test_update_missing_or_foreign_line_not_found`, `::test_add_unknown_hidden_foreign_item_not_found`, `::test_foreign_visit_context_cannot_lock`, `::test_http_foreign_ids_and_invalid_settings`, `::test_http_foreign_and_closed_visit_lines` (G5); `tests/db/test_guest_menu.py::test_foreign_tenant_item_not_found`, `::test_menu_category_filter_and_tenant_isolation`, `::test_search_menu_tenant_isolation`.
**Статус прогона:** PASS

### Preconditions
- Гость открытого визита в заведении A знает `id` позиции и строки корзины заведения B и `id` строки закрытого прошлого визита своего стола.

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | `GET /menu/items/{позиция B}` | 404 `menu_item_not_found` |
| 2 | `POST /cart/items` с позицией B | 404 `menu_item_not_found` |
| 3 | `PATCH` строки B и строки прошлого визита | 404 `cart_item_not_found` |
| 4 | `DELETE` этих строк | 200 с текущей корзиной гостя |
| 5 | Проверить БД | Строки B (`qty = 4`) и прошлого визита (`qty = 1`) не изменились |
| 6 | `list_menu(category_id=<категория B>)`, `search_menu` | Пусто; позиции B не находятся |
| 7 | Контекст с `visit_id` другого заведения | `lock_open_visit` не находит визит |

---

## TC-99-002: 401 — только из сессии кодами #9; доменные ошибки — 404/409/422, никогда `guest_session_*` (E-10, FR-12)

**Priority:** Critical
**Type:** Security
**AC:** E-10, FR-12; arch «Влияние на тихий повторный вход»
**E2E Automated:** No
**Автоматизация:** Авто — `tests/test_guest_menu_api.py::test_without_session_401_from_current_guest[*]`, `::test_domain_errors_map_to_codes[*]`, `::test_domain_error_table_never_maps_to_session_codes`, `::test_domain_error_unknown_exception_is_reraised`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Все 7 маршрутов без cookie | 401 `guest_session_required`; сервис и лимитер не вызываются |
| 2 | Сервисы мутаций бросают доменные ошибки | `menu_item_not_found` 404, `menu_item_unavailable` 409, `cart_item_not_found` 404, `cart_qty_limit`/`cart_lines_limit`/`cart_comment_too_long` 422; `visit_closed` 401 (закрытие под блокировкой) |
| 3 | Таблица `DOMAIN_ERRORS` | Нет кодов `guest_session_required`/`guest_session_invalid` |
| 4 | Исключение вне таблицы в `domain_error` | Пробрасывается (500) |

---

## TC-99-003: Закрытый визит — 401 `visit_closed` на чтение и правку корзины (FR-12)

**Priority:** High
**Type:** Security
**AC:** FR-12; #9 (`current_guest`)
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_cart.py::test_http_closed_visit`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Войти по QR, закрыть визит официантом; `GET /cart`, `POST /cart/items` | Оба — 401 `{"detail": {"code": "visit_closed"}}` |

---

## TC-99-004: Ответы и логи гостевого API без `price_tier`, `external_id`, `price_at_add` и текста комментариев (E-23)

**Priority:** High
**Type:** Security
**AC:** E-23, NFR-2
**E2E Automated:** No
**Автоматизация:** Авто — `tests/test_guest_menu_api.py::test_menu_passes_guest_context`, `::test_cart_read`, `::test_dish_response_has_no_internal_fields` (G5), `::test_domain_error_log_has_code_without_comment`; `tests/db/test_guest_cart.py::test_http_menu_and_cart_flow_with_tenant_limits`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Тела `GET /menu`, `/menu/items/{id}`, `/cart` и мутаций (стол `vip`) | Нет `price_at_add`, `price_tier`, `vip`, `external_id`, `visible_to_ai`, `tenant_id` |
| 2 | Лог отказа доменной операции | Только `code` |

---

## TC-100-001: Поиск для ИИ без HTTP: «суп», без глютена, до 6.00, `for_ai` (AC-13)

**Priority:** Critical
**Type:** Functional / AI
**AC:** AC-13; FR-13, ТЗ AI-1, AI-2
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_menu.py::test_search_menu_ai_scenario`.
**Статус прогона:** PASS

### Preconditions
- Супы: «Чечевичный суп» (4.00 / vip 4.50, проверены, без глютена), «Суп-лапша» (5.00, проверены, глютен), «Грибной суп» (4.00, не проверены), «Суп харчо» (9.00, проверены), «Суп дня» (3.00, `visible_to_ai = false`).

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | `search_menu(session, ctx, MenuSearchQuery(query="суп", exclude_allergens=["gluten"], max_price="6.00"), for_ai=True)` | Только «Чечевичный суп», `price = 4.50` (тариф стола `vip`), в JSON — `"4.50"` |

---

## TC-100-002: Фильтры поиска, экранирование `%`/`_`, лимит; скрытые и без цены не находятся (FR-13, E-25, AI-3)

**Priority:** High
**Type:** Functional / Security
**AC:** FR-13, E-25, ТЗ AI-3, NFR-3, Q-7
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_menu.py::test_search_menu_filters`; `tests/test_guest_menu_helpers.py::test_escape_like[*]`, `::test_search_query_validation`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | `query="plov"` (в описании AZ «PLOV», регистр другой) | Найдено по подстроке без учёта регистра; на любом языке (`"плов"` — в составе RU) |
| 2 | `only_available` по умолчанию / `False` | Стоп-лист исключён / включён |
| 3 | `category_id`, `tags_all=["hot"]`, `["hot","meat"]`, `limit=2`, `max_price="0.99"` | Фильтры применяются; результат ограничен |
| 4 | `exclude_allergens=["gluten"]` при непроверенных аллергенах | Пусто — непроверенные исключаются |
| 5 | `query="%"`, `"100%"`, `"v_x"`, `"o_e"` | `%` и `_` — литералы |
| 6 | Скрытая позиция и позиция без цены | Не находятся |
| 7 | `MenuSearchQuery`: `limit` 0 / 21, лишнее поле, `max_price` float | Ошибка валидации; по умолчанию `limit = 10` |

---

## TC-100-003: `visible_to_ai = false` — экран показывает, бот не предлагает; добавленную гостем строку бот видит (E-24, Q-6)

**Priority:** High
**Type:** Functional / AI
**AC:** E-24, Q-6, FR-13
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_menu.py::test_for_ai_hides_not_visible_to_ai`, `::test_category_of_priceless_or_ai_hidden_items_is_not_returned` (G5); `tests/db/test_guest_cart.py::test_guest_added_ai_hidden_item_is_in_cart` (G5).
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | `list_menu` / `list_menu(for_ai=True)` | Экран — обе позиции; бот — без «Суп дня» |
| 2 | `get_dish(for_ai=True)` | `MenuItemNotFoundError`; без `for_ai` — карточка |
| 3 | `search_menu(for_ai=True)` / `for_ai=False` | Без позиции / с ней |
| 4 | Гость добавляет позицию (`resolve_orderable_item`) | Разрешено; в `get_cart` строка `ok` и входит в итог |

---

## TC-100-004: Сервисы `app/guest/*` не зависят от FastAPI; корзина не импортирует модель заказа (NFR-3, AI-1)

**Priority:** High
**Type:** Architecture
**AC:** NFR-3, FR-13, ADR-10.1
**E2E Automated:** No
**Автоматизация:** Авто — `tests/test_import_boundaries.py::test_guest_services_do_not_import_http_layer`, `::test_guest_cart_does_not_import_orders`; `tests/test_guest_menu_api.py::test_cart_service_has_no_rate_limiter_and_no_order_submit` (G5).
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Сканирование импортов `app/guest/*`, `app/schemas/*` | Нет `fastapi`, `app.api` |
| 2 | Импорты `app/guest/cart.py` | Нет `app.models.order` |

---

## TC-101-001: `updateCartLine` при 409 отклоняется `ApiError` с кодом; при 200 — типизированная `GuestCart` (AC-14)

**Priority:** Critical
**Type:** Functional (frontend)
**AC:** AC-14; FR-14
**E2E Automated:** No
**Автоматизация:** Авто — `frontend/src/api/client.test.ts::«корзина гостя › AC-14: updateCartLine при 409 menu_item_unavailable отклоняется ApiError с кодом»`, `::«корзина гостя › updateCartLine: PATCH /api/guest/v1/cart/items/{lineId} — 200 возвращает корзину»`; `npm run typecheck`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Backend отвечает 409 `{"detail": {"code": "menu_item_unavailable"}}`; `updateCartLine(lineId, {qty: 2})` | Промис отклоняется `ApiError`, `status = 409`, `code = "menu_item_unavailable"` |
| 2 | Ответ 200 | Возвращается `GuestCart`; запрос `PATCH`, JSON-тело `{qty: 2}` |

---

## TC-101-002: Функции клиента меню и корзины — методы, пути, тела (FR-14)

**Priority:** High
**Type:** Functional (frontend)
**AC:** FR-14
**E2E Automated:** No
**Автоматизация:** Авто — `frontend/src/api/client.test.ts::«меню гостя › getMenu: GET /api/guest/v1/menu без тела, деньги строкой»`, `::«меню гостя › getDish: путь с экранированным id; 404 menu_item_not_found → ApiError»`, `::«корзина гостя › getCart: GET /api/guest/v1/cart»`, `::«корзина гостя › addCartItem: POST /api/guest/v1/cart/items с JSON-телом»`, `::«корзина гостя › removeCartLine: …»`, `::«корзина гостя › clearCart: DELETE /api/guest/v1/cart»`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | `getMenu()`, `getCart()` | `GET` без тела; деньги — строки |
| 2 | `getDish(id)` с символами, требующими экранирования | `id` в пути экранирован |
| 3 | `addCartItem({menu_item_id, qty, comment})` | `POST`, `Content-Type: application/json` |
| 4 | `removeCartLine(id)`, `clearCart()` | `DELETE` без тела; ответ — корзина |

---

## TC-101-003: Новые коды ошибок в `ApiError`; 422 валидации без кода (FR-14)

**Priority:** High
**Type:** Negative (frontend)
**AC:** FR-14, E-12
**E2E Automated:** No
**Автоматизация:** Авто — `frontend/src/api/client.test.ts::«корзина гостя › ответ %i {detail: {code: %s}} → ApiError с кодом»` (`cart_item_not_found` 404, `cart_qty_limit`/`cart_lines_limit`/`cart_comment_too_long` 422, `rate_limited` 429, `visit_closed` 401), `::«корзина гостя › 422 валидации тела (массив detail) → ApiError без кода»`, `::«меню гостя › getDish: … 404 menu_item_not_found → ApiError»`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Ответы с каждым из 6 новых кодов и `rate_limited`, `visit_closed` | `ApiError` с соответствующими `status` и `code` |
| 2 | 422 с `detail`-массивом | `ApiError`, `status = 422`, `code = null` |

---

## Для G6

Ручные TC, которые нельзя выполнить локально (нужен целевой сервер, данные пилота или `scaled` с настоящим Redis). Статус — **НЕ ВЫПОЛНЕН, отложен на G6**, G5 не блокируют:

| TC | Что проверить | Где |
|----|---------------|-----|
| TC-88-008 | Замер `GET /menu` на ~2000 позициях: p95 < 100 мс на сервере, размер ответа с gzip, загрузка на слабой мобильной сети | Целевой сервер (`single` / `scaled`) |
| TC-88-009 | Меню и корзина на данных пилота (restoran): цены VIP, названия AZ/RU (носитель языка), скрытые позиции и стоп-лист после синхронизации | Целевой сервер с меню пилота |
| TC-98-005 | Rate-limit корзины в `scaled` с Redis: общий счётчик реплик, fail-open при остановке Redis | Docker Compose (`scaled`) |

Вёрстка 360 px и тексты экрана меню и корзины на AZ к #10 не относятся — экрана в #10 нет (FR-14: только клиент API), они войдут в TC #13.

## Известные ограничения

- **TC-96-004 — переполнение суммы корзины.** `line_total`/`total` > 99 999 999,99 → 500 (ошибка валидации `MoneyStr`). Решение владельца 2026-12-16 (DEC-020): не исправлять, на реальных ценах недостижимо. Не дефект.
- **TC-97-008 — E-30.** Строку сверх сниженного `max_qty` нельзя уменьшить до значения выше нового лимита (`PATCH` → 422). Решение владельца (DEC-020) — ожидаемое поведение.
- **TC-95-004 — слияние строк недоступной позиции при смене комментария** (arch «Реализация» п. 7): `qty` строки позиции из стоп-листа/скрытой может вырасти слиянием; строка вне итога, заказ с ней не отправится (#12). Фиксация текущего поведения.
- **Живое обновление корзины на других телефонах стола** — нет в #10 (D-3, DEC-019), обязательно в #13.
- **Чтение меню и корзины без лимита по IP** — #26 (отступление от ТЗ NFR-4 принято владельцем).

## Related TCs
- TC-75-004 (#9, `GuestRoute`: 503 `try_again`, `no-store` на всех ответах) — используется гостевым API меню и корзины: TC-88-007, TC-89-005, TC-92-003.
- TC-77-004 / TC-77-005 (#9, rate-limit входа и fail-open) — вход переведён на общий `check_rate_limit` (`app/api/rate_limits.py`); INFO отказа по лимиту теперь «Запрос отклонён лимитом частоты» (логгер `app.api.rate_limits`, arch «Реализация» п. 1): TC-98-001, TC-98-004.
- TC-80-001…TC-80-003, TC-81-001 (#9, сессия и 401) — `current_guest` дополнительно строит `GuestContext.cart_limits`: TC-97-007, TC-99-002, TC-99-003.
- TC-39-004 / TC-40-001 (`RateLimiter` single/scaled) — лимит правок корзины: TC-98-001, TC-98-005.
- TC-50-* (#7, модель меню), TC-61-*…TC-67-* (#8, синхронизация меню) — источник цен, скрытия и стоп-листа: TC-88-001, TC-91-001, TC-95-001, TC-88-009.
- TC-41-005 (клиент API `/health`) — клиент расширен функциями меню и корзины: TC-101-001…TC-101-003.

## Сводка

Всего 68 TC: авто 64 — PASS (2026-12-16; TC-94-003 и TC-95-004 автоматизированы qa-lead в G5); статическая 1 — TC-96-004 (известное ограничение, не выполнялся); ручные 3 — TC-88-008, TC-88-009, TC-98-005 (НЕ ВЫПОЛНЕН, отложены на G6).

### AC и граничные случаи → TC

| AC / E | Story | TC |
|--------|-------|----|
| AC-1 | #88 | TC-88-001, TC-88-009 (ручной) |
| AC-2 | #89 | TC-89-001 |
| AC-3 | #91 | TC-91-001 |
| AC-4 | #95 | TC-95-001 |
| AC-5 | #90 | TC-90-001 |
| AC-6 | #92 | TC-92-001 |
| AC-7 | #93 | TC-93-001 |
| AC-8 | #94 | TC-94-001 |
| AC-9 | #96 | TC-96-001 |
| AC-10 | #97 | TC-97-001 |
| AC-11 | #98 | TC-98-001, TC-98-005 (ручной) |
| AC-12 | #99 | TC-99-001 |
| AC-13 | #100 | TC-100-001 |
| AC-14 | #101 | TC-101-001 |
| E-1 | #88, #96 | TC-88-001, TC-89-004, TC-90-002 |
| E-2 | #88, #91 | TC-91-002, TC-96-002 |
| E-3 | #88 | TC-88-002 |
| E-4 | #89 | TC-89-003 |
| E-5 | #89, #92 | TC-89-005 |
| E-6 | #91 | TC-91-003 |
| E-7 | #95 | TC-95-002, TC-95-003 |
| E-8 | #90 | TC-90-003 |
| E-9 | #90, #99 | TC-90-004 |
| E-10 | #90, #99 | TC-99-002 |
| E-11 | #92 | TC-92-002 |
| E-12 | #92 | TC-92-003 |
| E-13 | #93 | TC-93-002 |
| E-14 | #93, #97 | TC-93-003 |
| E-15 | #93 | TC-93-004 |
| E-16 | #94 | TC-94-001, TC-94-003 |
| E-17 | #92, #96 | TC-92-004 |
| E-18 | #97 | TC-97-002 |
| E-19 | #97 | TC-97-003 |
| E-20 | #98 | TC-98-002, TC-98-003 |
| E-21 | #98 | TC-98-004, TC-98-005 (ручной) |
| E-22 | #99 | TC-99-001 |
| E-23 | #99 | TC-89-006, TC-93-005, TC-99-004 |
| E-24 | #100 | TC-100-003, TC-91-003 |
| E-25 | #100 | TC-100-002 |
| E-26 | все | TC-88-007 |
| E-27 | #97 | TC-97-004 |
| E-28 | #97 | TC-97-005 |
| E-29 | #97 | TC-97-006 |
| E-30 | #97 | TC-97-007, TC-97-008 (DEC-020) |
| NFR-1 | #88 | TC-88-005, TC-88-006, TC-88-008 (ручной) |
| NFR-2 | #90, #99 | TC-90-005, TC-89-006, TC-99-004 |
| NFR-3 | #100 | TC-100-004, TC-100-002 |
| NFR-4 | #90 | TC-90-003, TC-90-004 |
| NFR-5 | все | TC-98-005 (ручной, `scaled`) |
| NFR-6 | все | покрыто авто-TC (unit + db + Vitest) |
| DEC-020 | #88, #96, #97 | TC-88-005, TC-96-004, TC-97-008 |
