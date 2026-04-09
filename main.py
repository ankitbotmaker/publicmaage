# main.py - Main bot application for Render hosting
import logging
import os
from config import BOT_TOKEN, MONGODB_URL, ADMIN_IDS, LOG_CHANNEL_ID, PORT
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ChatMemberHandler, ContextTypes, CallbackQueryHandler
from mongodb_database import MongoDBDatabase
from register import ChannelRegistration
from ban import ban_command, unban_command, broadcast_command, delete_command
from growth import GrowthAnalyzer, scheduled_member_count_update, growth_command, top_command, stats_command
from logger import ActivityLogger
from link import LinkGenerator, link_command
from admin_manager import AdminManager
from message_cleaner import MessageCleaner, rf_command, confirm_rf_command
from forward import MessageForwarder, forward_command, stop_command, tasks_command  # Updated imports
from flask import Flask
from threading import Thread
import time
import asyncio
import html

# Flask app for uptimerobot pinging
app = Flask(__name__)

@app.route('/')
def home():
    return "Bot is running!"

@app.route('/health')
def health():
    return "OK"

def run_flask():
    app.run(host='0.0.0.0', port=PORT)

# Logging setup
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s', 
    level=logging.INFO,
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler('bot.log')
    ]
)
logger = logging.getLogger(__name__)


def is_admin(user_id: int) -> bool:
    """Check if user is admin"""
    return user_id in ADMIN_IDS

async def admin_only(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Send message for non-admin users"""
    if update.message:
        await update.message.reply_text("❌ You don't have permission to use this command.")
    return False

class ChannelRegistrationBot:
    def __init__(self):
        self.db = MongoDBDatabase()
        self.registration = ChannelRegistration(self.db)
        self.growth_analyzer = GrowthAnalyzer(self.db)
        self.activity_logger = ActivityLogger(LOG_CHANNEL_ID)
        self.link_generator = LinkGenerator(self.db)
        self.admin_manager = AdminManager(self.db)
        self.message_cleaner = MessageCleaner(self.db)
        self.message_forwarder = MessageForwarder(self.db, LOG_CHANNEL_ID)  # Initialize forwarder with log channel

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Start command"""
    # Log command usage
    bot_instance = context.bot_data['bot_instance']
    await bot_instance.activity_logger.log_command_usage(
        context, "start", update.effective_user.id, update.effective_user.username
    )
    
    welcome_message = """
🤖 Channel Management Bot

How to use:
1. Add me to your channel as admin
2. Or forward a message from your channel
3. Your channel will be registered automatically!

Available Commands:
/help - See all commands
"""
    await update.message.reply_text(welcome_message)

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Help command"""
    # Log command usage
    bot_instance = context.bot_data['bot_instance']
    await bot_instance.activity_logger.log_command_usage(
        context, "help", update.effective_user.id, update.effective_user.username
    )
    
    help_text = """
📖 **Help Guide**

**Registration Methods:**
1. Add bot to channel as admin
2. Forward any message from channel to bot

**Channel Management:**
/list - View all channels
/link - Generate channel links
/update - Health check & clean inactive channels

**Admin Management:**
/newadmin <user_id> - Add user as admin to all channels
/removeadmin <user_id> - Remove admin rights

**Ban Management:**
/ban <user_id> - Ban user from all channels
/unban <user_id> - Unban user from all channels

**Broadcast System:**
/broadcast - Reply to a message to broadcast it
/del - Delete broadcasted messages

**Growth Analytics:**
/growth - Growth analysis
/top - Top performing channels
/stats - Detailed statistics

**Message Tools:**
/rf <link> - Delete specific message
/forward - Forward message range (with word replacement!)
/stop <task_id> - Stop forwarding task
/tasks - List active forwarding tasks

**Utility:**
/member_update - Manual member count update

**Note:** All commands are admin-only except /start and /help
"""
    await update.message.reply_text(help_text)

async def list_channels(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Show registered channels with pagination"""
    # Admin check
    if not is_admin(update.effective_user.id):
        await admin_only(update, context)
        return
    
    # Log command usage
    bot_instance = context.bot_data['bot_instance']
    await bot_instance.activity_logger.log_command_usage(
        context, "list", update.effective_user.id, update.effective_user.username
    )
    
    channels = bot_instance.db.get_registered_channels()
    
    if not channels:
        await update.message.reply_text("❌ No channels registered yet.")
        return
    
    # Store channels in context for pagination
    context.user_data['all_channels'] = channels
    context.user_data['current_page'] = 0
    
    await send_channel_page(update, context)

async def send_channel_page(update: Update, context: ContextTypes.DEFAULT_TYPE, is_callback=False):
    """Send a single page of channels"""
    channels = context.user_data.get('all_channels', [])
    current_page = context.user_data.get('current_page', 0)
    
    if not channels:
        if is_callback:
            await context.bot.answer_callback_query(update.callback_query.id, "❌ No channels available.")
        else:
            await update.message.reply_text("❌ No channels available.")
        return
    
    # Calculate pagination
    CHANNELS_PER_PAGE = 10
    total_pages = (len(channels) + CHANNELS_PER_PAGE - 1) // CHANNELS_PER_PAGE
    start_index = current_page * CHANNELS_PER_PAGE
    end_index = start_index + CHANNELS_PER_PAGE
    
    # Get current page channels
    page_channels = channels[start_index:end_index]
    
    # Build message
    message = f"📋 Registered Channels (Page {current_page + 1}/{total_pages})\n\n"
    
    for i, channel in enumerate(page_channels, 1):
        channel_id, name, username, reg_date, forward_count, last_activity, current_members = channel
        
        name_display = html.escape(name) if name else "Unknown"
        
        # Calculate actual serial number (normal counting from 1)
        actual_sr_no = start_index + i
        
        # Get growth analysis for this channel
        bot_instance = context.bot_data['bot_instance']
        growth_analysis = bot_instance.growth_analyzer.get_growth_analysis(channel_id)
        
        growth_indicator = ""
        if growth_analysis['trend'] == 'rapid_growth':
            growth_indicator = "🚀"
        elif growth_analysis['trend'] == 'growth':
            growth_indicator = "📈"
        elif growth_analysis['trend'] == 'decline':
            growth_indicator = "📉"
        
        message += f"{actual_sr_no}. {name_display} {growth_indicator}\n"
        message += f"   👥 Members: {current_members}"
        
        if growth_analysis['total_growth'] != 0:
            growth_sign = "+" if growth_analysis['total_growth'] > 0 else ""
            message += f" | 📈 {growth_sign}{growth_analysis['total_growth']} (7d)"
        
        message += f"\n   🆔 {channel_id}\n\n"
    
    message += f"📊 Total Channels: {len(channels)}"
    
    # Create navigation buttons
    keyboard = []
    if current_page > 0:
        keyboard.append(InlineKeyboardButton("⬅️ Previous", callback_data=f"page_{current_page - 1}"))
    
    if current_page < total_pages - 1:
        keyboard.append(InlineKeyboardButton("Next ➡️", callback_data=f"page_{current_page + 1}"))
    
    reply_markup = InlineKeyboardMarkup([keyboard]) if keyboard else None
    
    if is_callback:
        # Edit existing message for callbacks
        try:
            await context.bot.edit_message_text(
                chat_id=update.callback_query.message.chat_id,
                message_id=update.callback_query.message.message_id,
                text=message,
                reply_markup=reply_markup
            )
            await context.bot.answer_callback_query(update.callback_query.id)
        except Exception as e:
            logger.error(f"Error editing message: {e}")
            await context.bot.answer_callback_query(update.callback_query.id, "❌ Error updating page.")
    else:
        # Send new message for command
        await update.message.reply_text(message, reply_markup=reply_markup)

async def handle_page_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle pagination callback queries"""
    query = update.callback_query
    await query.answer()
    
    # Extract page number from callback data
    callback_data = query.data
    if callback_data.startswith("page_"):
        try:
            page_number = int(callback_data.split("_")[1])
            context.user_data['current_page'] = page_number
            await send_channel_page(update, context, is_callback=True)
        except (ValueError, IndexError) as e:
            logger.error(f"Error parsing callback data: {e}")
            await context.bot.answer_callback_query(query.id, "❌ Error changing page.")

async def handle_forwarded_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle forwarded messages"""
    bot_instance = context.bot_data['bot_instance']
    await bot_instance.registration.handle_forwarded_message(update, context)

async def handle_bot_added_to_channel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle when bot is added to a channel"""
    bot_instance = context.bot_data['bot_instance']
    await bot_instance.registration.handle_bot_added_to_channel(update, context)

# NEW: Admin management commands
async def newadmin_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Add user as admin to all registered channels"""
    if not is_admin(update.effective_user.id):
        await admin_only(update, context)
        return
    
    # Check if user ID is provided
    if not context.args:
        await update.message.reply_text(
            "❌ Usage: /newadmin <user_id>\n\n"
            "Example: /newadmin 123456789"
        )
        return
    
    try:
        target_user_id = int(context.args[0])
        
        # Log command usage
        bot_instance = context.bot_data['bot_instance']
        await bot_instance.activity_logger.log_command_usage(
            context, "newadmin", update.effective_user.id, update.effective_user.username, str(target_user_id)
        )
        
        # Add admin to channels
        await bot_instance.admin_manager.add_admin_to_channels(update, context, target_user_id)
        
    except ValueError:
        await update.message.reply_text("❌ Invalid user ID. Please provide a valid numeric user ID.")
    except Exception as e:
        logger.error(f"Error in newadmin_command: {e}")
        await update.message.reply_text("❌ Error processing command.")

async def removeadmin_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Remove user as admin from all registered channels"""
    if not is_admin(update.effective_user.id):
        await admin_only(update, context)
        return
    
    # Check if user ID is provided
    if not context.args:
        await update.message.reply_text(
            "❌ Usage: /removeadmin <user_id>\n\n"
            "Example: /removeadmin 123456789"
        )
        return
    
    try:
        target_user_id = int(context.args[0])
        
        # Log command usage
        bot_instance = context.bot_data['bot_instance']
        await bot_instance.activity_logger.log_command_usage(
            context, "removeadmin", update.effective_user.id, update.effective_user.username, str(target_user_id)
        )
        
        # Remove admin from channels
        await bot_instance.admin_manager.remove_admin_from_channels(update, context, target_user_id)
        
    except ValueError:
        await update.message.reply_text("❌ Invalid user ID. Please provide a valid numeric user ID.")
    except Exception as e:
        logger.error(f"Error in removeadmin_command: {e}")
        await update.message.reply_text("❌ Error processing command.")

# Protected link command
async def protected_link_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Protected link command"""
    if not is_admin(update.effective_user.id):
        await admin_only(update, context)
        return
    
    # Log command usage
    bot_instance = context.bot_data['bot_instance']
    await bot_instance.activity_logger.log_command_usage(
        context, "link", update.effective_user.id, update.effective_user.username
    )
    
    await link_command(update, context)

# Modified command handlers with admin check और logging
async def protected_ban_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Protected ban command"""
    if not is_admin(update.effective_user.id):
        await admin_only(update, context)
        return
    
    # Log command usage
    bot_instance = context.bot_data['bot_instance']
    user_args = " ".join(context.args) if context.args else ""
    await bot_instance.activity_logger.log_command_usage(
        context, "ban", update.effective_user.id, update.effective_user.username, user_args
    )
    
    await ban_command(update, context)

async def protected_unban_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Protected unban command"""
    if not is_admin(update.effective_user.id):
        await admin_only(update, context)
        return
    
    # Log command usage
    bot_instance = context.bot_data['bot_instance']
    user_args = " ".join(context.args) if context.args else ""
    await bot_instance.activity_logger.log_command_usage(
        context, "unban", update.effective_user.id, update.effective_user.username, user_args
    )
    
    await unban_command(update, context)

async def protected_broadcast_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Protected broadcast command"""
    if not is_admin(update.effective_user.id):
        await admin_only(update, context)
        return
    
    # Log command usage
    bot_instance = context.bot_data['bot_instance']
    await bot_instance.activity_logger.log_command_usage(
        context, "broadcast", update.effective_user.id, update.effective_user.username
    )
    
    await broadcast_command(update, context)

async def protected_delete_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Protected delete command"""
    if not is_admin(update.effective_user.id):
        await admin_only(update, context)
        return
    
    # Log command usage
    bot_instance = context.bot_data['bot_instance']
    user_args = " ".join(context.args) if context.args else ""
    await bot_instance.activity_logger.log_command_usage(
        context, "del", update.effective_user.id, update.effective_user.username, user_args
    )
    
    await delete_command(update, context)

async def protected_growth_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Protected growth command"""
    if not is_admin(update.effective_user.id):
        await admin_only(update, context)
        return
    
    # Log command usage
    bot_instance = context.bot_data['bot_instance']
    user_args = " ".join(context.args) if context.args else ""
    await bot_instance.activity_logger.log_command_usage(
        context, "growth", update.effective_user.id, update.effective_user.username, user_args
    )
    
    await growth_command(update, context)

async def protected_top_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Protected top command"""
    if not is_admin(update.effective_user.id):
        await admin_only(update, context)
        return
    
    # Log command usage
    bot_instance = context.bot_data['bot_instance']
    user_args = " ".join(context.args) if context.args else ""
    await bot_instance.activity_logger.log_command_usage(
        context, "top", update.effective_user.id, update.effective_user.username, user_args
    )
    
    await top_command(update, context)

async def protected_stats_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Protected stats command"""
    if not is_admin(update.effective_user.id):
        await admin_only(update, context)
        return
    
    # Log command usage
    bot_instance = context.bot_data['bot_instance']
    await bot_instance.activity_logger.log_command_usage(
        context, "stats", update.effective_user.id, update.effective_user.username
    )
    
    await stats_command(update, context)

async def manual_update_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Manual member count update command"""
    if not is_admin(update.effective_user.id):
        await admin_only(update, context)
        return

    # Log command usage
    bot_instance = context.bot_data['bot_instance']
    await bot_instance.activity_logger.log_command_usage(
        context, "update", update.effective_user.id, update.effective_user.username
    )
    
    try:
        await update.message.reply_text("🔄 Starting manual member count update...")
        await bot_instance.growth_analyzer.update_all_channel_member_counts(context)
        await update.message.reply_text("✅ Manual member count update completed!")
    except Exception as e:
        logger.error(f"Manual update error: {e}")
        await update.message.reply_text("❌ Error during manual update.")

async def update_channel_list_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Update channel list - remove channels where bot is not admin"""
    if not is_admin(update.effective_user.id):
        await admin_only(update, context)
        return
    
    # Log command usage
    bot_instance = context.bot_data['bot_instance']
    await bot_instance.activity_logger.log_command_usage(
        context, "update_channels", update.effective_user.id, update.effective_user.username
    )
    
    # Call the update_channel_list method from registration
    await bot_instance.registration.update_channel_list(update, context)

# NEW: RF command handler
async def protected_rf_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Protected rf command"""
    if not is_admin(update.effective_user.id):
        await admin_only(update, context)
        return
    
    # Log command usage
    bot_instance = context.bot_data['bot_instance']
    user_args = " ".join(context.args) if context.args else ""
    await bot_instance.activity_logger.log_command_usage(
        context, "rf", update.effective_user.id, update.effective_user.username, user_args
    )
    
    await rf_command(update, context)

async def protected_confirm_rf_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Protected confirm_rf command"""
    if not is_admin(update.effective_user.id):
        await admin_only(update, context)
        return
    
    # Log command usage
    bot_instance = context.bot_data['bot_instance']
    await bot_instance.activity_logger.log_command_usage(
        context, "confirm_rf", update.effective_user.id, update.effective_user.username
    )
    
    await confirm_rf_command(update, context)

# NEW: Forward command handler
async def protected_forward_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Protected forward command"""
    if not is_admin(update.effective_user.id):
        await admin_only(update, context)
        return
    
    # Log command usage
    bot_instance = context.bot_data['bot_instance']
    await bot_instance.activity_logger.log_command_usage(
        context, "forward", update.effective_user.id, update.effective_user.username
    )
    
    await forward_command(update, context)

# NEW: Stop command handler
async def protected_stop_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Protected stop command"""
    if not is_admin(update.effective_user.id):
        await admin_only(update, context)
        return
    
    # Log command usage
    bot_instance = context.bot_data['bot_instance']
    user_args = " ".join(context.args) if context.args else ""
    await bot_instance.activity_logger.log_command_usage(
        context, "stop", update.effective_user.id, update.effective_user.username, user_args
    )
    
    await stop_command(update, context)

# NEW: Tasks command handler
async def protected_tasks_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Protected tasks command"""
    if not is_admin(update.effective_user.id):
        await admin_only(update, context)
        return
    
    # Log command usage
    bot_instance = context.bot_data['bot_instance']
    await bot_instance.activity_logger.log_command_usage(
        context, "tasks", update.effective_user.id, update.effective_user.username
    )
    
    await tasks_command(update, context)

def main():
    """Start the bot"""
    max_retries = 3
    retry_delay = 5
    application = None
    
    for attempt in range(max_retries):
        try:
            logger.info(f"🚀 Starting bot (attempt {attempt + 1}/{max_retries})...")
            
            # Start Flask server in a separate thread for uptimerobot
            flask_thread = Thread(target=run_flask)
            flask_thread.daemon = True
            flask_thread.start()
            logger.info("✅ Flask server started on port 8000")
            
            # Create application
            application = Application.builder().token(BOT_TOKEN).build()
            
            # Initialize bot instance and store in bot_data
            bot_instance = ChannelRegistrationBot()
            application.bot_data['bot_instance'] = bot_instance
            
            # Log bot startup
            if bot_instance.activity_logger.enabled:
                logger.info(f"✅ Activity logging enabled for channel: {LOG_CHANNEL_ID}")
            else:
                logger.warning("⚠️ Activity logging disabled - LOG_CHANNEL_ID not set")
            
            # Job queue for scheduled tasks (optional - if job-queue is installed)
            job_queue = application.job_queue
            
            # Schedule member count updates every 6 hours if job queue is available
            if job_queue:
                job_queue.run_repeating(
                    scheduled_member_count_update,
                    interval=21600,  # 6 hours in seconds (21600 = 6 * 60 * 60)
                    first=10,  # Start first job after 10 seconds
                    name="member_count_update"
                )
                logger.info("✅ Scheduled member count updates enabled (every 6 hours)")
            else:
                logger.warning("⚠️ Job queue not available - scheduled updates disabled")
            
            # Add handlers with protected commands
            application.add_handler(CommandHandler("start", start))
            application.add_handler(CommandHandler("help", help_command))
            application.add_handler(CommandHandler("list", list_channels))
            application.add_handler(CommandHandler("link", protected_link_command))
            application.add_handler(CommandHandler("newadmin", newadmin_command))
            application.add_handler(CommandHandler("removeadmin", removeadmin_command))
            application.add_handler(CommandHandler("update", update_channel_list_command))
            application.add_handler(CommandHandler("growth", protected_growth_command))
            application.add_handler(CommandHandler("top", protected_top_command))
            application.add_handler(CommandHandler("stats", protected_stats_command))
            application.add_handler(CommandHandler("member_update", manual_update_command))
            application.add_handler(CommandHandler("ban", protected_ban_command))
            application.add_handler(CommandHandler("unban", protected_unban_command))
            application.add_handler(CommandHandler("broadcast", protected_broadcast_command))
            application.add_handler(CommandHandler("del", protected_delete_command))
            application.add_handler(CommandHandler("rf", protected_rf_command))
            application.add_handler(CommandHandler("confirm_rf", protected_confirm_rf_command))
            application.add_handler(CommandHandler("forward", protected_forward_command))  # Forward command
            application.add_handler(CommandHandler("stop", protected_stop_command))        # Stop command
            application.add_handler(CommandHandler("tasks", protected_tasks_command))      # Tasks command

            # Add callback query handler for pagination
            application.add_handler(CallbackQueryHandler(handle_page_callback, pattern="^page_"))
            
            # Chat member handler
            application.add_handler(ChatMemberHandler(handle_bot_added_to_channel, ChatMemberHandler.MY_CHAT_MEMBER))
            
            # Forward message handler
            application.add_handler(MessageHandler(filters.FORWARDED, handle_forwarded_message))
            
            # Start bot with close_loop=False to prevent conflict
            logger.info("Bot is running! Press Ctrl+C to stop.")
            print("Bot is running! Press Ctrl+C to stop.")
            
            application.run_polling(
                allowed_updates=Update.ALL_TYPES, 
                drop_pending_updates=True,
                close_loop=False
            )
            break
            
        except Exception as e:
            logger.error(f"❌ Startup error (attempt {attempt + 1}): {e}")
            if attempt < max_retries - 1:
                logger.info(f"🔄 Retrying in {retry_delay} seconds...")
                time.sleep(retry_delay)
            else:
                logger.error("❌ Failed to start bot after all retries")
        finally:
            # Close database
            if application and 'bot_instance' in application.bot_data:
                application.bot_data['bot_instance'].db.close()

if __name__ == '__main__':
    main()
