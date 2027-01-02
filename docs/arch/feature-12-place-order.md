# Architecture: Feature #12 — Оформление заказа: идемпотентность и перепроверка цены

**ТЗ:** FR-6 (итог и кнопка «Отправить официанту»), FR-7 (дозаказ), INT-3 (перепроверка цены), NFR-3 (заказ до ИИ, идемпотентность), NFR-4, 4.6 (жизненный цикл), раздел 5 (у ИИ нет функции отправки).
**Зависит от:** #7 (`orders`, `order_items`, `order_events`), #9 (`CurrentGuest`, `GuestRoute`, DEC-015, DEC-016), #10 (корзина, `lock_open_visit`, DEC-017…DEC-020).
**Потребители:** #13 (экран гостя), #14/#20 (панель официанта), #17 (касса), #11 (граница: отправить заказ не может).
**Spec:** `docs/specs/feature-12-place-order.md` (stories #103–#114). При расхождении формулировок требований действует spec, решений реализации — этот документ.

Гость на экране итога нажимает кнопку. Клиент посылает только ключ идемпотентности и версию показанной корзины; состав, цены и сумму сервер берёт из БД. Одна транзакция создаёт заказ, очищает корзину и либо фиксируется целиком, либо не оставляет следов.

## Компоненты и слои

```
HTTP    app/api/guest_orders.py   GuestRoute, CurrentGuest, rate-limit guest_order, исключения → код (+ cart)
          │ единственный импортёр
          ▼
Сервис  app/guest/orders.py       submit_order: одна транзакция, коммитит сам (DEC-007)
          │ блокировка, чтение строк, версия, удаление строк
          ▼
        app/guest/cart.py         общий код корзины; app.models.order не импортирует
          ▼
БД      visits (FOR UPDATE), cart_items, menu_*, orders, order_items, order_events
```

Функции ИИ #11 вызывают `app/guest/cart.py`, но не `app/guest/orders.py`.

## ADR-12.1. Идемпотентность — ключ клиента, `UNIQUE (tenant_id, idempotency_key)` и блокировка визита

**Контекст.** NFR-3: двойное нажатие и повтор после потери связи дают один заказ. Повтор может прийти параллельно с первым запросом, с другого процесса (`scaled`) или после того, как официант уже изменил статус.

**Решение.**
- Ключ — UUID, его создаёт клиент один раз на экран итога и повторяет до ответа 200/201.
- Под `lock_open_visit` сервис ищет заказ по `(tenant_id, idempotency_key)`. Найден в этом визите — 200 с текущим состоянием заказа: `cart_version` не проверяется, корзина и `last_activity_at` не меняются. Найден в другом визите — 409 `idempotency_key_conflict` без данных заказа. В другом заведении ключ независим.
- Двойное нажатие: второй запрос ждёт блокировку. В READ COMMITTED (уровень по умолчанию, `Database` его не меняет) следующий SELECT получает новый снимок и видит зафиксированный заказ.
- Блокировка визита не сериализует два **разных** визита с одним ключом. Для них — `INSERT … ON CONFLICT (tenant_id, idempotency_key) DO NOTHING RETURNING`: второй INSERT ждёт первый и после его COMMIT возвращает пусто → `IdempotencyKeyConflictError`. Повторный поиск не нужен: заказ своего визита уже был бы найден под блокировкой. Если первая транзакция откатилась, вставка второй проходит.
- Отказ (409/422) ключ не занимает: строки `orders` нет, тем же ключом можно отправить снова.

**Альтернативы.**
- Отдельная таблица ключей с сохранённым ответом. Отклонено: миграция и очистка ради одного маршрута; повтор должен показывать текущее состояние, а не старое тело.
- Ловить `IntegrityError`. Отклонено: прерывает транзакцию, нужен SAVEPOINT; `ON CONFLICT` уже принят в #9.
- Ключ как отпечаток корзины на сервере. Отклонено: законный дозаказ того же блюда стал бы «повтором».
- Блокировка в Redis. Отклонено: в `single` его нет; истина — в БД.
- 422 при повторе ключа с другим телом. Отклонено: повтор после потери ответа видит уже пустую корзину с другой версией и обязан вернуть заказ.

**Последствия.** Клиент, забывший сменить ключ после успеха, на дозаказ получит 200 со старым заказом, а корзина останется полной. Смена ключа после 200/201 — обязательное требование к #13. Если визит закрыт до повтора, ответ — 401 `visit_closed`: узнать судьбу заказа через API гость не может (`GET /orders` вне scope).

## ADR-12.2. Версия корзины — подтверждение показанной суммы

**Контекст.** INT-3: при изменении цены гость подтверждает новую сумму. Корзина общая, её меняют другие телефоны и бот. `price_changed` сравнивает цену с моментом добавления, а не с тем, что показано на экране итога.

**Решение.** `GuestCartOut.version` — отпечаток корзины без хранения в БД. Клиент возвращает его в `cart_version`. Совпало — гость видел ровно эту сумму, заказ создаётся даже при `price_changed = true`. Не совпало — 409 `cart_changed` с новой корзиной; `price_at_add` не меняется.

Алгоритм (чистая функция `cart.cart_version`):

```python
payload = {
    "currency": currency,
    "lines": [
        [str(l.id), str(l.menu_item_id), l.qty, l.comment, l.status.value,
         None if l.unit_price is None else format_money(l.unit_price)]
        for l in sorted(lines, key=lambda l: l.id)
    ],
}
raw = json.dumps(payload, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")
return hashlib.sha256(raw).hexdigest()[:32]
```

- `format_money` обязателен: `Decimal("4.5")` и `Decimal("4.50")` дают одну версию.
- Имён нет: у телефонов одного стола разный язык. `price_changed` нет: оно не меняет сумму. У пустой корзины версия тоже есть.
- Версия — не секрет и не подпись: подделка означает лишь «гость согласен с тем, что лежит в корзине сейчас». Сравнение обычное; в теле запроса проверяется только длина (1…64), любая чужая строка — 409, а не 422.
- Смена алгоритма при обновлении даёт открытым экранам один лишний `cart_changed`. Поэтому префикс формата не нужен.

**Альтернативы.**
- Клиент присылает сумму. Отклонено: замена блюда на блюдо той же цены не обнаруживается.
- Клиент присылает строки и цены. Отклонено: второй источник состава и больше проверок.
- Флаг `confirm: true` после первого отказа. Отклонено: подтверждает неизвестно какую сумму, если цена изменилась ещё раз.
- Счётчик `visits.cart_version`. Отклонено: миграция, и он не меняется при смене цены кассой.
- Сравнение с `price_at_add`. Отклонено: гость, уже видевший новую цену, получал бы отказ навсегда, пока не тронет строку.

**Последствия.** Смена тарифа стола без изменения цен версию не меняет: сумма та же, в заказ пишется действующий `price_tier`. Переименование позиции при тех же id и цене тоже не обнаруживается; `name_snapshot` хранит имя на момент отправки.

## ADR-12.3. Тело 409 с актуальной корзиной

**Контекст.** После отказа экран должен сразу показать новую сумму. Отдельный `GET /cart` — лишний запрос на слабой сети, и к его ответу корзина может снова измениться.

**Решение.** `cart_empty`, `cart_has_unavailable`, `cart_changed` возвращают `{"detail": {"code": "…", "cart": GuestCartOut}}` (расширение DEC-015 → DEC-022). Корзина построена из тех же строк, по которым принято решение, и содержит версию для следующей попытки. `idempotency_key_conflict` и `order_total_limit` — только `code`. Исключения `OrderCartError` несут `cart` атрибутом, а не аргументом: комментарии гостя не попадут в текст исключения и лог.

**Альтернативы.** Корзина в корне тела рядом с `detail` — отклонено: ломает единый разбор `detail`. Ответ 200 с признаком «не создан» — отклонено: клиент примет отказ за успех.

**Последствия.** Существующий разбор кода на frontend не ломается: лишнее поле он игнорирует.

## ADR-12.4. Одна транзакция и снимок цен одного SELECT

**Контекст.** Между проверкой и записью цену может изменить синхронизация меню, корзину — другой телефон, визит — официант.

**Решение.** Строки корзины с текущими ценами читаются **одним** SELECT под блокировкой визита. Из них же считаются версия и сумма и заполняются `order_items`: `name_snapshot = pos_name`, `price_at_order` — цена этого SELECT. Повторного чтения цены нет, поэтому сумма заказа всегда равна подтверждённой. Синхронизация, зафиксированная после SELECT, на заказ не влияет: «последний снимок» — это снимок на момент чтения.

- `order_items.id` выдаются `new_id()` в порядке корзины; `ORDER BY id` восстанавливает порядок (у всех строк один `created_at`).
- `order_events`: `type = created`, `from_status = NULL`, `to_status = submitted`, `actor_type = guest`, `actor_id = NULL`, `payload = {"total": "12.50", "currency": "AZN", "item_count": 3, "line_count": 2}` — без комментариев и имён.
- Удаляются все строки корзины визита: под блокировкой они совпадают с прочитанными.
- Любая ошибка — ROLLBACK, включая `last_activity_at`. Лимиты корзины не перепроверяются (E-23; как E-30 spec #10).

**Альтернативы.** `SELECT … FOR SHARE` строк меню — отклонено: гость тормозил бы синхронизацию, а выигрыша нет, раз цена берётся из одного чтения. REPEATABLE READ — отклонено: снимок берётся до ожидания блокировки, и второй запрос не увидел бы заказ первого. Очистка корзины отдельной транзакцией — отклонено: сбой между ними оставит полную корзину и приведёт к дублю.

**Последствия.** Блокировок ожидания в обратном порядке нет: визит → ключ заказа. FK `order_items → menu_items` берёт `KEY SHARE`, совместимый с обновлением неключевых колонок синхронизацией #8.

## ADR-12.5. Переполнение суммы — 422 до построения корзины

**Контекст.** `NUMERIC(10,2)` и `MoneyStr` ограничены 99 999 999,99. Корзину сверх предела нельзя сериализовать: `GET /cart` отвечает 500 (DEC-020). Мутация #10 с таким результатом откатывается, поэтому состояние возникает только при росте цены у уже добавленной позиции.

**Решение.** По сырым строкам, до `GuestCartOut`: `line_total` любой строки с ценой (`ok` или `unavailable`) или сумма строк `ok` больше `MONEY_MAX` → `OrderTotalLimitError` → 422 `order_total_limit` без корзины.

**Порядок относительно `cart_has_unavailable`.** Проверка предела стоит сразу после пустой корзины и раньше недоступных строк: если корзина содержит недоступную строку **и** не сериализуется, ответ 409 с `cart` построить нельзя, поэтому в пересечении ответ — 422 `order_total_limit` (spec E-18).

**Альтернативы.** 409 без корзины — отклонено: нарушает правило «код корзины всегда с `cart`». Расширить `NUMERIC` — отклонено: миграция ради недостижимых на практике сумм.

**Последствия.** Гость выходит из состояния через `DELETE /cart` или `DELETE /cart/items/{id}` строки-виновника. Исправление `GET /cart` вне scope.

## ADR-12.6. Граница с ИИ — отдельный модуль с одним импортёром

**Решение.** Создание заказа — только `app/guest/orders.py`; импортирует его только `app/api/guest_orders.py`, а тот — только `app/main.py`. Модуль не импортирует FastAPI, клиента ИИ, `app.core` (шина, задачи), `app.tasks`. Проверяют тесты границ; дополнительно запрещены относительные импорты в `app/`, которых сканер не видит.

**Альтернативы.** `submit_order` в `cart.py` — отклонено: модуль целиком доступен функциям #11. Проверка роли вызывающего внутри сервиса — отклонено: легко обойти, а граница импортов проверяется в CI.

**Последствия.** Подтверждение и правка (#14, #20, #21) — отдельный сервис персонала; `app/guest/orders.py` он не использует.

## ADR-12.7. Rate-limit — отдельный счётчик стола

**Решение.** `rate_key("guest_order", "table", tenant_id, table_id)`, лимит — `ctx.cart_limits.rate_limit_per_min` (60 по умолчанию, 0 — без лимита), окно 60 с, fail-open через `check_rate_limit`. Зависимость маршрута: после сессии, до валидации тела. Повторы ключа тоже считаются.

**Альтернативы.** Общий с корзиной счётчик — отклонено: активная правка корзины заблокировала бы отправку. Новая настройка — отклонено: нужной точности нет, порогов станет больше.

**Последствия.** 429 не теряет заказ: корзина цела, клиент повторяет с тем же ключом после `Retry-After`.

## ERD

**Миграция не нужна.** Новых таблиц, колонок, индексов и значений CHECK нет; последняя ревизия — `0005`, она заказы не затрагивает.

```
visits       (0003)  UNIQUE (tenant_id, id), status, last_activity_at        ← FOR UPDATE
cart_items   (0003)  UNIQUE (tenant_id, visit_id, menu_item_id, comment)     ← SELECT, DELETE
orders       (0004)  id UUID PK; tenant_id NOT NULL; visit_id FK (tenant_id, visit_id) RESTRICT
                     idempotency_key UUID NOT NULL, UNIQUE (tenant_id, idempotency_key)
                     status, price_tier, total NUMERIC(10,2), currency; created_at TIMESTAMPTZ
order_items  (0004)  FK (tenant_id, order_id) CASCADE, FK (tenant_id, menu_item_id) RESTRICT
                     name_snapshot, qty, price_at_order NUMERIC(10,2), comment, removed_by_staff
                     UNIQUE (tenant_id, order_id, menu_item_id, comment)
order_events (0004)  FK (tenant_id, order_id) RESTRICT, payload JSONB; триггер append-only
```

| Что пишет #12 | Ограничение | Почему выполняется |
|---|---|---|
| `orders.status = submitted` | `ck_orders_status`, `ck_orders_confirmed_at`, `ck_orders_reject_reason` | значение разрешено; `confirmed_at` и `reject_reason` нужны только другим статусам |
| `orders.total` | `total >= 0`, `NUMERIC(10,2)` | цены ≥ 0 (CHECK меню), верхний предел — ADR-12.5 |
| `orders.price_tier`, `currency` | шаблоны CHECK | те же шаблоны у `tables.price_tier` и `tenants.currency` |
| `orders.idempotency_key` | `uq_orders_tenant_id_idempotency_key` | цель `ON CONFLICT` — полный, не частичный UNIQUE |
| `order_items.qty`, `comment` | 1…99, ≤ 200 | те же константы, что у `cart_items` |
| уникальность строк заказа | `(tenant_id, order_id, menu_item_id, comment)` | в корзине тот же ключ уникален в пределах визита |
| `order_events` `created` | `ck_order_events_type`, `_actor_type`, `_to_status`, `_payload`, `_status_change` | `created`, `guest`, `submitted` есть в списках; payload — объект; `from_status` допускает NULL |
| повтор: поиск заказа и строк | `uq_orders_tenant_id_idempotency_key`, `uq_order_items_…` | индексы начинаются с нужных колонок |

Проверено прототипом на PostgreSQL при проектировании (временный тест удалён): все INSERT проходят на схеме `0005`; четыре параллельных запроса с одним ключом — один заказ и три повтора; два визита с одним ключом — один заказ и один конфликт; два ключа на одну корзину — заказ и «корзина пуста».

## API Contracts

`POST /api/guest/v1/orders`, `GuestRoute`, `Cache-Control: no-store` на всех ответах.

```jsonc
// Запрос (extra=forbid)
{ "idempotency_key": "3f1c0b7e-…", "cart_version": "9b1d…32 hex" }

// 201 — создан, 200 — повтор ключа
{ "id": "0192…", "status": "submitted", "currency": "AZN", "total": "9.00", "item_count": 2,
  "created_at": "2026-12-24T12:00:00Z",
  "items": [ { "id": "0192…", "menu_item_id": "0192…", "name": "Чечевичный суп", "qty": 2,
               "comment": "без лука", "unit_price": "4.50", "line_total": "9.00" } ] }

// 409 с корзиной
{ "detail": { "code": "cart_changed", "cart": { "version": "…", "lines": [ … ], "total": "10.00", … } } }
```

Порядок проверок и ответы:

| № | Условие | HTTP | code | cart | Действие клиента |
|---|---|---|---|---|---|
| 1 | нет/недействительна сессия, визит закрыт | 401 | `guest_session_required`, `guest_session_invalid`, `visit_closed` | — | как #9 |
| 2 | лимит частоты | 429 | `rate_limited` + `Retry-After` | — | повтор с тем же ключом |
| 3 | тело не прошло валидацию | 422 | — (`detail: [...]`) | — | ошибка клиента |
| 4 | визит закрыт к моменту блокировки | 401 | `visit_closed` | — | как #9 |
| 5 | ключ есть в этом визите | 200 | — | — | показать заказ, сменить ключ |
| 6 | ключ есть в другом визите заведения | 409 | `idempotency_key_conflict` | — | новый ключ |
| 7 | корзина пуста | 409 | `cart_empty` | да | показать пустую корзину |
| 8 | сумма заказа или строки сверх предела (ADR-12.5) | 422 | `order_total_limit` | — | очистить корзину |
| 9 | есть `unavailable`/`not_in_menu` | 409 | `cart_has_unavailable` | да | удалить строки |
| 10 | версия не совпала | 409 | `cart_changed` | да | показать новую сумму, отправить с новой версией |
| — | БД недоступна на любом шаге | 503 | `try_again` | — | повтор с тем же ключом |
| 11 | всё верно | 201 | — | — | показать заказ, сменить ключ |

Исключение: синтаксически битый JSON FastAPI отклоняет с 422 до проверки сессии и лимита (заказ не создаётся, счётчик не растёт).

503 при обрыве на COMMIT не говорит, создан ли заказ; повтор с тем же ключом даёт 200 или 201.

`GuestOrderOut.total` — всегда `orders.total`. На повторе после правки официантом (#14/#20) `items` не содержит `removed_by_staff`; пересчитать `orders.total` обязан сервис правки. Если убраны все строки, `items = []`, `item_count = 0`.

`GuestCartOut` (ответы #10) получает поле `version: str` — см. «Изменения для developer».

## Последовательности

**Транзакция отправки**

```mermaid
sequenceDiagram
    participant G as Клиент
    participant R as api/guest_orders
    participant S as guest/orders
    participant DB as PostgreSQL
    G->>R: POST /orders {idempotency_key, cart_version}
    R->>DB: current_guest (SELECT)
    R->>R: rate-limit, затем валидация тела
    R->>S: submit_order(ctx, key, version)
    S->>DB: SELECT visits … status='open' FOR UPDATE
    S->>DB: SELECT orders по (tenant_id, key)
    alt ключ найден в этом визите
        S->>DB: SELECT строк заказа, ROLLBACK
        S-->>R: created=False
        R-->>G: 200
    else ключ свободен
        S->>DB: SELECT корзины с текущими ценами
        S->>S: пусто, предел суммы, недоступные, версия
        opt отказ
            S->>DB: ROLLBACK
            R-->>G: 409 / 422
        end
        S->>DB: INSERT orders ON CONFLICT DO NOTHING
        S->>DB: INSERT order_items, order_events
        S->>DB: DELETE cart_items, UPDATE visits, COMMIT
        S-->>R: created=True
        R-->>G: 201
    end
```

**Двойное нажатие и два телефона**

```mermaid
sequenceDiagram
    participant A as Запрос A
    participant DB as visits / orders
    participant B as Запрос B (тот же визит)
    A->>DB: FOR UPDATE — получена
    B->>DB: FOR UPDATE — ждёт
    A->>DB: INSERT, DELETE корзины, COMMIT
    DB-->>B: блокировка получена, новый снимок
    alt тот же ключ
        B->>DB: SELECT orders — найден
        Note over B: 200, тот же заказ
    else другой ключ
        B->>DB: SELECT корзины — пусто
        Note over B: 409 cart_empty
    end
```

**Остальные гонки**

| Гонка | Исход |
|---|---|
| Один ключ, два визита | второй INSERT ждёт уникальный индекс → пусто → 409 `idempotency_key_conflict` |
| Правка корзины (телефон или бот) перед отправкой | версия другая → 409 `cart_changed` |
| Правка корзины после отправки | ждёт блокировку; `POST /cart/items` попадает в новую корзину (дозаказ), `PATCH` строки — 404 |
| Закрытие визита | кто первый взял строку: заказ создан, затем визит закрыт — или 401 `visit_closed` |
| Синхронизация меню до SELECT корзины | новая цена → 409 `cart_changed`; после — заказ по подтверждённой цене |

## События и фоновые задачи

#12 ничего не публикует и задач не ставит. Обязательства потребителей, одинаковые для `single` и `scaled`:

| Событие | Кто добавляет | Когда |
|---|---|---|
| `guest.cart_changed` `{tenant_id, visit_id}` | #13 (DEC-019) | после COMMIT, `created = True`: корзина очищена |
| новый заказ официанту `{tenant_id, order_id}` | #14/#20 | после COMMIT, `created = True` |

Публикует роутер `app/api/guest_orders.py` после возврата сервиса: сам сервис шину не импортирует. На повторе (`created = False`) событий нет. Сбой шины — WARNING, ответ остаётся 201. Событие может потеряться при падении процесса между COMMIT и публикацией, поэтому панель обязана перечитывать заказы из БД, а эскалация #23 — опираться на `orders`, а не на события.

## ИИ

Tools не добавляются. Функции отправки заказа у ИИ нет: `app.guest.orders` недоступен модулям #11 (ADR-12.6). Бот может менять корзину; это меняет версию, и гость обязан увидеть новую сумму. `version` в `tool_result` `cart_view` модели не нужна — #11 её исключает. Меню в промпт не кладётся; отправка работает при недоступном Claude API. Комментарии гостя в заказе — данные.

## Security

- **Изоляция.** `tenant_id` и `visit_id` — из `CurrentGuest`; каждый запрос и соединение — с `tenant_id`. Чужое заведение с тем же ключом неразличимо. Конфликт внутри заведения раскрывает только факт занятости ключа — UUID, который надо угадать; номер и состав заказа не отдаются.
- **Роль.** Только гость с действующей сессией; визит перепроверяется под блокировкой.
- **Валидация.** `extra="forbid"`: попытка прислать цену, сумму, стол — 422. UUID и длина версии проверяются схемой, SQL — через параметры.
- **CSRF.** `SameSite=Strict` и JSON-тело, как #9.
- **Rate-limit.** По столу, отдельный счётчик; fail-open осознанно: сбой лимитера не должен терять заказ.
- **Логи.** При отказе — только код, при создании — UUID заказа; без корзины, комментариев и ключа идемпотентности.
- **BREACH (DEC-020).** Секретов в теле нет: `version` — отпечаток данных, которые гость видит сам.
- **Prompt injection.** Комментарий попадёт к официанту текстом; экранирование при показе — #14.

## Производительность

Создание — около 8 коротких запросов плюс `current_guest`, число не зависит от размера корзины: `order_items` вставляются одним многострочным INSERT (≤ 100 строк). Повтор — 3 запроса. Версия — sha256 по ≤ ~30 КБ. Блокировка затрагивает один визит; внешних вызовов под ней нет.

## Риски

| # | Риск | Митигация |
|---|---|---|
| R-1 | Клиент не сменил ключ после успеха — дозаказ вернёт старый заказ | требование к #13 и его тест |
| R-2 | Клиент создал новый ключ после 503 — заказ мог уже уйти | корзина уже пуста → 409 `cart_empty`, дубля нет; #13 хранит ключ до 200/201 |
| R-3 | Частые `cart_changed`, когда стол правит корзину вместе | ответ сразу содержит корзину; живое обновление #13 |
| R-4 | Визит закрыт до повтора — гость не узнает о заказе | вопрос `GET /orders` в #13; официант заказ видит |
| R-5 | Разойдутся два построителя корзины | одна `load_cart_lines` и одна `build_cart` на `GET /cart`, мутации и 409 |

## Изменения для developer

**`app/guest/cart.py` — разделить `_load_cart` без смены поведения.** Модуль заказа не импортируется; наоборот, `orders.py` импортирует `cart.py`.

```python
@dataclass(frozen=True, slots=True)
class CartLine:                      # сырая строка: без ограничения MONEY_MAX
    id: uuid.UUID; menu_item_id: uuid.UUID; pos_name: str; name: str; qty: int; comment: str
    status: CartLineStatus; unit_price: Decimal | None; price_at_add: Decimal
    # line_total — property: unit_price * qty или None

async def load_cart_lines(session, ctx) -> list[CartLine]    # прежний SELECT _load_cart и статусы
def cart_total(lines) -> Decimal                              # сумма строк ok
def cart_version(currency, lines) -> str                      # ADR-12.2
def build_cart(currency, lines) -> GuestCartOut               # итоги, has_unavailable, version
async def delete_visit_lines(session, ctx) -> None            # общий с clear_cart
```

`_load_cart` становится `build_cart(ctx.currency, await load_cart_lines(session, ctx))`; `get_cart` и `_mutate` не меняются. `orders.py` вызывает `load_cart_lines` один раз, проверяет предел по сырым строкам и лишь затем `build_cart`. `name_snapshot` — из `CartLine.pos_name`, `GuestOrderItemOut.name` при 201 — из `CartLine.name`.

**`app/schemas/guest_menu.py`** — в `GuestCartOut` обязательное `version: str`. Значения по умолчанию не давать: пропуск версии должен быть ошибкой. **`frontend/src/api/types.ts`** — `version: string` в `GuestCart`.

Тесты #10, которые затронет поле:

| Файл | Что изменить |
|---|---|
| `backend/tests/test_guest_menu_api.py`, `_cart()` | передать `version` в `GuestCartOut(...)` |
| `backend/tests/test_guest_menu_helpers.py`, тест денег корзины | передать `version` в `GuestCartOut(...)` |
| `frontend/src/api/client.test.ts`, `cartBody` | добавить `version` (иначе не пройдёт typecheck) |

`backend/tests/db/test_guest_cart.py` сравнивает отдельные поля и корзину одного состояния (`first == second`) — правок не требует.

**Прочее.** Реализовать стабы; в `app/api/guest_orders.py` убрать `noqa: F401`; подключить роутер в `create_app` последним шагом. Для тела с `cart` — `HTTPException` напрямую в `order_error` или необязательный аргумент у `api_error` без изменения существующих вызовов. На frontend — `submitOrder` через `requestJson`, а разбор ошибки заполняет `ApiError.cart` только для трёх кодов `CartErrorCode` и при наличии объекта `detail.cart`.

**Требования к #13.** Ключ создаётся один раз на экран итога и хранится до 200/201 (в том числе через перезагрузку страницы), затем новый. После 409 с корзиной и после 429/503 ключ прежний; после `idempotency_key_conflict` — новый. `cart_version` — только от корзины, реально показанной на экране итога: нельзя автоматически повторить запрос с версией из 409.

## Module Structure (code stubs)

*История: состояние после G2. Стабы реализованы, роутер подключён — см. «Реализация (после G4, 2026-12-29)».*

Тела — `NotImplementedError`; роутер **не подключён**, в работающем приложении маршрута нет.

```
backend/app/schemas/guest_orders.py      # полностью: OrderSubmitRequest, GuestOrderItemOut, GuestOrderOut
backend/app/guest/orders.py              # SubmitResult, submit_order, _find_order (стабы)
backend/app/api/guest_orders.py          # router, DOMAIN_ERRORS, CartErrorDetail, OrderConflictBody;
                                         # enforce_order_rate_limit, order_error, submit_order (стабы)
backend/app/guest/errors.py              # + OrderCartError (cart): CartEmptyError, CartHasUnavailableError,
                                         #   CartChangedError; IdempotencyKeyConflictError, OrderTotalLimitError
backend/app/api/errors.py                # + 5 кодов ErrorCode
backend/tests/test_import_boundaries.py  # + 3 теста границ (ADR-12.6)
frontend/src/api/types.ts                # OrderSubmitBody, GuestOrder, GuestOrderItem, OrderStatus,
                                         # CartErrorCode, CartErrorBody, 5 кодов ApiErrorCode
frontend/src/api/client.ts               # submitOrder (стаб), ApiError.cart (пока всегда null), KNOWN_ERROR_CODES
```

## План тестов

**Unit (без БД).** `test_guest_cart_version.py`: порядок строк, `4.5`/`4.50`, имя и `price_changed` не влияют; qty, комментарий, статус, цена, валюта, состав влияют; пустая корзина; эталонное значение для одного примера. `test_guest_orders_api.py`: 201/200, все коды и наличие/отсутствие `cart`, `no-store`, порядок 401 → 429 → 422 (на неверных полях, не на битом JSON), лишние поля — 422, отдельный ключ лимита, 0 — без лимита, fail-open, в логе нет комментария. Границы импортов.

**БД (`tests/db/test_guest_orders.py`, маркер `db`).** Заказ, строки, событие, очистка корзины, `last_activity_at`; цена тарифа и `default`; изменённая цена → 409 без записи и без изменения `price_at_add` → отправка с новой версией тем же ключом; `price_changed = true` с актуальной версией → 201; недоступная и скрытая позиции; пустая корзина; предел суммы, в том числе вместе с недоступной строкой; повтор после смены статуса и `removed_by_staff`; ключ другого визита и другого заведения; дозаказ; строка сверх сниженного `max_qty` отправляется; сбой после INSERT заказа откатывает всё; язык имени на повторе; после ответа 201 заказ виден из другого соединения, обращений к `EventBus` нет (AC-11); число SQL-запросов одинаково для 1 и 10 строк (NFR-4 spec).

**Гонки (реальный COMMIT, отдельные соединения).** Один ключ параллельно; два ключа на одну корзину; один ключ из двух визитов; отправка и правка корзины; отправка и закрытие визита.

**Уборка после гонок.** Фикстура `committed` из `test_guest_cart.py` для заказов не подходит: триггер запрещает `DELETE` из `order_events`, а FK RESTRICT не даёт удалить заказ и визит. В тестовой БД перед удалением остальных строк нужен `TRUNCATE order_events, order_items, orders` (строчный триггер на TRUNCATE не срабатывает; проверено).

**Frontend.** `client.test.ts`: метод, путь, тело; `ApiError.cart` для трёх кодов; `null` для остальных и для тела без корзины.

## Реализация (после G4, 2026-12-29)

G4 PASS 2026-12-29 (https://github.com/shakirena/ai-waiter/issues/12#issuecomment-8178334629), security review PASS (LOW 2, INFO 4 — https://github.com/shakirena/ai-waiter/issues/12#issuecomment-8178297620). Ветка `feature/12-place-order`, PR #115 (черновик); коммиты de8157b (версия корзины, разделение `_load_cart`), be411b7 (сервис отправки), 46b65d1 (`hide_parameters`), d2aa83b (клиент frontend), fb35c7a (роутер), тесты — 7b4cf84, bf2fcca, 68db070. Прогон G4: backend 1929 passed без БД и 434 passed с маркером `db`, frontend 170 passed. Миграций, новых переменных окружения и событий EventBus нет.

**Файлы.**
- Сервисы: `backend/app/guest/orders.py` (`submit_order` — транзакция; `_find_order`, `_check_cart`, `_create_order`), `guest/cart.py` (`CartLine`, `load_cart_lines`, `cart_total`, `cart_item_count`, `cart_version`, `build_cart`, `has_unavailable`, `delete_visit_lines`), `guest/errors.py`.
- HTTP и схемы: `backend/app/api/guest_orders.py` (`enforce_order_rate_limit`, `order_error`, `submit_order`), `api/errors.py` (+5 кодов), `schemas/guest_orders.py`, `schemas/guest_menu.py` (`GuestCartOut.version`), `backend/app/main.py` (`include_router(guest_orders.router)`), `backend/app/db/session.py`.
- Frontend: `frontend/src/api/types.ts`, `client.ts` (`submitOrder`, `ApiError.cart`, `readErrorDetail`).
- Тесты: `backend/tests/test_guest_cart_version.py`, `test_guest_orders_api.py`, `db/test_guest_orders.py`, `db/test_guest_orders_races.py`, дополнения в `test_import_boundaries.py` и `test_db_session.py`; `frontend/src/api/client.test.ts`.

**Отступления и уточнения реализации** (требования spec не меняются):
1. **`hide_parameters=True`** у движка в `app/db/session.py` — вне «Изменений для developer», действует на всё приложение (DEC-024). Без него обрыв БД на `INSERT` писал бы в лог комментарии гостя и ключ идемпотентности.
2. **`cart_item_count` и `has_unavailable`** в `cart.py` — публичные функции сверх списка arch: их используют и `build_cart`, и `orders.py`.
3. **Тесты гонок и AC-11** — в отдельном `db/test_guest_orders_races.py`: им нужны настоящий `COMMIT` и уборка через `TRUNCATE`. «План тестов» относит их к `test_guest_orders.py`. Пересечение подтверждается через `pg_blocking_pids`.
4. **`orders.created_at`** — время начала транзакции, а не получения блокировки: у ждавшего запроса оно может быть чуть раньше, чем у соседнего заказа. Порядок заказов — по `id`.
5. **Тариф и валюта** заказа — из `GuestContext`, прочитанного до блокировки визита; по этому же тарифу выбираются цены, поэтому `price_tier` и сумма согласованы.
6. **422 `order_total_limit`** не описан в `responses` маршрута: своя модель вытеснила бы из OpenAPI схему ошибки валидации тела (как #9, #10).

**Security (2026-12-29).** LOW-1 (код до #12, общий `GuestRoute`): тело, значение которого нельзя вернуть в JSON или UTF-8, даёт 500 вместо 422; данные не меняются. LOW-2: `hide_parameters` не скрывает значения, которые вписал в текст сам PostgreSQL или asyncpg (`DETAIL`, «invalid input»); в отправке заказа такого пути не найдено, учесть в #14, #17, #20. INFO: нет `lock_timeout` на блокировке визита; границы лимита частоты — по ADR-12.7, лимит по IP — #26; комментарий гостя — недоверенный текст для #14, #17, #20; `npm audit` — 2 HIGH в `react-router` (было до #12, касается SSR). Обрыв соединения точно на `COMMIT` на security review не воспроизводился; проверен в G5 (`db/test_guest_orders_commit_loss.py`): 503 даёт только признак `connection_invalidated` в `_is_db_unavailable` (исключение — общий `DBAPIError`), повтор — 201 или 200. LOW-1 — #117.

**Устаревшие пометки.** «Module Structure» и «Изменения для developer» описывают состояние до разработки и оставлены как история.
