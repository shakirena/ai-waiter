# Architectural Decisions

*Только решения, влияющие на 2+ stories. Дописывает architect или developer. Базовые правила проекта — в CLAUDE.md, здесь не дублируются.*

---

<!--
## DEC-001: {название}

**Decision:** …
**Reason:** …
**Applies to:** …
**Revisit when:** …
-->

## DEC-001: Композиция режимов single/scaled через Container

**Decision:** Интерфейсы `EventBus`, `TaskScheduler`, `RateLimiter` — в `app/core/{events,scheduler,ratelimit}.py`; реализации — только в `app/core/single/` (память, APScheduler 3.x) и `app/core/scaled/` (Redis, arq). Выбор — `build_container(settings, registry)` по `APP_MODE`, ленивый импорт пакета реализаций. Зависимости в эндпоинтах — через `app/api/deps.py` (`Depends(get_event_bus)` и т. п.) из `app.state.container`. Каналы событий — `tenant_channel(tenant_id, topic)`; ключи лимитов — `rate_key(...)` с `tenant_id` для лимитов по столу. Отложенные задачи в single теряются при рестарте → бизнес-таймеры делать периодическим «подметанием» БД (`@registry.periodic`). Payload задач и событий — JSON-сериализуемый.
**Reason:** ТЗ 8 (один код, два режима); граница проверяется ruff TID251 и `tests/test_import_boundaries.py`.
**Applies to:** #20, #22, #23, #24, #26, #36 и любые stories с реалтаймом, фоновыми задачами, лимитами.
**Revisit when:** замена arq (режим поддержки) или появление второго заведения на одном single-инстансе.

## DEC-002: Конфигурация — pydantic-settings, только env

**Decision:** Все настройки — поля `Settings` (`app/core/config.py`) без префикса; секреты — `SecretStr`; каждая новая переменная добавляется одновременно в `Settings` и `.env.example`. Остальной код получает настройки через `Container`, не через `get_settings()`. `DATABASE_URL` — схема `postgresql+asyncpg://`, обязательным становится в #7.
**Reason:** ТЗ 9.2, NFR-4, NFR-8.
**Applies to:** все stories.
**Revisit when:** —

## DEC-003: Префиксы маршрутов и раздача фронтенда

**Decision:** SPA API — `/api` (без версии), Integration API — `/integration/v1`, WebSocket официанта — `/ws`, служебные — `/health`. Backend раздаёт `frontend/dist` в обоих режимах (`app/web/spa.py`, SPA fallback); зарезервированные префиксы (`RESERVED_PREFIXES`) не отдают `index.html`. Новый backend-префикс добавляется в `RESERVED_PREFIXES`, `BACKEND_PREFIXES` в `frontend/vite.config.ts` (proxy + navigateFallbackDenylist). Same-origin, CORS не включается.
**Reason:** ТЗ 9.1 (статика тем же процессом), одно поведение в single и scaled.
**Applies to:** все backend- и frontend-stories.
**Revisit when:** отдача статики через CDN/Caddy в #36.

## DEC-004: uv + pyproject; asyncpg; Windows-совместимость

**Decision:** Python-зависимости — `backend/pyproject.toml` + `uv.lock` (uv), extra `scaled` для redis/arq. Драйвер PostgreSQL — asyncpg (без смены event loop policy на Windows; psycopg запрещён ruff). Только `pathlib` (ruff PTH), только aware-datetime (ruff DTZ), `encoding="utf-8"` явно, `.gitattributes eol=lf`. Тесты с PostgreSQL/Redis — маркеры `db`/`scaled`, только Linux-джоб CI; unit-тесты scaled — через fakeredis.
**Reason:** ТЗ 9.1–9.2: нативный запуск на Windows Server 2019 и CI на двух ОС.
**Applies to:** все backend-stories, #7, #30, #36.
**Revisit when:** —

## DEC-005: Развёртывание scaled — deploy/.env, сети backend/edge, доверие к прокси

**Decision:** Конфигурация compose — `deploy/.env` (копия `.env.example`, рядом с `deploy/docker-compose.yml`): из неё и подстановка `${...}`, и `env_file` для api/worker. `APP_MODE=scaled`, `APP_ENV=prod`, `DATABASE_URL`, `REDIS_URL`, `PUBLIC_BASE_URL=https://${PUBLIC_DOMAIN}` задаёт сам compose. Две сети: `backend` (postgres, redis, api, worker) и `edge` (caddy, api) с явной подсетью `EDGE_SUBNET`; uvicorn запускается с `--proxy-headers --forwarded-allow-ips=${EDGE_SUBNET}` — X-Forwarded-* принимаются только от caddy. Healthcheck worker — `arq --check`, интервал записи ключа здоровья — `HEALTH_CHECK_INTERVAL` (60 с) в `app/core/scaled/worker.py`. Новый сервис на образе приложения (например, migrate в #7) наследует якорь `x-app`.
**Reason:** AC-7, ADR-6, раздел Security arch doc: наружу только caddy, адрес клиента нельзя подделать из внутренних контейнеров.
**Applies to:** #43, #45 (README), #7 (migrate), #32, #36.
**Revisit when:** переход на оркестратор или внешний балансировщик перед caddy.

## DEC-006: Ключи UUIDv7 и мультиарендность составными FK

**Decision:** Все PK — `uuid`, значение UUIDv7 из `app.db.ids.new_id()` (запасной `server_default gen_random_uuid()`); `tenant_id uuid NOT NULL` во всех таблицах заведения; у родителей `UNIQUE (tenant_id, id)`, ссылки внутри заведения — составные FK `(tenant_id, x_id)`; бизнес-уникальности — `(tenant_id, …)`, глобально уникален только `tables.qr_token`. Ссылки на персонал (`*_staff_id`) — uuid; FK на `staff_users` добавляет #19. Статусы — `text` + `CHECK`, значения из `app/models/enums.py`. Имена ограничений — `NAMING_CONVENTION` из `app/db/base.py`.
**Reason:** docs/arch/feature-7-data-model.md ADR-7.1–7.3, 7.7, 7.8: order_id Integration API — UUID; гостю не видны перебираемые ID; слияние БД пилота с VPS; БД сама отвергает межарендные ссылки; RLS подключается без изменения таблиц.
**Applies to:** #8–#36, все stories с новыми таблицами (#16 connectors, #19 staff_users, #22 waiter_calls, #25 reviews).
**Revisit when:** включение RLS на этапе SaaS (#36) — отдельный ADR.

## DEC-007: Сессии БД и транзакции

**Decision:** `Container.database: Database` (lazy async engine asyncpg, `expire_on_commit=False`); в эндпоинтах — `SessionDep` из `app/api/deps.py`; commit — явно в сервисе (заказ коммитится до любых вызовов ИИ и уведомлений, NFR-3), без автокоммита в зависимости. Миграции не запускаются при старте приложения: `alembic upgrade head` (scaled — сервис `migrate` в compose, single — шаг установки службы #30). Деньги — `NUMERIC(10,2)`/`Decimal`; исключение — стоимость ИИ `NUMERIC(12,6)`.
**Reason:** ADR-7.4, 7.9, 7.10.
**Applies to:** все backend-stories с БД; #23 (фоновые задачи берут Database из Container), #30, #36.
**Revisit when:** —

## DEC-008: Тесты с PostgreSQL

**Decision:** db-тесты — `backend/tests/db/`, маркер `db`, подключение только из `TEST_DATABASE_URL` (имя БД оканчивается на `_test`); нет переменной — skip локально, ошибка при `CI=true`. Схема — `alembic upgrade head` один раз за сессию (синхронная фикстура), изоляция — транзакция + `join_transaction_mode="create_savepoint"` с откатом. Инварианты metadata и офлайн-SQL миграций — unit-тесты без БД (идут и на Windows).
**Reason:** ADR-7.11; Windows-джоб CI без PostgreSQL.
**Applies to:** все stories с db-тестами.
**Revisit when:** параллельный запуск тестов (pytest-xdist) — нужна БД на воркер.

## DEC-009: CHECK из кода и шаблон тестов модели данных

**Decision:** Текст CHECK строится только построителями `app/models/checks.py` (`sql_in`, `sql_match`, `sql_not_match`, `sql_length`, `sql_between`, `sql_text_array`) из перечислений и шаблонов `app/models/enums.py`; короткое имя CHECK = имя колонки (`ck_<table>_<column>`), составные — по смыслу (`ck_menu_item_meta_weight`). Новая таблица/ревизия обязана дополнить: `EXPECTED_TABLES`, `EXPECTED_CHECKS`, `NUMERIC_EXCEPTIONS` в `tests/test_models_metadata.py`; `REVISION_TABLES` в `tests/test_migrations_offline.py` и `tests/db/test_migrations.py`; `ENUM_CHECKS` (CHECK «IN» ↔ перечисление) в `tests/db/test_migrations.py`; межарендные FK — в `tests/db/test_tenant_isolation.py`. db-тесты ограничений — через `tests/db/factories.py:expect_violation` (SAVEPOINT + имя нарушенного ограничения). Ревизия — autogenerate с ручной проверкой, комментарии autogenerate удаляются, docstring на русском. Колонки в DDL: `id`, `tenant_id`, …, `created_at`, `updated_at` (`sort_order` в миксинах); `sort_key` — `TEXT COLLATE "C"`.
**Reason:** ADR-7.2, 7.3, 7.8, 7.13: alembic check не сравнивает CHECK; одинаковые проверки для всех ревизий 0001–0004.
**Applies to:** #51, #52, #53, #54 и будущие таблицы (#16, #19, #22, #25).
**Revisit when:** —

## DEC-010: Инварианты схемы проверяются на реальной БД

**Decision:** `tests/db/test_schema_invariants.py` после `upgrade head` читает схему из `pg_catalog`/`information_schema`: в каждой таблице, кроме `tenants` и `alembic_version`, `tenant_id NOT NULL` — первая колонка полного (не частичного) индекса (обычного, UNIQUE или PK); денежные колонки ADR-7.4 и любые другие `numeric` — `numeric(10,2)`, кроме `NUMERIC_EXCEPTIONS` (`messages.cost_usd`, `menu_item_meta.weight_amount`); `real`/`double precision`/`money` запрещены; нет `timestamp without time zone`, все `*_at` — `timestamptz`. Если PK таблицы не начинается с `tenant_id` и составного UNIQUE с ним нет, нужен индекс `Index(None, "tenant_id", <ключ>)` (так сделано для `menu_item_prices`, `menu_item_meta`). Новая денежная колонка — в `MONEY_COLUMNS`; не-денежная `numeric` — в `NUMERIC_EXCEPTIONS` обоих тестов (метаданных и схемы) с обоснованием. CI (`backend-services`) перед pytest выполняет CLI `alembic upgrade head` / `downgrade base` / `upgrade head` / `check`.
**Reason:** NFR-1 spec #7, ADR-7.3, ADR-7.4, ADR-7.10; модельный тест не ловит миграцию, разошедшуюся с моделью в том, что не видит `alembic check`.
**Applies to:** все будущие таблицы и ревизии (#16, #19, #22, #25).
**Revisit when:** появится законная таблица заведения без `tenant_id` или колонка времени без часового пояса.

## DEC-011: Единый путь синхронизации меню — `app/menu_sync`

**Decision:** Любой источник меню (файл CSV/XLSX в #8, `PUT /integration/v1/menu` в #16) превращается в Pydantic-снимок `MenuSnapshot` (форма тела `PUT /menu`, ТЗ 4.4) и применяется только через `app.menu_sync.service.apply_menu_snapshot` в одной транзакции под `pg_try_advisory_xact_lock(8, hashtext(tenant_id::text))`; занят → `MenuSyncBusyError` (CLI код 3, API 409/503). Политика «всё или ничего»: любая ошибка — ничего не пишется, отчёт `MenuSyncReport` со списком `SyncIssue`. Пропавшие из снимка категории и позиции → `is_hidden`, вернувшиеся → `is_hidden=false`; тарифы, которых нет в снимке, удаляются; `is_available=None` — не менять; `menu_item_meta`/`menu_item_allergens` не трогаются; валюта ≠ валюте заведения → отказ всего снимка; ядро не округляет деньги. `PUT /stoplist` (#16) и ручной стоп-лист (#28) берут тот же lock. EventBus-событий о синхронизации нет (CLI — отдельный процесс): меню гостя и ИИ читают БД, без кеша в памяти процесса. Границы: `app/menu_sync/files` без SQLAlchemy, `openpyxl` только в `files/xlsx_reader.py`, пакет не импортирует `fastapi`/`app.api`.
**Reason:** docs/arch/feature-8-menu-import.md ADR-8.1–8.4, 8.6; ТЗ 4.2 (файловый импорт — вид коннектора), INT-1, INT-2.
**Applies to:** #61 (снимок, `check_snapshot`), #62 (`plan_menu_sync`, `apply_menu_snapshot`, lock), #64, #65 (`files`, границы), #66 (CLI); #16 (`PUT /menu`, `PUT /stoplist`), #10, #11, #12 (скрытые/недоступные позиции при оформлении), #28.
**Revisit when:** появится кеш меню в процессе или частичные (дельта) обновления меню.

## DEC-012: Журнал `menu_sync_runs` — источник хеша и времени синхронизации меню

**Decision:** Таблица `menu_sync_runs` (ревизия `0005`, владелец — #63; #62 работает без журнала, #63 добавляет пропуск по хешу и запись журнала без смены сигнатуры `apply_menu_snapshot`): `source` (`file`/`connector`), `source_ref` (имя файла без пути), `status` (`applied`/`unchanged`/`rejected`), `snapshot_hash` (SHA-256 канонического снимка), `started_at`/`finished_at`, `counts`/`issues` jsonb. Пропуск по хешу (INT-1) — сравнение с последним `applied`/`unchanged` заведения любого источника; `unchanged` тоже журналируется (для INT-4/FR-20). Отклонённые снимки журналируются отдельной транзакцией; пробный прогон — нет. Уточняет ADR-7.7: `connectors.last_menu_hash`/`last_menu_sync_at` не создаются, #16 добавляет `menu_sync_runs.connector_id` (составной FK). Очистка старых строк — #23.
**Reason:** ADR-8.5; у файлового импорта нет ключа/записи коннектора, а FR-20 нужна история ошибок любого источника.
**Applies to:** #63, #66, #16, #23 (алерт `menu_stale_alert_min`, очистка), #29 (FR-20 в админке).
**Revisit when:** пользователь не утвердит уточнение ADR-7.7 (открытый вопрос 1 arch #8).

## DEC-013: Деньги в Pydantic-схемах — `app.schemas.money.MoneyStr`

**Decision:** Денежные поля API и снимков — `MoneyStr` (`Annotated[Decimal, …]` из `app/schemas/money.py`, story #61): на входе `str`/`Decimal`/`int`, `float` (JSON-число) отвергается, ≤ 2 знаков после точки без округления, 0…99999999.99; в JSON — строка с двумя знаками (`"8.50"`). Не путать с `app.db.base.Money` (тип колонки `NUMERIC(10,2)`).
**Reason:** CLAUDE.md «Деньги», ADR-7.4 («общий тип Money появляется в #10/#12» — появляется раньше, в #8).
**Applies to:** #61 (вводит тип), #64/#65 (деньги из файла), #10, #12, #16, #17 и любые схемы с деньгами.
**Revisit when:** дробные количества/цены за вес (открытый вопрос 4 #7).

## DEC-014: Демо-данные и боевая база — проверка по содержимому БД

**Decision:** Политика «демо-заведение `DEMO_TENANT_ID` только в базе разработки» проверяется по содержимому базы, а не только по `APP_ENV` машины. Запросы — только в `app/seed/guard.py` (`foreign_tenants_exist`, `ensure_seed_target`, `demo_tenant_exists`; `DEMO_TENANT_ID` — из `app.seed.data`, не дублируется). (1) `python -m app.seed`: после отказа при `APP_ENV=prod` и загрузки `Settings`, первым запросом транзакции сида (READ COMMITTED, без `LOCK TABLE`) — есть заведение кроме демо → `ForeignTenantsError`, откат, код 2 (`EXIT_FORBIDDEN`; 2 = «запрещено политикой», 1 = ошибка конфигурации/БД); проверка в CLI, не в `apply_seed`. (2) Приложение при `APP_ENV=prod`: `DemoDataMonitor` (`app/api/demo_data.py`, `app.state.demo_data_monitor`) — один раз в lifespan после `start_container` (для лога; таймаут 2 с, старт не прерывает) и на каждом `/health/ready` параллельно с `database`; демо найдено или результат неизвестен → 503 `not_ready`; лог только при смене состояния, без `exc_info`, ошибки через `describe_error`. Тело `/health/ready` не меняется (ключа `demo_data` нет — не подсказывать, что демо-токены действуют; подтверждено пользователем 2026-10-26). Процесс в prod при демо не завершается.
**Reason:** docs/arch/feature-60-demo-data-guard.md ADR-60.1–60.3; arch #6 «недоступная зависимость не роняет процесс»; в `single` readiness никто не опрашивает, в `scaled` compose/Caddy смотрят на `/health`.
**Applies to:** #60, #71; story гостевого входа по QR (рекомендация: отклонять `DEMO_TENANT_ID` при `APP_ENV=prod`); #30/G6 (чек-лист `APP_ENV=prod`); любые будущие проверки политик в `/health/ready`.
**Revisit when:** пользователь выберет отдельный ключ в `checks` (открытый вопрос 1 arch #60), появится оркестратор, снимающий трафик по readiness, или флаг `--force` для сида.

## DEC-015: Формат ошибок `/api/*` — `{"detail": {"code": "<snake_case>"}}`

**Decision:** Ошибки API (гостевой API #9 и далее `/api/*`) возвращают тело `{"detail": {"code": "<snake_case>"}}` — совместимо с форматом FastAPI `{"detail": …}`; помощник `app/api/errors.py: api_error(status, code, headers=None)`, коды — `ErrorCode`. Текст ошибки не передаётся: frontend локализует по `code` (язык гостя при ошибке входа может быть неизвестен). 422 валидации тела остаётся стандартным `{"detail": [...]}`. В теле нет названий заведения, стола, токена и причины, кроме самого кода.
**Reason:** docs/arch/feature-9-guest-qr-entry.md ADR-9.6; ТЗ NFR-4 (без утечки данных других заведений).
**Applies to:** #9 (#75–#86), #10–#12, панель персонала #19+, админка #27+.
**Revisit when:** понадобятся параметры в ошибке (например, `retry_after` в теле) или единый формат с `/integration/v1`.

## DEC-016: Гостевая сессия — подписанная cookie `aiw_guest`, проверка по БД на каждом запросе

**Decision:** Гость определяется только подписанной HMAC-SHA256 cookie `aiw_guest` (`v1.<payload>.<sig>`, payload `vid, tid, tbl, tia, lang, iat`; `HttpOnly`, `SameSite=Strict`, `Path=/api/guest/`, `Secure` в prod, TTL `GUEST_SESSION_TTL_HOURS`), без таблицы сессий. Зависимость `current_guest` (`app/api/guest_auth.py`) на каждом запросе одним SELECT по `tid`/`vid`/`tbl` проверяет: визит открыт (`visit_closed`), стол активен и `tables.token_issued_at = tia` (иначе `guest_session_invalid` — перевыпуск токена и отключение стола обрывают сессии сразу, решение пользователя 2026-11-10), демо в prod. Секрет `GUEST_SESSION_SECRET` обязателен в prod и `scaled`. Гостевые API #10–#12 берут `tenant_id`, стол и визит только из `GuestContext`. Язык устройства — в cookie, `visits.lang` — последний выбор за столом.
**Reason:** docs/arch/feature-9-guest-qr-entry.md ADR-9.2, ADR-9.4; ТЗ NFR-4, NFR-5; CLAUDE.md «Мультиарендность».
**Applies to:** #9 (#75, #80–#83), #10, #11, #12, #13, #23, #26, #27.
**Revisit when:** понадобится отзыв отдельного устройства, учёт устройств за столом или ротация секрета без разлогинивания.

## DEC-017: Операции гостя — сервисы `app/guest/*` с `GuestContext`; корзина и заказ сериализуются блокировкой строки визита

**Decision:** Меню и корзина гостя — функции `app/guest/menu.py`, `app/guest/cart.py` с аргументами `AsyncSession` + `GuestContext` (`app/guest/context.py`), без FastAPI; возвращают схемы `app/schemas/guest_menu.py`. HTTP-роутер и функции ИИ #11 вызывают одни и те же функции (AI-1), отдельных «AI-версий» запросов нет; `for_ai=True` дополнительно скрывает `visible_to_ai = false`. Доменные ошибки — `app/guest/errors.py`, HTTP-коды назначает роутер (`DOMAIN_ERRORS`), ИИ — `tool_result` с `is_error`. Любая мутация корзины и оформление заказа #12 начинают транзакцию с `lock_open_visit` (`SELECT … FROM visits … status='open' FOR UPDATE`), без блокировок в Redis; закрытие визита ждёт текущую мутацию. Лимиты корзины — `GuestContext.cart_limits` из настроек заведения (DEC-018).
**Reason:** docs/arch/feature-10-guest-menu-cart.md ADR-10.1, ADR-10.4, ADR-10.5; ТЗ AI-1, NFR-4; CLAUDE.md «Два режима запуска».
**Applies to:** #10, #11 (tools `get_menu`, `search_menu`, `get_dish`, `cart_*`), #12 (заказ), #13 (экран), #21/#23 (закрытие визита).
**Revisit when:** понадобится оптимистичная версия корзины.

## DEC-018: Лимиты корзины гостя — в настройках заведения `tenants.settings["cart"]`, не в env

**Decision:** Решение владельца 2026-12-13 (#10, Q-1). Лимиты корзины хранятся в `tenants.settings["cart"]` = `{"max_qty", "max_lines", "comment_max", "rate_limit_per_min"}`, значения по умолчанию 20/30/200/60, границы 1…99 / 1…100 / 0…200 / ≥0 (0 у `comment_max` — комментарии запрещены, у `rate_limit_per_min` — без лимита). Проверка — Pydantic `CartSettings` (`app/schemas/tenant_settings.py`, `StrictInt`). Нет раздела или ключа — значение по умолчанию; невалидное значение ключа — значение по умолчанию для этого ключа + WARNING (`tenant_id`, имена ключей, без значений); раздел не объект — все по умолчанию + WARNING; гостю меню и корзина не закрываются. `current_guest` строит `CartLimits` (`app/guest/limits.py`) из уже загруженной строки `tenants` и кладёт в `GuestContext.cart_limits` — без лишнего запроса; HTTP и функции ИИ #11 используют одни лимиты. Переменных `GUEST_CART_*` нет. Также приняты рекомендации анализа #10: регистр комментария учитывается в ключе слияния; бот видит в корзине позиции `visible_to_ai = false`, но не предлагает; строка стоп-листа остаётся в корзине со статусом `unavailable`; `GZipMiddleware(minimum_size=1024)` в `create_app` — в #10, без ETag; раздача `/media/*` — #28; описание блюда — только в карточке, лимит по IP (NFR-4) — #26.
**Reason:** ТЗ 3 («все числовые пороги — в настройках заведения»); docs/arch/feature-10-guest-menu-cart.md ADR-10.5, ADR-10.6, «Решения владельца»; DEC-011 (без кеша в процессе).
**Applies to:** #10 (#88, #97, #98), #11, #21/#29 (админка порогов, общая модель `TenantSettings` включает `CartSettings` без смены ключей), #26, #28.
**Revisit when:** админка порогов (#21/#29) или замеры пилота (ETag).

## DEC-019: Живое обновление корзины на всех устройствах стола — обязательство #13 через `EventBus`

**Decision:** Решение владельца 2026-12-13 (#10, Q-2). В #10 живого обновления нет: экран перечитывает `GET /cart`. Мгновенное обновление корзины на всех телефонах стола обязательно и входит в критерии приёмки #13. Событие — только через интерфейс `EventBus` (`single` — в памяти, `scaled` — Redis pub/sub), без прямого Redis: после `COMMIT` мутации корзины (в т. ч. от бота #11 и очистки заказом #12) публикуется `guest.cart_changed` с `{tenant_id, visit_id}` без содержимого; гостевой SSE-канал визита передаёт сигнал, устройства перечитывают `GET /cart`. Публикация вне блокировки визита; сбой шины мутацию не откатывает.
**Reason:** docs/arch/feature-10-guest-menu-cart.md «События и фоновые задачи»; CLAUDE.md «Два режима запуска, один код».
**Applies to:** #13 (критерий приёмки), #11 (мутации бота, возможный общий SSE-канал), #12.
**Revisit when:** появится общий канал реального времени для гостя (чат #11) — сигнал корзины передаётся в нём.

## DEC-020: Секреты не отдаются в теле сжатого ответа (GZip и BREACH)

**Decision:** Решение владельца 2026-12-16 (#10, security review G4). `GZipMiddleware(minimum_size=1024)` из `create_app` сжимает все ответы приложения. Поэтому секреты (CSRF-токены, ключи коннекторов, токены сессий, одноразовые ссылки, пароли) не отдаются в теле ответа. Если без этого не обойтись, такой ответ отдаётся без сжатия: отдельный маршрут вне GZip или ответ короче `minimum_size`. Это правило проверяют analyst, architect и security-reviewer при работе над `/staff`, `/admin` и `/integration/v1`. Также приняты остальные решения по итогам #10: E-30 — при снижении лимитов во время визита строки корзины не трогаются, а `PATCH` с `qty` больше нового `max_qty` всегда возвращает 422, даже при уменьшении количества. Переполнение суммы корзины больше 99 999 999,99 (сейчас 500) сейчас не исправляется.
**Reason:** риск BREACH (сжатие и отражённые данные в одном ответе), LOW из security review #10; DEC-018 (GZip в #10).
**Applies to:** #10, все задачи `/staff` (официант), `/admin`, `/integration/v1`, #26.
**Revisit when:** появится ответ с секретом в теле или ограничение GZip по маршрутам.

## DEC-021: Отправка заказа — ключ клиента и версия корзины вместо суммы от клиента

**Decision:** `POST /api/guest/v1/orders` принимает только `idempotency_key` (UUID) и `cart_version`. Повтор ключа в том же визите — 200 с текущим состоянием заказа, в другом визите заведения — 409. `GuestCartOut.version` — sha256 (32 hex) валюты и строк (id, позиция, qty, комментарий, статус, цена), без имён и `price_changed`; не хранится в БД. Совпадение версии = гость подтвердил показанную сумму (INT-3). Клиент создаёт ключ один раз на экран итога, хранит до 200/201 и затем меняет; версию берёт только у показанной корзины и не повторяет отправку автоматически с версией из 409. Новое поле корзины, влияющее на сумму или состав, обязано входить в версию.
**Reason:** docs/arch/feature-12-place-order.md ADR-12.1, ADR-12.2; ТЗ FR-6, INT-3, NFR-3.
**Applies to:** #12, #13 (ключ и экран итога), #11 (мутации бота меняют версию; модели она не передаётся).
**Revisit when:** появятся скидки, сервисный сбор или модификаторы блюд.

## DEC-022: Ошибка API может нести данные рядом с `code`

**Decision:** Расширение DEC-015: `{"detail": {"code": "...", "<поле>": ...}}`. Первое применение — `cart` (`GuestCartOut`) в 409 `cart_empty`, `cart_has_unavailable`, `cart_changed`. Набор полей закреплён за кодом: такой код всегда приходит с полем. Доменное исключение несёт данные атрибутом, а не аргументом (они не должны попасть в лог). Секретов и чужих данных в поле нет.
**Reason:** docs/arch/feature-12-place-order.md ADR-12.3; экран показывает новую сумму без второго запроса.
**Applies to:** #12, #13, #14/#20 (конфликты правки заказа), прочие `/api/*`.
**Revisit when:** единый формат ошибок с `/integration/v1`.

## DEC-023: Заказ создаёт только `app/guest/orders.py`; события — роутер после COMMIT

**Decision:** `app.guest.orders` импортирует только `app/api/guest_orders.py` (тест границ); корзина и функции ИИ его не импортируют, сам он не импортирует ИИ, `app.core` и FastAPI. Относительные импорты в `app/` запрещены: их не видят тесты границ. События (`guest.cart_changed`, новый заказ официанту) публикует роутер после возврата сервиса и только при `created = True`; сбой шины заказ не отменяет, потребители перечитывают БД. Тесты с настоящим COMMIT заказов убирают данные через `TRUNCATE order_events, order_items, orders`: `DELETE` запрещает триггер append-only.
**Reason:** docs/arch/feature-12-place-order.md ADR-12.4, ADR-12.6; ТЗ раздел 5, NFR-3; DEC-019.
**Applies to:** #11, #12, #13, #14, #20, #23, #17 (тесты с заказами).
**Revisit when:** понадобится гарантированная доставка событий (outbox).

## DEC-024: Значения параметров SQL не попадают в тексты ошибок

**Decision:** Движок БД создаётся с `hide_parameters=True` (`app/db/session.py`), для всего приложения. Значения, которые вписывает в текст ошибки сам PostgreSQL или asyncpg (`DETAIL`, «invalid input»), это не скрывает: код, который пишет в лог ошибки БД с данными гостя, обязан это учитывать.
**Reason:** NFR-3 spec #12: обрыв БД на `INSERT` иначе записал бы в лог комментарии гостя и ключ идемпотентности; security review #12 (LOW-2).
**Applies to:** #12, #14, #17, #20.
**Revisit when:** для диагностики понадобятся значения параметров.

## DEC-025: Ход диалога ИИ — строка гостя в `messages`, короткие транзакции, аренда

**Decision:** Ход — сообщение гостя с `client_message_id`, `turn_status` (`running|done|failed`), `turn_expires_at`, `turn_error`; признак хода — `turn_status IS NOT NULL`, не `text`. Один ход `running` на визит, второй — 409 `chat_busy`; повтор `message_id` не вызывает модель и функции. Ход выполняет asyncio-задача процесса api (`ChatTurnRunner`, `app.state.chat_runner`), обрыв SSE её не отменяет, аварию закрывает аренда. Ответ модели сохраняется до выполнения его функций. Записи в `messages` — под блокировкой строки визита с `created_at = clock_timestamp()`; порядок — `created_at, id`.
**Reason:** docs/arch/feature-11-ai-chat.md ADR-11.1…11.4; ТЗ NFR-3, AI-7; DEC-017.
**Applies to:** #11, #13, #22, #23 (обезличивание, закрытие визитов), #29, #32.
**Revisit when:** понадобятся очередь сообщений, отмена ответа гостем или просмотр потока с других телефонов.

## DEC-026: Потоковый ответ не держит соединение с БД

**Decision:** Маршрут, который возвращает `StreamingResponse` или ждёт внешнюю систему, закрывает `SessionDep` явно (`await session.close()`) до возврата ответа: FastAPI закрывает yield-зависимости только после отправки потока. Дальше — короткие сессии `Database.session()`, не больше одной одновременно; во время внешнего вызова нет ни соединения, ни блокировки. Проверяется тестом через HTTP с пулом из одного соединения. uvicorn запускается с `timeout_graceful_shutdown`: иначе открытый поток не даёт приложению остановиться.
**Reason:** docs/arch/feature-11-ai-chat.md ADR-11.1, ADR-11.3; пул 5+5 общий с меню и заказами.
**Applies to:** #11, #13 (гостевой канал SSE), #14/#20 (панель официанта), #30, #36.
**Revisit when:** изменится порядок закрытия зависимостей в FastAPI.

## DEC-027: Доступ к модели — только через `ChatModel`; `anthropic` — в одном модуле

**Decision:** `anthropic` импортирует только `app/ai/anthropic_model.py` (ruff TID251 и тест границ), лениво и только при заданном `ANTHROPIC_API_KEY`; ключ передаётся SDK явно. Остальной код и тесты работают с протоколом `ChatModel`. `app.ai` не импортирует FastAPI, `app.api`, `app.guest.orders`, `app.models.order`; `app.guest` и `app.schemas` не импортируют `app.ai`. Модель, thinking, лимиты и цены — в env; модель без известной цены не используется. Текст исключений SDK в лог не пишется. Автотесты к API не обращаются.
**Reason:** docs/arch/feature-11-ai-chat.md ADR-11.5, ADR-11.7, ADR-11.9; ТЗ AI-8, раздел 5; DEC-023.
**Applies to:** #11, #15, #22, #25, #29, #32.
**Revisit when:** появится второй провайдер или фоновые вызовы модели.

## DEC-028: Функции ИИ — данные только из функций, честный результат, версия промпта

**Decision:** Схемы функций и общий блок промпта — литералы в репозитории, одинаковые для всех заведений; любая правка меняет `PROMPT_VERSION`. Данные заведения и гостя в общий блок не попадают. Аргументы проверяет Pydantic с `extra=forbid`; `tenant_id`, визита и цен среди них нет. Неизвестные аллергены модель получает как `unknown`/`null`, не как пустой список. Функция, которая ничего не сделала, обязана вернуть это явно (`sent: false`), а подсказку гостю создаёт сервер. Прошлые `tool_result` в историю не передаются.
**Reason:** docs/arch/feature-11-ai-chat.md ADR-11.4, ADR-11.6, ADR-11.8, ADR-11.10; ТЗ AI-1…AI-5.
**Applies to:** #11, #15, #22, #25, #28, #29 (правила бота — не в общий блок).
**Revisit when:** промпт станет настраиваться заведением.
