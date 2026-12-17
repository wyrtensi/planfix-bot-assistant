# planfix-bot-assistant

Сервис управления клиентскими Telegram-супергруппами и топиками для Планфикса по **Архитектуре 2** (прямой вебхук `Telegram <-> Планфикс`, без прокси в разрыве переписки), с встроенной поддержкой отдельного режима работы с официальным `@planfix_bot` и опциональным ботом-пропуском для привязки `telegramId` клиентов без `@username`.

## Архитектурные режимы

1. **`integration.mode: own_bot` (Архитектура 2, по умолчанию)**
   - Ваш собственный бот подключён в штатную интеграцию Telegram в Планфиксе.
   - Вебхук Telegram указывает напрямую в `https://<account>.planfix.com/endpoints/telegram?botId=<id>` — падение нашего сервера не останавливает клиентскую переписку и не создаёт дублей комментариев.
   - `telegram-assistant` (MTProto) вызывается только 1 раз на клиента (создать супергруппу-форум и добавить пул админов + бота).
   - Топики, `#General`, инвайты, модерация, массовый оффбординг уволенных менеджеров идут по официальному Telegram Bot API.
   - Привязка нового топика к подзадаче `Chat` выполняется тихим HTTP-запросом `/task <chat_task_id>` прямо в `/endpoints/telegram?botId=<id>` (без MTProto и без постинга `/task` в чат).

2. **`integration.mode: official_planfix_bot` (отдельный режим с официальным `@planfix_bot`)**
   - Поддерживается как глобально (`config.yml`), так и на уровне конкретной группы (`binding_mode: official_planfix_bot`) для плавной миграции.
   - Привязка `/task <chat_task_id>` делегируется в `telegram-assistant` через HTTP-мост (`clients/telegram_assistant.py`).
   - При `use_helper_bot_in_official_mode: true` создание/закрытие топиков и инвайты по-прежнему идут через Bot API; при `false` делегируются в `telegram-assistant`.
   - `sync-webhook` заблокирован в этом режиме (`HTTP 409 UnsupportedModeError`).

3. **Опциональный бот-пропуск (`onboarding_bot.enabled: true`, работает в обоих режимах)**
   - Отдельный бот с собственным токеном и HTTPS-вебхуком (`/webhook/onboarding-bot`), не встающий в разрыв переписки.
   - Поддерживает стратегии `dm_start` (`t.me/<JoinBot>?start=<token>`) и `join_request` (`creates_join_request=True` -> запись `telegramId` -> `approveChatJoinRequest` -> отзыв ссылки).
   - Поддерживает 3 режима выбора контакта: `explicit_contact` (явный `contact_id`), `single_linked` (единственный контакт физлица на Лиде `lead_task_id`) и `single_linked_or_create` (подставить в единственный либо создать и привязать к Лиду, не перезатирая компанию-контрагента).
   - Поддерживает адаптивную сверку телефона `phone_check_mode: off | if_available | required` и локализацию сообщений (`ru` по умолчанию / `en`, плюс кастомные тексты в `onboarding_bot.messages`).
   - Предохранители CRM: никогда не привязывает сотрудника ПФ, не перепривязывает занятый `telegramId`, не перезаписывает уже заполненный другой `telegramId`, не гадает при 2+ контактах на Лиде и не уходит в цикл ретраев при удалённых контактах/задачах (при конфликте шлёт алерт).

## Быстрый старт

```bash
uv sync --extra dev
cp config.example.yml config.yml
# Заполните токены через переменные окружения PFBOT_*
uv run pfbot mode sync-webhook --config config.yml
uv run pfbot serve --config config.yml
```

## Эксплуатация и обслуживание

- Массовая регистрация клиентских групп: `POST /api/v1/groups/register-batch` (до 500 записей с изоляцией ошибок зеркалирования в справочник) или CLI `pfbot groups register-batch --file groups.json --config config.yml`.
- Создание супергруппы через `telegram-assistant` (`POST /api/v1/groups/create-via-assistant`): немедленно сохраняет `telegram_chat_id` до добавления бота/привязки `#General`, а при `429` по умолчанию (`queue_if_rate_limited: true`) ставит задачу в долговечную SQLite-очередь и возвращает `HTTP 202 Accepted` (мониторинг: `GET /api/v1/groups/jobs`, `GET /api/v1/groups/jobs/{job_id}`, фоновый интервал `integration.group_queue_poll_interval_sec`). При `queue_if_rate_limited: false` пробрасывает `429` / `503` (включая `account_quarantined`) с заголовком `Retry-After`.
- Отдельная одноразовая ссылка для подключения сотрудника в клиентскую группу: `POST /api/v1/invites/employee` или CLI `pfbot invites create-employee`.
- Очистка меню slash-команд бота в Telegram (`deleteMyCommands` для default, групп и админов): выполняется автоматически при `sync-webhook` (`integration.clear_bot_commands_on_sync: true`, по умолчанию) или вручную через `POST /api/v1/mode/clear-bot-commands` / `pfbot mode clear-bot-commands`. Это убирает подсказки `/` в интерфейсе Telegram, чтобы менеджеры пользовались кнопками Планфикса, при этом прямой вебхук Планфикса по-прежнему обрабатывает вручную введённый `/endtask` от привязанных сотрудников.
- Проверка дрифта вебхука Telegram: `POST /api/v1/mode/check-drift` (`{"auto_heal": true}`) или `pfbot mode check-drift --auto-heal --config config.yml`, либо фоновый интервал `integration.webhook_monitor_interval_sec`.
- Очистка устаревших токенов онбординга и `processed_onboarding_updates`: `POST /api/v1/maintenance/cleanup` или `pfbot mode cleanup --retention-days 30 --config config.yml`, либо фоновый интервал `storage.cleanup_interval_hours`.
- Безопасные ретраи Planfix REST (`planfix.max_retries`): автоматически повторяются только `GET`, `*/list` и запросы с `Idempotency-Key` (на `429` с учётом `Retry-After` до 30 с, `502`/`503`/`504`, `ConnectError`/`ConnectTimeout`); неидемпотентные мутации и `/endpoints/telegram` никогда не ретраятся.
- Примеры HTTPS reverse proxy и бэкапа SQLite: `deploy/Caddyfile.example`, `deploy/nginx.conf.example`, `scripts/backup-sqlite.sh`.

## Проверки и тесты

```bash
uv run pytest
uv run ruff check src tests
uv run ruff format --check src tests
```

## Где взять каждый токен и ID

| Параметр / Env | Откуда брать |
|---|---|
| `PFBOT_TELEGRAM__BOT_TOKEN` | Создать основного бота в `@BotFather` (`/newbot`) и подключить его в Планфиксе: **Управление аккаунтом -> Интеграции -> Мессенджеры -> Telegram -> Добавить бота**. |
| `PFBOT_ONBOARDING_BOT__BOT_TOKEN` | Опционально: создать отдельного бота-пропуска в `@BotFather` (если включаете `onboarding_bot.enabled: true`). Подключать его в Планфикс не нужно. |
| `planfix.account_base_url` | URL вашего аккаунта вида `https://<account>.planfix.com` (без `/rest`). |
| `PFBOT_PLANFIX__REST_TOKEN` | Планфикс -> **Управление аккаунтом -> Доступ к API -> REST API -> Создать токен**. Обязательно включить scope `SYSTEM_SETTINGS` (для `POST /rest/integration/telegram/bots/{id}/webhook`), плюс права на задачи/контакты/пользователей/справочники. |
| `PFBOT_PLANFIX__WEBHOOK_SECRET_TOKEN` | Сгенерировать случайную строку 32–256 символов `[A-Za-z0-9_-]` (`python -c "import secrets; print(secrets.token_urlsafe(32))"`). Команда `pfbot mode sync-webhook` сама запишет её в Планфикс и синхронно вызовет Telegram `setWebhook`. |
| `planfix.service_employee_telegram_id` | Привязать 1 служебного сотрудника Планфикса (с английским именем) в **Профиль -> Подписки и уведомления -> Telegram -> Подписаться**. Его числовой TG ID получить через `@userinfobot` или `telegram-assistant whoami`. |
| `PFBOT_HTTP__BEARER_TOKEN` | Сгенерировать случайный секрет и передавать его в заголовке `Authorization: Bearer ...` из кнопок/сценариев Планфикса. |
| `PFBOT_ONBOARDING_BOT__WEBHOOK_SECRET_TOKEN` | Сгенерировать случайную строку `[A-Za-z0-9_-]`; после деплоя с HTTPS выполнить `pfbot onboarding sync-webhook --config config.yml`. |
| `telegram_assistant.base_url`, `PFBOT_TELEGRAM_ASSISTANT__BEARER_TOKEN`, `account_id` | Адрес и `http_api.auth_token` запущенного HTTP API `telegram-assistant` (`http://127.0.0.1:8085`, таймаут по умолчанию `telegram_assistant.timeout_sec: 60.0` с и проброс `429 Retry-After`), плюс имя аккаунта (`X-Telegram-Account`) для мультиаккаунта. |
| `planfix.directory_id`, `audit_datatag_id`, `onboarding_bot.new_contact_template_id` | Опционально (`0` = выключено). ID берутся в Web UI Планфикса или через `POST /rest/directory/list`, `POST /rest/datatag/list`, `GET /rest/contact/templates`. |

## Документация и ссылки

- Архитектурный дизайн: `docs/architecture.md`
- Настройка Планфикса, кнопок, сценариев и пост-деплой smoke-тест: `docs/planfix-buttons-guide.md`
- Шаблон конфигурации: `config.example.yml`
- Эталонный слепок Planfix API: `planfix-snapshot/SNAPSHOT-MANIFEST.md` и `planfix-snapshot/telegram-integration/live-verified-contracts.json`
- MTProto-сервис создания супергрупп (`telegram-assistant`): https://github.com/popstas/telegram-assistant (расширенная версия v1.0.0: https://github.com/popstas/telegram-assistant/pull/31)
- Официальная документация Planfix REST API v2: https://help.planfix.com/restapidocs/
- Официальная документация Telegram Bot API: https://core.telegram.org/bots/api
