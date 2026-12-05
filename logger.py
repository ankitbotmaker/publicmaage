# logger.py - Log channel notifications (channel additions only)
import html
import logging
from datetime import datetime
from telegram.ext import ContextTypes

logger = logging.getLogger(__name__)


class ActivityLogger:
    def __init__(self, log_channel_id: int | str | None = None):
        self.log_channel_id = log_channel_id
        self.enabled = bool(log_channel_id)

    async def log_channel_registration(
        self,
        context: ContextTypes.DEFAULT_TYPE,
        channel_id: str,
        channel_name: str,
        is_new: bool,
        user_id: int = None,
        username: str = None,
        channel_username: str = None,
        member_count: int = 0,
        method: str = None,
    ):
        """Send a log message to LOG_CHANNEL_ID only when a new channel is added."""
        if not self.enabled or not self.log_channel_id or not is_new:
            return

        try:
            timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            user_line = f"👤 Added By: <code>{user_id}</code>" if user_id else "👤 Added By: Unknown"
            if username:
                user_line += f" (@{html.escape(username)})"

            ch_user_line = (
                f"\n🔗 Username: @{html.escape(channel_username)}"
                if channel_username
                else ""
            )
            members_line = f"\n👥 Members: {member_count}" if member_count else ""
            method_line = f"\n📌 Source: {html.escape(method)}" if method else ""

            log_message = (
                f"📺 <b>New Channel Added</b>\n\n"
                f"📝 Name: {html.escape(channel_name or 'Unknown')}\n"
                f"🆔 Channel ID: <code>{html.escape(str(channel_id))}</code>"
                f"{ch_user_line}"
                f"{members_line}"
                f"{method_line}\n"
                f"{user_line}\n"
                f"⏰ Time: {timestamp}"
            )
            await context.bot.send_message(
                chat_id=self.log_channel_id,
                text=log_message,
                parse_mode='HTML',
            )
        except Exception as e:
            logger.error(f"Error logging channel addition: {e}")
