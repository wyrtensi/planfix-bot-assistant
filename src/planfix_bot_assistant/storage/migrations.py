"""Versioned SQLite DDL migrations with covering indexes."""

from __future__ import annotations

MIGRATIONS: list[tuple[int, str]] = [
    (
        1,
        """
        CREATE TABLE IF NOT EXISTS schema_version (
            version INTEGER PRIMARY KEY,
            applied_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS client_groups (
            telegram_chat_id INTEGER PRIMARY KEY,
            title TEXT NOT NULL,
            lead_task_id INTEGER,
            contact_id INTEGER,
            general_chat_task_id INTEGER,
            invite_link TEXT,
            binding_mode TEXT NOT NULL DEFAULT 'own_bot_http',
            is_active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_client_groups_active
            ON client_groups (is_active, telegram_chat_id);
        CREATE INDEX IF NOT EXISTS idx_client_groups_lead
            ON client_groups (lead_task_id);
        CREATE INDEX IF NOT EXISTS idx_client_groups_contact
            ON client_groups (contact_id);

        CREATE TABLE IF NOT EXISTS topic_bindings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            telegram_chat_id INTEGER NOT NULL,
            telegram_topic_id INTEGER NOT NULL,
            topic_name TEXT NOT NULL,
            chat_task_id INTEGER,
            parent_task_id INTEGER,
            external_ref TEXT,
            binding_mode TEXT NOT NULL DEFAULT 'own_bot_http',
            status TEXT NOT NULL DEFAULT 'created',
            last_error TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE (telegram_chat_id, telegram_topic_id)
        );
        CREATE UNIQUE INDEX IF NOT EXISTS idx_topic_bindings_external_ref
            ON topic_bindings (external_ref)
            WHERE external_ref IS NOT NULL;
        CREATE INDEX IF NOT EXISTS idx_topic_bindings_chat_task
            ON topic_bindings (chat_task_id);

        CREATE TABLE IF NOT EXISTS invite_links (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            telegram_chat_id INTEGER NOT NULL,
            invite_link TEXT NOT NULL UNIQUE,
            name TEXT,
            member_limit INTEGER,
            creates_join_request INTEGER NOT NULL DEFAULT 0,
            contact_id INTEGER,
            lead_task_id INTEGER,
            role TEXT NOT NULL DEFAULT 'client',
            revoked INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_invite_links_chat
            ON invite_links (telegram_chat_id, revoked);

        CREATE TABLE IF NOT EXISTS onboarding_tokens (
            token TEXT PRIMARY KEY,
            telegram_chat_id INTEGER NOT NULL,
            contact_id INTEGER NOT NULL,
            lead_task_id INTEGER,
            strategy TEXT NOT NULL DEFAULT 'dm_start',
            invite_link TEXT,
            expected_phone_last4 TEXT,
            status TEXT NOT NULL DEFAULT 'pending',
            captured_telegram_id INTEGER,
            captured_username TEXT,
            conflict_reason TEXT,
            expires_at TEXT,
            used_at TEXT,
            created_at TEXT NOT NULL
        );
        CREATE UNIQUE INDEX IF NOT EXISTS idx_onboarding_tokens_invite_link
            ON onboarding_tokens (invite_link)
            WHERE invite_link IS NOT NULL;
        CREATE INDEX IF NOT EXISTS idx_onboarding_tokens_pending_user
            ON onboarding_tokens (captured_telegram_id, status);

        CREATE TABLE IF NOT EXISTS processed_onboarding_updates (
            update_id INTEGER PRIMARY KEY,
            processed_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS webhook_state (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            integration_mode TEXT NOT NULL,
            bot_id INTEGER NOT NULL,
            target_webhook_url TEXT NOT NULL,
            webhook_managed_externally INTEGER NOT NULL DEFAULT 1,
            last_synced_at TEXT,
            last_verified_at TEXT,
            last_error TEXT,
            extra_json TEXT NOT NULL DEFAULT '{}'
        );
        """,
    ),
    (
        2,
        """
        CREATE TABLE onboarding_tokens_v2 (
            token TEXT PRIMARY KEY,
            telegram_chat_id INTEGER NOT NULL,
            contact_id INTEGER,
            lead_task_id INTEGER,
            strategy TEXT NOT NULL DEFAULT 'dm_start',
            contact_mode TEXT NOT NULL DEFAULT 'explicit_contact',
            phone_check_mode TEXT NOT NULL DEFAULT 'off',
            lang TEXT NOT NULL DEFAULT 'ru',
            invite_link TEXT,
            expected_phone_last4 TEXT,
            status TEXT NOT NULL DEFAULT 'pending',
            captured_telegram_id INTEGER,
            captured_username TEXT,
            resolved_contact_id INTEGER,
            conflict_reason TEXT,
            expires_at TEXT,
            used_at TEXT,
            created_at TEXT NOT NULL
        );
        INSERT INTO onboarding_tokens_v2 (
            token, telegram_chat_id, contact_id, lead_task_id, strategy,
            contact_mode, phone_check_mode, lang, invite_link, expected_phone_last4,
            status, captured_telegram_id, captured_username, resolved_contact_id,
            conflict_reason, expires_at, used_at, created_at
        )
        SELECT
            token, telegram_chat_id, contact_id, lead_task_id, strategy,
            'explicit_contact', 'off', 'ru', invite_link, expected_phone_last4,
            status, captured_telegram_id, captured_username,
            CASE WHEN status = 'completed' THEN contact_id ELSE NULL END,
            conflict_reason, expires_at, used_at, created_at
        FROM onboarding_tokens;
        DROP TABLE onboarding_tokens;
        ALTER TABLE onboarding_tokens_v2 RENAME TO onboarding_tokens;
        CREATE UNIQUE INDEX IF NOT EXISTS idx_onboarding_tokens_invite_link
            ON onboarding_tokens (invite_link)
            WHERE invite_link IS NOT NULL;
        CREATE INDEX IF NOT EXISTS idx_onboarding_tokens_pending_user
            ON onboarding_tokens (captured_telegram_id, status);
        """,
    ),
    (
        3,
        """
        ALTER TABLE invite_links ADD COLUMN expire_date INTEGER;

        CREATE TABLE IF NOT EXISTS group_creation_jobs (
            job_id TEXT PRIMARY KEY,
            external_ref TEXT NOT NULL UNIQUE,
            status TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            telegram_chat_id INTEGER,
            invite_link TEXT,
            bot_added INTEGER NOT NULL DEFAULT 0,
            general_bound INTEGER NOT NULL DEFAULT 0,
            attempts INTEGER NOT NULL DEFAULT 0,
            max_attempts INTEGER NOT NULL DEFAULT 20,
            not_before REAL NOT NULL,
            last_error TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_group_creation_jobs_due
            ON group_creation_jobs (status, not_before);
        """,
    ),
]
