from __future__ import annotations

import json
import logging
from enum import Enum
from pathlib import Path
from datetime import datetime, timezone
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    from constants import JsonType


logger = logging.getLogger("TwitchDrops")


class EventType(Enum):
    """Types of events that can be audited"""
    DROP_CLAIMED = "drop_claimed"
    CHANNEL_CHANGED = "channel_changed"
    ACCOUNT_SWITCHED = "account_switched"
    ACCOUNT_ERROR = "account_error"
    FAILOVER = "failover"
    CAMPAIGN_ENDED = "campaign_ended"
    STREAM_FREEZE = "stream_freeze"
    RATE_LIMIT = "rate_limit"
    LOGIN = "login"
    LOGOUT = "logout"


class AuditEvent:
    """Represents a single audit event with timestamp and data"""

    __slots__ = ("timestamp", "event_type", "data")

    def __init__(self, event_type: EventType, data: dict[str, Any]):
        self.timestamp: datetime = datetime.now(timezone.utc)
        self.event_type: EventType = event_type
        self.data: dict[str, Any] = data

    def to_dict(self) -> JsonType:
        """Convert to dictionary for JSON serialization"""
        return {
            "timestamp": self.timestamp.isoformat(),
            "event_type": self.event_type.value,
            "data": self.data,
        }

    def to_text(self) -> str:
        """Convert to human-readable text format"""
        data_str = ", ".join(f"{k}={v}" for k, v in self.data.items())
        return f"[{self.timestamp.strftime('%Y-%m-%d %H:%M:%S')}] {self.event_type.value}: {data_str}"


class AuditLog:
    """Dual-format audit logger that writes to both txt and JSON Lines formats"""

    def __init__(self, log_dir: Path):
        self.log_dir: Path = log_dir
        self.txt_path: Path = log_dir / "audit.txt"
        self.jsonl_path: Path = log_dir / "audit.jsonl"

        # Ensure log directory exists
        self.log_dir.mkdir(parents=True, exist_ok=True)

        logger.info(f"Audit log initialized: {self.log_dir}")

    def log_event(self, event_type: EventType, **kwargs: Any) -> None:
        """
        Log an audit event to both txt and JSON Lines files.

        Args:
            event_type: The type of event being logged
            **kwargs: Event-specific data fields
        """
        event = AuditEvent(event_type, kwargs)

        try:
            # Write to text file
            with open(self.txt_path, 'a', encoding='utf-8') as f:
                f.write(event.to_text() + '\n')

            # Write to JSON Lines file (one JSON object per line)
            with open(self.jsonl_path, 'a', encoding='utf-8') as f:
                json.dump(event.to_dict(), f, ensure_ascii=False)
                f.write('\n')

        except Exception as e:
            logger.error(f"Failed to write audit log: {e}")

    def log_drop_claimed(
        self,
        account_id: str,
        account_name: str,
        drop_name: str,
        campaign_name: str,
        game_name: str
    ) -> None:
        """Log a drop claim event"""
        self.log_event(
            EventType.DROP_CLAIMED,
            account_id=account_id,
            account_name=account_name,
            drop_name=drop_name,
            campaign_name=campaign_name,
            game_name=game_name,
        )

    def log_channel_changed(
        self,
        account_id: str,
        account_name: str,
        old_channel: str | None,
        new_channel: str,
        reason: str = "manual"
    ) -> None:
        """Log a channel change event"""
        self.log_event(
            EventType.CHANNEL_CHANGED,
            account_id=account_id,
            account_name=account_name,
            old_channel=old_channel,
            new_channel=new_channel,
            reason=reason,
        )

    def log_account_switched(
        self,
        from_account_id: str | None,
        from_account_name: str | None,
        to_account_id: str,
        to_account_name: str,
    ) -> None:
        """Log an account switch event"""
        self.log_event(
            EventType.ACCOUNT_SWITCHED,
            from_account_id=from_account_id,
            from_account_name=from_account_name,
            to_account_id=to_account_id,
            to_account_name=to_account_name,
        )

    def log_account_error(
        self,
        account_id: str,
        account_name: str,
        error_type: str,
        error_message: str,
    ) -> None:
        """Log an account error event"""
        self.log_event(
            EventType.ACCOUNT_ERROR,
            account_id=account_id,
            account_name=account_name,
            error_type=error_type,
            error_message=error_message,
        )

    def log_failover(
        self,
        failed_account_id: str,
        failed_account_name: str,
        replacement_account_id: str | None,
        replacement_account_name: str | None,
        reason: str,
    ) -> None:
        """Log a failover event"""
        self.log_event(
            EventType.FAILOVER,
            failed_account_id=failed_account_id,
            failed_account_name=failed_account_name,
            replacement_account_id=replacement_account_id,
            replacement_account_name=replacement_account_name,
            reason=reason,
        )

    def log_campaign_ended(
        self,
        account_id: str,
        account_name: str,
        campaign_name: str,
        game_name: str,
    ) -> None:
        """Log a campaign ending event"""
        self.log_event(
            EventType.CAMPAIGN_ENDED,
            account_id=account_id,
            account_name=account_name,
            campaign_name=campaign_name,
            game_name=game_name,
        )

    def log_stream_freeze(
        self,
        account_id: str,
        account_name: str,
        channel: str,
        duration_minutes: float,
    ) -> None:
        """Log a stream freeze detection event"""
        self.log_event(
            EventType.STREAM_FREEZE,
            account_id=account_id,
            account_name=account_name,
            channel=channel,
            duration_minutes=duration_minutes,
        )

    def log_rate_limit(
        self,
        account_id: str | None,
        account_name: str | None,
        endpoint: str,
        retry_after: int | None = None,
    ) -> None:
        """Log a rate limit event"""
        self.log_event(
            EventType.RATE_LIMIT,
            account_id=account_id,
            account_name=account_name,
            endpoint=endpoint,
            retry_after=retry_after,
        )

    def log_login(self, account_id: str, account_name: str) -> None:
        """Log a successful login event"""
        self.log_event(
            EventType.LOGIN,
            account_id=account_id,
            account_name=account_name,
        )

    def log_logout(self, account_id: str, account_name: str) -> None:
        """Log a logout event"""
        self.log_event(
            EventType.LOGOUT,
            account_id=account_id,
            account_name=account_name,
        )
