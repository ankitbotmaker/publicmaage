# father_broadcast.py - Father bot broadcast functionality

import asyncio
import logging
from telegram import Update, Bot
from telegram.ext import ContextTypes
from config import ADMIN_IDS

logger = logging.getLogger(__name__)


class FatherBroadcastManager:
    def __init__(self, database):
        self.db = database

    async def _send_to_user(self, child_bot: Bot, bot_token: str, user_id: int, message_content: dict):
        """Send a single message to a user using a shared child Bot instance."""
        try:
            if message_content.get("text"):
                await child_bot.send_message(
                    chat_id=user_id,
                    text=message_content["text"],
                    entities=message_content.get("entities"),
                    parse_mode=None,
                )
            elif "photo" in message_content:
                await child_bot.send_photo(
                    chat_id=user_id,
                    photo=message_content["photo"],
                    caption=message_content.get("caption"),
                    caption_entities=message_content.get("caption_entities"),
                    parse_mode=None,
                )
            elif "video" in message_content:
                await child_bot.send_video(
                    chat_id=user_id,
                    video=message_content["video"],
                    caption=message_content.get("caption"),
                    caption_entities=message_content.get("caption_entities"),
                    parse_mode=None,
                )
            elif "document" in message_content:
                await child_bot.send_document(
                    chat_id=user_id,
                    document=message_content["document"],
                    caption=message_content.get("caption"),
                    caption_entities=message_content.get("caption_entities"),
                    parse_mode=None,
                )
            elif "voice" in message_content:
                await child_bot.send_voice(
                    chat_id=user_id,
                    voice=message_content["voice"],
                    caption=message_content.get("caption"),
                    caption_entities=message_content.get("caption_entities"),
                    parse_mode=None,
                )
            elif "audio" in message_content:
                await child_bot.send_audio(
                    chat_id=user_id,
                    audio=message_content["audio"],
                    caption=message_content.get("caption"),
                    caption_entities=message_content.get("caption_entities"),
                    parse_mode=None,
                )
            elif "animation" in message_content:
                await child_bot.send_animation(
                    chat_id=user_id,
                    animation=message_content["animation"],
                    caption=message_content.get("caption"),
                    caption_entities=message_content.get("caption_entities"),
                    parse_mode=None,
                )
            else:
                await child_bot.send_message(
                    chat_id=user_id,
                    text="⚠️ Unsupported broadcast content.",
                )
            return True, None
        except Exception as e:
            logger.warning(f"Broadcast to user {user_id} failed (bot token {bot_token[:4]}••): {e}")
            return False, str(e)

    async def fbroadcast(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """/fbroadcast command implementation (Admin-only)."""
        bot_instance = context.bot_data.get("bot_instance")
        if not bot_instance:
            await update.effective_message.reply_text("❌ Bot instance not initialised.")
            return

        user_id = update.effective_user.id
        dynamic_admins = bot_instance.db.get_bot_admins() if hasattr(bot_instance.db, "get_bot_admins") else []
        if user_id not in ADMIN_IDS and user_id not in dynamic_admins:
            await update.effective_message.reply_text("❌ You don't have permission to use this command.")
            return

        if update.message.reply_to_message:
            src = update.message.reply_to_message
            payload = {}
            if src.text:
                payload["text"] = src.text
                payload["entities"] = src.entities
            else:
                if src.caption:
                    payload["caption"] = src.caption
                    payload["caption_entities"] = src.caption_entities
                if src.photo:
                    payload["photo"] = src.photo[-1].file_id
                elif src.video:
                    payload["video"] = src.video.file_id
                elif src.document:
                    payload["document"] = src.document.file_id
                elif src.voice:
                    payload["voice"] = src.voice.file_id
                elif src.audio:
                    payload["audio"] = src.audio.file_id
                elif src.animation:
                    payload["animation"] = src.animation.file_id
                elif src.caption:
                    payload["text"] = src.caption
                    payload["entities"] = src.caption_entities
                else:
                    await update.effective_message.reply_text("⚠️ Replied message has no recognizable content to broadcast.")
                    return
        else:
            text = " ".join(context.args).strip()
            if not text:
                await update.effective_message.reply_text(
                    "⚠️ Usage: /fbroadcast <text>\nOr reply to a message with /fbroadcast to forward that message."
                )
                return
            payload = {"text": text}

        child_tokens = bot_instance.db.get_all_bot_tokens()
        if not child_tokens:
            await update.effective_message.reply_text("❌ No child-bot tokens registered. Use /addbot <token> to add them.")
            return

        status_msg = await update.effective_message.reply_text("🔄 Starting father-broadcast…")
        total_success = 0
        total_failed = 0
        total_users = 0

        for token_index, token in enumerate(child_tokens, 1):
            user_ids = bot_instance.db.get_user_ids_for_bot(token)
            total_users += len(user_ids)
            child_bot = Bot(token=token)
            async with child_bot:
                for uid in user_ids:
                    success, _ = await self._send_to_user(child_bot, token, uid, payload)
                    if success:
                        total_success += 1
                    else:
                        total_failed += 1
                    await asyncio.sleep(0.04)

            if token_index % 3 == 0 or token_index == len(child_tokens):
                try:
                    await status_msg.edit_text(
                        f"🔄 Broadcasting…\n✅ Sent: {total_success}\n❌ Failed: {total_failed}\n"
                        f"🧑‍🤝‍🧑 Users processed: {total_success + total_failed}/{total_users}\n"
                        f"🤖 Tokens processed: {token_index}/{len(child_tokens)}"
                    )
                except Exception:
                    pass

        summary = (
            f"✅ **Father-broadcast completed**\n\n"
            f"📊 Total users targeted: {total_users}\n"
            f"✅ Successful sends: {total_success}\n"
            f"❌ Failed sends: {total_failed}\n"
        )
        try:
            await status_msg.edit_text(summary, parse_mode="Markdown")
        except Exception:
            await update.effective_message.reply_text(summary, parse_mode="Markdown")

        try:
            if hasattr(bot_instance, "activity_logger"):
                await bot_instance.activity_logger.log_activity(
                    context=context,
                    activity_type="FATHER_BROADCAST",
                    details=f"Sent to {total_users} users across {len(child_tokens)} bots",
                    user_id=update.effective_user.id,
                    username=update.effective_user.username,
                )
        except Exception as e:
            logger.error(f"Error logging father broadcast: {e}")
