# Story #11: Чат с Claude — tool calling и стриминг (stories #120…#136)

*Каждый агент дописывает свой раздел — не перезаписывает чужие.*

**Spec:** docs/specs/feature-11-ai-chat.md · **Arch:** docs/arch/feature-11-ai-chat.md (ADR-11.x)

---

## 📋 Задача (analyst)

**AC:** 17 stories, по одному G/W/T; FR-n ↔ AC-n ↔ story #(119+n). Ключевые:
- #120 — Given открытый визит и настроенный чат When `POST /api/guest/v1/chat/messages` `{message_id, text}` Then поток `start` → `status` → `delta`… → `done`, в `messages` — вопрос, ответ, токены, стоимость. Входят миграция `0006` (включая `messages.stop_reason`), зависимость `anthropic`, `AI_*`, `ChatTurnRunner`, `msg_max_chars`, `msg_per_table_hour`.
- #122 — Given меню с тегами When «без мяса до 20 манат» Then модель получает только подходящие блюда, промежуточный текст убран `reset`.
- #123 — Given `allergens_verified = false` When вопрос об орехах Then модель получает `unknown`/`null`, а не пустой список.
- #124 — Given корзина When «добавь две долмы» Then после COMMIT событие `cart`, та же корзина в `GET /cart`.
- #126 — Given ответ сохранён, `done` потерян When повтор `message_id` Then воспроизведение без модели и без второго добавления.
- #128 — Given ответ начат When связь оборвалась Then ход завершён и сохранён.
- #121 `chat_unavailable`, #125 `sent: false` + `hint`, #127 `chat_busy`, #129 история (`message_id` у сообщений гостя, просроченный ход — `chat_interrupted`), #130 `chat_failed`, #131 предел сообщений, #132 бюджет визита, #133 предел шагов, #134 prompt injection, #135 кэш и стоимость, #136 `sendChatMessage()`.

**Роли:** гость (сессия #9, любой телефон стола); ИИ-официант — функции меню и корзины, отправить заказ не может; владелец платформы — ключ, модель, бюджет; официант в #11 не уведомляется.

**Ограничения (вне scope):** экран чата и `guest.cart_changed` — #13; выбор модели — #15; вызов официанта и AI-4 — #22; обезличивание — #23; отзывы — #25; лимит по IP и суточный бюджет — #26; ввод аллергенов — #28; правила бота и просмотр диалогов — #29; метрики — #32.

**Зависимости:** #10 (влит), #12, #9, #7. Внутри: #120 → все; #122 → #123, #124, #125, #133, #134.

**Вопросы (приняты по умолчанию, ждут подтверждения владельца):** Q-1 диалог общий на стол; Q-2 занято → 409 без очереди; Q-3 обрыв не отменяет ответ; Q-4 `claude-sonnet-5`, thinking выключен; Q-5 бюджет визита 0.50 USD; Q-6 три лимита ТЗ 3.4 уже в #11; Q-7 `call_waiter`/`request_review` с `sent: false`; Q-8 `get_menu` без категории — только категории; Q-9 `guest.cart_changed` — в #13; Q-10 прошлые результаты функций в историю не идут.

**До пилота решает владелец:** уведомление гостей о внешнем сервисе ИИ и условия хранения данных; ключ API с лимитом расходов в Console.

**Требование к #13:** после `replayed: true` или обрыва потока перечитать корзину; `cart` и `hint` при повторе не приходят.

**Тестирование:** автотесты — с подставной моделью, без сети; живые ответы — ручные проверки M-1…M-6 spec.

---

## 🏗️ Архитектура (architect)

**Arch:** docs/arch/feature-11-ai-chat.md (ADR-11.1…11.11). **Решения:** DEC-025 (ход в `messages`), DEC-026 (поток не держит соединение), DEC-027 (`ChatModel`, границы `anthropic`), DEC-028 (функции и промпт).

**Миграция `0006_chat_turns`:** nullable-колонки `messages`: `client_message_id`, `turn_status`, `turn_expires_at`, `turn_error`, `stop_reason`; 4 CHECK, 2 частичных UNIQUE. Признак хода — `turn_status IS NOT NULL`. Точный DDL и downgrade — в arch, проверены на PostgreSQL 16 во временной таблице; ревизии Alembic ещё нет.

**Ход:** T1 `begin_turn` (под `lock_open_visit`) → `ChatTurnRunner.start` → `session.close()` → [модель без соединения → `save_step` → функции, каждая в своей сессии → `save_tool_results`] × до 6 → `finish_turn` или `fail_turn` → `done` или `error`.

**Developer, по порядку:**
1. AC-1: зависимость `anthropic`, миграция, `Settings`, `chat_limits`, `app/guest/chat.py`, `pricing`, `prompt`, `history`, `AnthropicChatModel`, `ChatTurnRunner`, роутер; runner — в lifespan `app/main.py`, `stop()` до `stop_container`. Роутер подключать последним шагом.
2. AC-2: без ключа SDK не импортируется, `available = false`, `GET` работает.
3. AC-3, AC-4, AC-5, AC-6, AC-14, AC-15: `tools.py`; `TOOL_SPECS` готовы, нужны `execute_tool` и `menu.list_allergens`, `menu.list_tags`.
4. AC-7…AC-13, AC-16; AC-17 — `frontend/src/api/client.ts`.

**Легко ошибиться:**
- забыть `await session.close()` в роутере — соединение занято весь поток (тест с пулом из одного соединения);
- выполнить функции до `save_step` — теряются проверка аренды и признак «корзина могла измениться»;
- держать сессию хода во время мутации корзины — взаимная блокировка;
- писать `created_at` через `now()` — нарушается порядок диалога;
- потерять расход при закрытом визите: `save_step` и `fail_turn` работают и для него;
- выполнить `tool_use` при `max_tokens` или `refusal` — аргументы могли обрезаться;
- не задать uvicorn `timeout_graceful_shutdown` в `app/__main__.py`, `deploy/Dockerfile`, `deploy/docker-compose.yml`;
- объявить `AI_PRICES` словарём: битый JSON даст `SettingsError` вместо `ConfigError`;
- записать в лог текст гостя, аргументы функции или текст исключения SDK.

**Требования к другим задачам:** #13 — `message_id`, перечитывание корзины, UUID в `Event`, `guest.cart_changed`; #15 — модели и стоимость; #22, #25 — обработчики вместо `sent: false`; #23 — ход по `turn_status`; #26 — IP, одновременные ходы, суточный бюджет.
