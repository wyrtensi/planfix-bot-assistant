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

## Документация

- Архитектурный дизайн: `docs/architecture.md`
- Настройка кнопок и сценариев Планфикса: `docs/planfix-buttons-guide.md`
- Эталонный слепок Planfix API: `planfix-snapshot/SNAPSHOT-MANIFEST.md`
