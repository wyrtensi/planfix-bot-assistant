# Дизайн-документ: `planfix-bot-assistant` (Архитектура 2 + режим официального `@planfix_bot`)

- **Дата:** 2026-12-12
- **Проект:** `planfix-bot-assistant`
- **Стек:** Python `>=3.12`, `uv`, `FastAPI`, `uvicorn[standard]`, `httpx[http2]`, `orjson`, `pydantic>=2`, `pydantic-settings`, `typer`, `aiosqlite`, `structlog`, `pyyaml`
- **Опора:** [planfix-snapshot](../planfix-snapshot) (113 JSON-файлов HTTP 200), [live-verified-contracts.json](../planfix-snapshot/telegram-integration/live-verified-contracts.json).

---

## 1. Архитектурное решение

**Выбрана Архитектура 2 (прямой вебхук без прокси в разрыве переписки) с встроенной поддержкой отдельного режима работы с официальным `@planfix_bot`.**

Главные принципы:
1. **Переписка клиентов всегда идёт напрямую `Telegram <==> Планфикс`.** Наш сервис не стоит на пути сообщений -> падение/перезагрузка сервера не прерывает чаты, а доказанный баг Планфикса с дублями комментариев при ретраях на `/endpoints/telegram` нас не касается.
2. **Вся штатная логика Планфикса (сообщения, файлы, правки, реплаи, сотрудники, контакты) остаётся в Планфиксе.**
3. **Два режима интеграции (`integration.mode`):**
   - **`own_bot` (Архитектура 2, по умолчанию):** один собственный бот подключён в штатную интеграцию Планфикса (`setWebhook` напрямую на `https://<account>.planfix.com/endpoints/telegram?botId=<id>`).
     - `telegram-assistant` (MTProto) вызывается **1 раз на клиента** — только создать супергруппу-форум и добавить пул админов + нашего бота.
     - Вся ежедневная рутина (топики, `#General`, инвайты, кик, массовый оффбординг, права/профиль/закрепы) идёт через официальный **Telegram Bot API**.
     - Привязка нового топика к задаче `Chat` выполняется **одним тихим HTTP-запросом** `/task <chat_task_id>` прямо в `/endpoints/telegram?botId=<id>` с `secretToken` (без MTProto и без постинга `/task` в чат).
   - **`official_planfix_bot` (отдельный режим с официальным `@planfix_bot`):**
     - Поддерживается как глобально (`integration.mode: "official_planfix_bot"`), так и точечно на уровне конкретной группы/запроса (`binding_mode`) для плавного сосуществования старых и новых групп.
     - Поскольку `@planfix_bot` не видит сообщения других ботов и его `secretToken` закрыт Планфиксом, в этом режиме привязка `/task <chat_task_id>` автоматически делегируется в `telegram-assistant` (через `clients/telegram_assistant.py`), а управление топиками/инвайтами либо выполняется вспомогательным ботом по Bot API (если токен задан), либо также делегируется в `telegram-assistant`.
     - В этом режиме операции `sync-webhook` и синтетический HTTP `/task` явно заблокированы с понятной ошибкой `UnsupportedModeError`.
4. **Опциональный бот-пропуск (`onboarding_bot`, отдельный токен, по умолчанию выключен):**
   - Решает проблему клиентов с номером телефона без `@username` **без прокси на переписке** и работает в **обоих** режимах (`own_bot` и `official_planfix_bot`).
   - Поддерживает два безопасных сценария записи `telegramId` в существующую карточку контакта Лида (`POST /rest/contact/{id}`) **до первого сообщения клиента**:
     - **Способ А (`dm_start`):** персональная ссылка `https://t.me/<JoinBot>?start=<token>` (бот-пропуск вообще не сидит в клиентской группе; опционально запрашивает `request_contact` для сверки телефона с Планфиксом) -> записывает `telegramId` -> выдаёт одноразовую ссылку в группу (`member_limit=1`).
     - **Способ Б (`join_request`):** бот-пропуск (админ с `can_invite_users`) ловит `chat_join_request` по персональной ссылке `creates_join_request=True` -> записывает `telegramId` -> вызывает `approveChatJoinRequest` -> сразу отзывает ссылку (`revokeChatInviteLink`).
   - **Три железных предохранителя** (никогда не портим чужие карточки CRM):
     1. Проверка, что `telegramId` не принадлежит сотруднику Планфикса.
     2. Проверка, что `telegramId` ещё не занят другим контактом в Планфиксе.
     3. Проверка, что у целевого контакта `contact_id` поле `telegramId` пустое (никогда не перезаписываем другой ID; при конфликте — алерт менеджеру).

---

## 2. Покрытие API и модульная структура

Строгий однонаправленный граф зависимостей (`1 файл = 1 ответственность`, ~80–220 строк):
`api / cli` -> `runtime` -> `services` -> `storage / clients` -> `models / config / errors / logging`.

```text
planfix-bot-assistant/
├── config.example.yml
├── pyproject.toml
├── Dockerfile
├── docker-compose.yml
├── README.md
├── deploy/
│   ├── Caddyfile.example                  # Пример HTTPS reverse proxy (Caddy)
│   └── nginx.conf.example                 # Пример HTTPS reverse proxy (Nginx)
├── scripts/
│   └── backup-sqlite.sh                   # WAL-безопасный бэкап SQLite
├── docs/
│   ├── architecture.md
│   └── planfix-buttons-guide.md
├── planfix-snapshot/                      # Эталонный read-only слепок Planfix (113 JSON)
├── src/planfix_bot_assistant/
│   ├── config.py                          # Pydantic-settings (YAML + env, SecretStr)
│   ├── logging.py                         # structlog + redaction секретов и запрет PII body
│   ├── errors.py                          # Иерархия доменных, клиентских и режимных ошибок
│   ├── models/
│   │   ├── domain.py                      # IntegrationMode, BindingMode, GroupRecord, TopicBinding, InviteRecord, GroupCreationJobRecord, OnboardingToken
│   │   ├── api.py                         # Request/Response схемы /api/v1/*
│   │   ├── planfix.py                     # Фильтры, пагинация, CommentFilter, Idempotency
│   │   └── telegram.py                    # Права бота, минимальные DTO Update для onboarding_bot
│   ├── storage/
│   │   ├── database.py                    # SQLite WAL + PRAGMA-тюнинг
│   │   ├── migrations.py                  # Версионированный DDL + покрывающие индексы
│   │   ├── state_repo.py                  # Состояние вебхука и режима
│   │   ├── groups_repo.py                 # Реестр клиентских групп (включая binding_mode на группу)
│   │   ├── group_jobs_repo.py             # Долговечная очередь создания супергрупп в SQLite
│   │   ├── topics_repo.py                 # Идемпотентные привязки топиков и статусы bind
│   │   ├── invites_repo.py                # Инвайт-ссылки (member_limit / join_request)
│   │   └── onboarding_repo.py             # Одноразовые токены бота-пропуска и аудит привязки telegramId
│   ├── clients/
│   │   ├── http.py                        # Общие HTTP/2 пулы httpx, таймауты, безопасные ретраи
│   │   ├── telegram_assistant.py          # Опциональный HTTP-мост к MTProto telegram-assistant
│   │   ├── telegram/
│   │   │   ├── base.py                    # Вызов Bot API, обработка 429 retry_after, защита от утечки токена
│   │   │   ├── chats.py                   # Группы, права, фото (bytes/base64), модерация, админы
│   │   │   ├── topics.py                  # Топики форума и #General
│   │   │   ├── invites.py                 # Инвайт-ссылки и approve/decline join requests
│   │   │   ├── messages.py                # Сообщения, медиа, protect_content, закрепы, реакции
│   │   │   └── bot_admin.py               # getMe, команды, профиль, права по умолчанию, setWebhook/getWebhookInfo
│   │   └── planfix/
│   │       ├── base.py                    # Bearer auth, Idempotency-Key, sourceId, парсинг ошибок
│   │       ├── tasks.py                   # Tasks, comments, global /comment/list, checklists, datatags, files
│   │       ├── contacts.py                # Contacts, companies, telegramId sync, templates, filters
│   │       ├── users.py                   # Users, positions, userinfo, workspaces, ping
│   │       ├── files.py                   # Upload, from-url, attach, metadata, download
│   │       ├── metadata.py                # Objects, processes, projects, customfields, directories, datatags, reports
│   │       └── integrations.py            # /integration/telegram/bots/{id}/webhook, /endpoints/telegram, Incoming Webhook
│   ├── services/
│   │   ├── webhook_sync.py                # Атомарная синхронизация secretToken + setWebhook -> Planfix + проверка getWebhookInfo
│   │   ├── maintenance.py                 # Проверка дрифта вебхука (auto_heal) и TTL-очистка SQLite
│   │   ├── group_provisioning.py          # Создание супергрупп через assistant, немедленный upsert, FIFO-очередь 429
│   │   ├── topics.py                      # Полный цикл топиков + тихий /task (own_bot) или делегирование (official_planfix_bot)
│   │   ├── invites.py                     # Инвайты (member_limit=1 / join_request), отзыв, обновление
│   │   ├── moderation.py                  # Управление чатом, аватарка, права, аудит прав бота (bot-rights)
│   │   ├── offboarding.py                 # Массовое удаление уволенного сотрудника из всех групп (с защитой от кика бота)
│   │   ├── messages.py                    # Отправка/редактирование/удаление/закреп/откреп/реакции (protect_content)
│   │   ├── planfix_sync.py                # Реестр групп в Planfix Directory, события в DataTags, Incoming Webhook
│   │   ├── analytics.py                   # SLA и выгрузка комментариев через POST /comment/list
│   │   ├── onboarding_bot.py              # Бот-пропуск (DM /start, join_request, режимы контактов и предохранители)
│   │   ├── onboarding_i18n.py             # RU/EN локализация сообщений бота-пропуска
│   │   └── alerter.py                     # Redacted-уведомления оператору/менеджеру
│   ├── runtime/
│   │   └── container.py                   # Сборка зависимостей, lifespan, фоновые задачи, graceful shutdown
│   ├── api/
│   │   ├── app.py                         # FastAPI app, Bearer auth, единый обработчик ошибок (46 маршрутов)
│   │   ├── routes_health.py               # /healthz, /readyz, /api/v1/mode/status|sync-webhook|check-drift, /maintenance/cleanup
│   │   ├── routes_groups.py               # Группы, register-batch, create-via-assistant, jobs, права, аватарка, оффбординг, bot-rights
│   │   ├── routes_topics.py               # Топики, #General, ручная допривязка /bind
│   │   ├── routes_invites.py              # Инвайты и отзыв ссылок
│   │   ├── routes_messages.py             # Сообщения: send, edit, delete, pin, unpin, reaction
│   │   ├── routes_planfix.py              # Planfix REST v2 фасад + SLA-аналитика
│   │   └── routes_onboarding.py           # /api/v1/onboarding/* и /webhook/onboarding-bot
│   ├── cli/
│   │   ├── app.py                         # Корневой Typer CLI (`pfbot`)
│   │   ├── cmd_serve.py                   # serve, mode status | sync-webhook | check-drift | cleanup
│   │   ├── cmd_groups.py                  # groups register | register-batch | audit-rights | offboard-user
│   │   ├── cmd_topics.py                  # topics create | bind | edit | close | reopen
│   │   ├── cmd_invites.py                 # invites create | revoke
│   │   └── cmd_onboarding.py              # onboarding create-link | sync-webhook
│   └── testing/
│       └── planfix_mock.py                # Оффлайн mock-сервер Planfix на базе 113 файлов planfix-snapshot/
└── tests/
    ├── unit/
    ├── integration/
    └── contract/
```

---

## 3. Ключевые инварианты безопасности и надёжности

1. **Никаких секретов в логах и ответах:** все токены в `SecretStr`, `structlog`-процессор вырезает токены и `Authorization`/`X-Telegram-Bot-Api-Secret-Token`, тексты клиентских сообщений не логируются.
2. **Антидубль при создании и привязке топика:** при `ReadTimeout` на тихом `/task` топик уже создан -> сохраняется `telegram_topic_id` со статусом `bind_uncertain` (без авто-ретрая) и возвращается `HTTP 200` с `bound: false`, чтобы сценарий Планфикса сохранил ID топика; допривязка выполняется явно через `POST /api/v1/topics/{topic_id}/bind`.
3. **Наименьшие права бота:** аудит `bot-rights` проверяет и рекомендует `is_anonymous=False`, `can_manage_topics=True`, `can_invite_users=True`, `can_restrict_members=True`, `can_delete_messages=False`, `can_promote_members=False`.
4. **Защита от серверного чтения файлов:** аватарки групп и файлы принимаются только как `base64`/bytes или URL — локальные пути файловой системы через HTTP API отклоняются.
5. **Защита от самокика:** `offboarding` и `ban` никогда не пытаются удалить самого бота (`bot_id`).
6. **Безопасная запись `telegramId`:** бот-пропуск никогда не перезаписывает заполненный чужой `telegramId`, не трогает сотрудников Планфикса и не привязывает занятый ID к другой карточке.
