from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from planfix_bot_assistant.models.domain import (
    BindingMode,
    GroupRecord,
    IntegrationMode,
    InviteRecord,
    OnboardingContactMode,
    OnboardingPhoneCheckMode,
    OnboardingStrategy,
    OnboardingTokenRecord,
    TopicBindingRecord,
    TopicBindStatus,
    WebhookStateRecord,
)
from planfix_bot_assistant.storage.database import Database
from planfix_bot_assistant.storage.groups_repo import GroupsRepository
from planfix_bot_assistant.storage.invites_repo import InvitesRepository
from planfix_bot_assistant.storage.onboarding_repo import OnboardingRepository
from planfix_bot_assistant.storage.state_repo import StateRepository
from planfix_bot_assistant.storage.topics_repo import TopicsRepository


async def test_database_wal_and_idempotent_migrations(tmp_path: Path) -> None:
    db_path = tmp_path / "state.db"
    db = Database(db_path)
    await db.open()
    try:
        journal = await db.fetch_scalar("PRAGMA journal_mode;")
        assert str(journal).lower() == "wal"
        fk = await db.fetch_scalar("PRAGMA foreign_keys;")
        assert int(fk) == 1
        # Running migrations twice must be a safe no-op
        await db.run_migrations()
    finally:
        await db.close()


async def test_groups_and_topics_repositories(tmp_path: Path) -> None:
    db = Database(tmp_path / "app.db")
    await db.open()
    try:
        groups = GroupsRepository(db)
        topics = TopicsRepository(db)

        await groups.upsert(
            GroupRecord(
                telegram_chat_id=-1001000000001,
                title="Client Chat",
                lead_task_id=36,
                contact_id=10,
                general_chat_task_id=39,
                binding_mode=BindingMode.OWN_BOT_HTTP,
            )
        )
        await groups.upsert(
            GroupRecord(
                telegram_chat_id=-1009999999999,
                title="Legacy // ExampleOrg",
                lead_task_id=50,
                binding_mode=BindingMode.OFFICIAL_PLANFIX_BOT,
            )
        )

        fetched = await groups.get(-1001000000001)
        assert fetched is not None
        assert fetched.contact_id == 10
        assert fetched.binding_mode == BindingMode.OWN_BOT_HTTP

        active = await groups.list_active()
        assert len(active) == 2
        assert {g.binding_mode for g in active} == {
            BindingMode.OWN_BOT_HTTP,
            BindingMode.OFFICIAL_PLANFIX_BOT,
        }

        created = await topics.create(
            TopicBindingRecord(
                telegram_chat_id=-1001000000001,
                telegram_topic_id=29,
                topic_name="Media coverage",
                chat_task_id=45,
                parent_task_id=42,
                external_ref="chat:45",
                binding_mode=BindingMode.OWN_BOT_HTTP,
                status=TopicBindStatus.CREATED,
            )
        )
        assert created.id is not None

        by_ref = await topics.get_by_external_ref("chat:45")
        assert by_ref is not None
        assert by_ref.telegram_topic_id == 29

        await topics.update_status(
            -1001000000001,
            29,
            TopicBindStatus.BOUND,
            chat_task_id=45,
        )
        updated = await topics.get_by_chat_and_topic(-1001000000001, 29)
        assert updated is not None
        assert updated.status == TopicBindStatus.BOUND
    finally:
        await db.close()


async def test_invites_onboarding_and_state_repositories(tmp_path: Path) -> None:
    db = Database(tmp_path / "app.db")
    await db.open()
    try:
        invites = InvitesRepository(db)
        onboarding = OnboardingRepository(db)
        state = StateRepository(db)

        await invites.create(
            InviteRecord(
                telegram_chat_id=-1001000000001,
                invite_link="https://t.me/+abc123",
                name="client:10",
                member_limit=1,
                contact_id=10,
                lead_task_id=36,
                role="client",
            )
        )
        inv = await invites.get_by_link("https://t.me/+abc123")
        assert inv is not None
        assert inv.revoked is False
        await invites.mark_revoked("https://t.me/+abc123")
        inv_after = await invites.get_by_link("https://t.me/+abc123")
        assert inv_after is not None and inv_after.revoked is True

        expires = datetime.now(UTC) + timedelta(hours=24)
        await onboarding.create_token(
            OnboardingTokenRecord(
                token="tok_xyz_123",
                telegram_chat_id=-1001000000001,
                contact_id=10,
                lead_task_id=36,
                strategy=OnboardingStrategy.JOIN_REQUEST,
                invite_link="https://t.me/+joinreq1",
                expected_phone_last4="1234",
                expires_at=expires,
            )
        )
        tok = await onboarding.get_by_invite_link("https://t.me/+joinreq1")
        assert tok is not None
        assert tok.token == "tok_xyz_123"
        assert tok.expected_phone_last4 == "1234"

        assert await onboarding.record_update_if_new(777001) is True
        assert await onboarding.record_update_if_new(777001) is False

        await onboarding.mark_completed("tok_xyz_123", telegram_id=888777666, username="sam")
        done = await onboarding.get_token("tok_xyz_123")
        assert done is not None
        assert done.status == "completed"
        assert done.captured_telegram_id == 888777666

        await state.save(
            WebhookStateRecord(
                integration_mode=IntegrationMode.OWN_BOT,
                bot_id=1000000001,
                target_webhook_url="https://example.planfix.com/endpoints/telegram?botId=1000000001",
                webhook_managed_externally=True,
                last_synced_at=datetime.now(UTC),
            )
        )
        loaded = await state.load()
        assert loaded is not None
        assert loaded.bot_id == 1000000001
        assert loaded.integration_mode == IntegrationMode.OWN_BOT
    finally:
        await db.close()


async def test_onboarding_migration_v2_preserves_v1_rows_and_allows_null_contact_id(
    tmp_path: Path,
) -> None:
    import aiosqlite

    from planfix_bot_assistant.storage.migrations import MIGRATIONS

    db_path = tmp_path / "upgrade_v1_to_v2.db"
    # Seed a genuine v1 database with an existing onboarding token row
    conn = await aiosqlite.connect(str(db_path))
    try:
        v1_sql = MIGRATIONS[0][1]
        for stmt in [s.strip() for s in v1_sql.split(";") if s.strip()]:
            await conn.execute(stmt)
        await conn.execute(
            "INSERT INTO schema_version (version, applied_at) "
            "VALUES (1, '2026-12-12T00:00:00+00:00');"
        )
        await conn.execute(
            """
            INSERT INTO onboarding_tokens (
                token, telegram_chat_id, contact_id, lead_task_id, strategy,
                status, created_at
            )
            VALUES (
                'legacy_tok', -1001000000001, 10, 36, 'dm_start',
                'pending', '2026-12-12T00:00:00+00:00'
            );
            """
        )
        await conn.commit()
    finally:
        await conn.close()

    # Opening via Database runs v2 migration automatically without losing legacy_tok
    db = Database(db_path)
    await db.open()
    try:
        ver = await db.fetch_scalar("SELECT MAX(version) FROM schema_version;")
        assert int(ver) >= 2

        repo = OnboardingRepository(db)
        legacy = await repo.get_token("legacy_tok")
        assert legacy is not None
        assert legacy.contact_id == 10
        assert legacy.contact_mode == OnboardingContactMode.EXPLICIT_CONTACT
        assert legacy.phone_check_mode == OnboardingPhoneCheckMode.OFF
        assert legacy.lang == "ru"

        # Now store a lead-based token with contact_id=None and resolve it on completion
        lead_tok = await repo.create_token(
            OnboardingTokenRecord(
                token="lead_tok_1",
                telegram_chat_id=-1001000000001,
                contact_id=None,
                lead_task_id=36,
                strategy=OnboardingStrategy.DM_START,
                contact_mode=OnboardingContactMode.SINGLE_LINKED_OR_CREATE,
                phone_check_mode=OnboardingPhoneCheckMode.IF_AVAILABLE,
                lang="en",
            )
        )
        assert lead_tok.contact_id is None
        assert lead_tok.contact_mode == OnboardingContactMode.SINGLE_LINKED_OR_CREATE
        assert lead_tok.phone_check_mode == OnboardingPhoneCheckMode.IF_AVAILABLE
        assert lead_tok.lang == "en"

        await repo.mark_completed(
            "lead_tok_1",
            telegram_id=12345678,
            username="new_client",
            resolved_contact_id=505,
        )
        done = await repo.get_token("lead_tok_1")
        assert done is not None
        assert done.status == "completed"
        assert done.resolved_contact_id == 505
    finally:
        await db.close()
