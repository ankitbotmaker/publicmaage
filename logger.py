# logger.py - Activity logging to a dedicated channel
import logging
from telegram import Update
from telegram.ext import ContextTypes
from datetime import datetime
import html
import asyncio

logger = logging.getLogger(__name__)

class ActivityLogger:
    def __init__(self, log_channel_id: str = None):
        self.log_channel_id = log_channel_id
        self.enabled = bool(log_channel_id)
    
    async def log_activity(self, context: ContextTypes.DEFAULT_TYPE, activity_type: str, details: str, user_id: int = None, username: str = None):
        """Log activity to the log channel"""
        if not self.enabled or not self.log_channel_id:
            return
        
        try:
            timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            
            user_info = ""
            if user_id:
                user_info = f"👤 User: {user_id}"
                if username:
                    user_info += f" (@{username})"
            
            log_message = f"""
🪵 **Activity Log** - {activity_type}

⏰ Time: {timestamp}
{user_info}
📝 Details: {details}
"""
            await context.bot.send_message(
                chat_id=self.log_channel_id,
                text=log_message,
                parse_mode='Markdown'
            )
            
        except Exception as e:
            logger.error(f"Error logging activity: {e}")
    
    async def log_broadcast(self, context: ContextTypes.DEFAULT_TYPE, broadcast_id: str, message_text: str, total_channels: int, successful: int, failed: int, user_id: int = None, username: str = None):
        """Log broadcast activity"""
        if not self.enabled:
            return
        
        # Truncate long message text
        if len(message_text) > 200:
            message_text = message_text[:200] + "..."
        
        details = f"""
📢 Broadcast Sent
🆔 Broadcast ID: `{broadcast_id}`
📊 Stats: {successful}/{total_channels} successful
📋 Message Preview: {html.escape(message_text)}
"""
        await self.log_activity(context, "BROADCAST", details, user_id, username)
    
    async def log_ban_operation(self, context: ContextTypes.DEFAULT_TYPE, operation: str, user_id: int, total_channels: int, successful: int, failed: int, admin_id: int = None, admin_username: str = None):
        """Log ban/unban operations"""
        if not self.enabled:
            return
        
        details = f"""
🔨 {operation.title()} Operation
👤 Target User: {user_id}
📊 Stats: {successful}/{total_channels} successful
❌ Failed: {failed}
"""
        await self.log_activity(context, f"USER_{operation.upper()}", details, admin_id, admin_username)
    
    async def log_channel_registration(self, context: ContextTypes.DEFAULT_TYPE, channel_id: str, channel_name: str, is_new: bool, user_id: int = None, username: str = None):
        """Log channel registration"""
        if not self.enabled:
            return
        
        action = "New Registration" if is_new else "Activity Update"
        details = f"""
📺 Channel {action}
📝 Name: {html.escape(channel_name)}
🆔 ID: {channel_id}
"""
        await self.log_activity(context, "CHANNEL_REGISTRATION", details, user_id, username)
    
    async def log_command_usage(self, context: ContextTypes.DEFAULT_TYPE, command: str, user_id: int, username: str = None, args: str = None):
        """Log command usage"""
        if not self.enabled:
            return
        
        details = f"Command: /{command}"
        if args:
            details += f" {args}"
        
        await self.log_activity(context, "COMMAND", details, user_id, username)
    
    async def log_error(self, context: ContextTypes.DEFAULT_TYPE, error_message: str, command: str = None, user_id: int = None):
        """Log errors"""
        if not self.enabled:
            return
        
        details = f"Error: {error_message}"
        if command:
            details += f" (Command: /{command})"
        
        await self.log_activity(context, "ERROR", details, user_id)
