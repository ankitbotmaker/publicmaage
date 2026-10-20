# reaction_manager.py - Manage permanent channel reactions using Pyrogram User Session
import logging
import asyncio
import re
from pyrogram.raw.functions.messages import SetChatAvailableReactions
from pyrogram.raw.types import ChatReactionsSome, ReactionEmoji
from pyrogram.errors import (
    FloodWait,
    PeerIdInvalid,
    RPCError,
)

logger = logging.getLogger(__name__)

# Telegram's official standard free reaction emojis (from messages.GetAvailableReactions)
ALLOWED_TELEGRAM_REACTIONS = {
    '\u2764', '\U0001f44d', '\U0001f44e', '\U0001f525', '\U0001f970', '\U0001f44f', '\U0001f601', '\U0001f914',
    '\U0001f92f', '\U0001f631', '\U0001f92c', '\U0001f622', '\U0001f389', '\U0001f929', '\U0001f92e', '\U0001f4a9',
    '\U0001f64f', '\U0001f44c', '\U0001f54a', '\U0001f921', '\U0001f971', '\U0001f974', '\U0001f60d', '\U0001f433',
    '\u2764\u200d\U0001f525', '\U0001f31a', '\U0001f32d', '\U0001f4af', '\U0001f923', '\u26a1', '\U0001f34c', '\U0001f3c6',
    '\U0001f494', '\U0001f928', '\U0001f610', '\U0001f353', '\U0001f37e', '\U0001f48b', '\U0001f595', '\U0001f608',
    '\U0001f634', '\U0001f62d', '\U0001f913', '\U0001f47b', '\U0001f468\u200d\U0001f4bb', '\U0001f440', '\U0001f383', '\U0001f648',
    '\U0001f607', '\U0001f628', '\U0001f91d', '\u270d', '\U0001f917', '\U0001fae1', '\U0001f385', '\U0001f384',
    '\u2603', '\U0001f485', '\U0001f92a', '\U0001f5ff', '\U0001f192', '\U0001f498', '\U0001f649', '\U0001f984',
    '\U0001f618', '\U0001f48a', '\U0001f64a', '\U0001f60e', '\U0001f47e', '\U0001f937\u200d\u2642', '\U0001f937', '\U0001f937\u200d\u2640',
    '\U0001f621', '\U0001f602'
}


class ReactionManager:
    def __init__(self, db, session_manager=None):
        self.db = db
        self.session_manager = session_manager

    def _get_session_manager(self):
        """Get or lazily instantiate SessionManager"""
        if not self.session_manager:
            from session_manager import SessionManager
            self.session_manager = SessionManager(self.db)
        return self.session_manager

    def parse_emojis(self, text: str) -> list[str]:
        """
        Extract list of individual emojis from user input.
        Supports space-separated, comma-separated, or concatenated emojis.
        Normalizes skin tones and variation selectors to Telegram supported format.
        Deduplicates while preserving order and limits to max 20 emojis.
        """
        if not text:
            return []

        pattern = re.compile(r'[\U00010000-\U0010ffff](?:[\U0001f3fb-\U0001f3ff])?|\u2764\ufe0f|[\u2600-\u2bbf]\ufe0f?')
        raw_emojis = pattern.findall(text)

        cleaned = []
        for e in raw_emojis:
            # Strip skin tone modifiers (U+1F3FB to U+1F3FF) and variation selectors (\ufe0f)
            base = re.sub(r'[\U0001f3fb-\U0001f3ff]|\ufe0f', '', e)
            if base in ALLOWED_TELEGRAM_REACTIONS and base not in cleaned:
                cleaned.append(base)
            elif e in ALLOWED_TELEGRAM_REACTIONS and e not in cleaned:
                cleaned.append(e)

        # Telegram channel reaction limit is 20
        return cleaned[:20]

    def get_configured_reactions(self) -> list[str]:
        """Get currently configured allowed reactions from database"""
        raw = self.db.get_allowed_reactions()
        if not raw:
            return []
        # Ensure any previously stored reactions are sanitized
        text = " ".join(raw)
        return self.parse_emojis(text)

    def set_configured_reactions(self, reactions: list[str]) -> bool:
        """Save configured allowed reactions to database"""
        sanitized = self.parse_emojis(" ".join(reactions))
        return self.db.set_allowed_reactions(sanitized)

    async def apply_to_channel(
        self,
        bot_or_chat_id=None,
        chat_id=None,
        reactions: list[str] = None,
        client=None
    ) -> tuple[bool, str]:
        """
        Apply available reactions to a channel using Pyrogram User Session MTProto SetChatAvailableReactions.
        Supports signatures:
          apply_to_channel(bot, chat_id, reactions, client=None)
          apply_to_channel(chat_id, reactions=reactions, client=None)
        Returns: (success: bool, message: str)
        """
        if isinstance(chat_id, (list, tuple)):
            reactions = chat_id
            target_chat_id = bot_or_chat_id
        elif chat_id is not None:
            target_chat_id = chat_id
        else:
            target_chat_id = bot_or_chat_id

        if target_chat_id is None:
            return False, "Chat ID is required."

        if reactions is None:
            reactions = self.get_configured_reactions()

        if not reactions:
            return False, "No valid reactions configured."

        # Sanitize reactions list
        valid_reactions = self.parse_emojis(" ".join(reactions))
        if not valid_reactions:
            return False, "No valid Telegram reactions found in specified list."

        sm = self._get_session_manager()
        _own_client = client is None

        if client is None:
            client = await sm.get_client()

        if not client:
            return False, "User session not active. Please log in with /login first."

        try:
            target_id = int(target_chat_id)
            try:
                peer = await client.resolve_peer(target_id)
            except Exception:
                try:
                    await client.get_chat(target_id)
                    peer = await client.resolve_peer(target_id)
                except PeerIdInvalid:
                    return False, "User session account is not a member of this channel. Add the logged-in account as admin first."
                except Exception as e:
                    err_str = str(e).upper()
                    if "NOT_FOUND" in err_str or "NOT FOUND" in err_str or "PEER_ID_INVALID" in err_str:
                        return False, "User session account is not a member of this channel."
                    return False, f"Could not resolve channel: {e}"

            # Prepare reactions list for MTProto
            reaction_objs = [ReactionEmoji(emoticon=e) for e in valid_reactions]
            available_reactions = ChatReactionsSome(reactions=reaction_objs)

            try:
                await client.invoke(
                    SetChatAvailableReactions(
                        peer=peer,
                        available_reactions=available_reactions
                    )
                )
                logger.info(f"✅ Successfully set {len(valid_reactions)} reactions for channel {target_id}")
                return True, f"Reactions set: {' '.join(valid_reactions)}"

            except FloodWait as fw:
                if fw.value <= 5:
                    logger.warning(f"⚠️ Short FloodWait {fw.value}s for {target_id}. Sleeping and retrying...")
                    await asyncio.sleep(fw.value + 1)
                    await client.invoke(
                        SetChatAvailableReactions(
                            peer=peer,
                            available_reactions=available_reactions
                        )
                    )
                    return True, f"Reactions set: {' '.join(valid_reactions)}"
                else:
                    return False, f"Telegram FloodWait ({fw.value}s). Please wait before retrying."

            except RPCError as rpc_err:
                err_msg = getattr(rpc_err, 'MESSAGE', str(rpc_err))
                err_msg_upper = err_msg.upper() if err_msg else ""
                if "CHAT_NOT_MODIFIED" in err_msg_upper:
                    return True, f"Reactions already set: {' '.join(valid_reactions)}"
                elif "CHAT_ADMIN_REQUIRED" in err_msg_upper or "not enough rights" in err_msg.lower():
                    return False, "User session account needs 'Change Channel Info' admin right in this channel."
                elif "PEER_ID_INVALID" in err_msg_upper:
                    return False, "User session account is not a member of this channel."
                elif "USER_NOT_PARTICIPANT" in err_msg_upper or "CHANNEL_PRIVATE" in err_msg_upper:
                    return False, "User session account is not a member of this channel."
                elif "CHANNEL_INVALID" in err_msg_upper or "NOT_FOUND" in err_msg_upper or "NOT FOUND" in err_msg_upper:
                    return False, "Channel not accessible — user session account is not a member or admin."
                elif "REACTIONS_TOO_MANY" in err_msg_upper:
                    return False, "Telegram allows a maximum of 20 reactions per chat."
                return False, f"Telegram API error: {err_msg}"

        except Exception as e:
            logger.error(f"Unexpected error setting reactions for chat {target_chat_id}: {e}")
            return False, f"Error: {str(e)}"

        finally:
            if _own_client and client:
                try:
                    await client.stop()
                except Exception:
                    pass

    async def apply_to_all_channels(self, bot=None, reactions: list[str] = None) -> dict:
        """
        Apply reactions to all registered active channels using a single Pyrogram client connection.
        Returns summary dict with success, failed, and total counts.
        """
        if reactions is None:
            reactions = self.get_configured_reactions()

        valid_reactions = self.parse_emojis(" ".join(reactions))

        channels = self.db.get_registered_channels()
        total = len(channels)
        success_count = 0
        failed_count = 0
        failed_details = []

        sm = self._get_session_manager()
        client = await sm.get_client()

        if not client:
            return {
                "total": total,
                "success": 0,
                "failed": total,
                "failed_details": ["• User session not active. Please use /login first."],
                "reactions": valid_reactions
            }

        try:
            flood_wait_hit = False
            for ch in channels:
                channel_id = ch[0]
                channel_name = ch[1] or "Unknown Channel"

                if flood_wait_hit:
                    failed_count += 1
                    failed_details.append(f"• {channel_name} (`{channel_id}`): Skipped due to Telegram FloodWait on account.")
                    continue

                ok, msg = await self.apply_to_channel(
                    bot_or_chat_id=channel_id,
                    reactions=valid_reactions,
                    client=client
                )
                if ok:
                    success_count += 1
                else:
                    failed_count += 1
                    failed_details.append(f"• {channel_name} (`{channel_id}`): {msg}")
                    if "FloodWait" in msg:
                        flood_wait_hit = True

                # Gentle delay to avoid MTProto rate limits
                await asyncio.sleep(0.5)

        finally:
            if client:
                try:
                    await client.stop()
                except Exception:
                    pass

        return {
            "total": total,
            "success": success_count,
            "failed": failed_count,
            "failed_details": failed_details,
            "reactions": valid_reactions
        }
