# Active Sprint

*Обновляется Team Leads. Рабочие агенты не обновляют.*

---

## Ready for Dev (#11)

- Feature #11 (чат с Claude: tool calling и стриминг; backend, ai, priority:high, size:l) и stories #120–#136. G1 и G2 PASS 2027-01-02 — kanban:ready-for-dev. Ветка feature/11-ai-chat (от main после PR #115).
  - Spec: docs/specs/feature-11-ai-chat.md; arch: docs/arch/feature-11-ai-chat.md (ADR-11.1…11.11); DEC-025…DEC-028; story memory — story-11.md.
  - Порядок: #120 → (#121, #122, #126–#132, #135, #136) → (#123, #124, #125, #133, #134). Backend-stories делят `ChatTurnRunner` и `app/ai` — одна ветка подряд.
  - Нужны: миграция `0006` (5 nullable-колонок `messages`), зависимость `anthropic>=2.25,<3`, переменные `AI_*`, `timeout_graceful_shutdown` uvicorn. Добавляет фаза разработки.
  - Стабы: backend/app/ai/*, app/guest/chat.py, app/schemas/guest_chat.py, app/api/guest_chat.py (роутер не подключён), frontend/src/api.
  - Q-1…Q-10 приняты по умолчанию, ждут подтверждения владельца. До пилота владелец решает: уведомление гостей о внешнем ИИ, хранение данных у провайдера, ключ с лимитом расходов.
  - Автотесты — без обращений к API; живые проверки M-1…M-6 — вручную, с ключом.

## In Development (WIP: 0/5)

*(пусто)*

## In Testing (WIP: 0/5)

*(пусто)*

## Ready to Deploy (#12)

- Feature #12 (оформление заказа: идемпотентность и перепроверка цены; backend, frontend, priority:high, size:l) и stories #103–#114. G1 и G2 PASS 2026-12-24, G3, G4 и G5 PASS 2026-12-29 — kanban:ready-to-deploy, qa:passed, security:passed. Ветка feature/12-place-order.
  - Spec: docs/specs/feature-12-place-order.md; arch: docs/arch/feature-12-place-order.md (ADR-12.1…12.7); DEC-021…DEC-023; story memory — story-12.md. Миграций, env и настроек нет.
  - Порядок: #103 → (#104, #105, #109, #110, #111, #113) → (#106, #107, #108, #112, #114).
  - Вопросы владельцу Q-1…Q-5 закрыты 2026-12-29: приняты все рекомендации.
  - Реализация: de8157b…c395b75 (developer), PR #115 (черновик); G4: https://github.com/shakirena/ai-waiter/issues/12#issuecomment-8178334629; security review: https://github.com/shakirena/ai-waiter/issues/12#issuecomment-8178297620 (LOW 2, INFO 4). DEC-024.
  - Известно: test_scaled_worker.py::test_enqueued_task_is_processed_by_worker нестабилен (и до #12) — #118; в прогонах G5 не падал.
  - G5 (b9f938b): 8 db-тестов (E-31, E-4 — обрыв точно на COMMIT, HTTP-гонки E-1 и E-6, E-5, E-13, E-29) и test_guest_body_errors.py. Прогон: unit 1943 passed и 14 xfailed (#117) за 41 с, db 442 passed за 91 с, frontend 170 passed; покрытие `app` 100% строк и ветвей; 8 мутаций блокировок и транзакции пойманы.
  - TC: docs/test-cases/feature-12-place-order.md — 61 TC: авто 56 PASS, TC-103-004 FAIL (#117, до #12, не блокирует), статическая 1 PASS, ручные 3 не выполнены: TC-103-018 и TC-111-004 — G6, TC-104-009 — #13.

## Ready to Deploy (#10)

- Feature #10 (API меню и корзины для гостя; backend, frontend, priority:high, size:l) и stories #88–#101 — kanban:ready-to-deploy, qa:passed, security:passed. G5 PASS 2026-12-24, G1 PASS 2026-11-24, G2 PASS 2026-12-13, G4 PASS 2026-12-16 (https://github.com/shakirena/ai-waiter/issues/10#issuecomment-7760909619), security review PASS 2026-12-16 (https://github.com/shakirena/ai-waiter/issues/10#issuecomment-7760583137). Ветка feature/10-guest-menu-cart, PR #102; коммиты: b5121e9 (анализ, стабы), 45a7b4e (лимиты из `tenants.settings["cart"]`, общий rate-limit HTTP), e7a7172 (сервисы меню и корзины), 96854ae (API `/api/guest/v1`, GZip в `create_app`), f85afcd (клиент frontend), aac9e6b (story memory); doc-sync после G4 — 2026-12-16. Developer: https://github.com/shakirena/ai-waiter/issues/10#issuecomment-7745624736.
  - Spec: docs/specs/feature-10-guest-menu-cart.md; arch: docs/arch/feature-10-guest-menu-cart.md (ADR-10.1…10.6, раздел «Реализация (после G4, 2026-12-16)»); трассировка — docs/traceability.md (раздел #10). Миграций и переменных окружения нет.
  - Код: backend/app/guest/{context,limits,menu,cart,errors}.py, app/schemas/{guest_menu,tenant_settings}.py, app/api/{guest_menu,rate_limits,guest,guest_auth,errors}.py, app/main.py; frontend/src/api/{types,client}.ts. Тесты: backend/tests/test_guest_menu_api.py, test_guest_menu_helpers.py, test_guest_cart_limits.py, test_guest_cart_comment.py, test_import_boundaries.py, tests/db/{guest_menu_data,test_guest_menu,test_guest_cart}.py; frontend/src/api/client.test.ts.
  - Прогон G4: backend 2214 passed, 3 skipped (Redis); frontend lint/typecheck/build OK, vitest 156 passed.
  - Отступления от arch: общий INFO-текст при 429 входа #9 («Запрос отклонён лимитом частоты»); строки из пробелов — отсутствие текста; WARNING для позиций без цены, кроме `search_menu` (отсечение в SQL); правка скрытой позиции без роста qty не меняет `price_at_add`; `DELETE` несуществующей строки обновляет `last_activity_at`.
  - Security LOW: глобальный GZip — латентный BREACH для будущих ручек с секретами в теле (/staff, /integration); чтение меню/корзины без лимита (#26). INFO: лимит корзины на стол (по дизайну); `tags_all`/`exclude_allergens` без `max_length` (учесть в #11); изменился текст INFO-лога отказа входа.
  - Решения владельца 2026-12-16 (DEC-020, c236140): E-30 — `PATCH qty` > `max_qty` всегда 422; переполнение суммы не чинится (TC-96-004); секреты не в теле сжатого ответа.
  - G5 (b7fbf12): 28 новых тестов; backend 2242 passed, 3 skipped (scaled без `REDIS_URL`), покрытие `app` 100% строк и ветвей; frontend 156 passed, строки 100%, ветви 99,23%; наборы CI: unit 1864 passed за 31 с, db 378 passed за 79 с.
  - TC: docs/test-cases/feature-10-guest-menu-cart.md — 68 TC: авто 64 PASS, известное ограничение 1; docs/test-cases/traceability-tc.md (раздел #10).
  - Для G6 (ручные TC): TC-88-008 — замер `GET /menu` на сервере; TC-88-009 — меню и корзина на данных пилота; TC-98-005 — rate-limit корзины в `scaled` (Redis).

## Ready to Deploy (#9)

- Feature #9 (вход гостя по QR-токену, визит, язык; backend, security, priority:high) и stories #75–#86 — security:passed, G5 PASS 2026-11-15 (G1 PASS 2026-11-04, G2 PASS 2026-11-10, G3 PASS 2026-11-13, G4 PASS и security review PASS 2026-11-15 — LOW 2, INFO 3). Ветка feature/9-guest-qr-entry, коммиты: 3f26a19 (backend #75–#83), 0501a87 (README, story memory), 614a347 (frontend #84–#86), 8074528 (doc-sync после G4), 60c0b3e (G5: тесты и TC). Spec: docs/specs/feature-9-guest-qr-entry.md; arch: docs/arch/feature-9-guest-qr-entry.md (раздел «Реализация (после G4, 2026-11-15)», абзац G5). G4 Report: https://github.com/shakirena/ai-waiter/issues/9#issuecomment-6890266233; G5 Report: https://github.com/shakirena/ai-waiter/issues/9#issuecomment-7033891832.
  - Код: backend/app/guest/*, app/api/{guest,guest_auth,errors}.py, app/schemas/guest.py, main.py, core/config.py, .env.example, README; frontend/src/guest/*, src/api/{client,types}.ts, src/pages/GuestPage.tsx, index.html. Тесты: backend/tests/test_guest_*.py, tests/db/test_guest_entry.py; frontend/src/guest/*.test.*, src/api/client.test.ts, src/App.test.tsx.
  - G5 (60c0b3e): tests/db/test_guest_entry.py::test_http_spa_page_does_not_open_visit (E-16); GuestScreen.test.tsx — язык экрана ошибки при сохранённом выборе, describe «GuestScreen: смена токена без перемонтирования»; App.test.tsx — `waitFor` (тест был нестабилен, после исправления 9 прогонов без падений).
  - TC: docs/test-cases/feature-9-guest-qr-entry.md — 57 TC, авто 54 PASS, ручные 3 не выполнены; docs/test-cases/traceability-tc.md (раздел #9).
  - Прогон G5: backend 2014 passed, 3 skipped (scaled без REDIS_URL), покрытие `app` 100% строк и ветвей; набор CI unit 1696 passed за 23 с, db 318 passed за 53 с; frontend 141 passed, строки 100%, ветви 99,19%.
  - Для G6 (ручные TC): TC-75-007 — замер p95 входа ≤ 200 мс (NFR-6); TC-84-004 — вёрстка экрана стола, ошибки и переключателя на 360 px; TC-86-006 — AZ-тексты экрана гостя, носитель языка (AI-6). Также: `GUEST_SESSION_SECRET` на боевом сервере (обязателен в prod и scaled, нужен и CLI `python -m app.menu_sync`); `${GUEST_SESSION_SECRET:?}` в deploy/docker-compose.yml → #30.
  - Отклонения от arch (backend): `clock_timestamp()` при перевыпуске токена; get-or-open одним `UPDATE … RETURNING`; `GuestRoute` (`no-store`, 503 `try_again`, в т. ч. на `OSError`); rate-limit входа до валидации тела; явные `description` в OpenAPI; `close_visit` с `staff_id` при `closed_by != staff` — `ValueError`. Frontend: токен из URL не удаляется; каждый заход — `POST /entry`; 422 → `qr_invalid`; `<meta name="referrer" content="same-origin">`; язык устройства — localStorage `aiw_guest_lang`.
  - Security LOW: токен `/t/{token}` в access-логе и истории браузера (R-2, #32); общий лимит входа на IP Wi-Fi заведения (#13 — сначала `GET /session`; лимит по столу — #26/#22). INFO: широкий перехват `OSError` в `GuestRoute`; `GUEST_COOKIE_SECURE=false` допустим в prod без предупреждения; Q-4/E-20 — принятый риск (#27).
  - Открытые вопросы: язык экрана ошибки входа при сохранённом на устройстве выборе (сейчас язык браузера, буквально по R-Q2; TC-85-006 фиксирует поведение); Q-4/E-20 (повторное включение стола без перевыпуска, TC-80-007) → #27.
  - Рекомендации QA по тестам (не блокируют): логи NFR-3 проверять через `caplog`; автотест `<meta name="referrer">`; границы `GUEST_SESSION_TTL_HOURS`; FR-12 — `GET /session` не трогает `last_activity_at`; 503 на `PUT /session/lang`.
  - Doc-sync после G4 выполнен 2026-11-15 (8074528); doc-sync после G5 — 2026-11-20 (docs/traceability.md, абзац G5 в arch, story memory).

## Ready to Deploy (#73)

- #73 (bug, security, priority:medium, size:s) — `describe_error` раскрывает детали подключения из `DATABASE_URL`. kanban:ready-to-deploy, qa:passed, security:passed. G3 PASS 2026-11-02, G4 PASS 2026-11-04, G5 PASS 2026-11-04. Ветка fix/73-describe-error-mask, draft PR #74. Код: 8be2d01 (реализация в backend/app/db/session.py, docstring health.py, menu_sync/__main__.py; тесты test_db_session.py, test_health.py, test_demo_data.py, test_seed.py, db/test_seed.py), a2688fd (маскирование по объединённым участкам — security LOW: обрывки пароля/IP), 0c0ac1c (сборка копии без пароля за O(n) — security LOW). Spec: docs/specs/feature-73-describe-error-mask.md; arch: docs/arch/feature-73-describe-error-mask.md (раздел «Реализация»).
  - Прогон: unit 1494 passed; полный pytest 1780 passed, 3 skipped (Redis); db 286 passed; покрытие app/db/session.py 100% строк.
  - Принятые остаточные риски: значения, слитые с буквами (`waiterdb`, `adminmin` при пароле `min` → `ad******`), порт по умолчанию, CNAME, IPv4 с ведущими нулями.
  - Doc-sync после G4 выполнен 2026-11-04 (7ffa804): документы #60 (NFR-1, E-6, Security, TC-60-006, TC-60-010), traceability.
  - G5 (2026-11-04): TC docs/test-cases/feature-73-describe-error-mask.md — 16 TC, PASS 16 (ручной TC-73-016); unit 1496 passed, db 286 passed локально; покрытие session.py 100% строк и ветвей; TC-60-006 и шаг 7 TC-60-010 перепрогнаны — PASS. Коммиты G5: cd8277d (тесты ветвей, перепрогон TC-60), e86675c (TC, трассировка, проверка хоста в test_menu_sync_cli.py), 0aa942b.
  - Деплой (G6) не планируется.

## Ready to Deploy (#71)

- #71 (выделено из #60: `/health/ready` 503 в prod при демо-заведении, AC-2) — kanban:ready-to-deploy, qa:passed, security:passed, G5 PASS 2026-10-29 (G4 PASS 2026-10-29), size:s. Код: коммит c2332c2 (backend/app/api/demo_data.py, deps.py, health.py, main.py; docstring app/seed/guard.py), security review — 1725f49, тесты G5 — 92affd0 (db/test_health_db.py: E-3, E-9); ветка feature/60-demo-seed-guard, PR #72. TC: docs/test-cases/feature-71-demo-data-readiness.md (14 TC, PASS 13; ручной TC-71-014 не выполнен). Прогон: unit 1448 passed, db 286 passed; покрытие demo_data.py, health.py, deps.py, main.py — 100% строк и ветвей. Spec: docs/specs/feature-60-demo-data-guard.md (AC-2, FR-3, FR-4, NFR-1…NFR-6, E-3, E-4, E-7…E-10); arch: docs/arch/feature-60-demo-data-guard.md («Реализация #71»). Doc-sync после G5 выполнен 2026-11-01.
  - Для G6: ручной TC-71-014 (prod на Windows, `single`: WARNING о демо в логе при старте — после «Приложение запущено», `/health/ready` 503, удаление демо → 200 + INFO); пункт чек-листа «APP_ENV=prod на боевом сервере»; Linux — по CI PR #72.
  - `_check` больше не пишет traceback (закрыт INFO security review #60): БД — `describe_error`, Redis — имена классов.
  - Security LOW: публичный `/health/ready` без rate-limit, в prod два соединения на запрос — закрыть путь в Caddy или `RateLimiter` отдельной задачей. INFO: маскирование host/user — #73.
  - Рекомендация для анализа #9 (комментарий в issue): в prod отклонять вход по токенам демо-заведения.

## Ready to Deploy (#60)

- #60 (сид не загружает демо в базу с другими заведениями, AC-1) — kanban:ready-to-deploy, qa:passed, security:passed, G5 PASS 2026-10-28 (G3, G4 PASS, security review 2026-10-26). Код: коммит 4ff4749 (backend/app/seed/guard.py, `__main__`.py, `__init__`.py, README), тесты G5 — коммит 7d3e0dd; ветка feature/60-demo-seed-guard, PR #72. TC: docs/test-cases/feature-60-demo-seed-guard.md (10 TC, PASS 10, ручной 1 — TC-60-010). Прогон: 1692 passed, 3 skipped (Redis), покрытие `app/seed` 100%, `app` 99% (непокрыт только app/api/demo_data.py — заглушка #71). Doc-sync после G5 выполнен 2026-10-28 (docs/traceability.md, раздел «Реализация #60» в arch).
  - Для G6: пункт чек-листа «APP_ENV=prod на боевом сервере»; Linux — по CI PR #72.
  - Security LOW (существует с #7): `Database.describe_error` маскирует только пароль; хост/порт/пользователь из текста ошибки драйвера могут попасть в stderr сида (код 1) — расходится с буквой NFR-1 spec («хоста или порта»). Ограничение зафиксировано в spec NFR-1, arch (Security) и TC-60-006; исправление — отдельная задача на `describe_error`.

## Ready to Deploy (группа feature #8: импорт меню из CSV/XLSX)

#61, #62, #63, #64, #65, #66, #67 — kanban:ready-to-deploy, qa:passed, security:passed (G5 PASS 2026-10-19). Код: ветка feature/8-menu-import, PR #69 (в main не влит); код выгрузки #67 — в репозитории кассы (ветка feature/67-ai-export-menu). Spec: docs/specs/feature-8-menu-import.md; arch: docs/arch/feature-8-menu-import.md. TC: docs/test-cases/feature-61…67-*.md (67 TC: PASS 66, из них ручных 9; не выполнен 1 — TC-62-010). Финальный прогон: 1669 passed, 3 skipped (Redis), покрытие `app` 100%, 81,5 с. Doc-sync после тестирования выполнен 2026-10-20 (docs/traceability.md, список файлов и тестов в docs/arch/feature-8-menu-import.md).
Для G6: замер NFR-5 на сервере пилота — TC-62-010 (2 000 позиций не дольше 10 с, Windows Server 2019, `single`); ревизия 0005 (`menu_sync_runs`) — `alembic upgrade head`. Метка родительской feature #8 на G5 не менялась.

## Backlog

- #70 (bug, #63/#66, NFR-8 spec #8) — итог синхронизации меню не пишется в структурированный лог; фиксируется только строкой `menu_sync_runs`. Не блокирует G5.

## Ready to Deploy (группа feature #6)

#37, #38, #39, #40, #41, #42, #43, #44, #45 — kanban:ready-to-deploy, qa:passed, security:passed (G5 PASS 2026-10-02). Код: ветка feature/6-project-scaffold (PR #47 в chore/feature-6-design). Ручные проверки для G6: TC-43-003 (запуск compose на Linux с доменом), TC-41-006 (вёрстка 360 px), TC-45-001 шаги 1-4 (чистая машина).

## Done

- Feature #7 (модель данных v1, #48–#54, #56) — PR #57 влит в main, issue #7 закрыт (kanban:done). Дефект #58 исправлен (PR #59). Остаётся ручная проверка TC-53-006 (AZ-названия, носитель языка) до показа демо заведению.
