# Test Cases: Feature #12 — Оформление заказа: идемпотентность и перепроверка цены

**Feature:** #12 (stories #103–#114, AC-1…AC-12)
**Spec:** docs/specs/feature-12-place-order.md (FR-1…FR-12, NFR-1…NFR-6, E-1…E-32, D-1…D-3, Q-1…Q-5)
**Arch:** docs/arch/feature-12-place-order.md (ADR-12.1…12.7, «API Contracts», раздел «Реализация (после G4, 2026-12-29)»)
**Решения:** DEC-020 (сумма сверх предела в `GET /cart`; лимиты корзины), DEC-021 (ключ и версия корзины), DEC-022 (данные рядом с `code`), DEC-023 (единственная точка создания заказа, события после COMMIT), DEC-024 (`hide_parameters`)
**Story memory:** .claude/memory/stories/story-12.md
**Created:** 2026-12-29

Обозначения: **Авто** — тест выполняется автоматически: backend — пути относительно `backend/` (`tests/db/` — маркер `db`, нужен PostgreSQL), frontend — `frontend/src/` (Vitest); имя теста — `файл::функция` (pytest, вместе со всеми параметрами) или `файл::«describe › it»` (Vitest); **Ручной** — шаги вручную; **Статическая** — проверка чтением. Пометка «(G5)» — тест дописан в G5.

**Статус прогона** — 2026-12-29 (qa-lead, G5), локально на Windows, код приложения — c395b75: backend без БД — 1943 passed, 14 xfailed (TC-103-004, #117); backend `-m db` (PostgreSQL) — 442 passed; frontend — 170 passed. Покрытие файлов #12 — 100% строк и ветвей. Тесты с настоящим Redis (маркер `scaled`) и Linux — в CI. Ручные TC (TC-103-018, TC-104-009, TC-111-004) не выполнены и G5 не блокируют.

Решения, от которых зависят ожидаемые результаты:
- **Q-1, DEC-021:** совпавшая `cart_version` — подтверждение показанной суммы, даже при `price_changed: true`. Отдельного «Согласен с новой ценой» в запросе нет.
- **Порядок проверок:** сессия → лимит частоты → тело → визит под блокировкой → ключ → пустая корзина → предел суммы → недоступные строки → версия. Битый JSON — 422 раньше всех.
- **Q-3, ADR-12.5:** предел суммы проверяется раньше недоступных строк: корзину с такой суммой нельзя вернуть в теле 409.
- **Q-5:** заказ с недоступной строкой отклоняется целиком.
- **Q-4, ADR-12.7:** счётчик отправок отдельный от корзины, число общее; при сбое лимитера отправка идёт без лимита.

Общее предусловие для db-тестов: миграции применены; заведение «Кафе А», стол «VIP 1» с тарифом `vip`, открытый визит; меню: «Шашлык» 8.00 (`vip` 10.00), «Чай» 2.00, «Суп» 4.50, «Долма» 6.00. В тестах гонок — два обычных стола одного заведения, отдельные соединения и настоящий `COMMIT`; ожидание блокировки подтверждается через `pg_blocking_pids`.

---

## TC-103-001: Отправка корзины визита заказом официанту (AC-1)

**Priority:** Critical
**Type:** Functional
**AC:** AC-1; FR-1, NFR-2, NFR-3, ADR-12.4
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_orders.py::test_ac1_submit_creates_order_from_cart`; `tests/test_guest_orders_api.py::test_created_order_is_201`.
**Статус прогона:** PASS

### Preconditions
- Стол с тарифом `vip`, открытый визит, гость вошёл по QR (язык `ru`).
- В корзине «Шашлык» (`vip` 10.00) `qty = 2`, «без лука», и «Чай» (только `default` 2.00) `qty = 1`.

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | `GET /api/guest/v1/cart` | `total: "22.00"` и `version`, та же, что в ответе последней правки корзины |
| 2 | `POST /api/guest/v1/orders` `{idempotency_key, cart_version}` | 201, `Cache-Control: no-store`; `status: "submitted"`, `currency: "AZN"`, `total: "22.00"`, `item_count: 3`; строки «Шашлык» 2 × 10.00 = 20.00 «без лука» и «Чай» 1 × 2.00; `created_at` с часовым поясом |
| 3 | Просмотреть тело ответа | Нет `price_tier`, `tenant_id`, `visit_id`, `idempotency_key`, полей `pos_*` и персонала |
| 4 | Проверить `orders`, `order_items` | Один заказ визита: `submitted`, `price_tier = "vip"`, `total = 22.00`, ключ запроса; строки со снимком кассового названия, `qty`, `price_at_order`, `comment` |
| 5 | Проверить `order_events` | Одно событие `created`: `from_status = NULL`, `to_status = submitted`, `actor_type = guest`, `actor_id = NULL`; payload `{total, currency, item_count: 3, line_count: 2}` — без комментариев и названий |
| 6 | Проверить корзину и визит | Корзина пуста; `visits.last_activity_at` обновлён |

---

## TC-103-002: Поле `version` в корзине: обязательное, есть и у пустой корзины

**Priority:** High
**Type:** Functional
**AC:** FR-1, ADR-12.2
**E2E Automated:** No
**Автоматизация:** Авто — `tests/test_guest_cart_version.py::test_version_is_required_in_schema`, `::test_build_cart_totals_and_version`, `::test_empty_cart_has_version_and_zero_total`, `::test_version_is_short_hex_accepted_by_request_schema`; `tests/db/test_guest_orders.py::test_ac1_submit_creates_order_from_cart`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Собрать `GuestCartOut` без `version` | Ошибка валидации схемы: значения по умолчанию нет |
| 2 | Собрать корзину из доступной, недоступной и пропавшей строк | Итог и `item_count` — только по строкам `ok`; `version` равна `cart_version` тех же строк |
| 3 | Пустая корзина | `lines: []`, `total: "0.00"`, `version` есть |
| 4 | Формат версии | 32 символа hex, помещается в предел поля `cart_version` (64) |
| 5 | Сравнить `version` в ответах `POST /cart/items` и `GET /cart` | Совпадает |

---

## TC-103-003: Валидация тела: неверный ключ, нет версии, лишние поля — 422 (E-26)

**Priority:** Critical
**Type:** Negative / Security
**AC:** E-26, E-27 (длина версии); FR-1, NFR-2
**E2E Automated:** No
**Автоматизация:** Авто — `tests/test_guest_orders_api.py::test_body_validation`, `::test_only_json_body`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | `{}`; только ключ; только версия; `idempotency_key` не UUID или `null` | 422, `detail` — список ошибок, `no-store` |
| 2 | `cart_version` пустая, длиной 65 или `null` | 422 |
| 3 | Лишние `total`, `items`, `table_id`, `visit_id` | 422: цену, состав, стол и визит клиент передать не может |
| 4 | Тело form-data или `text/plain` | 422 (защита от CSRF, как в #9) |
| 5 | Проверить сервис | Не вызван ни разу: записать нечего |

---

## TC-103-004: Тело, значение которого нельзя вернуть в JSON/UTF-8, — 422, а не 500 (LOW-1)

**Priority:** Medium
**Type:** Negative / Security
**AC:** E-26, E-27; security review #12 LOW-1
**E2E Automated:** No
**Автоматизация:** Авто — `tests/test_guest_body_errors.py::test_unserializable_body_is_422` (строгий xfail), `::test_unserializable_body_never_reaches_service` (G5).
**Статус прогона:** FAIL — известный дефект #117 (до #12), G5 не блокирует; тест — xfail

### Preconditions
- Действующая сессия гостя, лимит частоты не исчерпан.

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | `POST /api/guest/v1/orders` с каждым телом из списка: (а) `NaN`, `Infinity`, `-Infinity` или число вне диапазона (`1e999`) в ключе, версии, лишнем поле, в том числе вложенном, либо как всё тело; (б) одиночный суррогат (`"\ud800"`) в ключе, версии, значении или имени лишнего поля либо как всё тело; (в) тело не в UTF-8 с `Content-Type`, отличным от JSON, или без него | 422 валидации, `Cache-Control: no-store`; не 500 |
| 2 | Проверить сервис | Не вызван, данные не меняются |

### Notes
Ожидаемый результат — по spec. Дефект известен: стандартный ответ 422 возвращает присланное значение, и `GuestRoute` (`backend/app/api/guest.py`, код до #12) отвечает 500, если его нельзя сериализовать. Данные при этом не меняются. Затронуты все маршруты на `GuestRoute`, в том числе `/entry`. Результат G5: шаг 1 — **не выполняется** (500 без `no-store`, тело `Internal Server Error`), шаг 2 — выполняется. Без сессии `/orders` отвечает 401, на `/entry` сессия не нужна. Исправление — #117; после него снять `xfail`. Контроль: тело не в UTF-8 с JSON-типом, число длиннее 4300 цифр и чрезмерная вложенность дают 400, а не 500.

---

## TC-103-005: Порядок отказов: 401 → 429 → 422; битый JSON — 422 раньше всех

**Priority:** High
**Type:** Negative
**AC:** Spec «Порядок проверок»; FR-1, FR-9
**E2E Automated:** No
**Автоматизация:** Авто — `tests/test_guest_orders_api.py::test_order_of_checks_session_then_limit_then_body`, `::test_malformed_json_is_422_before_limit`, `::test_errors_without_cart`, `::test_error_table_never_maps_to_session_codes`, `::test_unknown_domain_error_is_reraised`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Без сессии, тело `{}`, лимит исчерпан | 401 `guest_session_required`; счётчик лимита не тронут |
| 2 | С сессией, тело `{}`, лимит исчерпан | 429 `rate_limited` |
| 3 | С сессией, тело `{}`, лимит не исчерпан | 422 валидации; запрос посчитан |
| 4 | Синтаксически битый JSON | 422, `no-store`; лимит и сервис не вызваны (исключение, оговорённое в spec) |
| 5 | Доменные отказы `visit_closed`, `idempotency_key_conflict`, `order_total_limit` | 401, 409, 422; в теле только `code` |
| 6 | Неизвестное доменное исключение | Пробрасывается, а не маскируется чужим кодом |

---

## TC-103-006: Всё или ничего: сбой после вставки заказа откатывает транзакцию (NFR-1)

**Priority:** Critical
**Type:** Resilience
**AC:** NFR-1; FR-1, ADR-12.4
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_orders.py::test_failure_after_insert_rolls_back_everything`; `tests/db/test_guest_orders_races.py::test_failed_transaction_leaves_nothing_committed`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Сбой при очистке корзины или обновлении визита (заказ в этой транзакции уже вставлен) | Ошибка; число заказов и событий, корзина и `last_activity_at` прежние |
| 2 | Посмотреть БД из другого соединения | Нет заказа, строк и события; корзина цела |
| 3 | Повторить с тем же ключом | Заказ создаётся: ключ не занят, блокировка визита снята |

---

## TC-103-007: Отправка одновременно с закрытием визита: заказа в закрытом визите не бывает (E-6, E-8)

**Priority:** Critical
**Type:** Concurrency / Negative
**AC:** E-6, E-8; NFR-1, ADR-12.4
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_orders_races.py::test_close_before_submit`, `::test_submit_before_close`; `tests/db/test_guest_orders.py::test_http_closed_visit`; `tests/db/test_guest_orders_races.py::test_http_visit_closed_after_session_check` (G5).
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Закрытие получило блокировку визита раньше отправки | `VisitClosedError` (HTTP 401 `visit_closed`); заказа, строк и событий нет, корзина цела |
| 2 | Отправка получила блокировку раньше закрытия | Заказ создан, затем визит закрыт; `closed_at` не раньше `last_activity_at` |
| 3 | HTTP: визит уже закрыт, отправка с новым ключом | 401 `{"detail": {"code": "visit_closed"}}`, новых заказов нет |

### Notes
В HTTP-тесте закрытый визит отклоняет проверка сессии (`current_guest`). Проверку под блокировкой, которую требует E-6, подтверждает `test_close_before_submit`.

---

## TC-103-008: Меню изменилось во время или после отправки — заказ по подтверждённой цене (E-12, D-2)

**Priority:** Critical
**Type:** Concurrency
**AC:** E-12; D-2, FR-1, ADR-12.4
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_orders_races.py::test_price_sync_during_submit`; `tests/db/test_guest_orders.py::test_order_keeps_prices_after_menu_change`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Цена 4.50 → 9.99 зафиксирована после чтения корзины, но до вставки строк заказа | Заказ создан; `total`, `price_at_order` и `total` события — 4.50 |
| 2 | Добавить то же блюдо в корзину после отправки | Корзина — по 9.99 |
| 3 | После отправки изменить цену, кассовое название и скрыть позицию; повторить ключ | Заказ прежний: цена 4.50, снимок названия и сумма не изменились |

---

## TC-103-009: Правка корзины после отправки остаётся для дозаказа (E-3)

**Priority:** High
**Type:** Concurrency
**AC:** E-3; FR-1, FR-7, NFR-1
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_orders_races.py::test_cart_edit_after_submit`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Отправка первой ждёт блокировку визита, за ней — добавление того же супа и `PATCH` отправленной строки | Заказ создан только из показанной строки (`qty = 1`) |
| 2 | Итог добавления | Новая строка с другим `id`, `qty = 1`, остаётся в корзине |
| 3 | Итог `PATCH` | `CartLineNotFoundError` (404 `cart_item_not_found`) |

---

## TC-103-010: Сниженные лимиты корзины не мешают отправке (E-23)

**Priority:** Medium
**Type:** Functional
**AC:** E-23; DEC-020
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_orders.py::test_lowered_limits_do_not_block_order`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | В корзине суп `qty = 18` с комментарием и чай; лимиты снижены до `max_qty = 1`, `max_lines = 1`, `comment_max = 0`; отправить | Заказ создан, `item_count = 19` |

---

## TC-103-011: Позиция с ценой 0.00 (E-30)

**Priority:** Low
**Type:** Functional
**AC:** E-30
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_orders.py::test_zero_price_order`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Корзина из чая по 0.00; отправить | Заказ создан, `total = 0.00` |

---

## TC-103-012: Меню давно не обновлялось — заказ принимается по последнему снимку (E-31)

**Priority:** High
**Type:** Functional
**AC:** E-31; D-2, ТЗ INT-4
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_orders.py::test_stale_menu_order_uses_last_snapshot` (G5).
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Последняя синхронизация меню — давно; отправить корзину с актуальной `version` | Заказ создан по ценам последнего снимка; отказа из-за возраста меню нет |

---

## TC-103-013: Строки одного блюда с разными комментариями; корзина соседнего стола не тронута

**Priority:** Medium
**Type:** Functional / Security
**AC:** FR-1, D-1, NFR-2
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_orders.py::test_same_dish_with_different_comments`, `::test_only_own_visit_cart_is_cleared`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Суп с комментариями «острый», без комментария, «без лука»; отправить, затем повторить ключ | Три отдельные строки в порядке корзины; повтор возвращает тот же порядок |
| 2 | У соседнего стола в корзине чай; отправить корзину своего стола | В заказе только свои строки; чай соседа остался в его корзине |

---

## TC-103-014: Число SQL-запросов не зависит от числа строк (NFR-4)

**Priority:** Medium
**Type:** Performance
**AC:** NFR-4
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_orders.py::test_query_count_does_not_depend_on_lines`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Отправить корзину из 1 и из 10 строк, посчитать запросы сервиса | Одинаково и не больше 9 |
| 2 | Повторить ключ для обоих заказов | По 3 запроса |

---

## TC-103-015: В логах нет корзины, комментариев и ключа (NFR-3)

**Priority:** High
**Type:** Security
**AC:** NFR-3; DEC-022, DEC-024
**E2E Automated:** No
**Автоматизация:** Авто — `tests/test_guest_orders_api.py::test_log_has_no_cart_comment_or_key`, `::test_cart_error_text_has_no_cart`; `tests/test_db_session.py::test_engine_hides_sql_parameters_in_error_text`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Создание заказа | В логе UUID заказа; нет комментария, названия блюда, ключа и версии |
| 2 | Отказы `cart_changed`, `cart_has_unavailable`, `idempotency_key_conflict` | В логе только `code` |
| 3 | Текст и `repr` исключения с корзиной | Корзины нет: она атрибут, а не аргумент |
| 4 | Ошибка БД на `INSERT` через `describe_error` | Параметров запроса (комментария) в тексте нет |

### Notes
Содержимое события `created` проверяет TC-103-001. Значения, которые вписал в текст сам PostgreSQL (`DETAIL`), `hide_parameters` не скрывает — LOW-2, DEC-024.

---

## TC-103-016: Контракт OpenAPI: маршрут и коды ответов

**Priority:** Low
**Type:** Functional
**AC:** FR-1; arch «API Contracts»
**E2E Automated:** No
**Автоматизация:** Авто — `tests/test_guest_orders_api.py::test_openapi_describes_order_route`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | `GET /openapi.json` | `/api/guest/v1/orders` — только `POST`; описаны 200, 201, 401, 409, 422, 429, 503 |

### Notes
Тело 422 `order_total_limit` в схеме не описано намеренно (arch «Реализация», п. 6).

---

## TC-103-017: Нет новых миграций, переменных окружения и зависимостей (NFR-5)

**Priority:** Low
**Type:** Статическая
**AC:** NFR-5
**E2E Automated:** No
**Автоматизация:** Статическая — просмотр `git diff --name-only main...HEAD`; работа на Windows и Linux — матрица CI.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Просмотреть список изменённых файлов ветки | Нет ревизий Alembic, `.env.example`, `app/core/config.py`, `pyproject.toml`, `uv.lock`, `package.json` |
| 2 | Проверить CI ветки | Джобы Linux и Windows зелёные |

---

## TC-103-018: Ручной — отправка заказа на данных пилота

**Priority:** Medium
**Type:** Functional (Ручной)
**AC:** AC-1, AC-3, AC-5, AC-7; ТЗ приложение A
**E2E Automated:** No
**Автоматизация:** Ручной.
**Статус прогона:** Ручной, не выполнен (выполнить в G6)

### Preconditions
- Целевой сервер, меню пилота импортировано (#8); есть обычный стол и стол с тарифом VIP; тестовый визит, который можно закрыть после проверки.

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Обычный стол и стол VIP: собрать корзину, отправить | 201; суммы совпадают с ценами кассы для тарифа стола |
| 2 | Сравнить `order_items` с кассой | Снимок названия и цена соответствуют позициям кассы, азербайджанские буквы не искажены |
| 3 | Собрать корзину, изменить цену блюда в кассе, синхронизировать меню, отправить с прежней версией | 409 `cart_changed` с новой суммой; отправка с новой версией — 201 |
| 4 | Поставить блюдо корзины в стоп-лист, синхронизировать, отправить | 409 `cart_has_unavailable`; после удаления строки — 201 |
| 5 | Отправить дозаказ за тем же столом | 201, второй заказ того же визита |

### Notes
Запросы — через HTTP с cookie гостя, экран #13 не нужен. Данные заведения в отчёт и репозиторий не переносить.

---

## TC-104-001: Повтор с тем же ключом — тот же заказ, корзина не тронута (AC-2, E-5)

**Priority:** Critical
**Type:** Functional
**AC:** AC-2, E-5; FR-2, ADR-12.1
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_orders.py::test_ac2_repeat_returns_same_order`; `tests/test_guest_orders_api.py::test_repeated_key_is_200_with_same_body`; `tests/db/test_guest_orders.py::test_http_old_key_with_current_version` (G5).
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Отправить корзину с ключом K | 201 |
| 2 | Добавить «Чай», повторить запрос с K и прежней `cart_version` | 200, `no-store`, тело совпадает с ответом 201 |
| 3 | Проверить БД | Один заказ и одно событие; «Чай» остаётся в корзине; `last_activity_at` не изменился |

### Notes
Это и отрицательный сценарий для клиента: со старым ключом новые блюда не уйдут, для них нужен новый ключ (D-3, #13).

---

## TC-104-002: Двойное нажатие: параллельные запросы с одним ключом — один заказ (E-1)

**Priority:** Critical
**Type:** Concurrency
**AC:** E-1; FR-2, NFR-1, ADR-12.1
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_orders_races.py::test_same_key_in_parallel_creates_one_order`; `tests/db/test_guest_orders_races.py::test_http_double_tap` (G5).
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Четыре соединения одновременно отправляют корзину с одним ключом; все ждут блокировку визита | Один результат `created`, три — повтор; во всех один и тот же заказ |
| 2 | Проверить БД | Один заказ, одна строка, одно событие; корзина пуста |

### Notes
Проверяется сервис; соответствие `created` → 201 и повтор → 200 — TC-104-001.

---

## TC-104-003: Повтор после решения официанта — текущий статус, нового заказа нет (E-24)

**Priority:** High
**Type:** Functional
**AC:** E-24; FR-2
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_orders.py::test_repeat_after_staff_decision`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Перевести заказ в `confirmed`, `rejected`, `escalated`; повторить ключ с посторонней версией | Тот же заказ с текущим статусом; заказ в БД один |

---

## TC-104-004: Повтор после правки официантом: убранные строки не отдаются (E-24)

**Priority:** High
**Type:** Functional
**AC:** E-24; FR-2
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_orders.py::test_repeat_hides_lines_removed_by_staff`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Официант убрал суп, статус `edited`, `total = 2.00`; повторить ключ | Только «Чай», `item_count = 1`, `total = 2.00` (из `orders.total`) |
| 2 | Убрать все строки, повторить | `items = []`, `item_count = 0` |

---

## TC-104-005: Повтор с телефона на другом языке (E-25)

**Priority:** Medium
**Type:** Functional
**AC:** E-25; FR-1, FR-2
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_orders.py::test_http_other_language_sees_same_version_and_order`; `tests/test_guest_cart_version.py::test_version_ignores`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Телефоны `ru` и `az` читают корзину | `version` одинаковая |
| 2 | Отправить с `ru`, повторить ключ с `az` | Тот же `id`; названия на языке телефона, без перевода — кассовое название |

---

## TC-104-006: Визит закрыт до повтора — 401, заказ остаётся (E-7)

**Priority:** High
**Type:** Negative
**AC:** E-7; ADR-12.1
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_orders_races.py::test_context_of_closed_visit_with_same_key`; `tests/db/test_guest_orders.py::test_http_closed_visit`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Создать заказ с ключом K, закрыть визит, повторить K | 401 `visit_closed` |
| 2 | Проверить БД | Заказ на месте, второго нет |

---

## TC-104-007: БД недоступна — 503 `try_again` (E-4)

**Priority:** High
**Type:** Negative
**AC:** E-4; `GuestRoute` #9
**E2E Automated:** No
**Автоматизация:** Авто — `tests/test_guest_orders_api.py::test_database_unavailable_is_try_again`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Сервис бросает `OperationalError` | 503 `{"detail": {"code": "try_again"}}`, `no-store`; текста ошибки БД в теле нет |

---

## TC-104-008: Обрыв соединения точно на COMMIT: повтор с тем же ключом даёт один заказ (E-4)

**Priority:** Critical
**Type:** Resilience
**AC:** E-4; NFR-1, ADR-12.1
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_orders_commit_loss.py::test_connection_lost_before_commit_reaches_server`, `::test_connection_lost_after_server_committed` (G5): TCP-прокси разбирает протокол PostgreSQL и рвёт соединение на `COMMIT` транзакции с заказом.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | `COMMIT` не дошёл до PostgreSQL | 503 `try_again`; заказа нет, корзина цела |
| 2 | Повторить с тем же ключом и версией | 201, один заказ |
| 3 | `COMMIT` выполнен, ответ потерян | 503 `try_again`; заказ в БД есть, корзина пуста |
| 4 | Повторить с тем же ключом и версией | 200, тот же заказ; второго нет |

---

## TC-104-009: Ручной — двойное нажатие и два телефона при слабой связи

**Priority:** High
**Type:** Resilience (Ручной)
**AC:** AC-2, AC-6; E-1, E-2, E-4, D-3
**E2E Automated:** No
**Автоматизация:** Ручной: нужен экран итога (#13).
**Статус прогона:** Ручной, не выполнен (выполнить в #13)

### Preconditions
- Два реальных телефона за одним столом, мобильная сеть со слабым сигналом или ограничение скорости.

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Один телефон: дважды быстро нажать «Отправить официанту» | Один заказ, экран показывает его |
| 2 | Включить авиарежим сразу после нажатия, вернуть связь, повторить с экрана | Один заказ: телефон повторил с тем же ключом |
| 3 | Два телефона одновременно нажимают кнопку для одной корзины | Один заказ; на втором — понятное сообщение, что корзина уже отправлена |
| 4 | Добавить блюдо и отправить снова | Второй заказ того же визита: ключ сменился |

---

## TC-105-001: Цена изменилась после показа итога — 409 `cart_changed` с новой корзиной (AC-3)

**Priority:** Critical
**Type:** Negative
**AC:** AC-3; FR-3, ТЗ INT-3, ADR-12.2, ADR-12.3
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_orders.py::test_ac3_ac4_changed_price_needs_confirmation`; `tests/test_guest_orders_api.py::test_cart_errors_carry_actual_cart`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Суп `qty = 2`, показано 9.00; цена 4.50 → 5.00; отправить с прежней версией | 409 `{"detail": {"code": "cart_changed", "cart": …}}`, `no-store` |
| 2 | Проверить `cart` | Совпадает с `GET /cart`: `total: "10.00"`, `price_changed: true`, новая `version` |
| 3 | Проверить БД | Заказа нет; строки корзины, `price_at_add` = 4.50 и активность визита прежние |

---

## TC-105-002: Правка состава, количества или комментария требует новой версии (FR-3)

**Priority:** High
**Type:** Negative
**AC:** FR-3, E-3; ADR-12.2
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_orders.py::test_cart_edit_requires_new_version`, `::test_replacing_dish_with_same_price_is_detected`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | После показа итога изменить `qty`, комментарий, добавить или удалить строку; отправить с прежней версией | `cart_changed` с актуальной корзиной; данные не изменились |
| 2 | Заменить блюдо другим с той же ценой | `cart_changed`, хотя сумма та же |

---

## TC-105-003: Правка корзины раньше отправки в очереди на блокировку (E-3)

**Priority:** High
**Type:** Concurrency
**AC:** E-3; FR-3, NFR-1
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_orders_races.py::test_cart_edit_before_submit`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Добавление чая и отправка ждут блокировку, добавление — первым | Чай добавлен; отправка — `cart_changed` с корзиной на 6.50; заказа нет |
| 2 | Отправить с новой версией и тем же ключом | Заказ на 6.50 |

---

## TC-105-004: Цена вернулась к показанной — заказ создаётся (E-9)

**Priority:** Medium
**Type:** Functional
**AC:** E-9; FR-3
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_orders.py::test_price_returned_before_submit`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Цена 4.50 → 5.00 → 4.50; отправить с версией первого показа | Заказ создан |

---

## TC-105-005: Стол переведён на другой тариф (E-13)

**Priority:** High
**Type:** Functional
**AC:** E-13; FR-3, ADR-12.2
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_orders.py::test_table_tier_change`; `tests/db/test_guest_orders.py::test_http_table_moved_to_other_tier` (G5).
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Корзина показана по `vip` (10.00), отправка по `default` (8.00) | `cart_changed`, `total` 8.00 |
| 2 | Блюдо с одинаковой ценой в обоих тарифах | Заказ создан с `price_tier = "default"` |

### Notes
Тариф в тесте меняется в контексте гостя, а не в таблице `tables`; в приложении `current_guest` читает его из БД на каждый запрос.

---

## TC-105-006: Произвольная строка версии — 409, а не 422 или 500 (E-27)

**Priority:** Medium
**Type:** Negative
**AC:** E-27; FR-3
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_orders.py::test_arbitrary_version_is_cart_changed`; `tests/test_guest_orders_api.py::test_any_short_version_reaches_service`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Отправить с версией «x», кириллицей, 64 символами | Валидация пройдена, результат — `cart_changed` |
| 2 | Пустая или длиной 65 | 422 — TC-103-003 |

---

## TC-105-007: Состав отпечатка корзины (ADR-12.2)

**Priority:** High
**Type:** Functional
**AC:** FR-3, E-25, NFR-6; DEC-021
**E2E Automated:** No
**Автоматизация:** Авто — `tests/test_guest_cart_version.py::test_version_reference_value`, `::test_version_ignores`, `::test_version_depends_on`, `::test_version_depends_on_currency`, `::test_comment_cannot_imitate_other_fields`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Изменить порядок строк, запись цены 4.5/4.50, названия, `price_at_add` | Версия та же |
| 2 | Изменить `qty`, комментарий, статус, цену, позицию, `id` строки, состав, валюту | Версия другая |
| 3 | Комментарий, похожий на служебную часть отпечатка | Версия не совпадает с версией другой корзины |
| 4 | Эталонные корзины | Версии равны закреплённым значениям: смена алгоритма видна в тесте |

---

## TC-106-001: Подтверждение новой суммы тем же ключом (AC-4)

**Priority:** Critical
**Type:** Functional
**AC:** AC-4; FR-4, Q-1, ADR-12.1
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_orders.py::test_ac3_ac4_changed_price_needs_confirmation`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | После 409 `cart_changed` отправить тот же ключ с `version` из ответа | 201, `total: "10.00"`; строку корзины править не пришлось |
| 2 | Проверить БД | Один заказ с этим ключом, `price_at_order = 5.00`; корзина пуста |

---

## TC-106-002: Цена изменилась ещё раз после `cart_changed` (E-10)

**Priority:** High
**Type:** Negative
**AC:** E-10; FR-3, FR-4
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_orders.py::test_price_changed_twice`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | 4.50 → 5.00, отказ; 5.00 → 6.00, отправить с версией из первого отказа | Снова `cart_changed`, `total` 6.00 |
| 2 | Отправить с последней версией | Заказ на 6.00 |

---

## TC-106-003: Новая цена уже показана на экране итога (E-11)

**Priority:** High
**Type:** Functional
**AC:** E-11; FR-4, Q-1
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_orders.py::test_already_shown_new_price_is_confirmation`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Цена выросла до показа итога (`price_changed: true`); отправить с показанной версией | Заказ на 5.00 с первого раза |

---

## TC-107-001: Позиция попала в стоп-лист — 409 `cart_has_unavailable`, частичного заказа нет (AC-5)

**Priority:** Critical
**Type:** Negative
**AC:** AC-5; FR-5, Q-5
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_orders.py::test_ac5_stop_listed_line_rejects_whole_order`; `tests/test_guest_orders_api.py::test_cart_errors_carry_actual_cart`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Суп и «Долма» в корзине; «Долма» попала в стоп-лист; отправить | 409 `cart_has_unavailable`; у «Долмы» `status: "unavailable"`, `has_unavailable: true`, `total: "4.50"` |
| 2 | Проверить БД | Заказа нет, обе строки в корзине |

---

## TC-107-002: Скрытая позиция или категория, нет цены, все строки недоступны (E-14, E-15)

**Priority:** High
**Type:** Negative
**AC:** E-14, E-15; FR-5
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_orders.py::test_unavailable_line_blocks_order`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Единственная строка корзины: стоп-лист, скрытая позиция, скрытая категория, нет цены; отправить с показанной версией | `cart_has_unavailable` — не `cart_changed` и не `cart_empty`; статус `unavailable` для стоп-листа, `not_in_menu` для остальных |
| 2 | Отправить с актуальной версией | Снова `cart_has_unavailable`; данные не изменились |

---

## TC-107-003: Стоп-лист снят до повторной отправки (E-16)

**Priority:** High
**Type:** Functional
**AC:** E-16; FR-3, FR-5
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_orders.py::test_ac5_stop_listed_line_rejects_whole_order`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Снять стоп-лист, отправить с версией из ответа `cart_has_unavailable` | 409 `cart_changed`: статус строки изменился |
| 2 | Отправить с новой версией и тем же ключом | 201, `total: "10.50"` |

---

## TC-108-001: Второй телефон отправляет уже отправленную корзину — 409 `cart_empty` (AC-6)

**Priority:** Critical
**Type:** Negative
**AC:** AC-6; FR-6
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_orders.py::test_ac6_second_phone_gets_empty_cart`; `tests/test_guest_orders_api.py::test_cart_errors_carry_actual_cart`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Два телефона видят одну версию; первый отправляет | 201 |
| 2 | Второй отправляет со своим ключом и прежней версией | 409 `cart_empty`, `lines: []`, `total: "0.00"` |
| 3 | Проверить БД | В визите один заказ |

---

## TC-108-002: Два телефона одновременно с разными ключами — один заказ (E-2)

**Priority:** Critical
**Type:** Concurrency
**AC:** E-2; FR-6, NFR-1
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_orders_races.py::test_two_phones_with_own_keys_create_one_order`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Две отправки одной корзины с разными ключами ждут блокировку визита | Одна создаёт заказ, вторая — `cart_empty` |
| 2 | Проверить БД | Один заказ, одна строка, одно событие |

---

## TC-108-003: Пустая корзина с её настоящей версией (FR-6)

**Priority:** Medium
**Type:** Negative
**AC:** FR-6
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_orders.py::test_empty_cart_with_its_own_version`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Отправить пустую корзину с её актуальной версией | `cart_empty`; пустой заказ не создан |

---

## TC-109-001: Дозаказ отдельным заказом в том же визите (AC-7)

**Priority:** Critical
**Type:** Functional
**AC:** AC-7; FR-7, ТЗ FR-7
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_orders.py::test_ac7_reorder_is_separate_order`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Первый заказ подтверждён; добавить «Чай», отправить с новым ключом | 201: новый `id`, `submitted`, только «Чай», `total: "2.00"` |
| 2 | Проверить БД | Два заказа одного визита; статус, сумма и строки первого не изменились |

### Notes
Отрицательный случай — дозаказ со старым ключом — TC-104-001 (E-5).

---

## TC-110-001: Сумма сверх предела — 422 `order_total_limit` (AC-8)

**Priority:** High
**Type:** Negative
**AC:** AC-8; FR-8, Q-3, ADR-12.5
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_orders.py::test_ac8_total_over_limit`; `tests/test_guest_orders_api.py::test_errors_without_cart`; `tests/test_guest_cart_version.py::test_raw_lines_are_not_limited_by_money_max`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | 20 × 4 000 000.00 в корзине; цена стала 6 000 000.00; отправить | 422, тело ровно `{"detail": {"code": "order_total_limit"}}`; не 500 |
| 2 | Проверить БД | Заказа нет, корзина прежняя |

---

## TC-110-002: Граница предела: ровно 99 999 999.99 и на копейку больше (E-17)

**Priority:** High
**Type:** Functional / Negative
**AC:** E-17; FR-8
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_orders.py::test_total_exactly_at_limit`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Сумма 99 999 999.99 | Заказ создан, `total: "99999999.99"` |
| 2 | Две строки: 99 999 998.00 + 2.00 | `order_total_limit` |

---

## TC-110-003: Превышение вместе с недоступной строкой — 422, а не 409 или 500 (E-18)

**Priority:** High
**Type:** Negative
**AC:** E-18; ADR-12.5
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_orders.py::test_limit_is_checked_before_unavailable`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Сверх предела — сама недоступная строка | `order_total_limit`; данные не изменились |
| 2 | Сверх предела — доступная строка, недоступна соседняя | То же |

---

## TC-111-001: 61-я отправка со стола за минуту — 429 (AC-9, E-29)

**Priority:** Critical
**Type:** Security / Negative
**AC:** AC-9, E-29; FR-9, Q-4
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_orders.py::test_ac9_rate_limit_per_table`; `tests/test_guest_orders_api.py::test_rate_limited`; `tests/db/test_guest_orders.py::test_http_same_key_after_rate_limit` (G5).
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Лимит 60; два телефона стола делают 60 отправок с одним ключом | 201, затем 59 раз 200: повторы проходят и считаются |
| 2 | 61-я отправка | 429 `rate_limited`, `Retry-After` ≥ 1; заказ не создан, корзина цела |
| 3 | Добавить блюдо в корзину | 200: правки корзины этим счётчиком не ограничены |

---

## TC-111-002: Отдельный счётчик по столу, число — из настроек заведения (FR-9)

**Priority:** High
**Type:** Security
**AC:** FR-9, Q-4, ADR-12.7; DEC-018
**E2E Automated:** No
**Автоматизация:** Авто — `tests/test_guest_orders_api.py::test_rate_limit_has_own_counter_and_tenant_limit`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | `rate_limit_per_min = 7`; отправить заказ | Ключ `guest_order:table:{tenant_id}:{table_id}`, лимит 7, окно 60 с |

---

## TC-111-003: Лимит 0 и сбой лимитера — отправка без лимита (E-28)

**Priority:** High
**Type:** Resilience
**AC:** E-28; ADR-12.7
**E2E Automated:** No
**Автоматизация:** Авто — `tests/test_guest_orders_api.py::test_zero_limit_disables_counter`, `::test_limiter_failure_is_fail_open`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Лимит заведения 0 | 201, счётчик не вызывается |
| 2 | Лимитер бросает `ConnectionError` | 201; WARNING с классом ошибки, без адреса и пароля |

---

## TC-111-004: Ручной — лимит отправки в `scaled` с настоящим Redis

**Priority:** Medium
**Type:** Security / Resilience (Ручной)
**AC:** AC-9, E-28, E-29; NFR-1, NFR-5
**E2E Automated:** No
**Автоматизация:** Ручной (автотесты лимита отправки работают со счётчиком в памяти и подменой).
**Статус прогона:** Ручной, не выполнен (выполнить в G6)

### Preconditions
- Docker Compose `scaled`, не меньше двух реплик приложения; `cart.rate_limit_per_min = 5`.

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Два телефона стола делают 5 отправок через разные реплики | Ответы 201/200 |
| 2 | Шестая отправка | 429 `rate_limited`, `Retry-After`; правка корзины — 200 |
| 3 | Повторить с тем же ключом после `Retry-After` | 200, тот же заказ |
| 4 | Одновременно отправить один ключ через две реплики | Один заказ; ответы 201 и 200 |
| 5 | Остановить Redis, отправить | Заказ принят; в логе WARNING без адреса Redis |

---

## TC-112-001: Ключ заказа прошлого визита стола — 409 без данных заказа (AC-10, E-20)

**Priority:** Critical
**Type:** Security / Negative
**AC:** AC-10, E-20; FR-10, NFR-2
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_orders.py::test_ac10_key_of_previous_visit`; `tests/test_guest_orders_api.py::test_errors_without_cart`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Гость нового визита отправляет корзину с ключом K прошлого визита | 409, тело ровно `{"detail": {"code": "idempotency_key_conflict"}}` |
| 2 | Проверить БД и корзину | Заказ и событие прошлого визита не изменились, нового заказа нет, корзина прежняя |

---

## TC-112-002: Ключ занят другим столом заведения (E-20)

**Priority:** High
**Type:** Security / Negative
**AC:** E-20; FR-10
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_orders.py::test_key_of_other_table_conflicts`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Соседний стол создал заказ с K; отправить с K за своим столом | `IdempotencyKeyConflictError` без данных заказа; своя корзина и заказы не изменились |

---

## TC-112-003: Тот же ключ в другом заведении независим (E-21)

**Priority:** Critical
**Type:** Security
**AC:** E-21; FR-10, NFR-2
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_orders.py::test_same_key_in_other_tenant_is_independent`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Два заведения отправляют корзины с одним ключом | Два разных заказа, каждый в своём заведении и визите; чужая корзина не тронута |

---

## TC-112-004: Один ключ одновременно из двух визитов (E-22)

**Priority:** High
**Type:** Concurrency
**AC:** E-22; NFR-1, ADR-12.1
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_orders_races.py::test_same_key_from_two_visits`, `::test_same_key_after_other_visit_rolled_back`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Вторая вставка ждёт первую на уникальном ключе, первая фиксируется | Первый заказ создан; второй — `IdempotencyKeyConflictError`, не `IntegrityError`; корзина второго визита цела |
| 2 | Первая транзакция откатилась | Ожидавший запрос создаёт заказ |

---

## TC-112-005: Визит чужого заведения недоступен (NFR-2)

**Priority:** Critical
**Type:** Security
**AC:** NFR-2
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_orders.py::test_foreign_visit_context_is_rejected`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Контекст гостя заведения A с `visit_id` заведения B | `VisitClosedError`; корзина и заказы B не изменились |

---

## TC-113-001: Заказ зафиксирован до ответа, без ИИ и событий (AC-11)

**Priority:** Critical
**Type:** Resilience
**AC:** AC-11; FR-11, ТЗ NFR-3
**E2E Automated:** No
**Автоматизация:** Авто — `tests/db/test_guest_orders_races.py::test_ac11_order_is_committed_without_ai_or_events`; `tests/test_guest_orders_api.py::test_router_does_not_publish_events`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Импорт клиента модели завершается ошибкой; отправить корзину по HTTP | 201, `total: "9.00"` |
| 2 | До отправки ответа прочитать БД из другого соединения | Видны один заказ, одна строка, одно событие |
| 3 | Проверить `EventBus` и планировщик | Публикаций и задач нет |

### Notes
Клиента модели в приложении пока нет, поэтому отсутствие обращений к ней доказывает в основном TC-113-002. После #11 тест стоит дополнить подменой настоящего клиента.

---

## TC-113-002: У ИИ нет функции отправки: границы импортов (E-32)

**Priority:** Critical
**Type:** Security
**AC:** E-32; FR-11, ТЗ AI-1, ADR-12.6, DEC-023
**E2E Automated:** No
**Автоматизация:** Авто — `tests/test_import_boundaries.py::test_order_service_is_imported_only_by_guest_orders_router`, `::test_order_service_does_not_import_ai_or_infrastructure`, `::test_application_has_no_relative_imports`, `::test_guest_cart_does_not_import_orders`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Найти модули, импортирующие `app.guest.orders` | Только `app/api/guest_orders.py`, а его — только `app/main.py` |
| 2 | Проверить импорты `app/guest/orders.py` | Нет FastAPI, клиента модели, HTTP-клиента, `app.ai`, `app.api`, `app.core`, `app.tasks` |
| 3 | Проверить `app/guest/cart.py` | Модель заказа не импортируется |
| 4 | Относительные импорты в `app/` | Отсутствуют: их не увидел бы сканер |

### Notes
Бота нет до #11: сценарий «гость пишет „отправь заказ“» и ответ бота проверяются в TC #11.

---

## TC-114-001: `submitOrder()` при 409 отдаёт код и актуальную корзину (AC-12)

**Priority:** Critical
**Type:** Functional (frontend)
**AC:** AC-12; FR-12, DEC-022
**E2E Automated:** No
**Автоматизация:** Авто — `frontend/src/api/client.test.ts::«submitOrder › AC-12: 409 %s → ApiError с кодом и актуальной корзиной»`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Ответ 409 с `cart_changed`, `cart_empty`, `cart_has_unavailable` и `cart` | `ApiError`: `status = 409`, код, `cart` типа `GuestCart` с новой `version` |
| 2 | Текст ошибки | Комментария гостя нет |

---

## TC-114-002: `submitOrder()`: запрос и ответы 201 и 200

**Priority:** High
**Type:** Functional (frontend)
**AC:** FR-12, FR-2
**E2E Automated:** No
**Автоматизация:** Авто — `frontend/src/api/client.test.ts::«submitOrder › POST /api/guest/v1/orders: ответ %i (%s) возвращает заказ»`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | Вызвать с ключом, версией и `AbortSignal` | `POST /api/guest/v1/orders`, JSON-тело из двух полей, сигнал передан |
| 2 | Ответ 201 или 200 | Возвращается `GuestOrder` |

---

## TC-114-003: Корзина в ошибке — только у трёх кодов и только объект

**Priority:** Medium
**Type:** Negative (frontend)
**AC:** FR-12, DEC-022
**E2E Automated:** No
**Автоматизация:** Авто — `frontend/src/api/client.test.ts::«submitOrder › ответ %i %s → корзины в ошибке нет»`, `::«submitOrder › cart_changed без корзины (%s) → cart: null»`.
**Статус прогона:** PASS

### Steps
| # | Action | Expected Result |
|---|--------|----------------|
| 1 | `idempotency_key_conflict`, `order_total_limit`, `visit_closed`, `rate_limited`, `try_again` с посторонним полем `cart` | Код заполнен, `cart = null` |
| 2 | `cart_changed` без `cart`, с `null`, массивом или строкой | `code = "cart_changed"`, `cart = null`, исключения разбора нет |

---

## Ручные TC

| TC | Что проверить | Когда и где |
|----|---------------|-------------|
| TC-103-018 | Отправка на данных пилота: цены обоих тарифов, названия, смена цены и стоп-лист после синхронизации | G6, целевой сервер |
| TC-111-004 | Лимит отправки в `scaled`: общий счётчик реплик, работа при остановленном Redis | G6, Docker Compose |
| TC-104-009 | Двойное нажатие и два реальных телефона при слабой связи | #13, нужен экран итога |

## Известные ограничения

- **E-19 — `GET /cart` при сумме сверх предела** отвечает 500: ограничение #10 (DEC-020, TC-96-004), в #12 не исправляется. Гость может очистить корзину или удалить строку.
- **LOW-1 (#117)** — TC-103-004: дефект общего `GuestRoute`, появился до #12; E-26 и E-27 для этих тел не выполняются, заказ при этом не создаётся.
- **LOW-2** — `hide_parameters` не скрывает значения, вписанные в текст ошибки самим PostgreSQL или asyncpg (DEC-024). В отправке заказа такого пути не найдено.
- **Визит закрыт до повтора (E-7):** узнать судьбу заказа через API гость не может; просмотр заказов — #13 (Q-2).
- **Смена ключа после 200/201, уведомление о новой цене, живое обновление корзины** — требования к #13.

## Related TCs
- TC-90-004 (#10, блокировка визита `lock_open_visit`) — та же блокировка при отправке: TC-103-007, TC-104-006.
- TC-96-001, TC-96-002 (#10, итог и статусы строк) — корзина в теле 409 и `version`: TC-103-002, TC-105-001, TC-107-002.
- TC-96-004 (#10, сумма сверх предела) — при отправке 422 вместо 500: TC-110-001, TC-110-003.
- TC-97-008 (#10, сниженные лимиты) — при отправке не проверяются: TC-103-010.
- TC-98-001, TC-98-004, TC-98-005 (#10, лимит правок корзины) — отдельный счётчик отправок: TC-111-001…TC-111-004.
- TC-100-004 (#10, корзина не импортирует модель заказа) — TC-113-002.
- TC-101-001, TC-101-003 (#10, `ApiError`) — добавлено поле `cart`: TC-114-001, TC-114-003.
- TC-75-004, TC-80-001…TC-80-003 (#9, `GuestRoute`, сессия) — TC-103-005, TC-104-007.
- TC-52-* (#7, таблицы заказа) — TC-103-001, TC-112-004.

## Сводка

Всего 61 TC: авто 57 — 56 PASS, 1 FAIL (TC-103-004, известный дефект #117); статическая 1 — TC-103-017, PASS; ручные 3 — TC-103-018, TC-104-009, TC-111-004 (не выполнены).

### AC, граничные случаи и NFR → TC

| AC / E / NFR | Story | TC |
|--------------|-------|----|
| AC-1 | #103 | TC-103-001; отрицательные — TC-103-003, TC-103-005; TC-103-018 (ручной) |
| AC-2 | #104 | TC-104-001, TC-104-002; отрицательный — TC-104-006; TC-104-009 (ручной) |
| AC-3 | #105 | TC-105-001, TC-105-002; положительный — TC-105-004; TC-103-018 (ручной) |
| AC-4 | #106 | TC-106-001, TC-106-003; отрицательный — TC-106-002 |
| AC-5 | #107 | TC-107-001, TC-107-002; положительный — TC-107-003; TC-103-018 (ручной) |
| AC-6 | #108 | TC-108-001, TC-108-002, TC-108-003; положительный (первый телефон) — TC-108-001; TC-104-009 (ручной) |
| AC-7 | #109 | TC-109-001; отрицательный (старый ключ) — TC-104-001; TC-103-018 (ручной) |
| AC-8 | #110 | TC-110-001, TC-110-003; положительный (граница) — TC-110-002 |
| AC-9 | #111 | TC-111-001, TC-111-002; положительный (без лимита) — TC-111-003; TC-111-004 (ручной) |
| AC-10 | #112 | TC-112-001, TC-112-002; положительный (другое заведение) — TC-112-003 |
| AC-11 | #113 | TC-113-001, TC-113-002; отрицательный сценарий не предусмотрен |
| AC-12 | #114 | TC-114-001, TC-114-003; положительный — TC-114-002 |
| E-1 | #104 | TC-104-002, TC-104-009 (ручной) |
| E-2 | #108 | TC-108-002, TC-104-009 (ручной) |
| E-3 | #105, #103 | TC-105-002, TC-105-003, TC-103-009 |
| E-4 | #104 | TC-104-007, TC-104-008 (G5), TC-104-009 (ручной) |
| E-5 | #104 | TC-104-001 |
| E-6 | #103 | TC-103-007 |
| E-7 | #104 | TC-104-006 |
| E-8 | #103 | TC-103-007 |
| E-9 | #105 | TC-105-004 |
| E-10 | #106 | TC-106-002 |
| E-11 | #106 | TC-106-003 |
| E-12 | #103 | TC-103-008 |
| E-13 | #105 | TC-105-005 |
| E-14 | #107 | TC-107-002 |
| E-15 | #107 | TC-107-002 |
| E-16 | #107, #105 | TC-107-003 |
| E-17 | #110 | TC-110-002 |
| E-18 | #110 | TC-110-003 |
| E-19 | — | Нет TC: вне scope #12, известное ограничение #10 (DEC-020, TC-96-004) |
| E-20 | #112 | TC-112-001, TC-112-002 |
| E-21 | #112 | TC-112-003 |
| E-22 | #112 | TC-112-004 |
| E-23 | #103 | TC-103-010 |
| E-24 | #104 | TC-104-003, TC-104-004 |
| E-25 | #104, #105 | TC-104-005, TC-105-007 |
| E-26 | #103 | TC-103-003, TC-103-004 (G5, LOW-1) |
| E-27 | #105 | TC-105-006, TC-103-003, TC-103-004 (G5, LOW-1) |
| E-28 | #111 | TC-111-003, TC-111-004 (ручной) |
| E-29 | #111 | TC-111-001, TC-111-004 (ручной) |
| E-30 | #103 | TC-103-011 |
| E-31 | #103 | TC-103-012 (G5) |
| E-32 | #113 | TC-113-002 (границы импортов; бота нет до #11) |
| NFR-1 | все | TC-103-006, TC-103-007, TC-104-002, TC-104-008 (G5), TC-105-003, TC-108-002, TC-112-004, TC-111-004 (ручной) |
| NFR-2 | все | TC-103-001, TC-103-003, TC-112-001, TC-112-003, TC-112-005 |
| NFR-3 | все | TC-103-001 (событие), TC-103-015 |
| NFR-4 | все | TC-103-014 |
| NFR-5 | все | TC-103-017, TC-111-004 (ручной) |
| NFR-6 | все | покрыто авто-TC (unit, db, Vitest); расчёт версии — TC-105-007 |
