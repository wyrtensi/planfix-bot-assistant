# Настройка Планфикса под `planfix-bot-assistant` (Архитектура 2 и `@planfix_bot`)

## 1. Подготовка своего бота в Планфиксе (режим `own_bot`, Архитектура 2)

1. В настройках Планфикса откройте **Управление аккаунтом -> Интеграции -> Мессенджеры -> Telegram -> Добавить бота** и укажите токен вашего бота из `@BotFather`.
2. Обязательно проверьте настройки карточки бота в Планфиксе:
   - **Template for creating new contacts:** выберите шаблон **обычного контакта (физлица)**, а не компании.
   - **Automatically create task when launching bot:** ВЫКЛ.
   - **Automatically create task when bot is added to group:** ВЫКЛ.
   - **Send messages on behalf of another user:** ВКЛ.
3. Привяжите одного служебного сотрудника Планфикса (с английским именем профиля) к его Telegram в **Профиль -> Подписки и уведомления -> Telegram** и укажите его числовой `telegram_id` в `planfix.service_employee_telegram_id`.
4. Один раз синхронизируйте `secretToken` и прямой вебхук Telegram -> Планфикс:

```bash
pfbot mode sync-webhook --config config.yml
pfbot mode status --config config.yml
```

По умолчанию (`integration.clear_bot_commands_on_sync: true`) `sync-webhook` также вызывает Telegram `deleteMyCommands` для областей `default`, `all_group_chats` и `all_chat_administrators`. Это скрывает меню `/` команд в Telegram-чатах, чтобы менеджеры пользовались кнопками в Планфиксе, но не мешает прямому вебхуку Планфикса обрабатывать вручную введённый `/endtask` от привязанных сотрудников. Очистить меню команд отдельно можно через `POST /api/v1/mode/clear-bot-commands` или `pfbot mode clear-bot-commands --config config.yml`.

5. Минимальные права бота-админа в клиентских супергруппах (проверяйте через `GET /api/v1/groups/{chat_id}/bot-rights`):
   - `is_anonymous: false`
   - `can_manage_topics: true`
   - `can_invite_users: true`
   - `can_restrict_members: true`
   - `can_delete_messages: false`
   - `can_promote_members: false`

---

## 2. HTTP-запросы в кнопках и сценариях Планфикса

Общие заголовки для всех запросов `/api/v1/*`:
- `Content-Type: application/json`
- `Authorization: Bearer <PFBOT_HTTP__BEARER_TOKEN>`

### Создать топик услуги и тихо привязать его к подзадаче `Chat`

```json
POST https://<host>/api/v1/topics
{
  "telegram_chat_id": -1001234567890,
  "topic_name": "Научная статья 1",
  "chat_task_id": 67890,
  "parent_task_id": 12345,
  "external_ref": "chat:67890"
}
```

- Повторный вызов с тем же `external_ref` идемпотентен (`"replayed": true`, дубль топика не создаётся).
- Если Planfix `/endpoints/telegram` ответил таймаутом, сервис вернёт `HTTP 200` с `telegram_topic_id`, `status: "bind_uncertain"`, `bound: false`, чтобы сценарий Планфикса не потерял ID топика. Допривязка: `POST /api/v1/topics/{topic_id}/bind`.
- Для агентских топиков без синхронизации с Планфиксом передайте `"bind_planfix": false`.

### Закрыть / переоткрыть / переименовать / удалить топик и управлять `#General`

```json
POST https://<host>/api/v1/topics/42/close
{ "telegram_chat_id": -1001234567890, "reason": "task closed" }

POST https://<host>/api/v1/topics/42/reopen
{ "telegram_chat_id": -1001234567890 }

POST https://<host>/api/v1/topics/42/edit
{ "telegram_chat_id": -1001234567890, "name": "Публикация Forbes" }

POST https://<host>/api/v1/topics/42/delete
{ "telegram_chat_id": -1001234567890 }

POST https://<host>/api/v1/topics/general/bind
{ "telegram_chat_id": -1001234567890, "chat_task_id": 39 }

POST https://<host>/api/v1/topics/general/hide
{ "telegram_chat_id": -1001234567890 }
```

- Для `#General` доступны действия `edit` (передать `name`), `close`, `reopen`, `hide`, `unhide` (`POST /api/v1/topics/general/{action}`).

### Выпустить одноразовую ссылку-приглашение (`member_limit=1`)

```json
POST https://<host>/api/v1/invites
{
  "telegram_chat_id": -1001234567890,
  "name": "client:10",
  "member_limit": 1,
  "contact_id": 10,
  "role": "client"
}
```

### Выпустить ссылку-приглашение для сотрудника (`POST /api/v1/invites/employee`)

```json
POST https://<host>/api/v1/invites/employee
{
  "telegram_chat_id": -1001234567890,
  "employee_user_id": 5550001,
  "expire_seconds": 86400,
  "member_limit": 1,
  "lead_task_id": 36
}
```

- Выпускает прямую ссылку (`creates_join_request: false`, `role: "employee"`, имя вида `employee:<employee_user_id>` при `employee_user_id >= 1`, либо `employee:<employee_name>` если `employee_user_id` не передан) со сроком действия `expire_seconds` (по умолчанию `86400` с).
- Аналог через CLI: `pfbot invites create-employee --chat-id -1001234567890 --employee-user-id 5550001 --config config.yml`.

### Убрать уволенного менеджера из всех клиентских групп и модерировать группу

```json
POST https://<host>/api/v1/groups/offboard-user
{ "user_id": 5550001, "unban_after": true }

POST https://<host>/api/v1/groups/-1001234567890/info
{ "title": "Новый заголовок", "description": "Описание" }

POST https://<host>/api/v1/groups/-1001234567890/permissions
{ "permissions": { "can_send_messages": true, "can_pin_messages": false } }

POST https://<host>/api/v1/groups/-1001234567890/members/ban
{ "user_id": 5550002, "revoke_messages": false }
```

### Отправка, правка, закрепление, реакции и удаление сообщений от бота

```json
POST https://<host>/api/v1/messages/send
{
  "telegram_chat_id": -1001234567890,
  "message_thread_id": 42,
  "text": "Служебное уведомление",
  "protect_content": true
}

POST https://<host>/api/v1/messages/edit
{ "telegram_chat_id": -1001234567890, "message_id": 101, "text": "Обновлённый текст" }

POST https://<host>/api/v1/messages/pin
{ "telegram_chat_id": -1001234567890, "message_id": 101, "disable_notification": true }

POST https://<host>/api/v1/messages/unpin
{ "telegram_chat_id": -1001234567890, "message_id": 101 }

POST https://<host>/api/v1/messages/reaction
{ "telegram_chat_id": -1001234567890, "message_id": 101, "reaction": [{"type": "custom_emoji", "custom_emoji_id": "5368324170671202286"}] }

POST https://<host>/api/v1/messages/delete
{ "telegram_chat_id": -1001234567890, "message_id": 101 }
```

### Пакетная регистрация клиентских супергрупп (до 500 за запрос)

```json
POST https://<host>/api/v1/groups/register-batch
{
  "groups": [
    {
      "telegram_chat_id": -1001234567890,
      "title": "Client A",
      "lead_task_id": 101,
      "sync_directory": true
    },
    {
      "telegram_chat_id": -1001234567891,
      "title": "Client B",
      "lead_task_id": 102,
      "sync_directory": true
    }
  ]
}
```

- Ошибка зеркалирования в справочник Планфикса на одной записи изолируется в поле `failed` и не прерывает регистрацию остальных групп.
- Аналог через CLI: `pfbot groups register-batch --file groups.json --config config.yml` (принимает JSON-массив `[...]` или объект `{"groups": [...]}`).

### Проверка дрифта вебхука, очистка меню команд и SQLite

```json
POST https://<host>/api/v1/mode/check-drift
{ "auto_heal": true }

POST https://<host>/api/v1/mode/clear-bot-commands

POST https://<host>/api/v1/maintenance/cleanup
{ "retention_days": 30 }
```

- В режиме `own_bot` `check-drift` сверяет `getWebhookInfo` с ожидаемым URL Планфикса, шлёт алерт при расхождении или `last_error_message` и при `auto_heal: true` автоматически пересинхронизирует вебхук. В режиме `official_planfix_bot` возвращает `{"skipped": true, "reason": "official_planfix_bot"}`.
- `POST /api/v1/mode/clear-bot-commands` (`pfbot mode clear-bot-commands --config config.yml`) принудительно очищает меню `/` команд через `deleteMyCommands` для областей `default`, `all_group_chats` и `all_chat_administrators`: меню команд в интерфейсе Telegram скрыто (менеджеры используют кнопки Планфикса), а прямой вебхук Планфикса продолжает обрабатывать вручную набранный `/endtask` от привязанных сотрудников.
- Аналоги через CLI: `pfbot mode check-drift --auto-heal --config config.yml`, `pfbot mode clear-bot-commands --config config.yml` и `pfbot mode cleanup --retention-days 30 --config config.yml`.
- Для регулярных запусков без внешнего cron можно задать `integration.webhook_monitor_interval_sec > 0` и `storage.cleanup_interval_hours > 0` в `config.yml`.
- Для резервного копирования SQLite (WAL-safe) используйте `scripts/backup-sqlite.sh`; примеры reverse proxy с HTTPS лежат в `deploy/Caddyfile.example` и `deploy/nginx.conf.example`.

---

## 3. Отдельный режим с официальным `@planfix_bot` и мост к `telegram-assistant`

- Мост `clients/telegram_assistant.py` работает с реальным HTTP API `telegram-assistant` (`/telegram/groups`, `/telegram/topics`, `/telegram/topics/{id}/close`, `/telegram/messages` с `telegram_topic_id`, `/telegram/bots/add`). При `account_id` в конфиге пробрасывает заголовок `X-Telegram-Account`.
- Создать группу через `telegram-assistant` и сразу добавить нашего бота админом с минимальными правами:
  ```json
  POST https://<host>/api/v1/groups/create-via-assistant
  {
    "title": "Client Chat",
    "lead_task_id": 36,
    "general_chat_task_id": 39,
    "folder_name": "Clients",
    "add_bot_as_admin": true
  }
  ```
  (Если `folder_name` не передан, клиент автоматически передаст `skip_folder: true`.)
- Глобально для `@planfix_bot`: задайте в `config.yml`:
  ```yaml
  integration:
    mode: official_planfix_bot
    use_helper_bot_in_official_mode: true
  telegram_assistant:
    enabled: true
    base_url: http://127.0.0.1:8085
    timeout_sec: 60.0
  ```
- По умолчанию `telegram_assistant.timeout_sec` равен `60.0` с (операции MTProto вроде создания супергрупп могут занимать больше 30 с).
- **Очередь создания супергрупп при `429` (`queue_if_rate_limited: true`, по умолчанию):**
  - При `429` от `telegram-assistant` сервис ставит задачу в долговечную SQLite-очередь и возвращает **`HTTP 202 Accepted`**:
    ```json
    {
      "queued": true,
      "job_id": "grp_a1b2c3d4e5f6",
      "status": "queued",
      "external_ref": "36",
      "retry_after_seconds": 60,
      "scheduled_for": "2026-12-17T20:00:00+00:00",
      "telegram_chat_id": null
    }
    ```
  - Повторный запрос с тем же `external_ref` (или `lead_task_id`, если `external_ref` не задан) идемпотентен и не создаёт дубль группы: пока задача в очереди — вернёт `202`, после завершения — `200` с `"replayed": true`.
  - Фоновый воркер (`integration.group_queue_poll_interval_sec: 5.0`) последовательно довыполняет отложенные задачи (включая частичные сбои после создания чата без дублирования группы), при `notify_lead_on_complete: true` оставляет комментарий в задаче Лида и шлёт событие `group_created_from_queue`.
  - Проверить очередь и статус задачи: `GET /api/v1/groups/jobs` (опциональный фильтр `?status=queued|running|completed|failed`) и `GET /api/v1/groups/jobs/{job_id}`.
  - Если передать `"queue_if_rate_limited": false`, `429` (и `503 account_quarantined`) от `telegram-assistant` пробрасываются синхронно с исходным HTTP-кодом, `"error"` и заголовком `Retry-After` (при наличии).
- Или точечно на отдельные группы (смешанный переходный период): регистрируйте старую группу с `"binding_mode": "official_planfix_bot"`, а новые — с `"binding_mode": "own_bot_http"`.
- В режиме `official_planfix_bot` вызов `POST /api/v1/topics` автоматически делегирует отправку `/task <chat_task_id>` в `telegram-assistant`.

---

## 4. Опциональный бот-пропуск (для клиентов без `@username`)

Работает одинаково в обоих режимах (`own_bot` и `official_planfix_bot`), не встаёт в разрыв переписки. **Требует публичный HTTPS URL** (`https://<host>/webhook/onboarding-bot`) через reverse proxy (Caddy/Nginx), так как Telegram доставляет вебхуки только по HTTPS.

### Вариант 1: явный контакт (`explicit_contact`, по умолчанию при передаче `contact_id`)

```json
POST https://<host>/api/v1/onboarding/links
{
  "telegram_chat_id": -1001234567890,
  "contact_id": 10,
  "lead_task_id": 36,
  "phone_check_mode": "if_available",
  "lang": "ru",
  "expected_phone": "+15550101234"
}
```

### Вариант 2: единственный контакт физлица на Лиде (`single_linked`)

```json
POST https://<host>/api/v1/onboarding/links
{
  "telegram_chat_id": -1001234567890,
  "lead_task_id": 36,
  "contact_mode": "single_linked",
  "phone_check_mode": "if_available",
  "lang": "ru"
}
```

### Вариант 3: единственный контакт на Лиде или создание нового (`single_linked_or_create`)

```json
POST https://<host>/api/v1/onboarding/links
{
  "telegram_chat_id": -1001234567890,
  "lead_task_id": 36,
  "contact_mode": "single_linked_or_create",
  "phone_check_mode": "if_available",
  "lang": "ru"
}
```

- Если на Лиде 1 активный контакт физлица — запишет `telegramId` в него.
- Если 0 контактов физлиц — создаст новый контакт физлица (с `template: new_contact_template_id`, если задан) и привяжет его к Лиду (`counterparty`, а если в `counterparty` уже стоит компания — добавит в `participants`, не затирая компанию).
- Если 2+ контакта физлиц — откажет с конфликтом `multiple_linked_contacts` и отправит алерт менеджеру.
- `phone_check_mode: "if_available"` запросит `request_contact` только если у контакта есть телефон (или передан `expected_phone`), а для клиентов без телефона пропустит шаг без ошибки.
- `lang`: `"ru"` (по умолчанию) или `"en"`; любые формулировки можно переопределить в `onboarding_bot.messages` в `config.yml`.

---

## 5. Пост-деплой smoke-тест на целевом аккаунте Планфикса

1. `GET https://<host>/healthz` и `GET https://<host>/readyz` -> `HTTP 200`.
2. `pfbot mode sync-webhook --config config.yml` и `pfbot mode status --config config.yml` -> `webhook_matches_expected: true`.
3. `GET /api/v1/groups/{chat_id}/bot-rights` -> `compliant: true`.
4. Создать тестовый топик `POST /api/v1/topics` на тестовой задаче `Chat` -> убедиться, что `bound: true`, сообщение клиента доходит в Планфикс и ответ сотрудника возвращается в топик.
5. Если включён `onboarding_bot`: `pfbot onboarding sync-webhook --config config.yml` -> создать тестовую ссылку `POST /api/v1/onboarding/links` -> проверить выдачу ссылки и запись `telegramId` в Планфикс.
