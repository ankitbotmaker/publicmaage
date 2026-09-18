# father_broadcast.py - Father bot broadcast functionality

"""Implements the /fbroadcast command.
The Father bot stores child‑bot tokens in the `bots` collection (see mongodb_database.py).
For each stored token it retrieves the list of user IDs that ever interacted with that child bot
(`bot_users` collection) and forwards the supplied message to all those users.
The command works in two ways:
1️⃣ `/fbroadcast <text>` – the text after the command is broadcast.
2️⃣ Reply to any message with `/fbroadcast` – the replied‑to message (text, caption or media) is broadcast.
"""

import asyncio
import html
import logging
from telegram import Update, Bot
from telegram.ext import ContextTypes

logger = logging.getLogger(__name__)


class FatherBroadcastManager:
    def __init__(self, database):
        self.db = database

    async def _send_to_user(self, bot_token: str, user_id: int, message_content: dict):
        """Send a single message to a user using a temporary Bot instance.
        `message_content` contains keys that mimic the attributes of a Telegram Message
        (text, caption, entities, photo, video, document, audio, voice, etc.).
        """
        try:
            child_bot = Bot(token=bot_token)
            # Text message
            if "text" in message_content and message_content["text"]:
                await child_bot.send_message(
                    chat_id=user_id,
                    text=message_content["text"],
                    entities=message_content.get("entities"),
                    parse_mode=None,
                )
            # Media with caption
            elif "caption" in message_content and "photo" in message_content:
                await child_bot.send_photo(
                    chat_id=user_id,
                    photo=message_content["photo"],
                    caption=message_content["caption"],
                    caption_entities=message_content.get("caption_entities"),
                    parse_mode=None,
                )
            elif "caption" in message_content and "video" in message_content:
                await child_bot.send_video(
                    chat_id=user_id,
                    video=message_content["video"],
                    caption=message_content["caption"],
                    caption_entities=message_content.get("caption_entities"),
                    parse_mode=None,
                )
            elif "caption" in message_content and "document" in message_content:
                await child_bot.send_document(
                    chat_id=user_id,
                    document=message_content["document"],
                    caption=message_content["caption"],
                    caption_entities=message_content.get("caption_entities"),
                    parse_mode=None,
                )
            else:
                # Fallback – try sending plain text "Unsupported" notice
                await child_bot.send_message(
                    chat_id=user_id,
                    text="⚠️ Unsupported broadcast content.",
                )
            return True, None
        except Exception as e:
            logger.warning(f"Broadcast to user {user_id} failed (bot token {bot_token[:4]}••): {e}")
            return False, str(e)

    async def fbroadcast(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """/fbroadcast command implementation.
        Admin‑only. Sends the supplied text *or* the replied‑to message to **every** user of **all** child bots.
        """
        # ------------------------------------------------------------------
        # 1️⃣ Permission check (admin only)
        # ------------------------------------------------------------------
        bot_instance = context.bot_data.get("bot_instance")
        if not bot_instance:
            await update.message.reply_text("❌ Bot instance not initialised.")
            return
        admin_ids = bot_instance.db.admin_ids if hasattr(bot_instance.db, "admin_ids") else []
        if update.effective_user.id not in admin_ids:
            await update.message.reply_text("❌ You don't have permission to use this command.")
            return

        # ------------------------------------------------------------------
        # 2️⃣ Determine the payload to broadcast
        # ------------------------------------------------------------------
        if update.message.reply_to_message:
            src = update.message.reply_to_message
            payload = {}
            if src.text:
                payload["text"] = src.text
                payload["entities"] = src.entities
            elif src.caption:
                payload["caption"] = src.caption
                payload["caption_entities"] = src.caption_entities
                # Attach the first available media file_id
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
            else:
                await update.message.reply_text("⚠️ Replied message has no recognizable content to broadcast.")
                return
        else:
            # Text after the command
            text = " ".join(context.args).strip()
            if not text:
                await update.message.reply_text(
                    "⚠️ Usage: /fbroadcast <text>\nOr reply to a message with /fbroadcast to forward that message.")
                return
            payload = {"text": text}

        # ------------------------------------------------------------------
        # 3️⃣ Load all child‑bot tokens
        # ------------------------------------------------------------------
        child_tokens = bot_instance.db.get_all_bot_tokens()
        if not child_tokens:
            await update.message.reply_text("❌ No child‑bot tokens registered. Use /addbot to add them.")
            return

        # ------------------------------------------------------------------
        # 4️⃣ Broadcast loop (with rate‑limit friendly delay)
        # ------------------------------------------------------------------
        status_msg = await update.message.reply_text("🔄 Starting father‑broadcast…")
        total_success = 0
        total_failed = 0
        total_users = 0
        for token_index, token in enumerate(child_tokens, 1):
            user_ids = bot_instance.db.get_user_ids_for_bot(token)
            total_users += len(user_ids)
            for uid in user_ids:
                success, _ = await self._send_to_user(token, uid, payload)
                if success:
                    total_success += 1
                else:
                    total_failed += 1
                # Respect the 30 msg/sec per‑bot limit (≈0.04 s per message)
                await asyncio.sleep(0.04)
            # Update progress each token batch
            if token_index % 3 == 0 or token_index == len(child_tokens):
                await status_msg.edit_text(
                    f"🔄 Broadcasting…\n✅ Sent: {total_success}\n❌ Failed: {total_failed}\n🧑‍🤝‍🧑 Users processed: {total_success + total_failed}/{total_users}\n🤖 Tokens processed: {token_index}/{len(child_tokens)}"
                )
        # ------------------------------------------------------------------
        # 5️⃣ Final summary
        # ------------------------------------------------------------------
        await status_msg.edit_text(
            f"✅ **Father‑broadcast completed**\n\n" 
            f"📊 Total users targeted: {total_users}\n" 
            f"✅ Successful sends: {total_success}\n" 
            f"❌ Failed sends: {total_failed}\n"
        )

        # Optional: log the broadcast (depends on ActivityLogger implementation)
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
