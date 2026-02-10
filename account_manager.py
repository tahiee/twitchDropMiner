from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

from account import Account, AccountStatus
from utils import json_load, json_save
from constants import ACCOUNTS_DIR, ACCOUNTS_DB, COOKIES_PATH

if TYPE_CHECKING:
    from constants import JsonType


logger = logging.getLogger("TwitchDrops")


class AccountGroup:
    """Group of accounts with a maximum size of 20"""

    MAX_SIZE = 20

    def __init__(self, group_id: int, name: str, active: bool = False):
        self.id: int = group_id
        self.name: str = name
        self.active: bool = active
        self.accounts: list[Account] = []

    def __repr__(self) -> str:
        return f"AccountGroup({self.name}, size={len(self.accounts)}, active={self.active})"

    def can_add_account(self) -> bool:
        """Check if more accounts can be added to this group"""
        return len(self.accounts) < self.MAX_SIZE

    def add_account(self, account: Account) -> bool:
        """Add an account to this group"""
        if not self.can_add_account():
            logger.warning(f"Cannot add account to group {self.name}: max size reached")
            return False
        if account not in self.accounts:
            self.accounts.append(account)
            account.group_id = self.id
            return True
        return False

    def remove_account(self, account: Account) -> bool:
        """Remove an account from this group"""
        if account in self.accounts:
            self.accounts.remove(account)
            return True
        return False

    def to_dict(self) -> JsonType:
        """Convert group to dictionary for serialization"""
        return {
            "id": self.id,
            "name": self.name,
            "active": self.active,
        }

    @classmethod
    def from_dict(cls, data: JsonType) -> AccountGroup:
        """Create group from dictionary"""
        return cls(
            group_id=data["id"],
            name=data["name"],
            active=data.get("active", False),
        )


class AccountManager:
    """Manages multiple accounts and account groups"""

    def __init__(self):
        self.accounts: dict[str, Account] = {}
        self.groups: dict[int, AccountGroup] = {}
        self._next_group_id: int = 1

        # Ensure accounts directory exists
        ACCOUNTS_DIR.mkdir(parents=True, exist_ok=True)

        # Perform migration if needed
        self._migrate_legacy_cookies()

        # Load accounts from database
        self.load_accounts()

    def _migrate_legacy_cookies(self) -> None:
        """
        Migrate old single-account cookies.jar to new accounts structure.
        Creates a default account in accounts/default/ directory.
        """
        if COOKIES_PATH.exists() and not ACCOUNTS_DB.exists():
            logger.info("Migrating legacy cookies.jar to new account structure")

            # Create default account directory
            default_account_dir = ACCOUNTS_DIR / "default"
            default_account_dir.mkdir(parents=True, exist_ok=True)

            # Move cookies.jar to default account
            new_cookies_path = default_account_dir / "cookies.jar"
            COOKIES_PATH.rename(new_cookies_path)

            # Create default account
            default_account = Account(
                account_id="default",
                display_name="Default Account",
                cookies_path=new_cookies_path,
                enabled=True,
                group_id=0,
            )

            # Create default group
            default_group = AccountGroup(0, "Default", active=True)
            default_group.add_account(default_account)

            # Save the migrated account
            self.accounts[default_account.account_id] = default_account
            self.groups[default_group.id] = default_group
            self.save_accounts()

            logger.info(f"Migration complete: created default account at {new_cookies_path}")

    def load_accounts(self) -> None:
        """Load accounts and groups from the accounts database"""
        if not ACCOUNTS_DB.exists():
            logger.info("No accounts database found, starting with empty state")
            return

        try:
            data: JsonType = json_load(ACCOUNTS_DB, {})

            # Load groups
            for group_data in data.get("groups", []):
                group = AccountGroup.from_dict(group_data)
                self.groups[group.id] = group
                if group.id >= self._next_group_id:
                    self._next_group_id = group.id + 1

            # Load accounts
            for account_data in data.get("accounts", []):
                account = Account.from_dict(account_data)
                self.accounts[account.account_id] = account

                # Add account to its group
                if account.group_id in self.groups:
                    self.groups[account.group_id].add_account(account)

            logger.info(f"Loaded {len(self.accounts)} accounts in {len(self.groups)} groups")

        except Exception as e:
            logger.error(f"Failed to load accounts: {e}")

    def save_accounts(self) -> None:
        """Save accounts and groups to the accounts database"""
        try:
            data: JsonType = {
                "groups": [group.to_dict() for group in self.groups.values()],
                "accounts": [account.to_dict() for account in self.accounts.values()],
            }
            json_save(ACCOUNTS_DB, data, sort=True)
            logger.debug("Accounts database saved")
        except Exception as e:
            logger.error(f"Failed to save accounts: {e}")

    def add_account(
        self,
        account_id: str,
        display_name: str,
        cookies_path: Path,
        group_id: int = 0,
    ) -> Account | None:
        """Add a new account"""
        if account_id in self.accounts:
            logger.warning(f"Account {account_id} already exists")
            return None

        # Verify group exists and has space
        if group_id not in self.groups:
            logger.error(f"Group {group_id} does not exist")
            return None

        group = self.groups[group_id]
        if not group.can_add_account():
            logger.error(f"Group {group.name} is full (max {AccountGroup.MAX_SIZE} accounts)")
            return None

        # Create account
        account = Account(account_id, display_name, cookies_path, enabled=True, group_id=group_id)
        self.accounts[account_id] = account
        group.add_account(account)

        self.save_accounts()
        logger.info(f"Added account: {account}")
        return account

    def remove_account(self, account_id: str) -> bool:
        """Remove an account"""
        if account_id not in self.accounts:
            logger.warning(f"Account {account_id} not found")
            return False

        account = self.accounts[account_id]

        # Remove from group
        if account.group_id in self.groups:
            self.groups[account.group_id].remove_account(account)

        # Remove from manager
        del self.accounts[account_id]

        self.save_accounts()
        logger.info(f"Removed account: {account_id}")
        return True

    def get_active_accounts(self, group_id: int | None = None) -> list[Account]:
        """
        Get all active (enabled) accounts, optionally filtered by group.

        Args:
            group_id: If specified, only return accounts from this group.
                     If None, return accounts from the active group.
        """
        if group_id is None:
            # Find the active group
            active_groups = [g for g in self.groups.values() if g.active]
            if not active_groups:
                return []
            group_id = active_groups[0].id

        if group_id not in self.groups:
            return []

        return [acc for acc in self.groups[group_id].accounts if acc.enabled]

    def create_group(self, name: str, active: bool = False) -> AccountGroup:
        """Create a new account group"""
        group_id = self._next_group_id
        self._next_group_id += 1

        # If setting as active, deactivate other groups
        if active:
            for group in self.groups.values():
                group.active = False

        group = AccountGroup(group_id, name, active)
        self.groups[group_id] = group

        self.save_accounts()
        logger.info(f"Created group: {group}")
        return group

    def delete_group(self, group_id: int) -> bool:
        """Delete a group (cannot delete if it has accounts)"""
        if group_id not in self.groups:
            logger.warning(f"Group {group_id} not found")
            return False

        group = self.groups[group_id]
        if group.accounts:
            logger.error(f"Cannot delete group {group.name}: still contains accounts")
            return False

        del self.groups[group_id]
        self.save_accounts()
        logger.info(f"Deleted group: {group_id}")
        return True

    def rename_group(self, group_id: int, new_name: str) -> bool:
        """Rename a group"""
        if group_id not in self.groups:
            logger.warning(f"Group {group_id} not found")
            return False

        self.groups[group_id].name = new_name
        self.save_accounts()
        logger.info(f"Renamed group {group_id} to {new_name}")
        return True

    def set_active_group(self, group_id: int) -> bool:
        """Set a group as the active group (only one can be active)"""
        if group_id not in self.groups:
            logger.warning(f"Group {group_id} not found")
            return False

        # Deactivate all groups
        for group in self.groups.values():
            group.active = False

        # Activate the specified group
        self.groups[group_id].active = True

        self.save_accounts()
        logger.info(f"Set active group: {self.groups[group_id].name}")
        return True

    def move_account_to_group(self, account_id: str, target_group_id: int) -> bool:
        """Move an account to a different group"""
        if account_id not in self.accounts:
            logger.warning(f"Account {account_id} not found")
            return False

        if target_group_id not in self.groups:
            logger.warning(f"Group {target_group_id} not found")
            return False

        account = self.accounts[account_id]
        target_group = self.groups[target_group_id]

        # Check if target group has space
        if not target_group.can_add_account():
            logger.error(f"Target group {target_group.name} is full")
            return False

        # Remove from current group
        if account.group_id in self.groups:
            self.groups[account.group_id].remove_account(account)

        # Add to target group
        target_group.add_account(account)

        self.save_accounts()
        logger.info(f"Moved account {account_id} to group {target_group.name}")
        return True

    def get_account(self, account_id: str) -> Account | None:
        """Get an account by ID"""
        return self.accounts.get(account_id)

    def get_group(self, group_id: int) -> AccountGroup | None:
        """Get a group by ID"""
        return self.groups.get(group_id)
