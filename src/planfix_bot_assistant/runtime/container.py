"""Dependency injection container with clean async startup and graceful shutdown."""

from __future__ import annotations

from planfix_bot_assistant.clients.planfix.client import PlanfixClient
from planfix_bot_assistant.clients.telegram.client import TelegramClient
from planfix_bot_assistant.clients.telegram_assistant import TelegramAssistantClient
from planfix_bot_assistant.config import AppConfig
from planfix_bot_assistant.logging import configure_logging
from planfix_bot_assistant.services.alerter import AlerterService
from planfix_bot_assistant.services.analytics import AnalyticsService
from planfix_bot_assistant.services.group_provisioning import GroupProvisioningService
from planfix_bot_assistant.services.invites import InvitesService
from planfix_bot_assistant.services.maintenance import MaintenanceService
from planfix_bot_assistant.services.messages import MessagesService
from planfix_bot_assistant.services.moderation import ModerationService
from planfix_bot_assistant.services.offboarding import OffboardingService
from planfix_bot_assistant.services.onboarding_bot import OnboardingBotService
from planfix_bot_assistant.services.planfix_sync import PlanfixSyncService
from planfix_bot_assistant.services.topics import TopicsService
from planfix_bot_assistant.services.webhook_sync import WebhookSyncService
from planfix_bot_assistant.storage.database import Database
from planfix_bot_assistant.storage.group_jobs_repo import GroupJobsRepository
from planfix_bot_assistant.storage.groups_repo import GroupsRepository
from planfix_bot_assistant.storage.invites_repo import InvitesRepository
from planfix_bot_assistant.storage.onboarding_repo import OnboardingRepository
from planfix_bot_assistant.storage.state_repo import StateRepository
from planfix_bot_assistant.storage.topics_repo import TopicsRepository


class ServiceContainer:
    """Owns SQLite WAL DB, shared HTTP/2 clients, repositories, and domain services."""

    def __init__(
        self,
        config: AppConfig,
        *,
        telegram_client: TelegramClient | None = None,
        planfix_client: PlanfixClient | None = None,
        assistant_client: TelegramAssistantClient | None = None,
        onboarding_telegram_client: TelegramClient | None = None,
    ) -> None:
        self.config = config
        self.db = Database(config.storage.sqlite_path)
        self.groups_repo = GroupsRepository(self.db)
        self.group_jobs_repo = GroupJobsRepository(self.db)
        self.topics_repo = TopicsRepository(self.db)
        self.invites_repo = InvitesRepository(self.db)
        self.onboarding_repo = OnboardingRepository(self.db)
        self.state_repo = StateRepository(self.db)

        self.telegram = telegram_client or TelegramClient(
            bot_token=config.telegram.bot_token.get_secret_value(),
            api_base_url=config.telegram.api_base_url,
            timeout_sec=config.telegram.request_timeout_sec,
        )
        self.planfix = planfix_client or PlanfixClient(
            account_base_url=config.planfix.account_base_url,
            rest_token=config.planfix.rest_token.get_secret_value(),
            timeout_sec=config.planfix.request_timeout_sec,
            max_retries=config.planfix.max_retries,
        )
        self.assistant: TelegramAssistantClient | None = assistant_client
        if self.assistant is None and config.telegram_assistant.enabled:
            self.assistant = TelegramAssistantClient(
                base_url=config.telegram_assistant.base_url,
                bearer_token=config.telegram_assistant.bearer_token.get_secret_value(),
                account_id=config.telegram_assistant.account_id,
                timeout_sec=config.telegram_assistant.timeout_sec,
                secrets=config.collect_secrets(),
            )

        self.onboarding_telegram: TelegramClient | None = onboarding_telegram_client
        if self.onboarding_telegram is None and config.onboarding_bot.enabled:
            self.onboarding_telegram = TelegramClient(
                bot_token=config.onboarding_bot.bot_token.get_secret_value(),
                api_base_url=config.telegram.api_base_url,
                timeout_sec=config.telegram.request_timeout_sec,
            )

        self.alerter = AlerterService(
            self.onboarding_telegram or self.telegram,
            alert_chat_id=config.onboarding_bot.alert_chat_id,
            secrets=config.collect_secrets(),
        )
        self.webhook_sync = WebhookSyncService(config, self.telegram, self.planfix, self.state_repo)
        self.maintenance = MaintenanceService(
            config,
            self.onboarding_repo,
            self.webhook_sync,
            self.alerter,
        )
        self.topics = TopicsService(
            config,
            self.telegram,
            self.planfix,
            self.topics_repo,
            self.groups_repo,
            assistant=self.assistant,
        )
        self.invites = InvitesService(self.telegram, self.invites_repo)
        self.moderation = ModerationService(self.telegram)
        self.offboarding = OffboardingService(self.telegram, self.groups_repo)
        self.messages = MessagesService(self.telegram)
        self.planfix_sync = PlanfixSyncService(config, self.planfix)
        self.analytics = AnalyticsService(self.planfix)
        self.group_provisioning = GroupProvisioningService(
            config,
            self.telegram,
            self.planfix,
            self.groups_repo,
            self.topics,
            self.group_jobs_repo,
            self.planfix_sync,
            self.alerter,
            assistant=self.assistant,
        )
        self.onboarding_bot: OnboardingBotService | None = None
        if config.onboarding_bot.enabled and self.onboarding_telegram is not None:
            self.onboarding_bot = OnboardingBotService(
                config,
                onboarding_tg=self.onboarding_telegram,
                group_invite_tg=self.telegram,
                planfix=self.planfix,
                onboarding_repo=self.onboarding_repo,
                invites_repo=self.invites_repo,
                alerter=self.alerter,
            )

    async def startup(self) -> None:
        configure_logging(
            level=self.config.logging.level,
            json_format=self.config.logging.json_format,
            secrets=self.config.collect_secrets(),
        )
        await self.db.open()
        await self.group_jobs_repo.requeue_stale_running()
        self.maintenance.start()
        self.group_provisioning.start()

    async def shutdown(self) -> None:
        await self.group_provisioning.stop()
        await self.maintenance.stop()
        await self.telegram.close()
        await self.planfix.close()
        if self.assistant is not None:
            await self.assistant.close()
        if self.onboarding_telegram is not None:
            await self.onboarding_telegram.close()
        await self.db.close()
