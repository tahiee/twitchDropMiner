from __future__ import annotations

from enum import Enum, auto
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from twitch import _AuthState
    from aiohttp import ClientSession
    from inventory import DropsCampaign
    from channel import Channel


class AccountStatus(Enum):
    """Status of an account in the mining system"""
    IDLE = auto()
    MINING = auto()
    QUEUED = auto()
    ERROR = auto()
    RATE_LIMITED = auto()


class Account:
    """Represents a single Twitch account for drop mining"""

    def __init__(
        self,
        account_id: str,
        display_name: str,
        cookies_path: Path,
        enabled: bool = True,
        group_id: int = 0,
    ):
        self.account_id: str = account_id
        self.display_name: str = display_name
        self.cookies_path: Path = cookies_path
        self.enabled: bool = enabled
        self.group_id: int = group_id
        self.status: AccountStatus = AccountStatus.IDLE

        # Per-account authentication and session state
        self._auth_state: _AuthState | None = None
        self._session: ClientSession | None = None

        # Per-account inventory and channels
        self.inventory: dict[str, DropsCampaign] = {}
        self.channels: dict[int, Channel] = {}
        self.watching_channel: Channel | None = None

    def __repr__(self) -> str:
        return f"Account({self.display_name}, status={self.status.name}, group={self.group_id})"

    def to_dict(self) -> dict[str, Any]:
        """Convert account to dictionary for serialization"""
        return {
            "account_id": self.account_id,
            "display_name": self.display_name,
            "cookies_path": str(self.cookies_path),
            "enabled": self.enabled,
            "group_id": self.group_id,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Account:
        """Create account from dictionary"""
        return cls(
            account_id=data["account_id"],
            display_name=data["display_name"],
            cookies_path=Path(data["cookies_path"]),
            enabled=data.get("enabled", True),
            group_id=data.get("group_id", 0),
        )

    def get_current_drop(self) -> Any:
        """Get the currently active drop for this account"""
        for campaign in self.inventory.values():
            if (drop := campaign.first_drop) is not None:
                return drop
        return None

    def get_progress_text(self) -> str:
        """Get progress text for current drop"""
        if (drop := self.get_current_drop()) is not None:
            return f"{drop.current_minutes}/{drop.required_minutes}"
        return "N/A"
