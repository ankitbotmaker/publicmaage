# reaction_manager.py - Manage permanent channel reactions
import logging
import asyncio
import re
from telegram.error import BadRequest, Forbidden, TelegramError

logger = logging.getLogger(__name__)

# Try to import ReactionTypeEmoji from telegram
try:
    from telegram import ReactionTypeEmoji
except ImportError:
    ReactionTypeEmoji = None


class ReactionManager:
    def __init__(self, db):
        self.db = db

    def parse_emojis(self, text: str) -> list[str]:
        """
        Extract list of individual emojis from user input.
        Supports space-separated, comma-separated, or concatenated emojis.
        """
        if not text:
            return []
        cleaned = text.strip()
        tokens = [t.strip() for t in cleaned.replace(',', ' ').split() if t.strip()]
        if len(tokens) > 1:
            return tokens
        if len(tokens) == 1:
            # Handle concatenated emojis like 👍❤️🔥
            found = re.findall(r'[\U00010000-\U0010ffff]|\u2764\ufe0f|[\u2600-\u27bf]', tokens[0])
            return found if found else tokens
        return []

    def get_configured_reactions(self) -> list[str]:
        """Get currently configured allowed reactions from database"""
        return self.db.get_allowed_reactions()

    def set_configured_reactions(self, reactions: list[str]) -> bool:
        """Save configured allowed reactions to database"""
        return self.db.set_allowed_reactions(reactions)

    async def apply_to_channel(self, bot, chat_id, reactions: list[str] = None) -> tuple[bool, str]:
        """
        Apply available reactions to a channel using Telegram Bot API setChatAvailableReactions.
        Returns: (success: bool, message: str)
        """
        if reactions is None:
            reactions = self.get_configured_reactions()

        if not reactions:
            return False, "No reactions specified or configured."

        try:
            # Format reactions for Bot API
            if ReactionTypeEmoji:
                parsed_reactions = [ReactionTypeEmoji(emoji=e) for e in reactions]
            else:
                parsed_reactions = [{"type": "emoji", "emoji": e} for e in reactions]

            data = {
                "chat_id": chat_id,
                "available_reactions": parsed_reactions
            }

            await bot._post("setChatAvailableReactions", data)
            logger.info(f"✅ Successfully set {len(reactions)} reactions for channel {chat_id}")
            return True, f"Reactions set: {' '.join(reactions)}"

        except BadRequest as e:
            err = str(e)
            logger.warning(f"BadRequest setting reactions for chat {chat_id}: {err}")
            if "not enough rights" in err.lower() or "right" in err.lower():
                return False, "Bot needs 'Change Channel Info' admin permission."
            elif "chat not found" in err.lower():
                return False, "Chat not found or bot was removed."
            return False, f"Telegram error: {err}"

        except Forbidden as e:
            logger.warning(f"Forbidden setting reactions for chat {chat_id}: {e}")
            return False, "Bot is not an administrator in this channel."

        except TelegramError as e:
            logger.error(f"TelegramError setting reactions for chat {chat_id}: {e}")
            return False, f"Telegram API error: {str(e)}"

        except Exception as e:
            logger.error(f"Unexpected error setting reactions for chat {chat_id}: {e}")
            return False, f"Error: {str(e)}"

    async def apply_to_all_channels(self, bot, reactions: list[str] = None) -> dict:
        """
        Apply reactions to all registered active channels.
        Returns summary dict with success, failed, and total counts.
        """
        if reactions is None:
            reactions = self.get_configured_reactions()

        channels = self.db.get_registered_channels()
        total = len(channels)
        success_count = 0
        failed_count = 0
        failed_details = []

        for ch in channels:
            channel_id = ch[0]
            channel_name = ch[1] or "Unknown Channel"

            ok, msg = await self.apply_to_channel(bot, channel_id, reactions)
            if ok:
                success_count += 1
            else:
                failed_count += 1
                failed_details.append(f"• {channel_name} (`{channel_id}`): {msg}")

            # Delay to avoid hitting rate limits
            await asyncio.sleep(0.2)

        return {
            "total": total,
            "success": success_count,
            "failed": failed_count,
            "failed_details": failed_details,
            "reactions": reactions
        }
