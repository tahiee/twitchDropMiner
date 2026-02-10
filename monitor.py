from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING

from account import AccountStatus

if TYPE_CHECKING:
    from twitch import Twitch
    from account import Account
    from channel import Channel
    from inventory import DropsCampaign


logger = logging.getLogger("TwitchDrops")


class StreamMonitor:
    """
    Monitors streams and accounts for issues like freezes, campaign endings, etc.
    """

    # Time without progress before considering a stream frozen
    FREEZE_TIMEOUT = timedelta(minutes=5)
    # Warning time before campaign ends
    CAMPAIGN_WARNING_TIME = timedelta(minutes=15)
    # Monitor interval
    MONITOR_INTERVAL = timedelta(seconds=30)

    def __init__(self, twitch: Twitch):
        self.twitch: Twitch = twitch
        self._monitor_task: asyncio.Task[None] | None = None
        self._running: bool = False

        # Track last progress time per account
        self._last_progress: dict[str, datetime] = {}
        # Track consecutive failures per account
        self._watch_failures: dict[str, int] = {}

    async def start(self) -> None:
        """Start the monitoring loop"""
        if self._monitor_task is None or self._monitor_task.done():
            self._running = True
            self._monitor_task = asyncio.create_task(self._monitor_loop())
            logger.info("StreamMonitor started")

    async def stop(self) -> None:
        """Stop the monitoring loop"""
        self._running = False
        if self._monitor_task is not None:
            self._monitor_task.cancel()
            try:
                await self._monitor_task
            except asyncio.CancelledError:
                pass
            self._monitor_task = None
            logger.info("StreamMonitor stopped")

    async def _monitor_loop(self) -> None:
        """Main monitoring loop that runs periodically"""
        while self._running:
            try:
                await asyncio.sleep(self.MONITOR_INTERVAL.total_seconds())

                # Check for frozen streams
                await self._check_frozen_streams()

                # Check for campaigns ending soon
                await self._check_campaign_endings()

            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Error in monitor loop: {e}")

    async def _check_frozen_streams(self) -> None:
        """Check if any accounts have frozen streams (no progress for FREEZE_TIMEOUT)"""
        now = datetime.now(timezone.utc)

        for account_id, last_progress_time in list(self._last_progress.items()):
            if now - last_progress_time > self.FREEZE_TIMEOUT:
                # Stream appears frozen
                account = self.twitch.accounts.get(account_id)
                if account and account.watching_channel:
                    channel_name = account.watching_channel.name
                    duration = (now - last_progress_time).total_seconds() / 60

                    logger.warning(
                        f"Stream freeze detected for account {account.display_name} "
                        f"on channel {channel_name} (no progress for {duration:.1f} minutes)"
                    )

                    # Log to audit
                    if self.twitch.audit_log:
                        self.twitch.audit_log.log_stream_freeze(
                            account_id=account.account_id,
                            account_name=account.display_name,
                            channel=channel_name,
                            duration_minutes=duration,
                        )

                    # Trigger a channel switch
                    from constants import State
                    self.twitch.change_state(State.CHANNEL_SWITCH)

                    # Clear the progress record
                    del self._last_progress[account_id]

    async def _check_campaign_endings(self) -> None:
        """Warn about campaigns ending soon"""
        now = datetime.now(timezone.utc)
        warning_time = now + self.CAMPAIGN_WARNING_TIME

        for campaign in self.twitch.inventory:
            if campaign.active and not campaign.finished:
                # Check if campaign ends within warning time
                if now < campaign.ends_at <= warning_time:
                    # Only warn once per campaign
                    if not hasattr(campaign, '_ending_warned'):
                        minutes_left = (campaign.ends_at - now).total_seconds() / 60
                        logger.warning(
                            f"Campaign '{campaign.name}' ({campaign.game.name}) "
                            f"ends in {minutes_left:.0f} minutes"
                        )
                        campaign._ending_warned = True  # type: ignore

                        # Log to audit
                        if self.twitch.audit_log and self.twitch.current_account:
                            self.twitch.audit_log.log_campaign_ended(
                                account_id=self.twitch.current_account.account_id,
                                account_name=self.twitch.current_account.display_name,
                                campaign_name=campaign.name,
                                game_name=campaign.game.name,
                            )

    def record_progress(self, account_id: str) -> None:
        """Record that progress was made for an account"""
        self._last_progress[account_id] = datetime.now(timezone.utc)
        # Clear failure count on successful progress
        self._watch_failures[account_id] = 0

    def record_watch_failure(self, account_id: str) -> None:
        """Record a watch failure for an account"""
        self._watch_failures[account_id] = self._watch_failures.get(account_id, 0) + 1

        # If failures exceed threshold, trigger failover
        if self._watch_failures[account_id] >= 3:
            account = self.twitch.accounts.get(account_id)
            if account:
                logger.error(
                    f"Account {account.display_name} has {self._watch_failures[account_id]} "
                    f"consecutive watch failures, triggering failover"
                )
                # Trigger failover
                asyncio.create_task(
                    self._handle_failover(account, "consecutive_watch_failures")
                )

    async def _handle_failover(self, failed_account: Account, reason: str) -> None:
        """Handle account failover (delegate to FailoverHandler)"""
        if hasattr(self, 'failover_handler'):
            await self.failover_handler.handle_account_failure(failed_account, reason)

    def process_stream_update(self, channel_id: int, message: dict) -> None:
        """
        Process stream update events to detect hosting or game changes.
        This should be called from the websocket event handler.
        """
        # TODO: Implement hosting detection
        # Check for sudden viewcount drops + game changes
        pass


class FailoverHandler:
    """
    Handles automatic failover when accounts encounter errors.
    Activates queued accounts when active accounts fail.
    """

    def __init__(self, twitch: Twitch, monitor: StreamMonitor):
        self.twitch: Twitch = twitch
        self.monitor: StreamMonitor = monitor
        # Link monitor to handler
        monitor.failover_handler = self  # type: ignore

    async def handle_account_failure(self, failed_account: Account, reason: str) -> None:
        """
        Handle a failed account by marking it as errored and activating a replacement.

        Args:
            failed_account: The account that failed
            reason: Why the account failed (for logging)
        """
        logger.warning(f"Handling failover for account {failed_account.display_name}: {reason}")

        # Mark account as errored
        failed_account.status = AccountStatus.ERROR

        # Log to audit
        if self.twitch.audit_log:
            self.twitch.audit_log.log_account_error(
                account_id=failed_account.account_id,
                account_name=failed_account.display_name,
                error_type="failover",
                error_message=reason,
            )

        # Find a replacement from queued accounts
        replacement = self._get_next_queued()

        if replacement:
            logger.info(
                f"Activating replacement account {replacement.display_name} "
                f"for failed account {failed_account.display_name}"
            )

            # Activate the replacement
            replacement.status = AccountStatus.MINING
            self.twitch.active_accounts.append(replacement)

            # Try to reuse channels from failed account if possible
            if failed_account.watching_channel:
                replacement.watching_channel = failed_account.watching_channel

            # Log failover to audit
            if self.twitch.audit_log:
                self.twitch.audit_log.log_failover(
                    failed_account_id=failed_account.account_id,
                    failed_account_name=failed_account.display_name,
                    replacement_account_id=replacement.account_id,
                    replacement_account_name=replacement.display_name,
                    reason=reason,
                )

            # Remove failed account from active list
            if failed_account in self.twitch.active_accounts:
                self.twitch.active_accounts.remove(failed_account)

        else:
            logger.warning("No queued accounts available for failover")

            # Log failover attempt with no replacement
            if self.twitch.audit_log:
                self.twitch.audit_log.log_failover(
                    failed_account_id=failed_account.account_id,
                    failed_account_name=failed_account.display_name,
                    replacement_account_id=None,
                    replacement_account_name=None,
                    reason=f"{reason} (no replacement available)",
                )

    def _get_next_queued(self) -> Account | None:
        """Get the next available queued account"""
        for account in self.twitch.queued_accounts:
            if account.enabled and account.status == AccountStatus.QUEUED:
                return account
        return None

    async def handle_rate_limit(self, account: Account | None = None) -> None:
        """
        Handle a rate limit response.
        If account is specified, mark it as rate limited.
        """
        if account:
            account.status = AccountStatus.RATE_LIMITED
            logger.warning(f"Account {account.display_name} hit rate limit")

            if self.twitch.audit_log:
                self.twitch.audit_log.log_rate_limit(
                    account_id=account.account_id,
                    account_name=account.display_name,
                    endpoint="gql",
                )
        else:
            logger.warning("Global rate limit hit")
            if self.twitch.audit_log:
                self.twitch.audit_log.log_rate_limit(
                    account_id=None,
                    account_name=None,
                    endpoint="gql",
                )

    async def handle_auth_failure(self, account: Account) -> None:
        """Handle authentication failure for an account"""
        logger.error(f"Authentication failed for account {account.display_name}")
        await self.handle_account_failure(account, "authentication_failed")
