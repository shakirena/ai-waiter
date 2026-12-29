# Test Case Traceability Matrix

Обновлено: 2026-12-29. Feature #6 «Каркас проекта» (stories #37–#45, прогон 2026-10-02), feature #7 «Модель данных v1 и миграции Alembic» (stories #48–#54, #56, прогон 2026-10-12, финальный прогон G5 2026-10-13), feature #8 «Импорт меню из CSV/XLSX» (stories #61–#67, прогон 2026-10-19), защита от демо-данных (story #60, прогон 2026-10-28; story #71, прогон 2026-10-29) маскирование `DATABASE_URL` в `describe_error` (story #73, прогон 2026-11-04) feature #9 «Вход гостя по QR-токену, визит, язык» (stories #75–#86, прогон 2026-11-15) и feature #10 «API меню и корзины для гостя» (stories #88–#101, прогон 2026-12-16), feature #12 «Оформление заказа» (stories #103–#114, прогон 2026-12-29). Столбец «Авто» — где тест выполняется автоматически (для #7 и #8 пути относительно `backend/tests/`, `db/` — тесты с маркером `db`, нужен PostgreSQL); «Прогон» — результат на дату прогона.

## Feature #6 — Каркас проекта

| TC ID | Title | Feature | AC | Priority | E2E Automated | Авто (unit/static) | Прогон |
|-------|-------|---------|-----|----------|---------------|--------------------|--------|
| TC-37-001 | Запуск backend и ответ /health в режиме single | #37 | AC-1 | Critical | No | test_health.py, test_main.py | PASS |
| TC-37-002 | Некорректный APP_MODE прерывает запуск | #37 | AC-1 | Critical | No | test_config.py, test_main.py | PASS |
| TC-37-003 | Отсутствие обязательной переменной в scaled | #37 | AC-1 | High | No | test_config.py | PASS |
| TC-37-004 | Безопасные значения по умолчанию и секреты | #37 | AC-1, NFR-2 | High | No | test_config.py, test_repo_artifacts.py | PASS |
| TC-37-005 | Готовность /health/ready, устойчивость к Redis | #37 | AC-1 | Medium | No | test_health.py | PASS |
| TC-37-006 | Структурированные логи, ленивое создание app | #37 | AC-1, NFR-4 | Medium | No | test_log.py, test_main.py | PASS |
| TC-38-001 | Фабрика возвращает реализации по APP_MODE | #38 | AC-2 | Critical | No | test_container.py, test_lifespan.py | PASS |
| TC-38-002 | Неизвестный режим и scaled без REDIS_URL | #38 | AC-2 | Critical | No | test_container.py, test_lifespan.py | PASS |
| TC-38-003 | Границы импортов redis, arq, apscheduler | #38 | AC-2, NFR-7 | High | No | test_import_boundaries.py | PASS |
| TC-38-004 | Контракты интерфейсов и событий | #38 | AC-2 | High | No | test_interfaces.py | PASS |
| TC-39-001 | Сквозной сценарий single без Redis | #39 | AC-3 | Critical | No | test_single_mode.py, test_events.py, test_scheduler.py, test_ratelimit.py | PASS |
| TC-39-002 | Изоляция тенантов и медленный подписчик | #39 | AC-3 | High | No | test_events.py | PASS |
| TC-39-003 | Планировщик: идемпотентность, отмена, остановка | #39 | AC-3 | High | No | test_scheduler.py | PASS |
| TC-39-004 | RateLimiter в памяти: окно и память | #39 | AC-3 | High | No | test_ratelimit.py | PASS |
| TC-40-001 | Событие, задача arq, общий счётчик лимита | #40 | AC-4 | Critical | No | test_scaled_*.py (fakeredis), test_scaled_redis.py (Redis, CI) | PASS (fakeredis); настоящий Redis — только CI |
| TC-40-002 | scaled без REDIS_URL, защита адреса | #40 | AC-4 | Critical | No | test_scaled_worker.py, test_container.py | PASS |
| TC-40-003 | Отказоустойчивость Redis-реализаций | #40 | AC-4 | High | No | test_scaled_events.py, test_scaled_scheduler.py, test_scaled_ratelimit.py, test_scaled_connection.py | PASS |
| TC-41-001 | Проверки frontend: lint, тесты, сборка | #41 | AC-5 | Critical | No | CI frontend (2 ОС) | PASS |
| TC-41-002 | Маршруты /t/:token, /staff, /admin | #41 | AC-5 | Critical | No | App.test.tsx, main.test.tsx | PASS |
| TC-41-003 | Неизвестные маршруты и отсутствие #root | #41 | AC-5 | Medium | No | App.test.tsx, main.test.tsx | PASS |
| TC-41-004 | PWA: манифест и service worker | #41 | AC-5 | High | No | pwa-config.test.ts | PASS |
| TC-41-005 | Клиент API: /health и ошибки | #41 | AC-5 | Medium | No | client.test.ts | PASS |
| TC-41-006 | Вёрстка на ширине 360 px | #41 | AC-5, NFR-3 | Medium | No | — (ручной) | НЕ ВЫПОЛНЕН |
| TC-42-001 | SPA fallback для маршрутов интерфейсов | #42 | AC-6 | Critical | No | test_spa.py | PASS |
| TC-42-002 | Кэширование статики | #42 | AC-6 | High | No | test_spa.py | PASS |
| TC-42-003 | Пути API не перехватываются | #42 | AC-6 | Critical | No | test_spa.py | PASS |
| TC-42-004 | Защита от обхода каталога | #42 | AC-6, NFR-2 | Critical | No | test_spa.py | PASS |
| TC-42-005 | Отсутствует каталог сборки | #42 | AC-6 | High | No | test_spa.py | PASS |
| TC-43-001 | Состав сервисов, healthcheck, тома (статика) | #43 | AC-7 | Critical | No | test_repo_artifacts.py | PASS |
| TC-43-002 | Сетевая изоляция и безопасность контейнеров | #43 | AC-7, NFR-2 | High | No | test_repo_artifacts.py | PASS |
| TC-43-003 | Запуск стека на Docker, /health по домену | #43 | AC-7 | Critical | No | — (ручной, Linux-хост) | НЕ ВЫПОЛНЕН |
| TC-44-001 | Матрица ОС и состав шагов CI | #44 | AC-8 | Critical | No | test_repo_artifacts.py; PR #47 CI | PASS |
| TC-44-002 | Падение шага делает проверку красной | #44 | AC-8 | High | No | test_repo_artifacts.py | PASS |
| TC-44-003 | Безопасность workflow | #44 | AC-8, NFR-2 | High | No | test_repo_artifacts.py | PASS |
| TC-45-001 | Локальный запуск по README (single) | #45 | AC-9 | Critical | No | — (ручной) | ЧАСТИЧНО (шаги 5–7) |
| TC-45-002 | Раздел scaled и команды проверок совпадают | #45 | AC-9 | High | No | test_repo_artifacts.py | PASS |
| TC-45-003 | README без секретов и адресов заведения | #45 | AC-9, NFR-2 | High | No | test_repo_artifacts.py | PASS |

Итого: 37 TC (PASS 34; не выполнены 2: TC-41-006, TC-43-003; частично 1: TC-45-001).

## Cross-reference между историями (#6)
- #37 → #38 (Settings → фабрика), #42 (`FRONTEND_DIST_DIR`)
- #38 → #39, #40 (реализации интерфейсов)
- #40 → #43 (worker и Redis в compose)
- #41 → #42 (сборка раздаётся backend-ом)
- #42, #43 → #45 (README описывает запуск)
- #37, #41 → #44 (CI выполняет их проверки)

## Feature #7 — Модель данных v1 и миграции Alembic

Прогон 2026-10-12: локально (Windows, PostgreSQL 16 как служба, база `ai_waiter_test`) `uv run pytest -q` — 1017 passed, 3 skipped (тесты настоящего Redis), все db-тесты PASS; CI по PR #57 — 5/5 зелёные. Финальный прогон G5 2026-10-13 после тестов tester (`test_seed_loader.py`, новые тесты в `test_seed.py` и `db/test_seed.py`), без параллельных прогонов на той же базе: полный `pytest -q --cov=app` — 1053 passed, 3 skipped, 1 xfailed (`db/test_seed.py::test_seed_rerun_when_demo_table_has_another_open_visit`, дефект #58, TC-53-007), 70 с, покрытие `app` 100%; без db (`-m "not db"`) — 830 passed, 3 skipped, 22 с, покрытие `app` 100%. Ошибки подготовки CLI-тестов `db/test_seed.py` в промежуточном прогоне были вызваны параллельной работой с той же базой и в финальном прогоне не воспроизвелись.

| TC ID | Title | Feature | AC | Priority | E2E Automated | Авто (unit/static) | Прогон |
|-------|-------|---------|-----|----------|---------------|--------------------|--------|
| TC-48-001 | Цикл Alembic upgrade / downgrade на пустой базе | #48 | AC-1 | Critical | No | db/test_alembic.py, test_alembic_setup.py, test_migrations_offline.py; CI PR #57 | PASS |
| TC-48-002 | Фикстура db: SELECT 1 и откат данных теста | #48 | AC-1 | Critical | No | db/test_db_fixture.py | PASS |
| TC-48-003 | Нет или ошибка DATABASE_URL — ошибка без пароля | #48 | AC-1 | High | No | test_config.py, test_db_session.py, db/test_db_fixture.py | PASS |
| TC-48-004 | Guard тестовой базы: TEST_DATABASE_URL и *_test | #48 | AC-1, FR-3 | Critical | No | test_db_guards.py, test_config.py, test_repo_artifacts.py | PASS |
| TC-48-005 | Базовый класс: имена ограничений, Money, timestamptz, UUIDv7 | #48 | AC-1, FR-2, NFR-2 | High | No | test_db_base.py, test_ids.py; ruff DTZ | PASS |
| TC-48-006 | Async-сессия и движок: ленивость, пул, закрытие | #48 | AC-1, FR-2 | Medium | No | test_db_session.py, test_container.py, test_lifespan.py, test_qa_coverage_gaps.py | PASS |
| TC-48-007 | Alembic без строк подключения и секретов | #48 | AC-1, NFR-5 | High | No | test_alembic_setup.py, test_config.py, test_repo_artifacts.py | PASS |
| TC-48-008 | Локальный запуск на Windows с PostgreSQL-службой | #48 | AC-1, NFR-5 | Medium | No | — (ручной) | PASS (ручной, 2026-10-12) |
| TC-49-001 | qr_token уникален на всю таблицу | #49 | AC-2 | Critical | No | db/test_tenants_tables.py, test_migrations_offline.py, test_models_metadata.py | PASS |
| TC-49-002 | external_id стола уникален внутри заведения | #49 | AC-2 | Critical | No | db/test_tenants_tables.py | PASS |
| TC-49-003 | Значения по умолчанию tenants и tables | #49 | AC-2 | High | No | db/test_tenants_tables.py, test_models_metadata.py | PASS |
| TC-49-004 | CHECK tenants, halls, tables | #49 | AC-2 | High | No | db/test_tenants_tables.py, db/test_migrations.py | PASS |
| TC-49-005 | Стол не ссылается на зал другого заведения | #49 | AC-2, NFR-1 | Critical | No | db/test_tenant_isolation.py, test_models_metadata.py | PASS |
| TC-49-006 | downgrade -1 удаляет три таблицы ревизии | #49 | AC-2 | High | No | db/test_migrations.py, test_migrations_offline.py | PASS |
| TC-49-007 | RESTRICT при удалении, перевыпуск qr_token | #49 | AC-2 | Medium | No | db/test_tenants_tables.py | PASS |
| TC-50-001 | Дубли external_id и тарифа внутри заведения | #50 | AC-3 | Critical | No | db/test_menu.py, test_models_metadata.py | PASS |
| TC-50-002 | Та же позиция в другом заведении принимается | #50 | AC-3 | High | No | db/test_menu.py | PASS |
| TC-50-003 | Скрытие не удаляет данные; RESTRICT для строк кассы | #50 | AC-3, NFR-7 | Critical | No | db/test_menu.py, test_models_metadata.py | PASS |
| TC-50-004 | CHECK меню: цена, острота, вес, путь фото | #50 | AC-3 | High | No | db/test_menu.py, db/test_migrations.py, test_models_metadata.py | PASS |
| TC-50-005 | Межарендные ссылки в меню отклоняются | #50 | AC-3, NFR-1 | Critical | No | db/test_tenant_isolation.py, test_models_metadata.py | PASS |
| TC-50-006 | allergens_verified = false по умолчанию, meta 1:1 | #50 | AC-3, AI-2 | High | No | db/test_menu.py, test_models_metadata.py | PASS |
| TC-50-007 | Деньги NUMERIC(10,2), сортировка sort_key | #50 | AC-3, NFR-2 | High | No | db/test_menu.py, db/test_schema_invariants.py, test_models_metadata.py | PASS |
| TC-50-008 | Справочник 14 аллергенов ЕС | #50 | AC-3 | Medium | No | test_models_metadata.py, db/test_menu.py | PASS |
| TC-51-001 | Не более одного открытого визита на стол | #51 | AC-4 | Critical | No | db/test_visits.py, test_migrations_offline.py, test_models_metadata.py | PASS |
| TC-51-002 | Корзина: комментарии и цена на момент добавления | #51 | AC-4 | Critical | No | db/test_visits.py, test_models_metadata.py | PASS |
| TC-51-003 | Количество в корзине 1..99 | #51 | AC-4 | High | No | db/test_visits.py | PASS |
| TC-51-004 | CHECK визита: status, lang, closed_by | #51 | AC-4 | High | No | db/test_visits.py, db/test_migrations.py, test_models_metadata.py | PASS |
| TC-51-005 | Сообщения: роль, токены, cost_usd, обезличивание | #51 | AC-4, NFR-8 | High | No | db/test_visits.py, db/test_schema_invariants.py, test_models_metadata.py | PASS |
| TC-51-006 | Межарендные ссылки визитов и корзины отклоняются | #51 | AC-4, NFR-1 | Critical | No | db/test_tenant_isolation.py | PASS |
| TC-51-007 | CASCADE для визита, RESTRICT для стола и меню | #51 | AC-4 | Medium | No | db/test_visits.py, db/test_migrations.py, test_models_metadata.py | PASS |
| TC-52-001 | Повтор idempotency_key отклоняется | #52 | AC-5, NFR-3 | Critical | No | db/test_orders.py, test_models_metadata.py | PASS |
| TC-52-002 | Ровно 8 статусов жизненного цикла | #52 | AC-5 | Critical | No | db/test_orders.py, db/test_migrations.py, test_order_status.py, test_models_metadata.py | PASS |
| TC-52-003 | Подтверждение и отклонение: обязательные поля | #52 | AC-5 | High | No | db/test_orders.py | PASS |
| TC-52-004 | Снимок названия и цены в позициях заказа | #52 | AC-5 | Critical | No | db/test_orders.py | PASS |
| TC-52-005 | order_events только дописывается (триггер) | #52 | AC-5 | Critical | No | db/test_orders.py, db/test_migrations.py, test_migrations_offline.py | PASS |
| TC-52-006 | Позиции заказа: CHECK, уникальность, removed_by_staff | #52 | AC-5 | High | No | db/test_orders.py | PASS |
| TC-52-007 | События заказа: CHECK типа, исполнителя, статусов | #52 | AC-5 | High | No | db/test_orders.py, db/test_migrations.py, test_models_metadata.py | PASS |
| TC-52-008 | Межарендные ссылки заказов отклоняются | #52 | AC-5, NFR-1 | Critical | No | db/test_tenant_isolation.py | PASS |
| TC-52-009 | Правила удаления и индексы ленты заказов | #52 | AC-5 | Medium | No | db/test_orders.py, db/test_migrations.py, test_models_metadata.py | PASS |
| TC-53-001 | Первый запуск: полный демонстрационный набор | #53 | AC-6 | Critical | No | db/test_seed.py, test_seed.py | PASS |
| TC-53-002 | Повторный запуск не меняет число строк | #53 | AC-6 | Critical | No | db/test_seed.py, test_seed_loader.py | PASS |
| TC-53-003 | Отказ при APP_ENV=prod | #53 | AC-6, NFR-6 | Critical | No | test_seed.py | PASS |
| TC-53-004 | Нет IP-адресов, секретов и реальных данных | #53 | AC-6, NFR-6 | High | No | test_seed.py | PASS |
| TC-53-005 | Ошибки запуска без раскрытия пароля; чужие строки | #53 | AC-6 | High | No | db/test_seed.py, test_seed.py, test_seed_loader.py | PASS |
| TC-53-006 | AZ-названия аллергенов и блюд проверены носителем | #53 | AC-6 | Low | No | — (ручной) | НЕ ВЫПОЛНЕН |
| TC-53-007 | Повторный сид при закрытом демо-визите и другом открытом визите | #53 | AC-6 | Medium | No | db/test_seed.py | PASS (дефект #58 исправлен) |
| TC-54-001 | Цикл миграций и alembic check в CI до pytest | #54 | AC-7 | Critical | No | test_repo_artifacts.py, db/test_alembic.py; CI PR #57 | PASS |
| TC-54-002 | alembic check без расхождений | #54 | AC-7 | Critical | No | db/test_alembic.py, test_migrations_offline.py; CI PR #57 | PASS |
| TC-54-003 | Инвариант tenant_id на реальной схеме | #54 | AC-7, NFR-1 | Critical | No | db/test_schema_invariants.py, test_models_metadata.py | PASS |
| TC-54-004 | Инвариант NUMERIC(10,2), исключение cost_usd | #54 | AC-7, NFR-2 | Critical | No | db/test_schema_invariants.py, test_models_metadata.py, test_db_base.py | PASS |
| TC-54-005 | Инвариант timestamptz | #54 | AC-7, NFR-2 | High | No | db/test_schema_invariants.py, test_models_metadata.py; ruff DTZ | PASS |
| TC-54-006 | Любое нарушение делает джоб красным | #54 | AC-7 | High | No | db/test_schema_invariants.py, test_repo_artifacts.py, test_db_guards.py | PASS (статика и детекторы) |
| TC-54-007 | Локальная проверка миграций на Windows по README | #54 | AC-7 | Medium | No | — (ручной); db/test_alembic.py | PASS (ручной, 2026-10-12) |
| TC-56-001 | БД доступна — 200, database: ok | #56 | AC | Critical | No | db/test_health_db.py, test_health.py | PASS |
| TC-56-002 | БД недоступна — 503, database: fail без деталей | #56 | AC | Critical | No | db/test_health_db.py, test_health.py | PASS |
| TC-56-003 | Таймаут проверки БД не больше 2 с | #56 | AC | High | No | test_health.py, test_db_session.py | PASS |
| TC-56-004 | /health не обращается к БД | #56 | AC (Tech Notes) | High | No | test_health.py | PASS |

Итого по #7: 57 TC (PASS 55, из них ручных 2 — TC-48-008, TC-54-007; FAIL 1 — TC-53-007, известный дефект сида #58, тест `xfail(strict=True)` добавлен tester 2026-10-13; не выполнен 1 — TC-53-006, ручной).


## Cross-reference между историями (#7)
- #48 → все stories #7 (база моделей, Alembic, фикстура `db`, guard `*_test`); #48 → #56 (`Database.ping()`)
- #49 → #50, #51 (составные FK на `tenants`, `tables`); #49 → #53 (уникальность `qr_token` защищает чужие столы)
- #50 → #51, #52 (`price_at_add`, `price_at_order`, RESTRICT на `menu_items`)
- #51 → #52 (заказ принадлежит визиту)
- #49–#52 → #54 (инварианты `tenant_id`, `NUMERIC(10,2)`, `timestamptz` на реальной схеме), #53 (сид наполняет все таблицы)
- #37 → #56 (TC-37-005 расширен проверкой БД); #44 → #54 (шаги CI)

## Feature #8 — Импорт меню из CSV/XLSX

Прогон qa-lead 2026-10-19 (ветка `feature/8-menu-import`): полный `uv run pytest -q --cov=app` — 1669 passed, 3 skipped (тесты настоящего Redis), покрытие `app` 100%. Код #67 — в репозитории кассы, TC ручные (приёмка пользователем на реальном меню; данные заведения в репозиторий не попадают). Полные списки тестов — в `docs/test-cases/feature-61-menu-snapshot.md` … `feature-67-restoran-export.md`.

| TC ID | Title | Feature | AC | Priority | E2E Automated | Авто (unit/static) | Прогон |
|-------|-------|---------|-----|----------|---------------|--------------------|--------|
| TC-61-001 | Три ошибки снимка за одну проверку | #61 | AC-1 | Critical | No | test_menu_snapshot.py::test_ac61_three_errors_at_once, ::test_shape_error_does_not_hide_cross_errors_of_other_items | PASS |
| TC-61-002 | Корректный снимок без ошибок, хеш не зависит от порядка | #61 | AC-1 | Critical | No | test_menu_snapshot.py::test_ac61_valid_snapshot_of_same_size_has_no_issues, ::test_ac61_valid_snapshot_hash_does_not_depend_on_item_order; test_menu_sync_runs.py | PASS |
| TC-61-003 | MoneyStr — Decimal без float | #61 | AC-1, NFR-4 | Critical | No | test_money.py | PASS |
| TC-61-004 | Ошибки формы, дубли, тарифы, пустой снимок, лимиты | #61 | AC-1, FR-1 | High | No | test_menu_snapshot.py | PASS |
| TC-61-005 | Валюта заведения и нулевая цена | #61 | AC-1, FR-1 | High | No | test_menu_snapshot.py, test_menu_sync_runs.py | PASS |
| TC-61-006 | Управляющие символы и санитизация отчёта | #61 | AC-1, NFR-6 | High | No | test_menu_snapshot.py | PASS |
| TC-61-007 | Отчёт: не больше 100 проблем | #61 | FR-3 | Medium | No | test_menu_snapshot.py | PASS |
| TC-61-008 | Границы импортов menu_sync и schemas | #61 | NFR-10 | Medium | No | test_import_boundaries.py | PASS |
| TC-62-001 | Сценарий AC: обновление, скрытие, возврат, создание | #62 | AC-2 | Critical | No | db/test_menu_sync_apply.py::test_ac62_scenario | PASS |
| TC-62-002 | Изоляция заведений при применении | #62 | AC-2, NFR-1 | Critical | No | db/test_menu_sync_apply.py::test_ac62_scenario, ::test_load_current_menu_is_tenant_scoped, ::test_unknown_tenant | PASS |
| TC-62-003 | План: создание, обновление, скрытие, возврат | #62 | AC-2, FR-2 | High | No | test_menu_plan.py, db/test_menu_sync_apply.py | PASS |
| TC-62-004 | Цены тарифов и наличие | #62 | FR-2, NFR-2 | High | No | test_menu_plan.py, db/test_menu_sync_apply.py::test_prices_and_availability | PASS |
| TC-62-005 | «Всё или ничего», пустой снимок, чужая валюта | #62 | FR-3 | Critical | No | db/test_menu_sync_apply.py | PASS |
| TC-62-006 | Защита от массового скрытия | #62 | FR-3 | High | No | test_menu_plan.py, db/test_menu_sync_apply.py::test_mass_hide_rejected_and_allowed | PASS |
| TC-62-007 | Пробный прогон dry_run | #62 | FR-3 | High | No | db/test_menu_sync_apply.py::test_dry_run_writes_nothing_and_matches_real_counts | PASS |
| TC-62-008 | Advisory lock занят — MenuSyncBusyError | #62 | FR-3, NFR-3 | High | No | db/test_menu_sync_apply.py::test_busy_lock_raises | PASS |
| TC-62-009 | Снимок максимального размера | #62 | ADR-8.2, NFR-5 | Medium | No | db/test_menu_sync_apply.py::test_max_size_snapshot_fits_bind_parameter_limit | PASS |
| TC-62-010 | 2 000 позиций не дольше 10 с на сервере пилота | #62 | NFR-5 | Medium | No | — (ручной) | НЕ ВЫПОЛНЕН |
| TC-63-001 | Тот же снимок в другом порядке — unchanged | #63 | AC-3 | Critical | No | db/test_menu_sync_runs.py::test_ac63_same_snapshot_in_other_order_is_unchanged | PASS |
| TC-63-002 | Хеш снимка канонический | #63 | AC-3, FR-1 | High | No | test_menu_sync_runs.py | PASS |
| TC-63-003 | force, изменённый снимок, другой источник | #63 | FR-4 | High | No | db/test_menu_sync_runs.py | PASS |
| TC-63-004 | rejected журналируется после отката | #63 | FR-4, NFR-6 | High | No | db/test_menu_sync_runs.py | PASS |
| TC-63-005 | Пробный прогон не пишет журнал | #63 | FR-4 | Medium | No | db/test_menu_sync_runs.py::test_dry_run_is_not_journaled | PASS |
| TC-63-006 | В журнал — только имя файла | #63 | NFR-6 | High | No | db/test_menu_sync_runs.py, test_menu_sync_runs.py | PASS |
| TC-63-007 | Журнал и хеш изолированы по заведению | #63 | NFR-1 | Critical | No | db/test_menu_sync_runs.py::test_journal_and_hash_are_tenant_scoped | PASS |
| TC-63-008 | Ревизия 0005 и CHECK menu_sync_runs | #63 | FR-4 | High | No | db/test_menu_sync_runs.py, test_migrations_offline.py, db/test_migrations.py, db/test_alembic.py, test_models_metadata.py | PASS |
| TC-64-001 | Ошибки строк 4 и 7, снимка нет | #64 | AC-4 | Critical | No | test_menu_csv.py::test_ac64_errors_with_rows_and_no_snapshot; test_menu_sync_cli.py::test_ac64_check_reports_row_4_price_and_row_7_duplicate_of_row_3 | PASS |
| TC-64-002 | Исправленный файл — Decimal("4.50") | #64 | AC-4 | Critical | No | test_menu_csv.py::test_ac64_fixed_file_gives_snapshot_with_decimal_comma | PASS |
| TC-64-003 | Синтетический пример, разделители, BOM | #64 | AC-4, FR-5 | High | No | test_menu_csv.py | PASS |
| TC-64-004 | Кодировка, кавычки, пустой файл, формат | #64 | FR-5 | High | No | test_menu_csv.py | PASS |
| TC-64-005 | Заголовок: регистр, #-колонки, неизвестные | #64 | FR-5 | High | No | test_menu_csv.py | PASS |
| TC-64-006 | Деньги в ячейках CSV | #64 | AC-4, NFR-4 | High | No | test_menu_csv.py | PASS |
| TC-64-007 | external_id и категории | #64 | AC-4 | High | No | test_menu_csv.py | PASS |
| TC-64-008 | Колонка is_available | #64 | FR-5 | High | No | test_menu_csv.py | PASS |
| TC-64-009 | Физические номера строк, сбор всех ошибок | #64 | AC-4, FR-5 | Medium | No | test_menu_csv.py | PASS |
| TC-64-010 | Лимиты файла и защита от DoS | #64 | ADR-8.2, NFR-6 | High | No | test_menu_csv.py | PASS |
| TC-64-011 | Управляющие символы в ячейках | #64 | NFR-6 | High | No | test_menu_csv.py | PASS |
| TC-64-012 | Граница импортов пакета files | #64 | NFR-10 | Medium | No | test_import_boundaries.py | PASS |
| TC-64-013 | Описание формата в README | #64 | FR-5 | Low | No | — (ручной) | PASS (ручной, 2026-10-19) |
| TC-65-001 | Лист Menu, снимок совпадает с CSV-примером | #65 | AC-5 | Critical | No | test_menu_xlsx.py::test_ac65_menu_sheet_matches_csv_example | PASS |
| TC-65-002 | Выбор листа: --sheet, menu, первый | #65 | AC-5 | High | No | test_menu_xlsx.py, test_menu_sync_cli.py::test_check_xlsx_with_sheet | PASS |
| TC-65-003 | Числа в ячейках: external_id, цены, наличие | #65 | AC-5, NFR-4 | High | No | test_menu_xlsx.py | PASS |
| TC-65-004 | Даты, ошибки Excel, формулы | #65 | FR-6 | High | No | test_menu_xlsx.py | PASS |
| TC-65-005 | Заголовок и пустые листы | #65 | FR-6 | Medium | No | test_menu_xlsx.py | PASS |
| TC-65-006 | Не-XLSX, макросы, повреждённая книга | #65 | FR-6, NFR-6 | Critical | No | test_menu_xlsx.py, test_menu_csv.py | PASS |
| TC-65-007 | XXE и XML-бомбы (defusedxml) | #65 | NFR-6 | Critical | No | test_menu_xlsx.py::test_defusedxml_is_used_by_openpyxl, ::test_xml_entities_are_rejected | PASS |
| TC-65-008 | Zip-бомба и лимиты архива | #65 | NFR-6 | Critical | No | test_menu_xlsx.py | PASS |
| TC-65-009 | DoS по CPU: строки, ячейки, элементы XML | #65 | NFR-6 | High | No | test_menu_xlsx.py | PASS |
| TC-65-010 | Книга только для чтения и закрывается; openpyxl изолирован | #65 | NFR-10 | Medium | No | test_menu_xlsx.py, test_import_boundaries.py | PASS |
| TC-66-001 | dry-run → applied → unchanged, код 0 | #66 | AC-6 | Critical | No | db/test_menu_sync_cli.py::test_ac66_dry_run_then_applied_then_unchanged; test_menu_sync_cli.py | PASS |
| TC-66-002 | check без БД и .env | #66 | FR-7 | High | No | test_menu_sync_cli.py | PASS |
| TC-66-003 | Ошибки в данных — код 2, rejected | #66 | AC-6, FR-7 | Critical | No | db/test_menu_sync_cli.py, test_menu_sync_cli.py | PASS |
| TC-66-004 | Массовое скрытие и --allow-mass-hide | #66 | FR-3, FR-7 | High | No | db/test_menu_sync_cli.py::test_mass_hide_needs_explicit_permission | PASS |
| TC-66-005 | Блокировка занята — код 3 | #66 | AC-6, NFR-3 | High | No | db/test_menu_sync_cli.py::test_busy_lock_is_exit_3; test_menu_sync_cli.py::test_import_busy_is_exit_3 | PASS |
| TC-66-006 | Ошибки окружения и аргументов — код 1 | #66 | FR-7 | High | No | db/test_menu_sync_cli.py::test_unknown_tenant_is_exit_1; test_menu_sync_cli.py | PASS |
| TC-66-007 | Пароль БД и путь не раскрываются | #66 | NFR-6 | Critical | No | db/test_menu_sync_cli.py::test_wrong_password_is_not_shown; test_menu_sync_cli.py | PASS |
| TC-66-008 | --json и кодировка консоли | #66 | FR-7, NFR-7 | Medium | No | test_menu_sync_cli.py | PASS |
| TC-66-009 | Нет колонки is_available — наличие не меняется | #66 | FR-5 | High | No | db/test_menu_sync_cli.py::test_missing_availability_column_keeps_availability | PASS |
| TC-66-010 | APP_ENV=prod, точка входа, справка | #66 | FR-7 | Medium | No | test_menu_sync_cli.py | PASS |
| TC-66-011 | README: команда, коды выхода, расписание | #66 | FR-7 | Low | No | — (ручной) | PASS (ручной, 2026-10-19) |
| TC-67-001 | Выгрузка проходит check с кодом 0 | #67 | AC-7 | Critical | No | ручной; формат со стороны ядра — test_menu_csv.py::test_pos_export_format_from_tz_a2_is_accepted, test_menu_sync_cli.py::test_check_accepts_pos_export_format | PASS (ручной, приёмка пользователем) |
| TC-67-002 | price_vip = 0 → пусто | #67 | AC-7 | High | No | — (ручной; unit-тесты в репозитории кассы) | PASS (ручной) |
| TC-67-003 | disabled = 1 → позиции нет в файле | #67 | AC-7 | High | No | — (ручной; unit-тесты в репозитории кассы) | PASS (ручной) |
| TC-67-004 | Цена 7.999999 → 8.00 | #67 | AC-7 | High | No | — (ручной; unit-тесты в репозитории кассы) | PASS (ручной) |
| TC-67-005 | Файл в local-data/, вне git | #67 | AC-7, NFR-9 | Critical | No | — (ручной, git check-ignore) | PASS (ручной, 2026-10-19) |
| TC-67-006 | Выгрузка импортируется: dry-run, import | #67 | AC-7, FR-8 | High | No | — (ручной) | PASS (ручной, приёмка пользователем: 362 позиции) |
| TC-67-007 | В ядре нет кода под кассу | #67 | ADR-8.8, NFR-9 | High | No | — (ручной) | PASS (ручной, 2026-10-19) |

Итого по #8: 67 TC (PASS 66, из них ручных 9 — TC-64-013, TC-66-011, TC-67-001…TC-67-007; не выполнен 1 — TC-62-010, производительность на сервере пилота, автотеста нет).

### AC → TC → автотест (#8)

| AC | Story | TC | Автотест |
|----|-------|----|----------|
| AC-1 | #61 | TC-61-001, TC-61-002 | test_menu_snapshot.py::test_ac61_three_errors_at_once, ::test_ac61_valid_snapshot_of_same_size_has_no_issues, ::test_ac61_valid_snapshot_hash_does_not_depend_on_item_order |
| AC-2 | #62 | TC-62-001, TC-62-002 | db/test_menu_sync_apply.py::test_ac62_scenario |
| AC-3 | #63 | TC-63-001 | db/test_menu_sync_runs.py::test_ac63_same_snapshot_in_other_order_is_unchanged |
| AC-4 | #64 | TC-64-001, TC-64-002 | test_menu_csv.py::test_ac64_errors_with_rows_and_no_snapshot, ::test_ac64_fixed_file_gives_snapshot_with_decimal_comma; test_menu_sync_cli.py::test_ac64_check_reports_row_4_price_and_row_7_duplicate_of_row_3 |
| AC-5 | #65 | TC-65-001 | test_menu_xlsx.py::test_ac65_menu_sheet_matches_csv_example |
| AC-6 | #66 | TC-66-001, TC-66-003, TC-66-005 | db/test_menu_sync_cli.py::test_ac66_dry_run_then_applied_then_unchanged, ::test_parse_errors_are_rejected_and_journaled, ::test_busy_lock_is_exit_3 |
| AC-7 | #67 | TC-67-001…TC-67-006 | ручная приёмка (код в репозитории кассы); формат выгрузки в ядре — test_menu_csv.py::test_pos_export_format_from_tz_a2_is_accepted, test_menu_sync_cli.py::test_check_accepts_pos_export_format |

Всего в матрице на конец #8: 161 TC (с #60 — 171, см. ниже).

## Cross-reference между историями (#8)
- #61 → #62 (снимок применяется), #63 (`snapshot_hash`), #64, #65 (разбор файла даёт `MenuSnapshot`)
- #62 → #63 (журнал добавляет шаги 3 и 6 в `apply_menu_snapshot`), #66 (CLI вызывает сервис)
- #64 → #65 (общий `format.py`), #66 (`check`/`import` печатают отчёт), #67 (формат выгрузки)
- #66 → #67 (проверка выгрузки `check` и `import`)
- #7: #50 → #62 (таблицы меню, RESTRICT, составные FK); #54 → #63 (инварианты схемы для `menu_sync_runs`); #53 → #63 (после сида журнал пуст)

## Защита от демо-данных в боевой базе — story #60

Прогон 2026-10-28: локально (Windows, PostgreSQL 16, тестовая база `*_test`) `pytest -q tests/test_seed_guard.py tests/test_seed.py tests/db/test_seed.py` — 56 passed, без пропусков; ручной TC-60-010 — PASS. AC-2 и E-7…E-9 относятся к #71 и здесь не учитываются.

| TC ID | Title | Feature | AC | Priority | E2E Automated | Авто (unit/static) | Прогон |
|-------|-------|---------|-----|----------|---------------|--------------------|--------|
| TC-60-001 | Только другое заведение — код 2, демо не создаётся | #60 | AC-1, E-4 | Critical | No | db/test_seed.py::test_cli_refuses_base_with_other_tenant, ::test_guard_on_other_only_base; test_seed.py::test_foreign_tenants_are_refused_with_exit_code_2; test_seed_guard.py | PASS |
| TC-60-002 | Демо и другое заведение — код 2, демо-строки не обновлены | #60 | AC-1, E-3 | Critical | No | db/test_seed.py::test_cli_refuses_demo_plus_other_without_updating_demo, ::test_guard_on_demo_and_other_base | PASS |
| TC-60-003 | Пустая база — сид загружает данные, код 0 | #60 | E-1, FR-2 | High | No | db/test_seed.py::test_guard_on_empty_base, ::test_cli_twice_commits_same_data; test_seed_guard.py | PASS |
| TC-60-004 | Только демо — повторный запуск идемпотентен | #60 | E-2, FR-2 | High | No | db/test_seed.py::test_guard_on_demo_only_base, ::test_cli_twice_commits_same_data, ::test_seed_twice_gives_same_row_counts | PASS |
| TC-60-005 | APP_ENV=prod — отказ до подключения, проверка не выполняется | #60 | E-5, FR-2 | Critical | No | test_seed.py::test_prod_refusal_happens_before_target_check, ::test_exit_prod_forbidden_is_alias_of_exit_forbidden | PASS |
| TC-60-006 | Ошибка БД при проверке — код 1 без деталей подключения | #60, #73 | E-6, NFR-1; spec #73 NFR-1 | High | No | test_seed.py::test_database_error_in_target_check_is_exit_1_without_password; test_seed_guard.py::test_database_error_is_not_caught; db/test_seed.py::test_cli_without_schema_fails_with_hint, ::test_cli_wrong_password_is_not_shown; test_db_session.py (тесты #73) | PASS (2026-10-28); ограничение NFR-1 закрыто в #73 (8be2d01, a2688fd, 0c0ac1c), ожидания расширены — перепрогон в G5 #73 |
| TC-60-007 | Сообщение отказа без строки подключения, идентификаторов и названий | #60 | AC-1, NFR-1 | Critical | No | test_seed_guard.py::test_refusal_text_is_russian_without_connection_details; test_seed.py::test_foreign_tenants_are_refused_with_exit_code_2; db/test_seed.py | PASS |
| TC-60-008 | Проверка — первый запрос транзакции, загрузчик не вызывается | #60 | FR-1, NFR-4 | High | No | test_seed.py::test_target_check_runs_before_apply_seed_in_same_session; test_seed_guard.py::test_foreign_tenants_exist_query | PASS |
| TC-60-009 | Одинаково в single/scaled, Windows/Linux | #60 | E-10, NFR-2 | Medium | No | test_seed.py::test_foreign_tenants_refusal_is_same_in_both_modes; test_seed_guard.py, test_seed.py (матрица CI); db/test_seed.py (backend-services) | PASS (локально Windows; Linux — по CI PR) |
| TC-60-010 | Ручной: сид с --database-url базы с другим заведением (Windows, single) | #60 | AC-1, E-4, E-6, E-10 | Critical | No | — (ручной) | PASS (ручной, 2026-10-28) |

Итого по #60: 10 TC (PASS 10, из них ручной 1 — TC-60-010).

### AC → TC → автотест (#60)

| AC | Story | TC | Автотест |
|----|-------|----|----------|
| AC-1 | #60 | TC-60-001, TC-60-002, TC-60-007, TC-60-010 | db/test_seed.py::test_cli_refuses_base_with_other_tenant, ::test_cli_refuses_demo_plus_other_without_updating_demo; test_seed.py::test_foreign_tenants_are_refused_with_exit_code_2; test_seed_guard.py::test_refusal_text_is_russian_without_connection_details |

Всего в матрице: 171 TC.

## Cross-reference между историями (#60)
- #53 → #60: TC-53-003 (отказ при `APP_ENV=prod`) сохраняется — TC-60-005; замечание security review #53 из Notes TC-53-003 закрыто TC-60-001, TC-60-002, TC-60-010; идемпотентность TC-53-002 — TC-60-004; ошибки запуска TC-53-005 — TC-60-006
- #60 ↔ #71: независимые проверки (сид смотрит на целевую базу; приложение в prod сообщает о неготовности); гонку сида (ADR-60.1) ловит #71

## Неготовность приложения в prod при демо-заведении — story #71

Прогон 2026-10-29: локально (Windows, PostgreSQL 16, тестовая база `*_test`) `uv run pytest -q tests/test_demo_data.py tests/test_health.py tests/test_lifespan.py tests/db/test_health_db.py` — 67 passed, без пропусков; ручной TC-71-014 не выполнен. Полные списки тестов — в `docs/test-cases/feature-71-demo-data-readiness.md`.

| TC ID | Title | Feature | AC | Priority | E2E Automated | Авто (unit/static) | Прогон |
|-------|-------|---------|-----|----------|---------------|--------------------|--------|
| TC-71-001 | prod и демо в базе — 503 not_ready, WARNING без строки подключения | #71 | AC-2, FR-3 | Critical | No | db/test_health_db.py::test_prod_with_demo_tenant_is_503_and_warns; test_health.py::test_prod_demo_found_is_503_with_unchanged_body | PASS |
| TC-71-002 | Тело и OpenAPI не раскрывают демо, ключа demo_data нет | #71 | AC-2, ADR-60.3 | Critical | No | test_health.py::test_prod_openapi_has_no_demo_key, ::test_prod_demo_found_is_503_with_unchanged_body, ::test_prod_demo_check_failed_is_503 | PASS |
| TC-71-003 | Лог без строки подключения, пароля и traceback | #71 | AC-2, NFR-1 | High | No | test_demo_data.py::test_log_texts_have_no_connection_details, ::test_exception_is_unknown_with_masked_password; test_health.py::test_check_database_exception_logged_masked_without_traceback, ::test_ready_returns_503_without_details_when_check_fails | PASS (ограничение NFR-1 закрыто в #73) |
| TC-71-004 | dev/test — проверка не выполняется | #71 | E-7, FR-4 | High | No | test_health.py::test_demo_check_not_called_outside_prod; test_lifespan.py::test_lifespan_outside_prod_does_not_refresh | PASS |
| TC-71-005 | prod без демо — готовность по прежним проверкам | #71 | E-4, E-8 | High | No | db/test_health_db.py::test_prod_without_demo_tenant_is_ready; test_health.py::test_prod_without_demo_is_ready | PASS |
| TC-71-006 | prod, база недоступна — 503 из-за database | #71 | E-9, NFR-5 | Critical | No | test_health.py::test_prod_database_down_is_503_regardless_of_demo; test_lifespan.py::test_lifespan_in_prod_survives_failed_check; db/test_health_db.py::test_prod_with_unreachable_database_is_503_and_demo_warning_is_masked | PASS |
| TC-71-007 | Ошибка/таймаут проверки — «неизвестно», 503 при database: ok | #71 | NFR-5, E-9 | Critical | No | test_health.py::test_prod_demo_check_failed_is_503, ::test_prod_demo_check_timeout_is_503; test_demo_data.py; db/test_health_db.py::test_prod_without_schema_is_503_with_database_ok | PASS |
| TC-71-008 | Демо удалено между опросами — 200 и INFO | #71 | ADR-60.2, FR-3 | High | No | db/test_health_db.py::test_prod_demo_removed_between_polls_becomes_ready; test_demo_data.py::test_found_then_absent_logs_info | PASS |
| TC-71-009 | Лог только при смене состояния | #71 | ADR-60.2, NFR-6 | Medium | No | test_health.py::test_prod_demo_warning_logged_once_for_repeated_polls; test_demo_data.py | PASS |
| TC-71-010 | Проверка при старте в prod, сбой не прерывает старт | #71 | ADR-60.2, E-9 | High | No | test_lifespan.py::test_lifespan_in_prod_refreshes_once_with_container_database, ::test_lifespan_in_prod_survives_failed_check, ::test_create_app_creates_demo_data_monitor | PASS |
| TC-71-011 | Проверка параллельно с ping-ами, таймаут 2 с | #71 | NFR-4 | Medium | No | test_health.py::test_prod_demo_check_runs_concurrently_with_pings, ::test_prod_demo_check_timeout_is_503 | PASS |
| TC-71-012 | prod, демо и боевое заведение — 503 и WARNING | #71 | E-3, AC-2 | High | No | db/test_health_db.py::test_prod_with_demo_and_real_tenant_is_503_and_warns; db/test_seed.py::test_guard_on_demo_and_other_base; test_health.py::test_prod_demo_found_is_503_with_unchanged_body | PASS |
| TC-71-013 | Одинаково в single/scaled, Windows/Linux | #71 | E-10, NFR-2 | Medium | No | test_health.py (параметры single/scaled, матрица CI); db/test_health_db.py (backend-services) | PASS (локально Windows; Linux — по CI PR #72) |
| TC-71-014 | Ручной: prod на Windows (single) с демо — лог и /health/ready | #71 | AC-2, E-8, E-10 | High | No | — (ручной) | НЕ ВЫПОЛНЕН |

Итого по #71: 14 TC (PASS 13; не выполнен 1 — TC-71-014, ручной).

### AC → TC → автотест (#71)

| AC | Story | TC | Автотест |
|----|-------|----|----------|
| AC-2 | #71 | TC-71-001, TC-71-002, TC-71-003, TC-71-012, TC-71-014 | db/test_health_db.py::test_prod_with_demo_tenant_is_503_and_warns; test_health.py::test_prod_demo_found_is_503_with_unchanged_body, ::test_prod_openapi_has_no_demo_key; test_demo_data.py::test_log_texts_have_no_connection_details |

Всего в матрице: 185 TC.

## Cross-reference между историями (#71)
- #60 → #71: гонка сида (ADR-60.1, Notes TC-60-008) обнаруживается TC-71-001, TC-71-012; E-3 и E-4 — сид в TC-60-002, TC-60-001, приложение в TC-71-012, TC-71-005
- #56 → #71: проверка `database` и таймаут 2 с (TC-56-001…TC-56-003) — регрессия в TC-71-006, TC-71-011; запись ошибок `_check` без traceback — TC-71-003
- #37 → #71: TC-37-005 (Redis в `/health/ready`) — ошибка Redis в логе теперь только именами классов (TC-71-003)

## Маскирование DATABASE_URL в describe_error — story #73

Прогон 2026-11-04: локально (Windows) `uv run pytest -q -m "not db and not scaled"` — 1494 passed; db-тесты локально (PostgreSQL 16) — 286 passed; покрытие `app/db/session.py` 100% строк и ветвей (1496 unit после тестов G5); Linux — CI PR #74 зелёный; ручной TC-73-016 — PASS. Полные списки тестов и шаги — в `docs/test-cases/feature-73-describe-error-mask.md`.

| TC ID | Title | Feature | AC | Priority | E2E Automated | Авто (unit/static) | Прогон |
|-------|-------|---------|-----|----------|---------------|--------------------|--------|
| TC-73-001 | Все значения из DATABASE_URL → `***`, тип и текст сохранены | #73 | AC-1, FR-1, FR-2, NFR-1 | Critical | No | test_db_session.py::test_describe_error_masks_all_url_parts, ::test_ping_failure_returns_false_and_masks_password | PASS |
| TC-73-002 | Строка подключения целиком — только схема и драйвер | #73 | E-10, FR-2 | Critical | No | test_db_session.py::test_describe_error_masks_whole_url_leaving_scheme | PASS |
| TC-73-003 | Хост: домен, регистр, IPv6 в скобках, список хостов, сокет | #73 | FR-1, E-5, E-6 | High | No | test_db_session.py::test_describe_error_tokens_are_case_insensitive_password_is_not, ::test_describe_error_masks_ipv6_host_in_brackets, ::test_describe_error_masks_multihost_netloc, ::test_describe_error_masks_unix_socket_path | PASS |
| TC-73-004 | Порт: явный маскируется (даже 5432), по умолчанию — нет | #73 | FR-1, E-1 | High | No | test_db_session.py::test_describe_error_does_not_mask_default_port, ::test_describe_error_masks_explicit_default_port, ::test_describe_error_token_boundaries | PASS |
| TC-73-005 | Query: host, port, user, password, database, passfile | #73 | FR-1, E-7 | Critical | No | test_db_session.py::test_describe_error_masks_query_hosts_ports_and_password, ::test_describe_error_masks_query_user_database_and_passfile, ::test_describe_error_does_not_mask_other_query_values, ::test_url_secrets_cover_asyncpg_connect_args | PASS |
| TC-73-006 | URL-кодированные пароль, пользователь и база | #73 | FR-1, E-9 | High | No | test_db_session.py::test_describe_error_masks_url_encoded_password, ::test_describe_error_masks_url_encoded_user_and_database | PASS |
| TC-73-007 | Литералы IPv4/IPv6 в тексте; время и версии не трогаются | #73 | E-13, FR-1 | Critical | No | test_db_session.py::test_describe_error_masks_resolved_ip_literals, ::test_mask_ip_literals | PASS |
| TC-73-008 | Имена типов, ` <- `, цепочка причин без зацикливания | #73 | FR-2, FR-5, E-12 | High | No | test_db_session.py::test_describe_error_keeps_exception_type_names, ::test_describe_error_masks_each_message_in_cause_chain, ::test_describe_error_follows_implicit_context_once, ::test_describe_error_without_password_and_empty_message | PASS |
| TC-73-009 | Границы токенов и пересечения без хвостов | #73 | E-2, E-3, E-4, FR-2 | High | No | test_db_session.py::test_describe_error_overlapping_values_masked_without_tails, ::test_describe_error_token_boundaries | PASS |
| TC-73-010 | Пароль внутри других значений — без `ad***`, `192.0.2.***` (security review LOW) | #73 | NFR-1, FR-1 | High | No | test_db_session.py::test_describe_error_password_inside_other_values_leaves_no_tails | PASS |
| TC-73-011 | URL без пароля — хост, пользователь, база маскируются | #73 | FR-3, E-8 | High | No | test_db_session.py::test_describe_error_url_without_password | PASS |
| TC-73-012 | Неразбираемый URL / сбой разбора — UNPARSABLE_URL_TEXT | #73 | FR-4, E-11 | Critical | No | test_db_session.py::test_describe_error_with_unparsable_url_hides_text, ::test_describe_error_url_secrets_failure_is_fail_closed; test_menu_sync_cli.py::test_unparsable_database_url_is_exit_1_without_password | PASS |
| TC-73-013 | Вызывающие (health, demo_data, seed, menu_sync) без деталей подключения | #73 | FR-5, NFR-1 | Critical | No | test_health.py::test_ready_with_real_database_object_masks_password_in_log, ::test_check_database_exception_logged_masked_without_traceback; test_demo_data.py::test_exception_is_unknown_with_masked_password; test_seed.py::test_database_error_in_target_check_is_exit_1_without_password; test_menu_sync_cli.py::test_import_database_error_hides_password, ::test_database_error_text_is_escaped_and_limited; db/test_seed.py::test_cli_wrong_password_is_not_shown | PASS |
| TC-73-014 | Переносимость, тестовые адреса, стоимость | #73 | NFR-2, NFR-3, NFR-4 | Medium | No | test_db_session.py (матрица CI Windows/Linux), ::test_ping_ok; чтение кода session.py | PASS (локально Windows; Linux — CI PR #74) |
| TC-73-015 | Регрессия TC-60-006 и TC-60-010 шаг 7 | #73, #60 | NFR-1; spec #60 E-6 | High | No | test_seed.py::test_database_error_in_target_check_is_exit_1_without_password; test_seed_guard.py::test_database_error_is_not_caught; db/test_seed.py::test_cli_without_schema_fails_with_hint, ::test_cli_wrong_password_is_not_shown | PASS |
| TC-73-016 | Ручной: сид на недоступный порт, Windows single — вывод без деталей подключения | #73 | AC-1, NFR-1, NFR-2 | High | No | — (ручной) | PASS (Windows, 2026-11-04) |

Итого по #73: 16 TC (PASS 16, из них ручной 1 — TC-73-016). Принятые остаточные риски (не дефекты): значения, слитые с буквами (`waiterdb`; `adminmin` при пароле `min` → `ad******`); порт по умолчанию; CNAME из DNS-ошибки; IPv4 с ведущими нулями — раздел «Принятые остаточные риски» TC-документа.

### AC и граничные случаи → TC → автотест (#73)

| AC / E | Story | TC | Автотест |
|--------|-------|----|----------|
| AC-1 | #73 | TC-73-001, TC-73-016 | test_db_session.py::test_describe_error_masks_all_url_parts |
| E-1 | #73 | TC-73-004 | test_db_session.py::test_describe_error_does_not_mask_default_port, ::test_describe_error_masks_explicit_default_port |
| E-2, E-3 | #73 | TC-73-009 | test_db_session.py::test_describe_error_overlapping_values_masked_without_tails |
| E-4 | #73 | TC-73-008, TC-73-009 | test_db_session.py::test_describe_error_token_boundaries, ::test_describe_error_keeps_exception_type_names |
| E-5 | #73 | TC-73-003 | test_db_session.py::test_describe_error_tokens_are_case_insensitive_password_is_not |
| E-6 | #73 | TC-73-003 | test_db_session.py::test_describe_error_masks_ipv6_host_in_brackets |
| E-7 | #73 | TC-73-005 | test_db_session.py::test_describe_error_masks_query_hosts_ports_and_password, ::test_describe_error_masks_query_user_database_and_passfile, ::test_url_secrets_cover_asyncpg_connect_args |
| E-8 | #73 | TC-73-011 | test_db_session.py::test_describe_error_url_without_password |
| E-9 | #73 | TC-73-006 | test_db_session.py::test_describe_error_masks_url_encoded_password, ::test_describe_error_masks_url_encoded_user_and_database |
| E-10 | #73 | TC-73-002 | test_db_session.py::test_describe_error_masks_whole_url_leaving_scheme |
| E-11 | #73 | TC-73-012 | test_db_session.py::test_describe_error_with_unparsable_url_hides_text |
| E-12 | #73 | TC-73-008 | test_db_session.py::test_describe_error_without_password_and_empty_message, ::test_describe_error_follows_implicit_context_once |
| E-13 | #73 | TC-73-007 | test_db_session.py::test_describe_error_masks_resolved_ip_literals, ::test_mask_ip_literals |
| Security review #73 (LOW) | #73 | TC-73-010 | test_db_session.py::test_describe_error_password_inside_other_values_leaves_no_tails |

Всего в матрице: 201 TC.

## Cross-reference между историями (#73)
- #60 → #73: известное ограничение NFR-1 spec #60 закрыто; TC-60-006 (ожидаемый результат расширен: нет хоста, порта, пользователя и базы) и TC-60-010 шаг 7 — регрессия в TC-73-015, повторный ручной прогон — TC-73-016
- #71 → #73: WARNING `DEMO_CHECK_FAILED` и `_check` через `describe_error` (TC-71-003, TC-71-006, TC-71-007) — ограничение из Notes TC-71-003 закрыто; проверка — TC-73-013
- #56 → #73: запись ошибки `database` в `/health/ready` (TC-56-001…TC-56-003) теперь без деталей подключения — TC-73-013, шаги 1–2
- #66 (menu_sync) → #73: отчёт `python -m app.menu_sync` об ошибке БД через `describe_error`, обрезка `MAX_SHOWN_ERROR_CHARS` после маскирования — TC-73-013, шаг 5; неразбираемый URL — TC-73-012
- #53 → #73: TC-53-005 (ошибки запуска сида без пароля) расширено до всех деталей подключения — TC-73-013, шаг 4

## Feature #9 — Вход гостя по QR-токену, визит, язык

Прогон 2026-11-15 (qa-lead, Windows, PostgreSQL 16): backend — 2014 passed, 3 skipped (scaled без `REDIS_URL`), покрытие `app` 100% строк и ветвей; frontend — 141 passed, строки 100%, ветви 99,19%. Нестабильный тест `App.test.tsx` «/t/demo лениво загружает экран гостя…» исправлен (`waitFor`). Backend-пути — относительно `backend/tests/`, frontend — `frontend/src/` (кроме `pwa-config.test.ts`). Полные списки тестов и шаги — в `docs/test-cases/feature-9-guest-qr-entry.md`.

| TC ID | Title | Feature | AC | Priority | E2E Automated | Авто (unit/static) | Прогон |
|-------|-------|---------|-----|----------|---------------|--------------------|--------|
| TC-75-001 | Первый вход открывает визит, 200 и cookie aiw_guest (HttpOnly) | #75 | AC-1, FR-1, FR-6 | Critical | No | test_guest_api.py::test_entry_success_body_and_cookie; db/test_guest_entry.py::test_first_entry_opens_visit, ::test_http_full_flow_entry_session_lang | PASS |
| TC-75-002 | Ответ входа без внутренних идентификаторов, tenant_id от клиента не принимается | #75 | AC-1, NFR-2, NFR-3 | Critical | No | test_guest_api.py::test_entry_success_body_and_cookie, ::test_session_ignores_client_supplied_ids, ::test_openapi_has_guest_paths_without_internal_details | PASS |
| TC-75-003 | Превью и prefetch /t/{token} не открывают визит | #75 | E-16, ADR-9.1 | High | No | db/test_guest_entry.py::test_http_spa_page_does_not_open_visit (G5); test_guest_api.py::test_entry_get_is_not_allowed; test_spa.py::test_spa_routes_fall_back_to_index | PASS |
| TC-75-004 | БД недоступна — 503 try_again с no-store (в т.ч. OSError) | #75 | E-15 | High | No | test_guest_api.py::test_database_unavailable_is_try_again_without_details, ::test_database_error_text_is_masked_in_log, ::test_other_errors_are_500, ::test_entry_visit_conflict_is_try_again | PASS |
| TC-75-005 | Только JSON-тело (CSRF), стандартная 422 | #75 | NFR-5, E-4 | High | No | test_guest_api.py::test_entry_rejects_non_json_body, ::test_entry_body_validation_is_standard_422, ::test_change_lang_requires_json_body; frontend pwa-config.test.ts | PASS |
| TC-75-006 | Логи входа и отказов без токена, cookie, Accept-Language | #75 | NFR-3 | High | No | test_guest_api.py::test_session_invalid_and_closed, ::test_entry_rate_limiter_failure_is_fail_open; статически app/guest/entry.py | PASS (авто-часть + статическая) |
| TC-75-007 | Ручной: замер p95 входа ≤ 200 мс | #75 | NFR-6 | Medium | No | — (ручной) | НЕ ВЫПОЛНЕН |
| TC-76-001 | Второе устройство присоединяется к открытому визиту | #76 | AC-2, FR-2, FR-12 | Critical | No | db/test_guest_entry.py::test_second_entry_joins_open_visit; test_guest_api.py::test_entry_rejoin_returns_is_new_false | PASS |
| TC-76-002 | Одновременные входы — ровно один визит, не 500 | #76 | E-1, ADR-9.3 | Critical | No | db/test_guest_entry.py::test_concurrent_entries_open_exactly_one_visit, ::test_insert_conflict_joins_visit_of_parallel_transaction; test_guest_services.py::test_get_or_open_visit_gives_up_after_attempts | PASS |
| TC-76-003 | Перезагрузка с cookie — тот же визит и язык | #76, #82 | E-2, FR-7 | High | No | db/test_guest_entry.py::test_reentry_keeps_language_of_same_table_cookie, ::test_http_full_flow_entry_session_lang; test_guest_api.py::test_entry_passes_claims_of_existing_cookie | PASS |
| TC-76-004 | last_activity_at: вход, смена языка, touch_visit | #76, #83 | FR-12 | Medium | No | db/test_guest_entry.py::test_second_entry_joins_open_visit, ::test_change_lang_updates_visit, ::test_touch_visit_updates_only_open_visit_of_tenant | PASS |
| TC-77-001 | Единый 404 qr_invalid: неизвестный, формат, перевыпущенный | #77 | AC-3, FR-3, ADR-9.6 | Critical | No | test_guest_api.py::test_entry_invalid_token_responses_are_identical; db/test_guest_entry.py::test_unknown_token_does_not_create_visit, ::test_http_reissue_and_disable_break_sessions | PASS |
| TC-77-002 | Формат токена без запроса в БД; 422 для пустого/>128 | #77 | E-4, FR-3 | High | No | test_guest_tokens.py::test_invalid_formats, ::test_valid_formats; test_guest_api.py::test_entry_format_check_does_not_touch_database; test_guest_services.py::test_enter_table_rejects_format_without_query | PASS |
| TC-77-003 | Отключённый стол — 403 table_inactive без данных | #77 | E-5, ADR-9.6 | Critical | No | test_guest_api.py::test_entry_table_inactive; db/test_guest_entry.py::test_inactive_table_is_refused, ::test_http_reissue_and_disable_break_sessions | PASS |
| TC-77-004 | Rate-limit входа по IP — 429 + Retry-After, 422 считаются | #77 | E-18, NFR-4, ADR-9.7 | High | No | test_guest_api.py::test_entry_rate_limited, ::test_entry_rate_limit_counts_invalid_bodies, ::test_entry_rate_limit_with_real_single_limiter, ::test_client_ip_key | PASS |
| TC-77-005 | Сбой RateLimiter — fail-open | #77 | E-19 | High | No | test_guest_api.py::test_entry_rate_limiter_failure_is_fail_open, ::test_exception_chain_names_uses_context_and_stops_on_cycles | PASS |
| TC-78-001 | Демо-токен при prod — как неизвестный | #78 | AC-4, FR-4 | Critical | No | db/test_guest_entry.py::test_http_demo_in_prod, ::test_demo_tokens_rejected_only_with_reject_demo; test_guest_api.py::test_entry_secure_cookie_and_reject_demo_flags | PASS |
| TC-78-002 | dev/test — демо-токены работают | #78 | E-9 | High | No | db/test_guest_entry.py::test_demo_tokens_rejected_only_with_reject_demo, ::test_http_demo_in_prod | PASS |
| TC-78-003 | Сессия демо-заведения при prod — 401 guest_session_invalid | #78, #80 | E-10, FR-4 | Critical | No | db/test_guest_entry.py::test_http_demo_in_prod, ::test_demo_session_is_invalid_with_reject_demo; test_guest_services.py::test_load_guest_context_rejects_demo_before_query | PASS |
| TC-79-001 | Перевыпуск: T2 32 символа, T1 → 404, T2 работает | #79 | AC-5, FR-5 | Critical | No | db/test_guest_entry.py::test_reissue_token, ::test_http_reissue_and_disable_break_sessions; test_guest_tokens.py::test_generated_token_is_32_base64url_chars_with_192_bits | PASS |
| TC-79-002 | Перевыпуск при гостях — сессии 401, новый QR в тот же визит | #79, #80 | E-6, R-Q3 | Critical | No | db/test_guest_entry.py::test_reissue_token, ::test_http_reissue_and_disable_break_sessions | PASS |
| TC-79-003 | Двойной перевыпуск в одной транзакции меняет tia (clock_timestamp) | #79 | FR-5, R-Q3 | High | No | db/test_guest_entry.py::test_reissue_twice_in_one_transaction_changes_issued_at | PASS |
| TC-79-004 | Коллизия токена — повтор в SAVEPOINT | #79 | E-17 | Medium | No | db/test_guest_entry.py::test_reissue_retries_on_collision, ::test_reissue_gives_up_after_attempts; test_guest_services.py::test_reissue_collision_retries_up_to_limit | PASS |
| TC-79-005 | Токены через secrets; tenant-фильтр перевыпуска | #79 | NFR-1, NFR-2 | High | No | test_guest_tokens.py::test_generator_uses_secrets, ::test_generated_tokens_are_unique; db/test_guest_entry.py::test_reissue_filters_by_tenant | PASS |
| TC-80-001 | GET /session из cookie, без id из запроса | #80 | AC-6, NFR-2 | Critical | No | test_guest_api.py::test_session_returns_view_without_set_cookie, ::test_session_ignores_client_supplied_ids; db/test_guest_entry.py::test_load_guest_context_returns_view | PASS |
| TC-80-002 | Подделка, версия, срок — 401 guest_session_required | #80 | AC-6, E-14 | Critical | No | test_guest_api.py::test_session_required, ::test_session_with_foreign_secret_or_expired; test_guest_session.py::test_decode_* | PASS |
| TC-80-003 | Чужие vid/tid/tbl при верной подписи — 401 guest_session_invalid | #80 | E-14a, NFR-2 | Critical | No | db/test_guest_entry.py::test_session_of_other_tenant_or_table_is_invalid; test_guest_api.py::test_session_invalid_and_closed | PASS |
| TC-80-004 | Атрибуты cookie и состав payload | #80 | FR-6, NFR-8 | High | No | test_guest_api.py::test_entry_secure_cookie_and_reject_demo_flags, ::test_entry_ttl_from_settings; test_guest_session.py::test_payload_is_compact_json_without_extra_fields | PASS |
| TC-80-005 | GUEST_SESSION_SECRET и настройки сессии | #80 | NFR-7 | High | No | test_config.py::test_guest_session_secret_*, ::test_guest_cookie_secure_effective, ::test_guest_defaults; test_guest_session.py::test_build_codec_* | PASS |
| TC-80-006 | Отключение стола обрывает сессии, визит не закрывается | #80 | E-5, R-Q3 | Critical | No | db/test_guest_entry.py::test_http_reissue_and_disable_break_sessions, ::test_inactive_table_and_reactivation_e20 | PASS |
| TC-80-007 | Повторное включение стола — прежние cookie действуют (фиксация, Q-4) | #80 | E-20, Q-4 | Medium | No | db/test_guest_entry.py::test_inactive_table_and_reactivation_e20 | PASS (текущее поведение, не дефект) |
| TC-80-008 | QR другого стола/заведения заменяет сессию | #75, #80 | E-3, D-2 | High | No | db/test_guest_entry.py::test_http_scanning_other_tenant_replaces_session, ::test_cookie_of_other_table_does_not_set_language; frontend GuestScreen.test.tsx «смена токена без перемонтирования» (G5) | PASS |
| TC-81-001 | Сессия закрытого визита — 401 visit_closed | #81 | AC-7, FR-8 | Critical | No | db/test_guest_entry.py::test_http_closed_visit, ::test_closed_visit_session_and_new_visit | PASS |
| TC-81-002 | После закрытия — новый визит, старый в истории | #81 | E-7 | High | No | db/test_guest_entry.py::test_closed_visit_session_and_new_visit, ::test_http_closed_visit | PASS |
| TC-81-003 | Повторное закрытие, tenant-фильтр, staff_id только для staff | #81 | E-8, FR-8 | High | No | db/test_guest_entry.py::test_close_visit_is_idempotent_and_keeps_first_closer, ::test_close_visit_filters_by_tenant, ::test_close_visit_staff_id_only_for_staff | PASS |
| TC-82-001 | Язык по Accept-Language: ru-RU → ru | #82 | AC-8, FR-7 | Critical | No | test_guest_lang.py::test_resolve_entry_lang, ::test_parse_accept_language; db/test_guest_entry.py::test_first_entry_opens_visit | PASS |
| TC-82-002 | Нет/мусорный/длинный заголовок — язык по умолчанию | #82 | E-11 | High | No | test_guest_lang.py::test_parse_accept_language, ::test_parse_truncates_long_header; db/test_guest_entry.py::test_default_language_of_tenant | PASS |
| TC-82-003 | Порядок выбора языка: тело → cookie стола → браузер → default | #82 | FR-7, FR-10 | High | No | test_guest_lang.py::test_resolve_entry_lang; db/test_guest_entry.py::test_cookie_of_other_table_does_not_set_language | PASS |
| TC-83-001 | PUT /session/lang — 200, переподпись, GET → az | #83 | AC-9, FR-9 | Critical | No | test_guest_api.py::test_change_lang_resigns_cookie_without_extending; db/test_guest_entry.py::test_http_full_flow_entry_session_lang, ::test_change_lang_updates_visit | PASS |
| TC-83-002 | Язык вне Lang / заведения — 422 | #83 | E-12 | High | No | test_guest_api.py::test_change_lang_not_supported, ::test_change_lang_invalid_value; db/test_guest_entry.py::test_change_lang_not_supported_by_tenant | PASS |
| TC-83-003 | Смена языка без сессии / по закрытому визиту — 401 | #83 | FR-9, NFR-5 | High | No | test_guest_api.py::test_change_lang_requires_session, ::test_change_lang_requires_json_body; db/test_guest_entry.py::test_http_closed_visit | PASS |
| TC-84-001 | Экран стола: заведение, стол, переключатель | #84 | AC-10 | Critical | No | frontend GuestScreen.test.tsx «#84 экран стола»; App.test.tsx «/t/demo лениво загружает…» (нестабилен 2026-11-15, исправлен tester'ом) | PASS |
| TC-84-002 | Экран без токена и HTML-разметки; referrer same-origin | #84 | FR-11, NFR-3 | High | No | frontend GuestScreen.test.tsx «токен не выводится…», «названия с разметкой…»; client.test.ts; статически index.html | PASS |
| TC-84-003 | Каждый заход — POST /entry с сохранённым языком; отмена | #84 | FR-11 | Medium | No | frontend GuestScreen.test.tsx «передаёт при входе язык…», «размонтирование до ответа…»; client.test.ts | PASS |
| TC-84-004 | Ручной: вёрстка экрана стола, ошибки и переключателя на 360 px | #84, #85, #86 | AC-10…AC-12, ТЗ NFR-2 | Medium | No | — (ручной) | НЕ ВЫПОЛНЕН |
| TC-85-001 | Ошибка qr_invalid на языке браузера, без кода и токена | #85 | AC-11, R-Q2 | Critical | No | frontend GuestScreen.test.tsx «404 qr_invalid, браузер %s»; i18n.test.ts; errors.test.ts | PASS |
| TC-85-002 | 422 входа показывается как qr_invalid | #85 | E-4 | High | No | frontend GuestScreen.test.tsx «422 валидации токена…»; errors.test.ts | PASS |
| TC-85-003 | table_inactive и rate_limited без кнопки и автоповтора | #85 | E-5, E-18 | High | No | frontend GuestScreen.test.tsx «403 table_inactive», «429 rate_limited…» | PASS |
| TC-85-004 | Сеть/5xx — «Сервис временно недоступен» и «Повторить» | #85 | E-15 | High | No | frontend GuestScreen.test.tsx «%s → «Сервис временно недоступен»…», «кнопка «Повторить» на языке браузера (az)» | PASS |
| TC-85-005 | visit_closed — «Начать заново»; guest_session_* — тихий вход | #85 | E-7, FR-6 | High | No | frontend GuestScreen.test.tsx «401 visit_closed…», «401 %s — тихий повторный вход…»; errors.test.ts | PASS |
| TC-85-006 | Язык ошибки входа — браузера при сохранённом выборе (Открытый вопрос) | #85 | AC-11, R-Q2 | Medium | No | frontend GuestScreen.test.tsx «язык ошибки — браузера…», «браузер %s, на устройстве %s…» (G5) | PASS (текущее поведение, открытый вопрос) |
| TC-86-001 | Переключатель меняет тексты сразу и сохраняет выбор | #86 | AC-12 | Critical | No | frontend GuestScreen.test.tsx «меняет тексты сразу…» | PASS |
| TC-86-002 | Выбор языка после перезагрузки | #86 | AC-12, E-2 | High | No | frontend GuestScreen.test.tsx «выбор остаётся после перезагрузки…»; langStorage.test.ts | PASS |
| TC-86-003 | Один язык — нет переключателя; порядок языков | #86 | E-13 | High | No | frontend GuestScreen.test.tsx «заведение с одним языком…», «показывает только языки заведения…» | PASS |
| TC-86-004 | Ошибка смены языка — язык прежний, понятное сообщение | #86 | AC-12, E-12 | High | No | frontend GuestScreen.test.tsx «ошибка %s — язык прежний…», «после ошибки повторное нажатие…» | PASS |
| TC-86-005 | localStorage недоступен / постороннее значение | #86 | FR-11 | Medium | No | frontend langStorage.test.ts; i18n.test.ts «isGuestLang» | PASS |
| TC-86-006 | Ручной: AZ-тексты экрана гостя — носитель языка | #86 | AI-6 | High | No | — (ручной) | НЕ ВЫПОЛНЕН |

Итого по #9: 57 TC (авто 54 — PASS; ручные 3 — TC-75-007, TC-84-004, TC-86-006 — НЕ ВЫПОЛНЕН, G5 не блокируют). Фиксация текущего поведения (не дефекты): TC-80-007 (E-20, Q-4 → #27), TC-85-006 (язык экрана ошибки — открытый вопрос).

Всего в матрице на 2026-11-15: 258 TC (с #10 — см. итог раздела #10).

## Cross-reference между историями (#9)
- #41 → #9: заглушка `/t/:token` (TC-41-002) заменена экраном гостя — TC-84-001; Service Worker не перехватывает `/api` (TC-41-004) — TC-75-005
- #42 → #9: SPA fallback `/t/{token}` (TC-42-001) — превью не открывает визит, TC-75-003
- #39/#40 → #9: `RateLimiter` single/scaled (TC-39-004, TC-40-001) — лимит входа TC-77-004, fail-open TC-77-005
- #60/#71 → #9: демо-данные в prod — дополнительно отказ во входе и в сессии по демо-токенам, TC-78-001…TC-78-003
- #73 → #9: `describe_error` вызывается из `GuestRoute` (503 `try_again`) — TC-75-004

## Feature #10 — API меню и корзины для гостя

Прогон 2026-12-16 (test-case-writer, Windows, PostgreSQL 16, ветка `feature/10-guest-menu-cart`, HEAD c236140 + незакоммиченные тесты tester'а G5): backend — тесты #10 (`test_guest_menu_api.py`, `test_guest_menu_helpers.py`, `test_guest_cart_limits.py`, `test_guest_cart_comment.py`, `test_import_boundaries.py`, `db/test_guest_menu.py`, `db/test_guest_cart.py`) — 237 passed; frontend `src/api/client.test.ts` — 39 passed, typecheck OK. Полный прогон с покрытием — за qa-lead. Backend-пути — относительно `backend/tests/`, frontend — `frontend/src/`. «(G5)» — тест дописан tester'ом в G5. Полные списки тестов и шаги — в `docs/test-cases/feature-10-guest-menu-cart.md`.

| TC ID | Title | Feature | AC | Priority | E2E Automated | Авто (unit/static) | Прогон |
|-------|-------|---------|-----|----------|---------------|--------------------|--------|
| TC-88-001 | Меню по тарифу vip с fallback на default, порядок sort_key, no-store, без внутренних полей | #88 | AC-1, FR-1, E-1 | Critical | No | db/test_guest_menu.py::test_menu_prices_by_table_tier_with_default_fallback, ::test_menu_default_tier_table, ::test_menu_order_by_sort_key_then_id; test_guest_menu_api.py::test_menu_passes_guest_context, ::test_openapi_lists_guest_menu_routes; db/test_guest_cart.py::test_http_menu_and_cart_flow_with_tenant_limits | PASS |
| TC-88-002 | Названия на языке сессии, иначе pos_name | #88 | E-3, FR-1 | High | No | db/test_guest_menu.py::test_menu_language_and_fallback_to_pos_name, ::test_category_name_falls_back_to_pos_name (G5); test_guest_menu_helpers.py::test_localized_text | PASS |
| TC-88-003 | Краткая карточка позиции в списке меню | #88 | FR-1, ADR-10.6 | Medium | No | db/test_guest_menu.py::test_menu_card_fields; test_guest_menu_helpers.py::test_build_photo_url, ::test_format_weight_amount | PASS |
| TC-88-004 | Чтение меню, карточки и поиск не продлевают визит | #88 | FR-1 | Medium | No | db/test_guest_menu.py::test_menu_reads_do_not_extend_visit (G5); db/test_guest_cart.py::test_cart_totals_and_statuses | PASS |
| TC-88-005 | GZip-сжатие; секретов в теле гостевых ответов нет | #88 | NFR-1, Q-3, DEC-020 | High | No | test_guest_menu_api.py::test_menu_response_is_gzipped, ::test_menu_passes_guest_context, ::test_cart_read, ::test_dish_response_has_no_internal_fields (G5) | PASS |
| TC-88-006 | 2000 позиций — один SQL-запрос и < 500 мс | #88 | NFR-1 | High | No | db/test_guest_menu.py::test_list_menu_2000_items_single_query | PASS |
| TC-88-007 | БД недоступна — 503 try_again с no-store | #88 | E-26 | High | No | test_guest_menu_api.py::test_database_unavailable_is_try_again | PASS |
| TC-88-008 | Ручной: замер GET /menu на сервере (p95 < 100 мс, объём gzip) | #88 | NFR-1 | Medium | No | — (ручной) | НЕ ВЫПОЛНЕН, отложен на G6 |
| TC-88-009 | Ручной: меню и корзина на данных пилота (VIP, AZ/RU, скрытые, стоп-лист) | #88, #91, #95, #96 | AC-1, AC-3, AC-4, AC-9 | Medium | No | — (ручной) | НЕ ВЫПОЛНЕН, отложен на G6 |
| TC-89-001 | Аллергены без флага неизвестны — allergens: null | #89 | AC-2, FR-2, AI-2 | Critical | No | db/test_guest_menu.py::test_dish_card_allergens_unknown_without_flag; test_guest_menu_api.py::test_dish_and_not_found; test_guest_menu_helpers.py::test_dish_allergens_only_when_verified | PASS |
| TC-89-002 | Проверенные аллергены — список на языке сессии, пустой = «нет» | #89 | FR-2, AI-2 | High | No | db/test_guest_menu.py::test_dish_card_verified_allergens_localized_and_ordered | PASS |
| TC-89-003 | Описание и состав: язык сессии → другой → null | #89 | E-4 | Medium | No | db/test_guest_menu.py::test_dish_text_fallback_to_other_language; test_guest_menu_helpers.py::test_localized_text | PASS |
| TC-89-004 | Цена в карточке по тарифу стола, без неё — default | #89 | E-1, D-1 | High | No | db/test_guest_menu.py::test_dish_card_price_default_fallback_for_vip_table (G5) | PASS |
| TC-89-005 | item_id/line_id не UUID — 422 | #89, #92 | E-5 | Medium | No | test_guest_menu_api.py::test_path_id_must_be_uuid, ::test_delete_line_id_must_be_uuid (G5) | PASS |
| TC-89-006 | Ответ карточки без внутренних полей | #89 | E-23 | High | No | test_guest_menu_api.py::test_dish_response_has_no_internal_fields (G5) | PASS |
| TC-90-001 | Добавление со слиянием одинаковой позиции | #90 | AC-5, FR-4 | Critical | No | db/test_guest_cart.py::test_add_merges_same_item_and_comment, ::test_http_menu_and_cart_flow_with_tenant_limits; test_guest_menu_api.py::test_add_item_arguments | PASS |
| TC-90-002 | Другой комментарий — новая строка; регистр значим; price_tier стола | #90 | FR-4, Q-4, E-1 | High | No | db/test_guest_cart.py::test_add_with_different_comment_creates_line | PASS |
| TC-90-003 | Параллельные добавления — одна строка, сумма qty, без 500 | #90 | E-8, NFR-4 | Critical | No | db/test_guest_cart.py::test_concurrent_adds_sum_quantity, ::test_mutation_waits_for_visit_lock | PASS |
| TC-90-004 | Визит закрыт до правки — 401 visit_closed под блокировкой | #90, #99 | E-9 | Critical | No | db/test_guest_cart.py::test_closed_visit_rejects_mutations_under_lock; test_guest_menu_api.py::test_domain_errors_map_to_codes[visit_closed-*] | PASS |
| TC-90-005 | Валидация тела POST: только JSON, extra=forbid, строгие типы | #90 | NFR-2 | High | No | test_guest_menu_api.py::test_post_body_validation, ::test_mutations_accept_only_json, ::test_qty_bounds_are_accepted (G5); test_guest_menu_helpers.py::test_cart_requests_are_strict | PASS |
| TC-91-001 | Скрытая позиция — 404 неотличимо, нет в меню | #91 | AC-3, FR-3, INT-2 | Critical | No | db/test_guest_menu.py::test_hidden_and_priceless_items_are_invisible; db/test_guest_cart.py::test_add_unknown_hidden_foreign_item_not_found; test_guest_menu_api.py::test_dish_and_not_found | PASS |
| TC-91-002 | Позиция без цены — невидима, 404, WARNING | #91 | E-2 | High | No | db/test_guest_menu.py::test_hidden_and_priceless_items_are_invisible, ::test_priceless_dish_card_and_order_log_warning (G5); db/test_guest_cart.py::test_priceless_line_is_not_in_menu (G5) | PASS |
| TC-91-003 | Категории: стоп-лист — видна; скрытая/пустая/без видимых — нет | #91 | E-6, E-24 | High | No | db/test_guest_menu.py::test_hidden_and_priceless_items_are_invisible, ::test_category_of_priceless_or_ai_hidden_items_is_not_returned (G5), ::test_stop_list_item_visible_but_not_orderable | PASS |
| TC-92-001 | Изменение qty — абсолютное, идемпотентное | #92 | AC-6, FR-5 | Critical | No | db/test_guest_cart.py::test_update_qty_is_absolute_and_idempotent, ::test_http_menu_and_cart_flow_with_tenant_limits; test_guest_menu_api.py::test_update_and_delete_arguments | PASS |
| TC-92-002 | PATCH удалённой строки — 404 cart_item_not_found | #92 | E-11 | High | No | db/test_guest_cart.py::test_update_missing_or_foreign_line_not_found, ::test_comment_change_merges_lines | PASS |
| TC-92-003 | PATCH с qty 0/−1/100/дробным/true/строкой, {} — 422 | #92 | E-12 | High | No | test_guest_menu_api.py::test_patch_body_validation; frontend api/client.test.ts «422 валидации тела…» | PASS |
| TC-92-004 | price_changed после смены цены; правка запоминает новую цену | #92, #96 | E-17 | High | No | db/test_guest_cart.py::test_update_refreshes_remembered_price | PASS |
| TC-92-005 | qty и комментарий в одном PATCH; лимиты | #92 | FR-5, FR-6, FR-10 | Medium | No | db/test_guest_cart.py::test_comment_and_qty_in_one_patch | PASS |
| TC-93-001 | Смена комментария — слияние строк, порядок сохранён | #93 | AC-7, FR-6 | Critical | No | db/test_guest_cart.py::test_comment_change_merges_lines, ::test_comment_merge_keeps_order_of_other_lines (G5) | PASS |
| TC-93-002 | Нормализация комментария: NFC, управляющие/bidi, пробелы | #93 | E-13, AI-3 | High | No | test_guest_cart_comment.py (5 тестов); db/test_guest_cart.py::test_add_with_different_comment_creates_line, ::test_comment_limit | PASS |
| TC-93-003 | Слияние сверх max_qty — 422, строки без изменений | #93, #97 | E-14 | High | No | db/test_guest_cart.py::test_comment_merge_over_limit_changes_nothing | PASS |
| TC-93-004 | Комментарий > 200 до нормализации — 422; 200 — принят | #93 | E-15 | Medium | No | test_guest_menu_api.py::test_comment_over_200_before_normalization_is_422 (G5), ::test_comment_of_200_chars_is_accepted (G5), ::test_patch_body_validation | PASS |
| TC-93-005 | Комментарий гостя не попадает в лог | #93 | FR-6, E-23 | High | No | test_guest_menu_api.py::test_domain_error_log_has_code_without_comment | PASS |
| TC-94-001 | Идемпотентное удаление строки — 200 с корзиной | #94 | AC-8, E-16 | Critical | No | db/test_guest_cart.py::test_remove_is_idempotent_and_clear, ::test_http_menu_and_cart_flow_with_tenant_limits; test_guest_menu_api.py::test_update_and_delete_arguments; frontend api/client.test.ts «removeCartLine…» | PASS |
| TC-94-002 | DELETE /cart — пустая корзина, total "0.00", визит продлевается | #94 | FR-7 | High | No | db/test_guest_cart.py::test_remove_is_idempotent_and_clear; frontend api/client.test.ts «clearCart…» | PASS |
| TC-94-003 | DELETE несуществующей строки обновляет last_activity_at (arch п. 5) | #94 | FR-7, E-16 | Low | No | db/test_guest_cart.py::test_remove_missing_line_and_clear_empty_cart_touch_visit (G5) | PASS |
| TC-95-001 | Стоп-лист виден, добавление — 409 menu_item_unavailable | #95 | AC-4, FR-8 | Critical | No | db/test_guest_menu.py::test_stop_list_item_visible_but_not_orderable; db/test_guest_cart.py::test_add_stop_list_item_unavailable, ::test_http_menu_and_cart_flow_with_tenant_limits | PASS |
| TC-95-002 | Строка стоп-листа: уменьшить/комментарий/удалить — можно, рост — 409 | #95 | E-7, Q-8 | High | No | db/test_guest_cart.py::test_stop_listed_line_can_shrink_comment_delete_not_grow | PASS |
| TC-95-003 | Строка скрытой позиции: рост — 409, остальное можно, price_at_add прежний | #95 | E-7 | High | No | db/test_guest_cart.py::test_hidden_line_keeps_remembered_price, ::test_hidden_line_comment_change_and_delete (G5), ::test_priceless_line_is_not_in_menu (G5) | PASS |
| TC-95-004 | Слияние строк недоступной позиции при смене комментария (фиксация, arch п. 7) | #95 | FR-6, FR-8 | Low | No | db/test_guest_cart.py::test_comment_change_merges_unavailable_lines_without_conflict (G5) | PASS (текущее поведение) |
| TC-96-001 | Итог по текущим ценам со статусами ok/unavailable/not_in_menu | #96 | AC-9, FR-9 | Critical | No | db/test_guest_cart.py::test_cart_totals_and_statuses; test_guest_menu_api.py::test_cart_read | PASS |
| TC-96-002 | Скрытая категория и позиция без цены — not_in_menu, итог 0 | #96 | FR-9, E-2 | High | No | db/test_guest_cart.py::test_hidden_category_and_missing_price_are_not_in_menu, ::test_priceless_line_is_not_in_menu (G5) | PASS |
| TC-96-003 | Инварианты строки корзины, стабильный порядок | #96 | FR-9 | Medium | No | test_guest_menu_helpers.py::test_cart_line_prices_match_status; db/test_guest_cart.py::test_add_with_different_comment_creates_line, ::test_comment_merge_keeps_order_of_other_lines (G5) | PASS |
| TC-96-004 | Известное ограничение: сумма > 99 999 999,99 → 500 | #96 | FR-9, DEC-020 | Low | No | статически app/schemas/guest_menu.py (MoneyStr) | Известное ограничение, не дефект |
| TC-97-001 | max_qty при добавлении — 422 cart_qty_limit | #97 | AC-10, FR-10 | Critical | No | db/test_guest_cart.py::test_qty_limit_on_add_and_merge, ::test_http_menu_and_cart_flow_with_tenant_limits | PASS |
| TC-97-002 | max_lines — 422, слияние разрешено | #97 | E-18 | High | No | db/test_guest_cart.py::test_lines_limit_allows_merge, ::test_http_foreign_ids_and_invalid_settings | PASS |
| TC-97-003 | comment_max после нормализации; 0 — запрещены | #97 | E-19 | High | No | db/test_guest_cart.py::test_comment_limit, ::test_comment_limit_on_update (G5) | PASS |
| TC-97-004 | Нет раздела/ключей — значения по умолчанию без WARNING | #97 | E-27, Q-1 | High | No | test_guest_cart_limits.py::test_defaults_match_owner_decision, ::test_missing_section_or_keys_give_defaults_without_warning, ::test_partial_section_overrides_only_given_keys, ::test_all_keys_and_bounds_are_accepted, ::test_unknown_keys_are_ignored | PASS |
| TC-97-005 | Невалидный ключ — default этого ключа и WARNING без значений | #97 | E-28 | High | No | test_guest_cart_limits.py::test_invalid_key_falls_back_to_default_for_that_key, ::test_several_invalid_keys_are_listed_in_one_warning; db/test_guest_cart.py::test_http_foreign_ids_and_invalid_settings | PASS |
| TC-97-006 | settings["cart"] не объект — все default и WARNING | #97 | E-29 | Medium | No | test_guest_cart_limits.py::test_section_not_object_gives_all_defaults_with_warning; db/test_guest_cart.py::test_http_cart_settings_not_object_uses_defaults (G5) | PASS |
| TC-97-007 | Лимиты из загруженной строки tenants; изменение со следующего запроса | #97 | FR-10, E-30 | High | No | test_guest_cart_limits.py::test_current_guest_builds_limits_from_loaded_tenant_row, ::test_context_default_limits; db/test_guest_cart.py::test_http_menu_and_cart_flow_with_tenant_limits | PASS |
| TC-97-008 | Сниженные лимиты: строки не меняются; PATCH qty > max_qty — 422 даже при уменьшении | #97 | E-30, DEC-020 | High | No | db/test_guest_cart.py::test_lowered_limit_applies_to_existing_line, ::test_lowered_lines_limit_keeps_lines_blocks_new (G5) | PASS (ожидаемое поведение по DEC-020) |
| TC-98-001 | Rate-limit правок по столу — 429 + Retry-After; чтение не ограничено | #98 | AC-11, FR-11 | Critical | No | test_guest_menu_api.py::test_cart_rate_limited, ::test_reads_are_not_rate_limited, ::test_check_rate_limit_allowed_and_retry_after_minimum; db/test_guest_cart.py::test_http_cart_rate_limit_per_table | PASS |
| TC-98-002 | Ключ — стол, лимит из настроек; 0 — выкл.; до валидации тела | #98 | E-20, FR-11 | High | No | test_guest_menu_api.py::test_cart_rate_limit_key_and_limit_from_tenant_settings, ::test_rate_limit_zero_disables, ::test_rate_limit_counted_before_body_validation; db/test_guest_cart.py::test_http_cart_rate_limit_per_table | PASS |
| TC-98-003 | Функции ИИ не проходят HTTP-лимит; нет отправки заказа | #98, #100 | E-20, AI-1 | Medium | No | test_guest_menu_api.py::test_cart_service_has_no_rate_limiter_and_no_order_submit (G5) | PASS |
| TC-98-004 | Сбой RateLimiter — fail-open с WARNING | #98 | E-21 | High | No | test_guest_menu_api.py::test_rate_limiter_failure_is_fail_open | PASS |
| TC-98-005 | Ручной: rate-limit корзины в scaled (Redis), fail-open при остановке Redis | #98 | AC-11, E-21, NFR-5 | Medium | No | — (ручной) | НЕ ВЫПОЛНЕН, отложен на G6 |
| TC-99-001 | Чужие id и строки закрытого визита — 404; DELETE — 200 без изменений | #99 | AC-12, E-22 | Critical | No | db/test_guest_cart.py::test_update_missing_or_foreign_line_not_found, ::test_add_unknown_hidden_foreign_item_not_found, ::test_foreign_visit_context_cannot_lock, ::test_http_foreign_ids_and_invalid_settings, ::test_http_foreign_and_closed_visit_lines (G5); db/test_guest_menu.py::test_foreign_tenant_item_not_found, ::test_menu_category_filter_and_tenant_isolation, ::test_search_menu_tenant_isolation | PASS |
| TC-99-002 | 401 только из сессии; доменные ошибки — 404/409/422 | #99 | E-10, FR-12 | Critical | No | test_guest_menu_api.py::test_without_session_401_from_current_guest, ::test_domain_errors_map_to_codes, ::test_domain_error_table_never_maps_to_session_codes, ::test_domain_error_unknown_exception_is_reraised | PASS |
| TC-99-003 | Закрытый визит — 401 visit_closed на чтение и правку | #99 | FR-12 | High | No | db/test_guest_cart.py::test_http_closed_visit | PASS |
| TC-99-004 | Ответы и логи без price_tier, external_id, price_at_add, комментариев | #99 | E-23, NFR-2 | High | No | test_guest_menu_api.py::test_menu_passes_guest_context, ::test_cart_read, ::test_dish_response_has_no_internal_fields (G5), ::test_domain_error_log_has_code_without_comment; db/test_guest_cart.py::test_http_menu_and_cart_flow_with_tenant_limits | PASS |
| TC-100-001 | Поиск для ИИ: «суп», без глютена, до 6.00, for_ai | #100 | AC-13, FR-13 | Critical | No | db/test_guest_menu.py::test_search_menu_ai_scenario | PASS |
| TC-100-002 | Фильтры поиска, экранирование %/_, лимит; скрытые и без цены не находятся | #100 | FR-13, E-25, AI-3 | High | No | db/test_guest_menu.py::test_search_menu_filters; test_guest_menu_helpers.py::test_escape_like, ::test_search_query_validation | PASS |
| TC-100-003 | visible_to_ai=false: экран показывает, бот не предлагает, корзина видна | #100 | E-24, Q-6 | High | No | db/test_guest_menu.py::test_for_ai_hides_not_visible_to_ai, ::test_category_of_priceless_or_ai_hidden_items_is_not_returned (G5); db/test_guest_cart.py::test_guest_added_ai_hidden_item_is_in_cart (G5) | PASS |
| TC-100-004 | app/guest без FastAPI; корзина без модели заказа | #100 | NFR-3, AI-1 | High | No | test_import_boundaries.py::test_guest_services_do_not_import_http_layer, ::test_guest_cart_does_not_import_orders; test_guest_menu_api.py::test_cart_service_has_no_rate_limiter_and_no_order_submit (G5) | PASS |
| TC-101-001 | updateCartLine: 409 → ApiError с кодом; 200 → GuestCart | #101 | AC-14, FR-14 | Critical | No | frontend api/client.test.ts «AC-14: updateCartLine при 409…», «updateCartLine: PATCH … — 200 возвращает корзину»; typecheck | PASS |
| TC-101-002 | Функции клиента меню и корзины — методы, пути, тела | #101 | FR-14 | High | No | frontend api/client.test.ts «меню гостя › …», «корзина гостя › getCart/addCartItem/removeCartLine/clearCart…» | PASS |
| TC-101-003 | Новые коды ошибок в ApiError; 422 валидации без кода | #101 | FR-14, E-12 | High | No | frontend api/client.test.ts «ответ %i {detail: {code: %s}} → ApiError с кодом», «422 валидации тела…» | PASS |

Итого по #10: 68 TC (авто 64 — PASS (TC-94-003, TC-95-004 автоматизированы в G5); известное ограничение 1 — TC-96-004; ручные 3 — TC-88-008, TC-88-009, TC-98-005 — НЕ ВЫПОЛНЕН, отложены на G6). Ожидаемое поведение по решениям владельца (не дефекты): TC-97-008 (E-30, DEC-020), TC-96-004 (переполнение суммы, DEC-020), TC-95-004 (фиксация текущего поведения).

Всего в матрице: 326 TC.

## Cross-reference между историями (#10)
- #9 → #10: `GuestRoute` (503 `try_again`, `no-store`, TC-75-004) — TC-88-007, TC-89-005; `current_guest` и 401 сессии (TC-80-001…TC-80-003, TC-81-001) — TC-99-002, TC-99-003; `current_guest` строит `GuestContext.cart_limits` — TC-97-007
- #9 → #10: лимит входа переведён на общий `check_rate_limit` (`app/api/rate_limits.py`); INFO отказа по лимиту — «Запрос отклонён лимитом частоты» (логгер `app.api.rate_limits`) вместо «Отказ во входе гостя»; TC-77-004/TC-77-005 проходят без изменения ожиданий по коду, `Retry-After`, `no-store` — TC-98-001, TC-98-004
- #39/#40 → #10: `RateLimiter` single/scaled (TC-39-004, TC-40-001) — лимит правок корзины по столу TC-98-001, TC-98-005
- #7/#8 → #10: модель меню (TC-50-*) и синхронизация (TC-61-*…TC-67-*) — источник цен, `is_hidden`, `is_available`: TC-88-001, TC-91-001, TC-95-001, TC-88-009
- #41 → #10: клиент API (TC-41-005) расширен функциями меню и корзины — TC-101-001…TC-101-003
- #10 → #11/#12/#13: сервисы `list_menu`, `get_dish`, `search_menu`, `cart.*` (TC-100-*, TC-90-*…TC-97-*) — функции ИИ #11; `lock_open_visit` и статусы строк (TC-90-004, TC-96-001) — оформление заказа #12; клиент API (TC-101-*) и живое обновление корзины (DEC-019) — экран #13

## Feature #12 — Оформление заказа: идемпотентность и перепроверка цены

Прогон 2026-12-29 (G5, ветка `feature/12-place-order`): backend без БД — 1943 passed, 14 xfailed (TC-103-004, #117); backend `-m db` (PostgreSQL) — 442 passed; frontend — 170 passed. Backend-пути — относительно `backend/tests/`, frontend — `frontend/src/`. «(G5)» — тест дописан в G5. Шаги и ожидаемые результаты — в `docs/test-cases/feature-12-place-order.md`.

| TC ID | Title | Feature | AC | Priority | E2E Automated | Авто (unit/static) | Прогон |
|-------|-------|---------|-----|----------|---------------|--------------------|--------|
| TC-103-001 | Отправка корзины визита заказом официанту | #103 | AC-1; FR-1, NFR-2, NFR-3, ADR-12.4 | Critical | No | db/test_guest_orders.py::test_ac1_submit_creates_order_from_cart; test_guest_orders_api.py::test_created_order_is_201 | PASS |
| TC-103-002 | Поле version в корзине: обязательное, есть и у пустой корзины | #103 | FR-1, ADR-12.2 | High | No | test_guest_cart_version.py::test_version_is_required_in_schema, ::test_build_cart_totals_and_version, ::test_empty_cart_has_version_and_zero_total, ::test_version_is_short_hex_accepted_by_request_schema; db/test_guest_orders.py::test_ac1_submit_creates_order_from_cart | PASS |
| TC-103-003 | Валидация тела: неверный ключ, нет версии, лишние поля — 422 | #103 | E-26, E-27 (длина версии); FR-1, NFR-2 | Critical | No | test_guest_orders_api.py::test_body_validation, ::test_only_json_body | PASS |
| TC-103-004 | Тело, значение которого нельзя вернуть в JSON/UTF-8, — 422, а не 500 | #103 | E-26, E-27; security review #12 LOW-1 | Medium | No | test_guest_body_errors.py::test_unserializable_body_is_422 (xfail), ::test_unserializable_body_never_reaches_service (G5) | FAIL — известный дефект #117 |
| TC-103-005 | Порядок отказов: 401 → 429 → 422; битый JSON — 422 раньше всех | #103 | Spec «Порядок проверок»; FR-1, FR-9 | High | No | test_guest_orders_api.py::test_order_of_checks_session_then_limit_then_body, ::test_malformed_json_is_422_before_limit, ::test_errors_without_cart, ::test_error_table_never_maps_to_session_codes, ::test_unknown_domain_error_is_reraised | PASS |
| TC-103-006 | Всё или ничего: сбой после вставки заказа откатывает транзакцию | #103 | NFR-1; FR-1, ADR-12.4 | Critical | No | db/test_guest_orders.py::test_failure_after_insert_rolls_back_everything; db/test_guest_orders_races.py::test_failed_transaction_leaves_nothing_committed | PASS |
| TC-103-007 | Отправка одновременно с закрытием визита: заказа в закрытом визите не бывает | #103 | E-6, E-8; NFR-1, ADR-12.4 | Critical | No | db/test_guest_orders_races.py::test_close_before_submit, ::test_submit_before_close; db/test_guest_orders.py::test_http_closed_visit; db/test_guest_orders_races.py::test_http_visit_closed_after_session_check (G5) | PASS |
| TC-103-008 | Меню изменилось во время или после отправки — заказ по подтверждённой цене | #103 | E-12; D-2, FR-1, ADR-12.4 | Critical | No | db/test_guest_orders_races.py::test_price_sync_during_submit; db/test_guest_orders.py::test_order_keeps_prices_after_menu_change | PASS |
| TC-103-009 | Правка корзины после отправки остаётся для дозаказа | #103 | E-3; FR-1, FR-7, NFR-1 | High | No | db/test_guest_orders_races.py::test_cart_edit_after_submit | PASS |
| TC-103-010 | Сниженные лимиты корзины не мешают отправке | #103 | E-23; DEC-020 | Medium | No | db/test_guest_orders.py::test_lowered_limits_do_not_block_order | PASS |
| TC-103-011 | Позиция с ценой 0.00 | #103 | E-30 | Low | No | db/test_guest_orders.py::test_zero_price_order | PASS |
| TC-103-012 | Меню давно не обновлялось — заказ принимается по последнему снимку | #103 | E-31; D-2, ТЗ INT-4 | High | No | db/test_guest_orders.py::test_stale_menu_order_uses_last_snapshot (G5) | PASS |
| TC-103-013 | Строки одного блюда с разными комментариями; корзина соседнего стола не тронута | #103 | FR-1, D-1, NFR-2 | Medium | No | db/test_guest_orders.py::test_same_dish_with_different_comments, ::test_only_own_visit_cart_is_cleared | PASS |
| TC-103-014 | Число SQL-запросов не зависит от числа строк | #103 | NFR-4 | Medium | No | db/test_guest_orders.py::test_query_count_does_not_depend_on_lines | PASS |
| TC-103-015 | В логах нет корзины, комментариев и ключа | #103 | NFR-3; DEC-022, DEC-024 | High | No | test_guest_orders_api.py::test_log_has_no_cart_comment_or_key, ::test_cart_error_text_has_no_cart; test_db_session.py::test_engine_hides_sql_parameters_in_error_text | PASS |
| TC-103-016 | Контракт OpenAPI: маршрут и коды ответов | #103 | FR-1; arch «API Contracts» | Low | No | test_guest_orders_api.py::test_openapi_describes_order_route | PASS |
| TC-103-017 | Нет новых миграций, переменных окружения и зависимостей | #103 | NFR-5 | Low | No | — (статически: состав изменённых файлов; CI Linux и Windows) | PASS |
| TC-103-018 | Ручной — отправка заказа на данных пилота | #103 | AC-1, AC-3, AC-5, AC-7; ТЗ приложение A | Medium | No | — (ручной) | Ручной, не выполнен (выполнить в G6) |
| TC-104-001 | Повтор с тем же ключом — тот же заказ, корзина не тронута | #104 | AC-2, E-5; FR-2, ADR-12.1 | Critical | No | db/test_guest_orders.py::test_ac2_repeat_returns_same_order; test_guest_orders_api.py::test_repeated_key_is_200_with_same_body; db/test_guest_orders.py::test_http_old_key_with_current_version (G5) | PASS |
| TC-104-002 | Двойное нажатие: параллельные запросы с одним ключом — один заказ | #104 | E-1; FR-2, NFR-1, ADR-12.1 | Critical | No | db/test_guest_orders_races.py::test_same_key_in_parallel_creates_one_order; db/test_guest_orders_races.py::test_http_double_tap (G5) | PASS |
| TC-104-003 | Повтор после решения официанта — текущий статус, нового заказа нет | #104 | E-24; FR-2 | High | No | db/test_guest_orders.py::test_repeat_after_staff_decision | PASS |
| TC-104-004 | Повтор после правки официантом: убранные строки не отдаются | #104 | E-24; FR-2 | High | No | db/test_guest_orders.py::test_repeat_hides_lines_removed_by_staff | PASS |
| TC-104-005 | Повтор с телефона на другом языке | #104 | E-25; FR-1, FR-2 | Medium | No | db/test_guest_orders.py::test_http_other_language_sees_same_version_and_order; test_guest_cart_version.py::test_version_ignores | PASS |
| TC-104-006 | Визит закрыт до повтора — 401, заказ остаётся | #104 | E-7; ADR-12.1 | High | No | db/test_guest_orders_races.py::test_context_of_closed_visit_with_same_key; db/test_guest_orders.py::test_http_closed_visit | PASS |
| TC-104-007 | БД недоступна — 503 try_again | #104 | E-4; GuestRoute #9 | High | No | test_guest_orders_api.py::test_database_unavailable_is_try_again | PASS |
| TC-104-008 | Обрыв соединения точно на COMMIT: повтор с тем же ключом даёт один заказ | #104 | E-4; NFR-1, ADR-12.1 | Critical | No | db/test_guest_orders_commit_loss.py::test_connection_lost_before_commit_reaches_server, ::test_connection_lost_after_server_committed (G5) | PASS |
| TC-104-009 | Ручной — двойное нажатие и два телефона при слабой связи | #104 | AC-2, AC-6; E-1, E-2, E-4, D-3 | High | No | — (ручной) | Ручной, не выполнен (выполнить в #13) |
| TC-105-001 | Цена изменилась после показа итога — 409 cart_changed с новой корзиной | #105 | AC-3; FR-3, ТЗ INT-3, ADR-12.2, ADR-12.3 | Critical | No | db/test_guest_orders.py::test_ac3_ac4_changed_price_needs_confirmation; test_guest_orders_api.py::test_cart_errors_carry_actual_cart | PASS |
| TC-105-002 | Правка состава, количества или комментария требует новой версии | #105 | FR-3, E-3; ADR-12.2 | High | No | db/test_guest_orders.py::test_cart_edit_requires_new_version, ::test_replacing_dish_with_same_price_is_detected | PASS |
| TC-105-003 | Правка корзины раньше отправки в очереди на блокировку | #105 | E-3; FR-3, NFR-1 | High | No | db/test_guest_orders_races.py::test_cart_edit_before_submit | PASS |
| TC-105-004 | Цена вернулась к показанной — заказ создаётся | #105 | E-9; FR-3 | Medium | No | db/test_guest_orders.py::test_price_returned_before_submit | PASS |
| TC-105-005 | Стол переведён на другой тариф | #105 | E-13; FR-3, ADR-12.2 | High | No | db/test_guest_orders.py::test_table_tier_change; db/test_guest_orders.py::test_http_table_moved_to_other_tier (G5) | PASS |
| TC-105-006 | Произвольная строка версии — 409, а не 422 или 500 | #105 | E-27; FR-3 | Medium | No | db/test_guest_orders.py::test_arbitrary_version_is_cart_changed; test_guest_orders_api.py::test_any_short_version_reaches_service | PASS |
| TC-105-007 | Состав отпечатка корзины | #105 | FR-3, E-25, NFR-6; DEC-021 | High | No | test_guest_cart_version.py::test_version_reference_value, ::test_version_ignores, ::test_version_depends_on, ::test_version_depends_on_currency, ::test_comment_cannot_imitate_other_fields | PASS |
| TC-106-001 | Подтверждение новой суммы тем же ключом | #106 | AC-4; FR-4, Q-1, ADR-12.1 | Critical | No | db/test_guest_orders.py::test_ac3_ac4_changed_price_needs_confirmation | PASS |
| TC-106-002 | Цена изменилась ещё раз после cart_changed | #106 | E-10; FR-3, FR-4 | High | No | db/test_guest_orders.py::test_price_changed_twice | PASS |
| TC-106-003 | Новая цена уже показана на экране итога | #106 | E-11; FR-4, Q-1 | High | No | db/test_guest_orders.py::test_already_shown_new_price_is_confirmation | PASS |
| TC-107-001 | Позиция попала в стоп-лист — 409 cart_has_unavailable, частичного заказа нет | #107 | AC-5; FR-5, Q-5 | Critical | No | db/test_guest_orders.py::test_ac5_stop_listed_line_rejects_whole_order; test_guest_orders_api.py::test_cart_errors_carry_actual_cart | PASS |
| TC-107-002 | Скрытая позиция или категория, нет цены, все строки недоступны | #107 | E-14, E-15; FR-5 | High | No | db/test_guest_orders.py::test_unavailable_line_blocks_order | PASS |
| TC-107-003 | Стоп-лист снят до повторной отправки | #107 | E-16; FR-3, FR-5 | High | No | db/test_guest_orders.py::test_ac5_stop_listed_line_rejects_whole_order | PASS |
| TC-108-001 | Второй телефон отправляет уже отправленную корзину — 409 cart_empty | #108 | AC-6; FR-6 | Critical | No | db/test_guest_orders.py::test_ac6_second_phone_gets_empty_cart; test_guest_orders_api.py::test_cart_errors_carry_actual_cart | PASS |
| TC-108-002 | Два телефона одновременно с разными ключами — один заказ | #108 | E-2; FR-6, NFR-1 | Critical | No | db/test_guest_orders_races.py::test_two_phones_with_own_keys_create_one_order | PASS |
| TC-108-003 | Пустая корзина с её настоящей версией | #108 | FR-6 | Medium | No | db/test_guest_orders.py::test_empty_cart_with_its_own_version | PASS |
| TC-109-001 | Дозаказ отдельным заказом в том же визите | #109 | AC-7; FR-7, ТЗ FR-7 | Critical | No | db/test_guest_orders.py::test_ac7_reorder_is_separate_order | PASS |
| TC-110-001 | Сумма сверх предела — 422 order_total_limit | #110 | AC-8; FR-8, Q-3, ADR-12.5 | High | No | db/test_guest_orders.py::test_ac8_total_over_limit; test_guest_orders_api.py::test_errors_without_cart; test_guest_cart_version.py::test_raw_lines_are_not_limited_by_money_max | PASS |
| TC-110-002 | Граница предела: ровно 99 999 999.99 и на копейку больше | #110 | E-17; FR-8 | High | No | db/test_guest_orders.py::test_total_exactly_at_limit | PASS |
| TC-110-003 | Превышение вместе с недоступной строкой — 422, а не 409 или 500 | #110 | E-18; ADR-12.5 | High | No | db/test_guest_orders.py::test_limit_is_checked_before_unavailable | PASS |
| TC-111-001 | 61-я отправка со стола за минуту — 429 | #111 | AC-9, E-29; FR-9, Q-4 | Critical | No | db/test_guest_orders.py::test_ac9_rate_limit_per_table; test_guest_orders_api.py::test_rate_limited; db/test_guest_orders.py::test_http_same_key_after_rate_limit (G5) | PASS |
| TC-111-002 | Отдельный счётчик по столу, число — из настроек заведения | #111 | FR-9, Q-4, ADR-12.7; DEC-018 | High | No | test_guest_orders_api.py::test_rate_limit_has_own_counter_and_tenant_limit | PASS |
| TC-111-003 | Лимит 0 и сбой лимитера — отправка без лимита | #111 | E-28; ADR-12.7 | High | No | test_guest_orders_api.py::test_zero_limit_disables_counter, ::test_limiter_failure_is_fail_open | PASS |
| TC-111-004 | Ручной — лимит отправки в scaled с настоящим Redis | #111 | AC-9, E-28, E-29; NFR-1, NFR-5 | Medium | No | — (ручной) | Ручной, не выполнен (выполнить в G6) |
| TC-112-001 | Ключ заказа прошлого визита стола — 409 без данных заказа | #112 | AC-10, E-20; FR-10, NFR-2 | Critical | No | db/test_guest_orders.py::test_ac10_key_of_previous_visit; test_guest_orders_api.py::test_errors_without_cart | PASS |
| TC-112-002 | Ключ занят другим столом заведения | #112 | E-20; FR-10 | High | No | db/test_guest_orders.py::test_key_of_other_table_conflicts | PASS |
| TC-112-003 | Тот же ключ в другом заведении независим | #112 | E-21; FR-10, NFR-2 | Critical | No | db/test_guest_orders.py::test_same_key_in_other_tenant_is_independent | PASS |
| TC-112-004 | Один ключ одновременно из двух визитов | #112 | E-22; NFR-1, ADR-12.1 | High | No | db/test_guest_orders_races.py::test_same_key_from_two_visits, ::test_same_key_after_other_visit_rolled_back | PASS |
| TC-112-005 | Визит чужого заведения недоступен | #112 | NFR-2 | Critical | No | db/test_guest_orders.py::test_foreign_visit_context_is_rejected | PASS |
| TC-113-001 | Заказ зафиксирован до ответа, без ИИ и событий | #113 | AC-11; FR-11, ТЗ NFR-3 | Critical | No | db/test_guest_orders_races.py::test_ac11_order_is_committed_without_ai_or_events; test_guest_orders_api.py::test_router_does_not_publish_events | PASS |
| TC-113-002 | У ИИ нет функции отправки: границы импортов | #113 | E-32; FR-11, ТЗ AI-1, ADR-12.6, DEC-023 | Critical | No | test_import_boundaries.py::test_order_service_is_imported_only_by_guest_orders_router, ::test_order_service_does_not_import_ai_or_infrastructure, ::test_application_has_no_relative_imports, ::test_guest_cart_does_not_import_orders | PASS |
| TC-114-001 | submitOrder() при 409 отдаёт код и актуальную корзину | #114 | AC-12; FR-12, DEC-022 | Critical | No | frontend api/client.test.ts «submitOrder › AC-12: 409 %s → ApiError с кодом и актуальной корзиной» | PASS |
| TC-114-002 | submitOrder(): запрос и ответы 201 и 200 | #114 | FR-12, FR-2 | High | No | frontend api/client.test.ts «submitOrder › POST /api/guest/v1/orders: ответ %i (%s) возвращает заказ» | PASS |
| TC-114-003 | Корзина в ошибке — только у трёх кодов и только объект | #114 | FR-12, DEC-022 | Medium | No | frontend api/client.test.ts «submitOrder › ответ %i %s → корзины в ошибке нет», «submitOrder › cart_changed без корзины (%s) → cart: null» | PASS |

Итого по #12: 61 TC (авто 57 — 56 PASS, TC-103-004 FAIL (известный дефект #117); статическая 1 — TC-103-017, PASS; ручные 3 — TC-103-018 и TC-111-004 (G6), TC-104-009 (#13) — не выполнены). Без TC: E-19 — вне scope (DEC-020, TC-96-004).

Всего в матрице: 387 TC.

## Cross-reference между историями (#12)
- #9 → #12: `GuestRoute` (503 `try_again`, `no-store`, TC-75-004) и сессия гостя (TC-80-001…TC-80-003) — TC-103-005, TC-104-007; дефект LOW-1 (#117) в `GuestRoute` — TC-103-004
- #10 → #12: блокировка визита (TC-90-004) — TC-103-007, TC-104-006; статусы и итог корзины (TC-96-001, TC-96-002) — `version` и корзина в 409: TC-103-002, TC-105-001, TC-107-002; сумма сверх предела (TC-96-004) — при отправке 422: TC-110-001, TC-110-003
- #10 → #12: сниженные лимиты (TC-97-008) при отправке не проверяются — TC-103-010; лимит правок (TC-98-001, TC-98-004) и отдельный счётчик отправок — TC-111-001…TC-111-004
- #10 → #12: корзина не импортирует модель заказа (TC-100-004) — TC-113-002; `ApiError` (TC-101-001, TC-101-003) получил поле `cart` — TC-114-001, TC-114-003
- #7 → #12: таблицы заказа и журнал событий (TC-52-*) — TC-103-001, TC-112-004
- #8 → #12: синхронизация меню меняет цену, стоп-лист и видимость — TC-103-008, TC-103-012, TC-105-001, TC-107-002, TC-103-018
- #39/#40 → #12: `RateLimiter` single/scaled (TC-39-004, TC-40-001) — TC-111-001, TC-111-004
- Внутри #12: `cart_changed` (TC-105-001) → подтверждение новой суммы (TC-106-001); повтор ключа (TC-104-001) → дозаказ с новым ключом (TC-109-001); коды 409 (TC-105-001, TC-107-001, TC-108-001) → клиент (TC-114-001)
- #12 → #11/#13/#14/#17/#20: границы импортов (TC-113-002) — у ИИ нет отправки (#11); ключ и версия (TC-104-001, TC-106-001) — экран итога #13 и ручной TC-104-009; повтор после правки официантом (TC-104-003, TC-104-004) — #14/#20; снимок цены (TC-103-008) — передача в кассу #17
