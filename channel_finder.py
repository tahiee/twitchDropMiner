from __future__ import annotations

import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from twitch import Twitch
    from utils import Game
    from channel import Channel


logger = logging.getLogger("TwitchDrops")


class SmartChannelFinder:
    """
    Enhanced channel discovery system that goes beyond basic GameDirectory queries.
    Implements multiple strategies to find the best channels for drop mining.
    """

    def __init__(self, twitch: Twitch):
        self.twitch: Twitch = twitch

    async def find_channels(
        self,
        game: Game,
        existing_channels: set[Channel],
        limit: int = 30
    ) -> set[Channel]:
        """
        Find channels streaming the given game using multiple strategies.

        Args:
            game: The game to find channels for
            existing_channels: Channels we already know about (to avoid duplicates)
            limit: Maximum number of channels to return

        Returns:
            Set of Channel objects found
        """
        found_channels: set[Channel] = set()

        # Strategy 1: Standard GameDirectory GQL (existing behavior)
        try:
            standard_channels = await self.twitch.get_live_streams(game, drops_enabled=True)
            found_channels.update(standard_channels)
            logger.debug(f"Strategy 1 (GameDirectory): Found {len(standard_channels)} channels for {game.name}")
        except Exception as e:
            logger.warning(f"Strategy 1 failed for {game.name}: {e}")

        # Strategy 2: Paginated results (fetch multiple pages if available)
        # This would require modifying get_live_streams to support pagination
        # For now, we rely on the limit parameter in the GQL query

        # Strategy 3: Cross-reference with campaign ACL channels
        # Check if any campaigns for this game have ACL-based channels
        try:
            acl_channels = await self._get_acl_channels_for_game(game)
            if acl_channels:
                found_channels.update(acl_channels)
                logger.debug(f"Strategy 3 (ACL): Found {len(acl_channels)} ACL channels for {game.name}")
        except Exception as e:
            logger.warning(f"Strategy 3 failed for {game.name}: {e}")

        # Strategy 4: Prefer high-viewer channels for stability
        # Sort found channels by viewers (this is already done in the main code)
        # We just ensure we're returning channels with good viewership

        # Remove channels we already have
        found_channels.difference_update(existing_channels)

        # Verify drops are actually available on these channels
        verified_channels = await self.verify_drops_available(found_channels)

        # Limit to requested amount
        if len(verified_channels) > limit:
            # Sort by viewers and take top N
            sorted_channels = sorted(
                verified_channels,
                key=lambda ch: ch._stream.viewers if ch._stream else 0,
                reverse=True
            )
            verified_channels = set(sorted_channels[:limit])

        logger.info(f"SmartChannelFinder: Found {len(verified_channels)} channels for {game.name}")
        return verified_channels

    async def _get_acl_channels_for_game(self, game: Game) -> set[Channel]:
        """
        Get ACL-based channels for campaigns of this game.
        """
        acl_channels: set[Channel] = set()

        for campaign in self.twitch.inventory:
            if campaign.game == game and campaign.allowed_channels:
                acl_channels.update(campaign.allowed_channels)

        # Check if these ACL channels are actually online
        if acl_channels:
            await self.twitch.bulk_check_online(acl_channels)

        # Filter to only online channels
        return {ch for ch in acl_channels if ch.online}

    async def verify_drops_available(self, channels: set[Channel]) -> set[Channel]:
        """
        Verify that drops are actually available on the given channels.
        For now, this is a passthrough - in the future could query each channel.
        """
        # If available_drops_check is enabled, we need to verify
        if self.twitch.settings.available_drops_check:
            # TODO: Implement actual drops verification per channel
            # This would involve querying AvailableDrops GQL for each channel
            pass

        # For now, return all channels (they were already filtered by drops_enabled)
        return channels
