# Architecture: Feature #10 — API меню и корзины для гостя

**ТЗ:** FR-3, FR-5, FR-15 (тариф стола), AI-1 (те же операции — функции ИИ), AI-2 (аллергены), AI-3 (данные, не инструкции), FR-17 (стоп-лист), INT-2 (скрытие), NFR-2, NFR-4; флаг `visible_to_ai` — ТЗ 7 (`menu_item_meta`).
**Зависит от:** #9 (гостевая сессия `aiw_guest`, `current_guest`, `GuestRoute`, DEC-015, DEC-016), #7 (модель данных), #8 (синхронизация меню, DEC-011).
**Потребители:** #11 (функции ИИ `get_menu`, `search_menu`, `get_dish`, `cart_add/remove/update`, `cart_view`), #12 (оформление заказа: перепроверка цены, очистка корзины), #13 (экран гостя: меню и корзина).
**Spec:** `docs/specs/feature-10-guest-menu-cart.md` (analyst). При расхождении формулировок требований действует spec, решений реализации — этот документ.

Гость после входа по QR видит меню заведения по категориям с ценой по тарифу своего стола и ведёт корзину визита: добавляет позиции, меняет количество и комментарий, удаляет строки. Корзина общая для всех устройств за столом (визит — сессия стола, ADR-7.5). Те же операции, без HTTP, вызывают функции ИИ #11: сервисный слой получает контекст гостя и сессию БД, а не `Request`.

## Компоненты и слои

```
HTTP  app/api/guest_menu.py  ── GuestRoute (no-store, 503 try_again), CurrentGuest, rate-limit мутаций
        │  маппинг доменных исключений → api_error(code)        ИИ #11: app/ai/tools/*.py (позже)
        ▼                                                          │  те же функции, тот же контекст
Сервис app/guest/menu.py, app/guest/cart.py  ◄─────────────────────┘
        │  GuestContext (app/guest/context.py, + cart_limits) + AsyncSession
        │  возвращает Pydantic-модели app/schemas/guest_menu.py (без FastAPI)
        ▼
БД     categories, menu_items, menu_item_prices, menu_item_meta, allergens, menu_item_allergens,
       visits (блокировка строки), cart_items
```

Границы: `app/guest/*` и `app/schemas/*` не импортируют `fastapi` и `app.api` (как в #9, `tests/test_import_boundaries.py`). Redis и реализации режимов не используются напрямую: лимит — только через `RateLimiter`.

## ADR-10.1. Сервисный слой меню и корзины в `app/guest/`, контекст — `GuestContext` без HTTP

**Контекст.** AI-1: функции ИИ (#11) должны вызывать те же операции, что и экран гостя, и получать те же данные (цены по тарифу, наличие, аллергены). `GuestContext` из #9 объявлен в `app/api/guest_auth.py` (HTTP-слой) — его нельзя импортировать из будущего `app/ai/` без зависимости от `fastapi`.

**Решение.**
- `GuestContext` переносится в `app/guest/context.py` (тот же frozen dataclass: `tenant_id`, `table_id`, `visit_id`, `lang`, `price_tier`, `languages`, `currency`); `app/api/guest_auth.py` импортирует и реэкспортирует его — существующие импорты и тесты #9 не меняются.
- Меню — `app/guest/menu.py`: `list_menu`, `get_dish`, `search_menu`, `resolve_orderable_item`. Корзина — `app/guest/cart.py`: `get_cart`, `add_item`, `update_line`, `remove_line`, `clear_cart`. Аргументы: `AsyncSession`, `GuestContext`, параметры операции, лимиты корзины — `ctx.cart_limits` (из `tenants.settings["cart"]`, ADR-10.5).
- Сервис возвращает Pydantic-модели `app/schemas/guest_menu.py` — они же тела ответов API; функции ИИ #11 сериализуют их `model_dump(mode="json")` (деньги — строки, DEC-013) и при необходимости урезают поля.
- Параметр `for_ai: bool` у чтения меню: `True` дополнительно исключает позиции с `menu_item_meta.visible_to_ai = false` (ТЗ 7, `menu_item_meta.visible_to_ai`; решение админа «не рекомендовать ботом»). Экран гостя такие позиции показывает.
- Доменные ошибки — в `app/guest/errors.py`; HTTP-коды назначает роутер, функции ИИ #11 переводят их в `tool_result` с `is_error`.
- Мутации коммитят сами (DEC-007) и вызывают `visits.touch_visit` в той же транзакции (ADR-9.4, автозакрытие #23). Чтение (`GET /menu`, `GET /cart`) визит не продлевает.

**Альтернативы.**
- Пакеты `app/menu/`, `app/cart/` вне `app/guest/`. Отклонено пока: единственный потребитель — гость и его ИИ; меню персонала/админки (#14, #28) читает другие поля (`pos_name`, скрытые позиции). Если общий код появится — вынесем запросы в `app/menu/queries.py` без смены сигнатур сервиса.
- Сервис возвращает dataclass-ы, роутер маппит в схемы. Отклонено: две параллельные иерархии одинаковых структур без выигрыша; схемы уже без FastAPI.
- Отдельные «AI-версии» функций в #11 со своими запросами. Отклонено: расхождение цен/наличия между экраном и ботом — прямое нарушение AI-1.

**Последствия.** #11 получает готовые функции; #12 использует `resolve_orderable_item` и блокировку визита (ADR-10.4). Перенос `GuestContext` — единственная правка кода #9.

## ADR-10.2. Цена по тарифу стола считается в запросе; корзина хранит снимок, но итог — по текущему меню

**Контекст.** FR-3/FR-15: цена по тарифу стола. Арх #7 (словарь `menu_item_prices`) и A.2: «тариф стола, при отсутствии — `default`»; синхронизация удаляет тариф `vip`, если его нет в кассе. CLAUDE.md: касса — источник цен. `cart_items.price_at_add` и `price_tier` уже есть (NOT NULL, ADR-7.4) — для INT-3 в #12.

**Решение.**
- Действующая цена позиции для стола: `COALESCE(p_tier.price, p_default.price)` — два `LEFT JOIN menu_item_prices` (по `ctx.price_tier` и по `DEFAULT_PRICE_TIER`) в том же запросе. Нет ни той, ни другой (нарушение инварианта синхронизации) — позиция гостю не показывается и в корзину не добавляется (как скрытая), WARNING в лог с `tenant_id`/`menu_item_id`.
- Тариф берётся только из `GuestContext.price_tier` (стол из сессии); в API тариф не принимается и не отдаётся (как в #9: гостю не показываем `price_tier`).
- `cart_items.price_at_add`/`price_tier` записываются при добавлении и **обновляются при любой правке строки гостем** (qty/comment): это «цена, которую гость видел последней» (арх #7: «в момент добавления/последнего подтверждения»).
- `GET /cart` и все ответы мутаций считают `unit_price`, `line_total = unit_price × qty` и `total` по **текущему** меню и тарифу (`Decimal`, без округления: цены уже с двумя знаками). Признак строки `price_changed = (unit_price != price_at_add)` — экран может подсветить изменение. Окончательная перепроверка и подтверждение новой суммы — `POST /orders` в #12 (вне scope).
- Валюта — `tenants.currency` (`ctx.currency`); `menu_items.currency` совпадает с ней (DEC-011: снимок с иной валютой отвергается), в ответ отдаётся одна валюта на меню/корзину.

**Альтернативы.**
- Итог корзины по `price_at_add` («цена как добавили»). Отклонено: гость увидит одну сумму, а официант и касса — другую; FR-6 требует видеть итог перед отправкой.
- Хранить в корзине только `menu_item_id`/`qty` (удалить снимок). Отклонено: снимок нужен #12 для вопроса «цена изменилась, подтвердите» (INT-3), колонки уже в схеме.
- Предрасчитанная таблица/представление цен по тарифам. Отклонено: два LEFT JOIN по PK `(menu_item_id, price_tier)` дешевле материализации и не требует инвалидации.

**Последствия.** Изменение цены кассой сразу видно в корзине; «молчаливой» смены суммы при отправке нет (#12 сравнивает `price_at_add`).

## ADR-10.3. Видимость и наличие: скрытое — 404, стоп-лист — показывается с пометкой и не добавляется

**Контекст.** INT-2: пропавшие из кассы позиции `is_hidden`, не удаляются. FR-17: стоп-лист `is_available = false`. Арх #8: «гостевое меню не показывает пустые категории». NFR-4: объекты другого заведения неотличимы от несуществующих.

**Решение.**

| Состояние позиции | `GET /menu` | `GET /menu/items/{id}` | Добавить в корзину | Строка уже в корзине |
|---|---|---|---|---|
| `is_hidden` позиции или её категории | нет | 404 `menu_item_not_found` | 404 `menu_item_not_found` | `status = "not_in_menu"`, без цены, не входит в `total` |
| нет цены ни по тарифу, ни `default` | нет | 404 | 404 | как `not_in_menu` |
| `is_available = false` (стоп-лист) | да, `is_available: false` | да | 409 `menu_item_unavailable` | `status = "unavailable"`, цена видна, не входит в `total` |
| чужое заведение / не UUID | — | 404 (UUID — 422 валидации пути) | 404 | — |
| `visible_to_ai = false` | да | да | да | как обычная |
| (только `for_ai=True`) `visible_to_ai = false` | нет | `MenuItemNotFoundError` | разрешено (гость добавил сам; бот может видеть строку в `cart_view`) | обычная |

- Категория показывается, если у неё есть хотя бы одна видимая позиция (в том числе в стоп-листе); пустые категории не отдаются.
- Увеличение количества строки позиции в стоп-листе или скрытой после добавления — 409 `menu_item_unavailable` (строка корзины существует, поэтому не 404); уменьшение, правка комментария и удаление разрешены (гость должен суметь убрать позицию).
- Каждый запрос фильтрует `tenant_id = ctx.tenant_id`; строки корзины — дополнительно `visit_id = ctx.visit_id`. Строка чужого визита — 404 `cart_item_not_found`.

**Альтернативы.** Отдавать скрытые позиции с флагом. Отклонено: позиции, снятой с продажи в кассе, у гостя быть не должно; бот не должен её «рекомендовать».

## ADR-10.4. Конкурентные правки корзины — блокировка строки визита `SELECT … FOR UPDATE` + атомарный UPSERT

**Контекст.** Корзина общая для всех устройств визита и функций ИИ. Одновременно: два телефона жмут «+», бот добавляет позицию, гость отправляет заказ (#12), официант закрывает визит (#21). Нужны: корректное слияние одинаковых позиций (`UNIQUE (tenant_id, visit_id, menu_item_id, comment)`), лимиты qty и числа строк, отсутствие изменений корзины закрытого визита. Одинаково в `single` и `scaled` (без Redis-блокировок).

**Решение.**
1. Каждая мутация в одной транзакции начинает с `SELECT id FROM visits WHERE tenant_id = :t AND id = :v AND status = 'open' FOR UPDATE` (`cart.lock_open_visit`). Нет строки — `VisitClosedError` → 401 `visit_closed` (визит закрыли между `current_guest` и мутацией). Мутации одной корзины сериализуются, корзины разных визитов не мешают друг другу.
2. Под блокировкой — проверки лимитов (`COUNT(*)` строк визита ≤ `max_lines`, `qty` ≤ `max_qty`) и запись.
3. Добавление: `INSERT … ON CONFLICT (tenant_id, visit_id, menu_item_id, comment) DO UPDATE SET qty = cart_items.qty + excluded.qty, price_at_add = excluded.price_at_add, price_tier = excluded.price_tier, updated_at = now() WHERE cart_items.qty + excluded.qty <= :max_qty RETURNING id`. Пустой `RETURNING` (строка есть, сумма превышает лимит) → `CartQtyLimitError`. Новая строка при `count >= max_lines` → `CartLinesLimitError` (проверка до INSERT; слияние в существующую строку лимит строк не трогает).
4. Правка комментария, совпавшего с комментарием другой строки той же позиции, **сливает** строки: qty суммируется (≤ `max_qty`, иначе `CartQtyLimitError`, ничего не меняется), правимая строка удаляется, в ответе — оставшаяся строка. Порядок строк — по `created_at` (UUIDv7 `id`) — стабилен.
5. `POST /orders` (#12) берёт ту же блокировку визита перед чтением корзины и удалением строк: заказ и параллельная правка корзины не перемешиваются. `close_visit` (#21, #23) делает `UPDATE visits` той же строки и ждёт текущую мутацию.
6. Ответ мутации — полная корзина, прочитанная в той же транзакции до `COMMIT`.

**Альтернативы.**
- Оптимистичная версия корзины (`visits.cart_version`, `If-Match`/412). Отклонено для v1: правки разных устройств и бота почти всегда совместимы (разные позиции), а 412 заставлял бы каждого клиента и функцию ИИ перечитывать и повторять; плюс миграция. Живая синхронизация экранов (#13, DEC-019) версии не требует: событие `guest.cart_changed` — сигнал перечитать `GET /cart`.
- Только атомарные UPDATE без блокировки. Отклонено: лимит числа строк и слияние при смене комментария — «проверка, потом запись», гонка двух устройств превысила бы лимит или нарушила UNIQUE (IntegrityError → 500).
- `pg_advisory_xact_lock` по визиту. Отклонено: блокировка строки визита заодно проверяет `status = 'open'` и согласована с закрытием визита без отдельного протокола.
- Блокировка в Redis/`EventBus`. Отклонено: правило «только через интерфейсы», в `single` Redis нет; БД — единственный источник истины.

**Последствия.** Миграция не нужна. Время удержания блокировки — несколько коротких запросов (миллисекунды). Deadlock невозможен: одна мутация блокирует одну строку `visits`, затем только строки `cart_items` этого визита.

## ADR-10.5. Лимиты корзины — в настройках заведения `tenants.settings["cart"]`, rate-limit мутаций — `RateLimiter` по столу, fail-open

**Контекст.** ТЗ 3: «все числовые пороги — в настройках заведения»; ТЗ 3.4 значений лимитов корзины не задаёт; NFR-4 — rate-limit по IP и столу. Схема БД: `qty BETWEEN 1 AND 99`, `comment ≤ 200` — абсолютные границы. Решение владельца 2026-12-13 (Q-1, DEC-018): лимиты хранятся в настройках заведения, не в переменных окружения.

**Решение.**

Раздел `tenants.settings["cart"]` (jsonb, колонка есть с #7, миграции нет), модель `CartSettings` (`app/schemas/tenant_settings.py`, `StrictInt`, неизвестные ключи игнорируются):

| Ключ | По умолчанию | Границы | Назначение |
|---|---|---|---|
| `max_qty` | 20 | 1…99 (`QTY_MAX`) | максимум количества одной строки |
| `max_lines` | 30 | 1…100 | максимум строк в корзине визита |
| `comment_max` | 200 | 0…200 (`COMMENT_MAX`) | длина комментария после нормализации; 0 — комментарии запрещены |
| `rate_limit_per_min` | 60 | ≥ 0 | мутаций корзины в минуту со стола; 0 — выкл. |

Пример: `{"cart": {"max_qty": 10, "rate_limit_per_min": 30}}` — остальные ключи по умолчанию.

- `CartLimits` (frozen dataclass, `app/guest/limits.py`) строит `cart_limits_from_tenant_settings(tenant.settings, tenant_id=…)`: нет раздела или ключа — значение по умолчанию; значение ключа не проходит `CartSettings` — значение по умолчанию **для этого ключа** и WARNING (`tenant_id`, имена ключей, без значений); `settings["cart"]` не объект — все по умолчанию и WARNING. Функция не бросает исключений: ошибка настройки не закрывает гостю меню и корзину.
- **Без лишнего запроса.** `current_guest` (#9) уже читает строку `tenants` (валюта, языки) — `CartLimits` строится из неё и кладётся в `GuestContext.cart_limits` (поле со значением по умолчанию `DEFAULT_CART_LIMITS`, существующие конструкторы и тесты #9 не меняются). Сервисы корзины аргумента `limits` не принимают — берут `ctx.cart_limits`; функции ИИ #11 получают те же лимиты через тот же контекст. Изменение настроек действует со следующего запроса гостя.
- Правка лимитов из админки и общая модель `TenantSettings` — #21/#29 (`CartSettings` войдёт в неё без смены ключей). Переменных окружения `GUEST_CART_*` нет.
- Pydantic-схемы тела проверяют абсолютные границы (`qty` 1…99, `comment` ≤ 200 символов до нормализации — 422 стандартный); настраиваемые лимиты проверяет сервис → 422 `cart_qty_limit` / `cart_lines_limit` / `cart_comment_too_long`.
- Нормализация комментария (сервис, `normalize_comment`): NFC, удаление управляющих символов (Cc, кроме пробела) и символов форматирования bidi (Cf), схлопывание пробельных в один пробел, `strip`. Пустой — `""` (ключ слияния). Регистр не меняется: «без лука» и «Без лука» — разные строки (решение владельца, вопрос 4).
- Rate-limit: зависимость `enforce_cart_rate_limit` на POST/PATCH/DELETE корзины: `limiter.hit(rate_key("guest_cart", "table", tenant_id, table_id), ctx.cart_limits.rate_limit_per_min, window=60 s)`; превышение — 429 `rate_limited` + `Retry-After`; ошибка лимитера — fail-open с WARNING (имена классов исключений, как `_check_entry_rate_limit` #9). Общий помощник выносится из `app/api/guest.py` в `app/api/rate_limits.py` (`check_rate_limit(limiter, key, limit, window, log_message)`), вход #9 переходит на него без изменения поведения. Функции ИИ лимит корзины HTTP не проходят — их ограничивают лимиты сообщений AI-7 (#26).
- Чтение (`GET /menu`, `/menu/items/{id}`, `/cart`) отдельным лимитом не ограничивается; общий лимит по IP (NFR-4) — #26 (отступление принято владельцем).

**Альтернативы.** Переменные окружения `GUEST_CART_*` (черновик анализа). Отклонено владельцем: пороги — свойство заведения (ТЗ 3), одно развёртывание обслуживает несколько заведений. Отдельный запрос `tenants.settings` в каждой мутации — отклонено: строка уже прочитана `current_guest`. Кеш настроек в памяти процесса — отклонено (DEC-011, расхождение между процессами в `scaled`).

## ADR-10.6. Формат меню: один запрос списка без длинных текстов, карточка — отдельным запросом

**Контекст.** FR-3: категории и карточки (фото, описание, вес, цена, теги), «доступно и без чата, обычным списком»; NFR-2 — слабый мобильный интернет; меню до ~2000 позиций.

**Решение.**
- `GET /menu` — все видимые категории и позиции одним ответом, краткая карточка: `id`, `name`, `price`, `is_available`, `photo_url`, `weight`, `tags`, `spice_level`, `has_description`. Описание, состав и аллергены — в `GET /menu/items/{id}`. Оценка: 2000 позиций × ~250 байт ≈ 0,5 МБ JSON, после gzip/br ~60–90 КБ.
- Сжатие ответа: `GZipMiddleware(minimum_size=1024)` — в `create_app` для всех ответов (в `scaled` Caddy тоже сжимает; в `single` клиента обслуживает сам uvicorn). Входит в #10 по решению владельца (вопрос 3), хотя затрагивает `create_app` из #6.
- Язык — `ctx.lang` (язык устройства из cookie): `name = meta.name_<lang> → pos_name`; описание и состав: `<lang> → другой язык → null`; категория: `name_<lang> → pos_name`. Смена языка (`PUT /session/lang`) → фронтенд перечитывает меню.
- Порядок: категории по `sort_key`, затем `id`; позиции внутри — по `sort_key`, затем `id` (`sort_key` — `COLLATE "C"`, ADR-7.13).
- `photo_url` — `"/media/" + quote(photo_path)` при наличии `photo_path`; раздача `/media/*` — story админки фото (#28). До неё `photo_url` будет указывать на ещё не обслуживаемый путь — раздачу добавляет #28 (решение владельца, вопрос 5).
- Вес — `{"amount": "250", "unit": "g"}` (`amount` — строка без лишних нулей, не float).
- Аллергены (AI-2): в карточке `allergens_verified: bool` и `allergens: [{code, name}] | null` — список только при `allergens_verified = true` (может быть пустым = «аллергенов нет»); без флага — `null` («неизвестно»), даже если связи есть.
- `ETag`/кеш не используются: `GuestRoute` ставит `no-store` (решение #9), меню без кеша в процессе (DEC-011). Если трафик станет проблемой — ETag по последнему `menu_sync_runs.id` + `max(menu_item_meta.updated_at)` (по замерам пилота; решение владельца, вопрос 3).

**Альтернативы.** Пагинация меню / ленивые категории. Отклонено: «обычный список» прокручивается и ищется на клиенте, а пагинация — лишние запросы на медленной сети. Полные карточки в списке — отклонено из-за объёма описаний (до 2000 символов × 2 языка).

## ERD

Схема БД **не меняется, миграции нет** — все нужные ограничения есть с #7 (ревизии `0002_menu`, `0003_visits`):

```
tables      (tenant_id, id) … price_tier TEXT NOT NULL DEFAULT 'default'
visits      (tenant_id, id) … status, last_activity_at          ← FOR UPDATE при мутации корзины
categories  (tenant_id, id) … is_hidden, sort_key COLLATE "C", name_az/ru, pos_name
menu_items  (tenant_id, id) FK (tenant_id, category_id) … is_hidden, is_available, sort_key
            INDEX (tenant_id, category_id), UNIQUE (tenant_id, external_id)
menu_item_prices PK (menu_item_id, price_tier), INDEX (tenant_id, menu_item_id), price NUMERIC(10,2)
menu_item_meta   PK menu_item_id, INDEX (tenant_id, menu_item_id) … allergens_verified, visible_to_ai, tags[]
menu_item_allergens PK (menu_item_id, allergen_id) → allergens (tenant_id, id)
cart_items  id UUIDv7 PK
            tenant_id, visit_id FK → visits CASCADE, menu_item_id FK → menu_items RESTRICT
            qty INTEGER CHECK 1..99, comment TEXT NOT NULL DEFAULT '' CHECK len ≤ 200
            price_tier TEXT, price_at_add NUMERIC(10,2) CHECK ≥ 0
            UNIQUE (tenant_id, visit_id, menu_item_id, comment)   ← ключ слияния и индекс выборки корзины
```

Проверенные решения без миграции: версия корзины не вводится (ADR-10.4); отдельный индекс для корзины не нужен (UNIQUE начинается с `tenant_id, visit_id`); `comment NOT NULL DEFAULT ''` делает UNIQUE рабочим для «без комментария» (NULL ≠ NULL не мешает). Индекс под список меню — `ix_menu_items_tenant_id_category_id` (фильтр `tenant_id`, видимость — в выборке; ~2000 строк читаются целиком).

## API Contracts

Префикс `/api/guest/v1`, маршруты на `GuestRoute` (`Cache-Control: no-store` на всех ответах, 503 `try_again` при недоступной БД). Гость — только из `CurrentGuest`; `tenant_id`, стол, тариф и визит из клиента не принимаются. Тела мутаций — только JSON (CSRF, как #9). Деньги — строка `"12.50"`, время — ISO 8601 с зоной. Все ответы с ошибкой гостевой сессии — 401 из #9 (`guest_session_required | guest_session_invalid | visit_closed`).

| Method | Path | Request | Response 200 | Ошибки |
|---|---|---|---|---|
| GET | `/menu` | — | `GuestMenuResponse` | 401, 503 |
| GET | `/menu/items/{item_id}` | path `item_id: UUID` | `GuestDishOut` | 404 `menu_item_not_found`, 422 (не UUID), 401, 503 |
| GET | `/cart` | — | `GuestCartOut` | 401, 503 |
| POST | `/cart/items` | `{menu_item_id: UUID, qty?: int=1 (1…99), comment?: str=""(≤200)}` | `GuestCartOut` | 404 `menu_item_not_found`, 409 `menu_item_unavailable`, 422 `cart_qty_limit` / `cart_lines_limit` / `cart_comment_too_long` / валидация, 429 `rate_limited`, 401, 503 |
| PATCH | `/cart/items/{line_id}` | `{qty?: int (1…99), comment?: str (≤200)}`, хотя бы одно поле | `GuestCartOut` | 404 `cart_item_not_found`, 409 `menu_item_unavailable` (рост qty позиции в стоп-листе или скрытой), 422 `cart_qty_limit` / `cart_comment_too_long` / валидация, 429, 401, 503 |
| DELETE | `/cart/items/{line_id}` | — | `GuestCartOut` (идемпотентно: строки нет — 200 с текущей корзиной) | 429, 401, 503 |
| DELETE | `/cart` | — | `GuestCartOut` (пустая) | 429, 401, 503 |

POST при совпадении позиции и нормализованного комментария увеличивает `qty` существующей строки (ADR-10.4); ответ 200 в обоих случаях (клиенту важна корзина, а не «создано/слито»). DELETE идемпотентен, чтобы два устройства, удаляющие одну строку, не получали ошибку; PATCH отсутствующей строки — 404 (экран перечитывает корзину). `qty: 0` в PATCH — 422 валидации (удаление — DELETE). Количество уменьшается PATCH-ем с новым `qty`, а не дельтой: повтор запроса идемпотентен.

Новые коды `ErrorCode` (DEC-015): `menu_item_not_found` (404), `menu_item_unavailable` (409), `cart_item_not_found` (404), `cart_qty_limit` (422), `cart_lines_limit` (422), `cart_comment_too_long` (422).

### Схемы (`app/schemas/guest_menu.py`)

```jsonc
// GET /menu → GuestMenuResponse
{
  "currency": "AZN",
  "lang": "ru",
  "categories": [
    { "id": "0192…", "name": "Супы",
      "items": [
        { "id": "0192…", "name": "Чечевичный суп", "price": "4.50", "is_available": true,
          "photo_url": "/media/menu/soup.jpg", "weight": {"amount": "300", "unit": "ml"},
          "tags": ["vegetarian"], "spice_level": 1, "has_description": true }
      ] }
  ]
}
// GET /menu/items/{id} → GuestDishOut = краткая карточка + 
{ "category_id": "0192…", "description": "…", "ingredients": "…", "prep_minutes": 15,
  "allergens_verified": true, "allergens": [{"code": "gluten", "name": "Глютен"}] }   // null без флага
// GET /cart → GuestCartOut
{
  "currency": "AZN",
  "lines": [
    { "id": "0192…", "menu_item_id": "0192…", "name": "Чечевичный суп", "qty": 2, "comment": "без лука",
      "status": "ok",                 // ok | unavailable | not_in_menu
      "unit_price": "4.50",           // null при not_in_menu
      "line_total": "9.00",           // null при not_in_menu
      "price_changed": false }
  ],
  "total": "9.00",                    // сумма line_total строк со status = ok
  "item_count": 2,                    // сумма qty строк со status = ok
  "has_unavailable": false            // есть строки unavailable / not_in_menu — #12 не даст отправить
}
```

`price_at_add`, `price_tier`, `external_id`, `pos_name` (кроме как запасное имя), `visible_to_ai` гостю не отдаются.

### Влияние на тихий повторный вход (замечание security #9)

Новые эндпоинты возвращают 401 только из `current_guest` и только кодами #9; доменные ошибки — 404/409/422, никогда 401 (иначе фронтенд делал бы `POST /entry`). Закрытый визит в мутации — 401 `visit_closed`, по которому фронтенд **не** входит заново (#9). Экран #13: на `guest_session_required`/`guest_session_invalid` — не больше одного тихого входа на загрузку страницы, затем экран ошибки; меню и корзина запрашиваются после `GET /session`, а не после `POST /entry` при каждом открытии (рекомендация #9, Frontend п. 2).

## Последовательности

**Добавление в корзину (экран или функция ИИ `cart_add`).**
1. (HTTP) `current_guest` → `GuestContext`; `enforce_cart_rate_limit`; валидация тела.
2. `cart.add_item(session, ctx, menu_item_id=…, qty=…, comment=…)` (лимиты — `ctx.cart_limits`, ADR-10.5):
   `normalize_comment` → длина ≤ `ctx.cart_limits.comment_max` → `qty ≤ ctx.cart_limits.max_qty` → `lock_open_visit` → `menu.resolve_orderable_item` (видимость, цена по тарифу; стоп-лист → `MenuItemUnavailableError`) → `COUNT` строк, если строки с таким ключом нет → UPSERT с `WHERE qty_sum ≤ max` → `touch_visit` → `_load_cart` → `COMMIT` → `GuestCartOut`.
3. (HTTP) исключения → `api_error`; ИИ — `tool_result` с кодом.

**Отправка заказа (#12, для согласования).** `cart.lock_open_visit` (тот же помощник, что у мутаций корзины) → `_load_cart` → проверки INT-3 → INSERT заказа → `DELETE cart_items` визита → `COMMIT`.

## События и фоновые задачи

В #10 событий EventBus нет: экран перечитывает `GET /cart` после своих мутаций, при возврате на вкладку и после ответа бота (решение владельца 2026-12-13, вопрос 2).

**Обязательство для #13 (DEC-019).** Мгновенное обновление корзины на всех телефонах стола обязательно и входит в критерии приёмки #13. Событие идёт **только через интерфейс `EventBus`** (реализации `single` — в памяти, `scaled` — Redis pub/sub), без прямого Redis. Ожидаемая схема: после `COMMIT` любой мутации корзины (`add_item`, `update_line`, `remove_line`, `clear_cart`, а также очистка корзины заказом #12) сервис публикует `guest.cart_changed` с `{tenant_id, visit_id}` (без содержимого корзины и комментариев); гостевой канал доставки (SSE) по визиту передаёт сигнал устройствам, они перечитывают `GET /cart`. Публикация — после `COMMIT`, вне блокировки визита (R-2); сбой шины не откатывает мутацию. Мутации от бота (#11) проходят через те же функции сервиса и поэтому тоже вызывают событие; если #11 введёт собственный SSE-канал, сигнал корзины можно передать в нём. Точка публикации в сервисе корзины уже одна на мутацию (после `COMMIT`), поэтому изменения #10 для этого не потребуются.

Фоновых задач нет; автозакрытие визита (#23) использует `last_activity_at`, который обновляют мутации корзины.

## ИИ

#10 не вызывает Claude API, но задаёт функции, которые #11 обернёт в tools (AI-1):

| Tool (#11) | Функция #10 | Особенности |
|---|---|---|
| `get_menu(category?)` | `menu.list_menu(session, ctx, category_id=…, for_ai=True)` | без `visible_to_ai=false`; бот получает краткие карточки |
| `search_menu(query, filters)` | `menu.search_menu(session, ctx, MenuSearchQuery, for_ai=True)` (`MenuSearchQuery` — `app/schemas/guest_menu.py`) | `query` — подстрока имени/описания/состава на любом языке (ILIKE, экранирование `%_\`); фильтры: `category_id`, `max_price`, `tags_all`, `exclude_allergens` (только среди `allergens_verified = true`, остальные исключаются при непустом фильтре), `only_available`; `limit` ≤ 20 |
| `get_dish(id)` | `menu.get_dish(session, ctx, item_id, for_ai=True)` | аллергены только при флаге (AI-2) |
| `cart_add/remove/update`, `cart_view` | `cart.add_item/remove_line/update_line/get_cart` | те же лимиты `ctx.cart_limits` (из настроек заведения), та же блокировка; без HTTP rate-limit |

Функции отправки заказа нет и в сервисе корзины: `cart.py` пишет только `cart_items` (запрет импортировать `app.models.order` из `app/guest/cart.py` — тест границ). Меню целиком в промпт не попадает: #11 вызывает функции по запросу модели. Описания блюд и комментарии гостя — данные (AI-3): #11 передаёт их в `tool_result` как JSON-значения, не как текст инструкций; нормализация комментария удаляет управляющие и bidi-символы.

## Security

- **Мультиарендность (NFR-4).** Все запросы — с `tenant_id = ctx.tenant_id`; корзина — плюс `visit_id = ctx.visit_id`; соединения меню — по составным ключам `(tenant_id, id)`. `item_id`/`line_id` чужого заведения или визита — 404, неотличимо от несуществующего. Тест db: два заведения, два визита одного стола (закрытый и открытый), чужие id во всех эндпоинтах.
- **Роль.** Только гость с действующей сессией; закрытый визит — 401 `visit_closed` (и при проверке под блокировкой).
- **Валидация.** UUID в пути (422), `qty` int 1…99 (bool и float отвергаются: `StrictInt`), комментарий — строка ≤ 200 + нормализация + настраиваемый лимит; `extra="forbid"` в телах.
- **CSRF.** Cookie `SameSite=Strict`, тела только JSON (`application/json`), как #9.
- **Rate-limit.** Мутации — по столу (`tenants.settings.cart.rate_limit_per_min`, по умолчанию 60/мин), fail-open; невалидная настройка — значение по умолчанию, а не отключение лимита; лимит строк и qty защищают от раздувания корзины ботом или скриптом.
- **Утечки.** Ответы без `price_tier`, `external_id`, `price_at_add`; ошибки — только код (DEC-015); в лог — коды и UUID, без комментариев гостя.
- **Prompt injection (AI-3).** См. «ИИ»: комментарий и описания — данные; управляющие/bidi-символы вырезаются из комментария.
- **`OSError` в `GuestRoute`** (замечание #9): #10 не читает файлов (`photo_url` строится строкой), поэтому сужение не требуется; при появлении файловых операций в гостевом API — сузить до ошибок asyncpg.

## Производительность

- `GET /menu`: **один** SELECT — `menu_items` ⋈ `categories` (видимые) ⟕ `menu_item_prices` (тариф) ⟕ `menu_item_prices` (default) ⟕ `menu_item_meta`, `WHERE tenant_id`, `ORDER BY c.sort_key, c.id, i.sort_key, i.id`; для `for_ai` — плюс `COALESCE(meta.visible_to_ai, true)`. Без N+1: группировка по категориям — в Python за один проход. Плюс запрос `current_guest` (#9). Ожидание на 2000 позиций: < 30 мс в БД, сериализация < 50 мс. Тест db (маркер `db`): 2000 позиций, 20 категорий — число SQL-запросов на `list_menu` = 1 (счётчик `before_cursor_execute`) и время < 500 мс на CI (грубая граница от регрессий).
- `GET /menu/items/{id}`: 2 запроса (позиция с ценой и мета; аллергены — только при `allergens_verified`).
- Корзина: чтение — один SELECT `cart_items` ⟕ `menu_items` ⟕ `categories` ⟕ цены ×2 ⟕ meta по `(tenant_id, visit_id)`; мутация — 4–6 коротких запросов в одной транзакции.
- Без кеша в памяти процесса (DEC-011).

## Риски

| # | Риск | Митигация |
|---|---|---|
| R-1 | Ответ меню ~0,5 МБ на слабой сети (NFR-2) | краткие карточки, gzip, карточка по запросу; ETag — по замерам пилота (вопрос 3) |
| R-2 | Блокировка визита удерживается долго (медленный запрос) | в транзакции только короткие запросы по индексам; ИИ/внешние вызовы под блокировкой запрещены (#11 вызывает сервис, сервис коммитит до возврата) |
| R-3 | Расхождение цены корзины и заказа | итог по текущему меню + `price_changed`; окончательная проверка в #12 (INT-3) |
| R-4 | Фото по `/media/*` пока не раздаются | `photo_url` вычисляется, раздача — #28 (вопрос 5); у пилота фото пока нет |
| R-5 | Ошибка в `tenants.settings.cart` (ручная правка до админки #21/#29) | значение по умолчанию для ключа + WARNING; меню и корзина продолжают работать |
| R-6 | Позиция без цены по `default` из-за ошибки синхронизации | не показывается + WARNING; синхронизация #8 такие снимки отвергает |

## Решения владельца (2026-12-13)

Открытые вопросы анализа закрыты (DEC-018, DEC-019; комментарий в #10 «Решения владельца 2026-12-13»):

1. **Лимиты корзины** — в настройках заведения `tenants.settings["cart"]`, не в env (ADR-10.5). Значения по умолчанию 20/30/200/60. Правка из админки — #21/#29.
2. **Живая синхронизация корзины** — в #10 нет, экран перечитывает `GET /cart`. Мгновенное обновление на всех телефонах стола обязательно в #13, через `EventBus` («События и фоновые задачи»); касается и мутаций бота #11.
3. **Сжатие** — `GZipMiddleware(minimum_size=1024)` в `create_app` входит в #10 (story #88). ETag не вводится; вернуться по замерам пилота.
4. **Регистр комментария** — «Без лука» и «без лука» — разные строки (нормализуются пробелы и управляющие символы).
5. **Раздача `/media/*`** — #28 (добавляет `/media` в `RESERVED_PREFIXES` и маршрут); #10 отдаёт `photo_url` как `"/media/<path>"`.
6. **`visible_to_ai = false` в корзине** — бот видит всю корзину (`cart_view`), но такие позиции не предлагает.
7. **Строка стоп-листа в корзине** (spec Q-8) — остаётся со статусом `unavailable`, гость удаляет её сам.
8. **Отступления от буквы ТЗ приняты:** описание блюда — только в карточке `GET /menu/items/{id}` (FR-3, ADR-10.6); лимит по IP (NFR-4) — #26.

## Module Structure (code stubs)

Стабы созданы (тела — `raise NotImplementedError` с описанием в docstring; роутер **не подключён**, как стабы #9):

```
backend/app/guest/context.py         # GuestContext (перенесён из api/guest_auth.py; там реэкспорт, импорты #9 не меняются);
                                     # + cart_limits: CartLimits = DEFAULT_CART_LIMITS
backend/app/guest/limits.py          # CartLimits, DEFAULT_CART_LIMITS, cart_limits_from_tenant_settings (DEC-018)
backend/app/schemas/tenant_settings.py  # CartSettings — раздел tenants.settings["cart"], CART_*_DEFAULT, CART_SETTINGS_KEY
backend/app/guest/menu.py            # list_menu, get_dish, search_menu, resolve_orderable_item(require_available=True),
                                     # OrderableItem, MEDIA_URL_PREFIX; чистые помощники localized_text, build_photo_url,
                                     # format_weight_amount, escape_like
backend/app/guest/cart.py            # normalize_comment, lock_open_visit, get_cart, add_item,
                                     # update_line, remove_line, clear_cart, _load_cart
backend/app/guest/errors.py          # + MenuItemNotFoundError, MenuItemUnavailableError, CartLineNotFoundError,
                                     #   CartQtyLimitError, CartLinesLimitError, CartCommentTooLongError (таблица в docstring)
backend/app/schemas/guest_menu.py    # полностью: GuestMenuResponse, GuestCategoryOut, GuestMenuItemOut, GuestDishOut, WeightOut,
                                     # AllergenOut, GuestCartOut, GuestCartLineOut, CartLineStatus, CartAddRequest,
                                     # CartUpdateRequest, MenuSearchQuery
backend/app/api/guest_menu.py        # router (GuestRoute) — 7 маршрутов, DOMAIN_ERRORS (исключение → статус, код),
                                     # enforce_cart_rate_limit (лимит из guest.cart_limits), domain_error
backend/app/api/rate_limits.py       # check_rate_limit, exception_chain_names (общий помощник; вход #9 переводит developer)
backend/app/api/errors.py            # + 6 кодов ErrorCode
backend/app/api/guest_auth.py        # GuestContext импортируется из app.guest.context
backend/tests/test_import_boundaries.py  # + test_guest_cart_does_not_import_orders
frontend/src/api/types.ts            # GuestMenuResponse, GuestCategory, GuestMenuItem, GuestDish, GuestWeight, GuestAllergen,
                                     # GuestCart, GuestCartLine, CartLineStatus, CartAddBody, CartUpdateBody, 6 кодов ApiErrorCode
frontend/src/api/client.ts           # getMenu, getDish, getCart, addCartItem, updateCartLine, removeCartLine, clearCart (стабы);
                                     # requestJson принимает PATCH/DELETE; KNOWN_ERROR_CODES дополнен
```

Developer: `backend/app/main.py` — `app.include_router(guest_menu.router)` и `GZipMiddleware(minimum_size=1024)` в `create_app` (ADR-10.6, решение владельца — вопрос 3; story #88); `app/api/guest_auth.py` — `current_guest` заполняет `GuestContext.cart_limits = cart_limits_from_tenant_settings(view.tenant.settings, tenant_id=…)` из уже загруженной строки `tenants` (#97); `app/api/guest.py` — `_check_entry_rate_limit` и `_exception_chain_names` через `app/api/rate_limits.py` без изменения поведения.

Уточнения при создании стабов:
- `MenuSearchQuery` — Pydantic-модель в `app/schemas/guest_menu.py` (а не dataclass в `menu.py`): #11 валидирует ею аргументы tool `search_menu` (`extra="forbid"`, `limit` 1…20, `max_price` — строка-деньги, float отвергается).
- `resolve_orderable_item(..., require_available=True)`: `update_line` вызывает его **только при росте qty** (с `True`); позиция скрыта, без цены или в стоп-листе — 409 `menu_item_unavailable` (`MenuItemNotFoundError` при росте qty переводится в `MenuItemUnavailableError`: строка существует, 404 был бы про строку). Уменьшение qty и правка комментария строки скрытой позиции или позиции в стоп-листе разрешены без `resolve_orderable_item`; `price_at_add`/`price_tier` при этом обновляются только если позиция видима и имеет цену, иначе остаются прежними (spec FR-8, E-7; G2 #10).
- `cart_items.price_tier` при записи — `ctx.price_tier` (тариф стола), даже если цена взята из `default`.
- `CartLimits` — в `app/guest/limits.py` (не в `cart.py`): его импортирует `context.py`, а `cart.py` импортирует `context.py` — так нет цикла. Сервисы корзины аргумента `limits` не принимают, берут `ctx.cart_limits`. Пакет `app.guest` по-прежнему не читает `Settings` (правило #9); переменных `GUEST_CART_*` нет (решение владельца, DEC-018).
- Схемы проверяют инварианты: `GuestDishOut.allergens` не `null` только при `allergens_verified`; у строки корзины `unit_price`/`line_total` заданы ровно при `status` ≠ `not_in_menu`; `CartUpdateRequest` — хотя бы одно из `qty`/`comment` (`null` = отсутствие).

Тесты (developer/tester): unit — `tests/test_guest_menu_api.py` (маршруты, коды ошибок, no-store, rate-limit fail-open, 401 только из сессии), `tests/test_guest_cart_comment.py` (`normalize_comment`), `tests/test_guest_cart_limits.py` (`cart_limits_from_tenant_settings`: нет раздела/ключа, невалидный ключ — дефолт этого ключа + WARNING, раздел не объект, `StrictInt`), `tests/test_import_boundaries.py` (`app/guest/cart.py` не импортирует `app.models.order` — уже добавлен; `app/guest/*` — `fastapi`); db — `tests/db/test_guest_menu.py` (тариф/fallback, скрытые, стоп-лист, пустые категории, язык, аллергены, 2000 позиций — 1 запрос), `tests/db/test_guest_cart.py` (слияние, смена комментария со слиянием, лимиты из `tenants.settings.cart`, чужой визит/заведение, закрытый визит под блокировкой, параллельные добавления двумя соединениями — итог qty и ни одного IntegrityError).

## Реализация (после G4, 2026-12-16)

G4 PASS 2026-12-16 (https://github.com/shakirena/ai-waiter/issues/10#issuecomment-7760909619), security review PASS (LOW 2, INFO 3 — https://github.com/shakirena/ai-waiter/issues/10#issuecomment-7760583137). Ветка `feature/10-guest-menu-cart`, PR #102; коммиты 45a7b4e (лимиты корзины из настроек заведения, общий rate-limit HTTP), e7a7172 (сервисы меню и корзины без HTTP), 96854ae (API `/api/guest/v1`, GZip в `create_app`), f85afcd (клиент frontend), aac9e6b (story memory). Прогон G4: backend 2214 passed, 3 skipped (scaled без `REDIS_URL`); frontend lint, typecheck, build OK, vitest 156 passed. Миграции, новых переменных окружения и событий EventBus нет.

**Файлы.**
- Сервисы: `backend/app/guest/context.py` (`GuestContext.cart_limits`), `guest/limits.py` (`CartLimits`, `DEFAULT_CART_LIMITS`, `cart_limits_from_tenant_settings`), `guest/menu.py` (`list_menu`, `get_dish`, `search_menu`, `resolve_orderable_item`, общий запрос `_visible_items_select`), `guest/cart.py` (`normalize_comment`, `lock_open_visit`, `get_cart`, `add_item`, `update_line`, `remove_line`, `clear_cart`, `_load_cart`, общая транзакция `_mutate`: `lock_open_visit` → изменение → `touch_visit` → `_load_cart` → `COMMIT`, исключение → `ROLLBACK`), `guest/errors.py`.
- Схемы: `backend/app/schemas/guest_menu.py` (`__all__`), `schemas/tenant_settings.py` (`CartSettings`).
- HTTP: `backend/app/api/guest_menu.py` (7 маршрутов, `DOMAIN_ERRORS`, `domain_error`, `enforce_cart_rate_limit`), `api/rate_limits.py` (`check_rate_limit`, `exception_chain_names`), `api/guest.py` (`_check_entry_rate_limit` через `check_rate_limit`; `_exception_chain_names` оставлен алиасом для тестов #9), `api/guest_auth.py` (`current_guest` заполняет `cart_limits` из уже загруженной строки `tenants`), `api/errors.py` (+6 кодов), `backend/app/main.py` (`include_router(guest_menu.router)`, `GZipMiddleware(minimum_size=GZIP_MINIMUM_SIZE)` = 1024).
- Frontend: `frontend/src/api/types.ts`, `client.ts` (7 функций, `requestJson` с PATCH/DELETE, `KNOWN_ERROR_CODES`).
- Тесты: `backend/tests/test_guest_menu_api.py` (24), `test_guest_menu_helpers.py` (8), `test_guest_cart_limits.py` (10), `test_guest_cart_comment.py` (5), `test_import_boundaries.py`; `backend/tests/db/guest_menu_data.py` (построители меню и `guest_ctx`), `db/test_guest_menu.py` (17), `db/test_guest_cart.py` (27); `frontend/src/api/client.test.ts`. Тесты db требуют `TEST_DATABASE_URL`.

**Отступления и уточнения реализации** (требования spec не меняются):
1. **Лог отказа по лимиту входа #9.** Вход переведён на общий `check_rate_limit`; INFO при 429 теперь общий для входа и корзины — «Запрос отклонён лимитом частоты» (логгер `app.api.rate_limits`, `extra.code = rate_limited`) вместо «Отказ во входе гостя» (логгер `app.api.guest`). Код ответа, `Retry-After`, `no-store` и WARNING fail-open входа не изменились (security INFO). INFO «Отказ во входе гостя» из `app.guest.entry._refuse_entry` (404/403) остался прежним.
2. **Строка из пробелов — отсутствие текста.** `localized_text` (имена, описание, состав) и `has_description` (`length(btrim(col)) > 0` в SQL) считают строку только из пробелов отсутствующей: имя берётся из `pos_name`, описание — с другого языка или `null`.
3. **WARNING для позиции без цены** пишут `list_menu`, `get_dish` и `resolve_orderable_item` (ADR-10.2). `search_menu` отсекает такие позиции в SQL (`price IS NOT NULL`, иначе `limit` вернул бы меньше результатов) и WARNING не пишет.
4. **Правка строки скрытой позиции без роста `qty`** (уменьшение, комментарий) не меняет `price_at_add`/`price_tier`: текущей цены у невидимой позиции нет. Позиция из стоп-листа видима — её цена при такой правке запоминается заново («Уточнения при создании стабов», spec E-7, E-17).
5. **`DELETE /cart/items/{line_id}` несуществующей (уже удалённой или чужой) строки** проходит общую транзакцию `_mutate` и обновляет `visits.last_activity_at` своего визита; данные корзины не меняются, ответ — 200 с текущей корзиной (spec FR-7, FR-12, E-16, E-22). Так же `DELETE /cart` пустой корзины.
6. **E-30, `PATCH qty` > `max_qty`.** Проверка `qty ≤ ctx.cart_limits.max_qty` выполняется до блокировки для любого нового значения: строку, лежащую в корзине сверх сниженного лимита (например, `qty = 25` при новом `max_qty = 20`), нельзя уменьшить до 22 — только до ≤ 20 или удалить (тест `test_lowered_limit_applies_to_existing_line`). Spec E-30 требует проверять по новому лимиту «рост и новые строки» — вопрос владельцу, код не меняется до решения.
7. **Слияние при смене комментария** строки скрытой позиции или позиции из стоп-листа: `update_line` считает правку комментария разрешённой (spec FR-8) и суммирует `qty` в другую строку той же позиции без проверки наличия — проверяется только `max_qty`. Растёт `qty` строки той же недоступной позиции; статус строки в корзине остаётся `unavailable`/`not_in_menu`, в `total` она не входит.
8. **Переполнение суммы.** `line_total = unit_price × qty` и `total` сериализуются `MoneyStr` (≤ 99 999 999.99); превышение даёт ошибку валидации ответа → 500. На реальных ценах недостижимо (цена ≥ ~1 010 101 при `qty = 99`); вопрос владельцу — ограничить или оставить.
9. **Сигнатуры.** Сервисы корзины принимают `menu_item_id`, `qty`, `comment` только по имени (`*`); `search_menu` по умолчанию `for_ai=True` (функция только для ИИ #11), `list_menu`/`get_dish` — `for_ai=False`. Последовательность «Добавление в корзину» в этом документе исправлена: аргумента `limits` нет (ADR-10.5).
10. **Rate-limit корзины** — зависимость маршрута: проверяется после сессии и до валидации тела (как вход #9); `rate_limit_per_min = 0` — без лимита.
11. **`domain_error`** пишет INFO «Операция гостя отклонена» только с `code` (без комментария и `id`); исключение вне `DOMAIN_ERRORS` пробрасывается (500).

**Security (2026-12-16).** LOW: глобальный `GZipMiddleware` — латентный BREACH для будущих ответов с секретами в теле (`/staff`, `/integration`; правило — вопрос владельцу); чтение меню и корзины без лимита — #26. INFO: лимит мутаций общий на стол (по дизайну, E-20); элементы `MenuSearchQuery.tags_all`/`exclude_allergens` без `max_length` — учесть в #11; изменился текст INFO-лога отказа входа (п. 1).

**Устаревшие пометки.** «Module Structure» описывает состояние после G2 (стабы, роутер не подключён) и оставлен как история; docstring модуля `app/api/guest_menu.py` ещё говорит «Роутер подключает `create_app` … — developer» (роутер подключён в 96854ae).
