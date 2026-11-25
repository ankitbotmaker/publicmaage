# clone.py - Interactive channel cloning via ConversationHandler
import logging
import asyncio
import time
from datetime import datetime
import html
from telegram import Update
from telegram.ext import ContextTypes, ConversationHandler, CommandHandler, MessageHandler, filters
from config import ADMIN_IDS

logger = logging.getLogger(__name__)

# Define states for the ConversationHandler
WAITING_FOR_SOURCE = 1
WAITING_FOR_TARGET = 2
WAITING_FOR_START_MSG = 3
WAITING_FOR_END_MSG = 4

class CloneManager:
    def __init__(self, db, message_forwarder):
        self.db = db
        self.forwarder = message_forwarder

    async def start_clone(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Start the /clone conversation"""
        # Admin check
        if update.effective_user.id not in ADMIN_IDS and update.effective_user.id not in self.db.get_bot_admins():
            await update.message.reply_text("❌ You don't have permission to use this command.")
            return ConversationHandler.END

        await update.message.reply_text(
            "🔄 **Interactive Channel Cloning**\n\n"
            "Let's clone a channel step by step. You can type /cancel at any time to abort.\n\n"
            "**Step 1:** Please send the link to any message from the **SOURCE** channel (the channel you want to copy FROM).\n"
            "Example: `https://t.me/c/1234567890/100` or `https://t.me/username/100`",
            parse_mode='Markdown'
        )
        return WAITING_FOR_SOURCE

    async def receive_source(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Receive source message link to extract chat_id"""
        link = update.message.text
        chat_id, _ = self.forwarder.parse_message_link(link)
        
        if not chat_id:
            await update.message.reply_text("❌ Invalid link format. Please try again or type /cancel.")
            return WAITING_FOR_SOURCE
            
        context.user_data['clone_source_id'] = chat_id
        
        await update.message.reply_text(
            f"✅ Source channel detected: `{chat_id}`\n\n"
            "**Step 2:** Now, please send the ID or username of the **TARGET** channel (the channel you want to copy TO).\n"
            "Make sure the bot is an admin there.\n"
            "Example: `-1001234567890` or `@targetchannel`",
            parse_mode='Markdown'
        )
        return WAITING_FOR_TARGET

    async def receive_target(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Receive target chat ID"""
        target_input = update.message.text.strip()
        
        # Basic validation
        try:
            if target_input.startswith('@'):
                target_chat_id = target_input
            elif target_input.startswith('-100'):
                target_chat_id = int(target_input)
            else:
                # Try to convert to int if it's a regular chat ID
                target_chat_id = int(target_input)
        except ValueError:
            await update.message.reply_text("❌ Invalid target chat ID. Use format: -100123456789 or @username. Try again or /cancel")
            return WAITING_FOR_TARGET

        context.user_data['clone_target_id'] = target_chat_id
        
        await update.message.reply_text(
            f"✅ Target channel set to: `{target_chat_id}`\n\n"
            "**Step 3:** Send the link to the **STARTING** message (the oldest message you want to start copying from).\n"
            "Example: `https://t.me/c/1234567890/10`",
            parse_mode='Markdown'
        )
        return WAITING_FOR_START_MSG

    async def receive_start_msg(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Receive start message link to extract message ID"""
        link = update.message.text
        _, start_msg_id = self.forwarder.parse_message_link(link)
        
        if not start_msg_id:
            await update.message.reply_text("❌ Invalid link format. Please try again or type /cancel.")
            return WAITING_FOR_START_MSG
            
        context.user_data['clone_start_msg'] = start_msg_id
        
        await update.message.reply_text(
            f"✅ Start message ID set to: `{start_msg_id}`\n\n"
            "**Step 4:** Send the link to the **ENDING** message (the most recent message you want to stop at).\n"
            "Example: `https://t.me/c/1234567890/5000`",
            parse_mode='Markdown'
        )
        return WAITING_FOR_END_MSG

    async def receive_end_msg(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Receive end message link and start the task"""
        link = update.message.text
        _, end_msg_id = self.forwarder.parse_message_link(link)
        
        if not end_msg_id:
            await update.message.reply_text("❌ Invalid link format. Please try again or type /cancel.")
            return WAITING_FOR_END_MSG
            
        start_msg_id = context.user_data.get('clone_start_msg')
        
        if start_msg_id > end_msg_id:
            await update.message.reply_text("❌ Start message ID must be less than the End message ID. Please provide a valid ending message link.")
            return WAITING_FOR_END_MSG

        source_chat_id = context.user_data.get('clone_source_id')
        target_chat_id = context.user_data.get('clone_target_id')
        
        # Clean up user data
        for key in ['clone_source_id', 'clone_target_id', 'clone_start_msg']:
            if key in context.user_data:
                del context.user_data[key]
                
        total_messages = end_msg_id - start_msg_id + 1
        task_id = f"clone_{update.effective_user.id}_{int(time.time())}"
        replacements = {} # Interactive clone doesn't support word replacements out-of-the-box to keep it simple, but we pass empty dict.
        
        task_info = f"""
🎯 **Cloning Task Started**

**🆔 Task ID:** `{task_id}`
**📊 Messages:** {total_messages:,}
**📤 Source:** `{source_chat_id}`
**📥 Target:** `{target_chat_id}`
**⏰ Started:** {datetime.now().strftime('%H:%M:%S')}
**🛑 Stop:** `/stop {task_id}`

**📈 Progress will update below...**
"""
        status_msg = await update.message.reply_text(task_info, parse_mode='Markdown')
        
        # Start forwarding task in background using the forwarder
        asyncio.create_task(
            self.forwarder._forward_task(
                task_id, update, context, 
                source_chat_id, target_chat_id,
                start_msg_id, end_msg_id,
                total_messages, replacements,
                status_msg.message_id
            )
        )
        
        return ConversationHandler.END

    async def cancel_clone(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Cancel the interactive clone process"""
        # Clean up user data
        for key in ['clone_source_id', 'clone_target_id', 'clone_start_msg']:
            if key in context.user_data:
                del context.user_data[key]
                
        await update.message.reply_text("🚫 Clone process cancelled.")
        return ConversationHandler.END

def get_clone_conversation_handler(clone_manager):
    """Returns the ConversationHandler for cloning"""
    return ConversationHandler(
        entry_points=[CommandHandler('clone', clone_manager.start_clone)],
        states={
            WAITING_FOR_SOURCE: [MessageHandler(filters.TEXT & ~filters.COMMAND, clone_manager.receive_source)],
            WAITING_FOR_TARGET: [MessageHandler(filters.TEXT & ~filters.COMMAND, clone_manager.receive_target)],
            WAITING_FOR_START_MSG: [MessageHandler(filters.TEXT & ~filters.COMMAND, clone_manager.receive_start_msg)],
            WAITING_FOR_END_MSG: [MessageHandler(filters.TEXT & ~filters.COMMAND, clone_manager.receive_end_msg)],
        },
        fallbacks=[CommandHandler('cancel', clone_manager.cancel_clone)]
    )
