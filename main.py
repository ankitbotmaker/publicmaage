# main.py - Main bot application for Render hosting
import logging
import os
from config import BOT_TOKEN, MONGODB_URL, ADMIN_IDS, LOG_CHANNEL_ID, PORT
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, BotCommand, MenuButtonDefault
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ChatMemberHandler, ContextTypes, CallbackQueryHandler, ChatJoinRequestHandler, ConversationHandler, ApplicationHandlerStop
from mongodb_database import MongoDBDatabase
from register import ChannelRegistration
from ban import ban_command, unban_command, broadcast_command, delete_command, blacklist_command, unblacklist_command, syncbans_command, batch_command, batch_callback_handler
from growth import GrowthAnalyzer, scheduled_member_count_update, growth_command, top_command, stats_command
from logger import ActivityLogger
from link import LinkGenerator, link_command
from admin_manager import AdminManager
from message_cleaner import MessageCleaner, rf_command, confirm_rf_command
from forward import MessageForwarder, forward_command, stop_command, tasks_command  # Updated imports
from father_broadcast import FatherBroadcastManager
from clone import CloneManager, get_clone_conversation_handler
from session_manager import SessionManager
from reaction_manager import ReactionManager
from schedule_manager import ScheduleManager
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

DYNAMIC_ADMIN_IDS = set()

def is_admin(user_id: int) -> bool:
    """Check if user is admin"""
    return user_id in ADMIN_IDS or user_id in DYNAMIC_ADMIN_IDS

async def admin_only(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Send message for non-admin users"""
    if update.message:
        await update.effective_message.reply_text("❌ You don't have permission to use this command.")
    return False

class ChannelRegistrationBot:
    def __init__(self):
        self.db = MongoDBDatabase()
        
        # Load dynamic admins from DB
        try:
            dynamic_admins = self.db.get_bot_admins()
            for admin_id in dynamic_admins:
                DYNAMIC_ADMIN_IDS.add(admin_id)
            logger.info(f"Loaded {len(dynamic_admins)} dynamic bot admins from DB")
        except Exception as e:
            logger.error(f"Error loading dynamic bot admins: {e}")
            
        self.session_manager = SessionManager(self.db)  # Pyrogram session for pending requests & reactions
        self.reaction_manager = ReactionManager(self.db, self.session_manager)
        self.registration = ChannelRegistration(self.db, self.reaction_manager)
        self.growth_analyzer = GrowthAnalyzer(self.db)
        self.activity_logger = ActivityLogger(LOG_CHANNEL_ID)
        self.link_generator = LinkGenerator(self.db)
        self.admin_manager = AdminManager(self.db)
        self.message_cleaner = MessageCleaner(self.db)
        self.message_forwarder = MessageForwarder(self.db, LOG_CHANNEL_ID)  # Initialize forwarder with log channel
        self.father_broadcast = FatherBroadcastManager(self.db)
        self.clone_manager = CloneManager(self.db, self.message_forwarder)  # Initialize clone manager
        self.schedule_manager = ScheduleManager(self.db)  # Broadcast scheduler and auto-delete timer manager

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Start command"""
    if not is_admin(update.effective_user.id):
        await update.effective_message.reply_text("Bot is off")
        return

    # Log command usage
    bot_instance = context.bot_data['bot_instance']
    await bot_instance.activity_logger.log_command_usage(
        context, "start", update.effective_user.id, update.effective_user.username
    )
    
    welcome_message = """🤖 *Channel Management Bot*

*How to use:*
1. Add me to your channel as admin
2. Or forward a message from your channel
3. Your channel will be registered automatically!

📋 *Available Commands:*
• /help - Full command guide
• /reactions - View configured permanent reactions
• /setreactions - Set permanent reactions (e.g. `/setreactions 👍 ❤️ 🔥 🎉 🥰`)
• /applyreactions - Sync reactions to all channels
• /list - View all registered channels
• /broadcast - Broadcast message (-pin, -del 1h)
• /schedule - Schedule broadcast for future
• /schedules - View pending scheduled broadcasts
• /cancelschedule - Cancel a scheduled broadcast
• /autodel - Set auto-delete timer on broadcast
• /cancelautodel - Cancel auto-delete timer
• /del - Delete broadcast from all channels
• /batch - Multi-message batch broadcast
• /forward - Forward message range
• /clone - Clone channel
• /pending - Approve join requests
• /stats - Channel statistics"""
    await update.effective_message.reply_text(welcome_message, parse_mode='Markdown')

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Help command"""
    if not is_admin(update.effective_user.id):
        await update.effective_message.reply_text("Bot is off")
        return

    # Log command usage
    bot_instance = context.bot_data['bot_instance']
    await bot_instance.activity_logger.log_command_usage(
        context, "help", update.effective_user.id, update.effective_user.username
    )
    
    help_text = (
        "📖 <b>Bot Commands Guide (/help)</b>\n\n"
        "✅ Sabhi commands DM + Channel + Group mein kaam karte hain!\n\n"
        "<b>📌 Registration Methods:</b>\n"
        "1. Add bot to channel/group as admin\n"
        "2. Forward any message from channel/group to bot\n\n"
        "<b>⚡ Basic Commands:</b>\n"
        "/start - Start bot &amp; check status\n"
        "/help - View full command guide\n\n"
        "<b>📢 Channel Management:</b>\n"
        "/list - View all registered channels (with pagination)\n"
        "/link - Generate channel invite links\n"
        "/update - Health check &amp; clean inactive channels\n\n"
        "<b>👮 Admin Management:</b>\n"
        "/newadmin &lt;user_id&gt; - Add admin to all channels\n"
        "/removeadmin &lt;user_id&gt; - Remove admin rights\n"
        "/addbotadmin &lt;user_id&gt; - Add bot admin\n"
        "/delbotadmin &lt;user_id&gt; - Remove bot admin\n\n"
        "<b>🚫 Ban Management:</b>\n"
        "/ban &lt;user_id&gt; - Ban user from all channels\n"
        "/unban &lt;user_id&gt; - Unban user\n"
        "/blacklist &lt;user_id&gt; - Add to global blacklist silently\n"
        "/unblacklist &lt;user_id&gt; - Remove from blacklist\n"
        "/syncbans - Sync bans across all channels\n\n"
        "<b>📣 Broadcast &amp; Timer System:</b>\n"
        "/broadcast - Broadcast to all channels (-pin, -del &lt;time&gt;)\n"
        "   └ <i>Auto-delete:</i> <code>/broadcast -del 1h</code> | <code>/broadcast -pin -del 2h</code>\n"
        "/schedule &lt;time&gt; - Schedule future broadcast\n"
        "   └ <i>Examples:</i> <code>/schedule 30m</code> | <code>/schedule 2h -del 1h</code> | <code>/schedule 18:30</code>\n"
        "/schedules - View active scheduled broadcasts (Alias: <code>/scheduled</code>)\n"
        "/cancelschedule &lt;id&gt; - Cancel scheduled broadcast (Alias: <code>/delschedule</code>)\n"
        "/autodel &lt;time&gt; - Set auto-delete timer on existing broadcast\n"
        "/cancelautodel &lt;id&gt; - Cancel auto-delete timer\n"
        "/del - Delete broadcast messages immediately from all channels\n"
        "/batch - Interactive multi-message batch broadcast (use -pin to pin)\n"
        "/fbroadcast - Father broadcast system\n\n"
        "<b>📊 Growth Analytics:</b>\n"
        "/growth - Growth analysis\n"
        "/top - Top performing channels\n"
        "/stats - Detailed statistics\n\n"
        "<b>⏳ Pending Requests (User Session required):</b>\n"
        "/login - Interactive login for user session\n"
        "/pending [channel_id] - Approve pending join requests (Alias: <code>/approve</code>)\n"
        "/logout - Remove saved user session\n\n"
        "<b>🔧 Message Tools:</b>\n"
        "/rf &lt;link&gt; - Delete specific message from channel\n"
        "/confirm_rf - Confirm message deletion\n"
        "/forward - Forward message range (with word replacement)\n"
        "/clone - Interactive channel cloning\n"
        "/stop &lt;task_id&gt; - Stop forwarding/cloning task\n"
        "/tasks - List active forwarding tasks\n\n"
        "<b>✨ Permanent Reactions:</b>\n"
        "/reactions - View current configured reactions\n"
        "/setreactions &lt;emojis&gt; - Set permanent reactions\n"
        "/applyreactions - Sync reactions across all channels (Alias: <code>/syncreactions</code>)\n"
        "/setreactions_here &lt;emojis&gt; - Set reactions for current channel\n\n"
        "<b>⚙️ Utility:</b>\n"
        "/member_update - Manual member count update\n\n"
        "<b>💡 Channel Usage Tips:</b>\n"
        "• Bot must be <b>admin</b> in the channel to receive commands\n"
        "• Use /pending directly in channel to approve requests\n"
        "• All commands reply inside the channel itself\n\n"
        "<b>🔒 Note:</b> All commands are admin-only"
    )
    await update.effective_message.reply_text(help_text, parse_mode='HTML')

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
        await update.effective_message.reply_text("❌ No channels registered yet.")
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
            await update.effective_message.reply_text("❌ No channels available.")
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
        await update.effective_message.reply_text(message, reply_markup=reply_markup)

async def handle_page_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle pagination callback queries"""
    query = update.callback_query
    if not is_admin(query.from_user.id):
        await query.answer("❌ You don't have permission!", show_alert=True)
        return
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
    if not update.effective_user or not is_admin(update.effective_user.id):
        return
    bot_instance = context.bot_data['bot_instance']
    await bot_instance.registration.handle_forwarded_message(update, context)

async def handle_bot_added_to_channel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle when bot is added to a channel"""
    bot_instance = context.bot_data['bot_instance']
    await bot_instance.registration.handle_bot_added_to_channel(update, context)

async def handle_user_join(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle when a user joins any registered channel"""
    bot_instance = context.bot_data['bot_instance']
    await bot_instance.registration.handle_user_join(update, context)

async def handle_new_chat_members(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle new members joining groups via service message"""
    bot_instance = context.bot_data.get('bot_instance')
    if bot_instance:
        await bot_instance.registration.handle_new_chat_members_message(update, context)

async def handle_message_blacklist(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle message in group to ban if user is blacklisted"""
    bot_instance = context.bot_data.get('bot_instance')
    if bot_instance:
        await bot_instance.registration.handle_message_blacklist_check(update, context)

# NEW: Admin management commands
async def newadmin_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Add user as admin to all registered channels"""
    if not is_admin(update.effective_user.id):
        await admin_only(update, context)
        return
    
    # Check if user ID is provided
    if not context.args:
        await update.effective_message.reply_text(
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
        await update.effective_message.reply_text("❌ Invalid user ID. Please provide a valid numeric user ID.")
    except Exception as e:
        logger.error(f"Error in newadmin_command: {e}")
        await update.effective_message.reply_text("❌ Error processing command.")

async def removeadmin_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Remove user as admin from all registered channels"""
    if not is_admin(update.effective_user.id):
        await admin_only(update, context)
        return
    
    # Check if user ID is provided
    if not context.args:
        await update.effective_message.reply_text(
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
        await update.effective_message.reply_text("❌ Invalid user ID. Please provide a valid numeric user ID.")
    except Exception as e:
        logger.error(f"Error in removeadmin_command: {e}")
        await update.effective_message.reply_text("❌ Error processing command.")

async def addbotadmin_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Add user as a dynamic bot admin"""
    if not is_admin(update.effective_user.id):
        await admin_only(update, context)
        return
    
    if not context.args:
        await update.effective_message.reply_text("❌ Usage: /addbotadmin <user_id>")
        return
        
    try:
        target_user_id = int(context.args[0])
        bot_instance = context.bot_data['bot_instance']
        
        if bot_instance.db.add_bot_admin(target_user_id):
            DYNAMIC_ADMIN_IDS.add(target_user_id)
            await update.effective_message.reply_text(f"✅ User {target_user_id} is now a bot admin and can use bot commands.")
        else:
            await update.effective_message.reply_text("❌ Failed to add bot admin.")
    except ValueError:
        await update.effective_message.reply_text("❌ Invalid user ID.")

async def delbotadmin_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Remove user from dynamic bot admins"""
    if not is_admin(update.effective_user.id):
        await admin_only(update, context)
        return
    
    if not context.args:
        await update.effective_message.reply_text("❌ Usage: /delbotadmin <user_id>")
        return
        
    try:
        target_user_id = int(context.args[0])
        bot_instance = context.bot_data['bot_instance']
        
        if target_user_id in ADMIN_IDS:
            await update.effective_message.reply_text("❌ Cannot remove a static admin defined in config.")
            return
            
        if bot_instance.db.remove_bot_admin(target_user_id):
            DYNAMIC_ADMIN_IDS.discard(target_user_id)
            await update.effective_message.reply_text(f"✅ User {target_user_id} removed from bot admins.")
        else:
            await update.effective_message.reply_text("❌ Failed to remove bot admin or user not found.")
    except ValueError:
        await update.effective_message.reply_text("❌ Invalid user ID.")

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

async def link_callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle callback queries for /link options (public / private / all)"""
    query = update.callback_query
    if not is_admin(query.from_user.id):
        await query.answer("❌ You don't have permission!", show_alert=True)
        return
    await query.answer()

    bot_instance = context.bot_data['bot_instance']
    data = query.data
    if data == "link_public":
        await bot_instance.link_generator.generate_channel_links(update, context, filter_type="public")
    elif data == "link_private":
        await bot_instance.link_generator.generate_channel_links(update, context, filter_type="private")
    elif data == "link_all":
        await bot_instance.link_generator.generate_channel_links(update, context, filter_type="all")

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

async def protected_blacklist_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Protected blacklist command"""
    if not is_admin(update.effective_user.id):
        await admin_only(update, context)
        return
    
    bot_instance = context.bot_data['bot_instance']
    user_args = " ".join(context.args) if context.args else ""
    await bot_instance.activity_logger.log_command_usage(
        context, "blacklist", update.effective_user.id, update.effective_user.username, user_args
    )
    
    await blacklist_command(update, context)

async def protected_unblacklist_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Protected unblacklist command"""
    if not is_admin(update.effective_user.id):
        await admin_only(update, context)
        return
    
    bot_instance = context.bot_data['bot_instance']
    user_args = " ".join(context.args) if context.args else ""
    await bot_instance.activity_logger.log_command_usage(
        context, "unblacklist", update.effective_user.id, update.effective_user.username, user_args
    )
    
    await unblacklist_command(update, context)

async def protected_syncbans_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Protected syncbans command"""
    if not is_admin(update.effective_user.id):
        await admin_only(update, context)
        return
    
    bot_instance = context.bot_data['bot_instance']
    await bot_instance.activity_logger.log_command_usage(
        context, "syncbans", update.effective_user.id, update.effective_user.username
    )
    
    await syncbans_command(update, context)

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

async def protected_batch_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Protected batch broadcast command"""
    if not is_admin(update.effective_user.id):
        await admin_only(update, context)
        return
    
    # Log command usage
    bot_instance = context.bot_data['bot_instance']
    user_args = " ".join(context.args) if context.args else ""
    await bot_instance.activity_logger.log_command_usage(
        context, "batch", update.effective_user.id, update.effective_user.username, user_args
    )
    
    await batch_command(update, context)

async def handle_batch_collect_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Intercept messages when batch broadcast mode is active in private chat"""
    if not update.message:
        return
    if context.user_data.get('batch_broadcast', {}).get('active'):
        bot_inst = context.bot_data.get('bot_instance')
        if bot_inst and update.effective_user.id in bot_inst.session_manager._pending_login:
            return
        if any(k in context.user_data for k in ('clone_source_id', 'clone_target_id', 'clone_start_msg')):
            return
        bot_instance = context.bot_data.get('bot_instance')
        if bot_instance:
            if not hasattr(bot_instance, 'ban_manager'):
                from ban import UserBanManager
                bot_instance.ban_manager = UserBanManager(bot_instance.db)
            collected = await bot_instance.ban_manager.collect_batch_message(update, context)
            if collected:
                raise ApplicationHandlerStop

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

async def protected_schedule_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Protected schedule broadcast command"""
    if not is_admin(update.effective_user.id):
        await admin_only(update, context)
        return
    bot_instance = context.bot_data['bot_instance']
    user_args = " ".join(context.args) if context.args else ""
    await bot_instance.activity_logger.log_command_usage(
        context, "schedule", update.effective_user.id, update.effective_user.username, user_args
    )
    await bot_instance.schedule_manager.schedule_command(update, context)

async def protected_schedules_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Protected list active schedules command"""
    if not is_admin(update.effective_user.id):
        await admin_only(update, context)
        return
    bot_instance = context.bot_data['bot_instance']
    await bot_instance.activity_logger.log_command_usage(
        context, "schedules", update.effective_user.id, update.effective_user.username
    )
    await bot_instance.schedule_manager.schedules_command(update, context)

async def protected_cancelschedule_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Protected cancel schedule command"""
    if not is_admin(update.effective_user.id):
        await admin_only(update, context)
        return
    bot_instance = context.bot_data['bot_instance']
    user_args = " ".join(context.args) if context.args else ""
    await bot_instance.activity_logger.log_command_usage(
        context, "cancelschedule", update.effective_user.id, update.effective_user.username, user_args
    )
    await bot_instance.schedule_manager.cancelschedule_command(update, context)

async def protected_autodel_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Protected set auto-delete timer command"""
    if not is_admin(update.effective_user.id):
        await admin_only(update, context)
        return
    bot_instance = context.bot_data['bot_instance']
    user_args = " ".join(context.args) if context.args else ""
    await bot_instance.activity_logger.log_command_usage(
        context, "autodel", update.effective_user.id, update.effective_user.username, user_args
    )
    await bot_instance.schedule_manager.autodel_command(update, context)

async def protected_cancelautodel_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Protected remove auto-delete timer command"""
    if not is_admin(update.effective_user.id):
        await admin_only(update, context)
        return
    bot_instance = context.bot_data['bot_instance']
    user_args = " ".join(context.args) if context.args else ""
    await bot_instance.activity_logger.log_command_usage(
        context, "cancelautodel", update.effective_user.id, update.effective_user.username, user_args
    )
    await bot_instance.schedule_manager.cancelautodel_command(update, context)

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
        await update.effective_message.reply_text("🔄 Starting manual member count update...")
        await bot_instance.growth_analyzer.update_all_channel_member_counts(context)
        await update.effective_message.reply_text("✅ Manual member count update completed!")
    except Exception as e:
        logger.error(f"Manual update error: {e}")
        await update.effective_message.reply_text("❌ Error during manual update.")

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

# ─── Auto Approve Join Requests ───────────────────────────────────
async def auto_approve_join_request(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Automatically approve join requests for channels where bot is admin, but decline & ban blacklisted users"""
    join_request = update.chat_join_request
    if not join_request:
        return

    try:
        user = join_request.from_user
        chat = join_request.chat
        bot_instance = context.bot_data.get('bot_instance')

        # Check if user is blacklisted/banned
        if bot_instance and bot_instance.db.is_user_banned(user.id):
            logger.info(f"🚫 Blacklisted user {user.id} tried to join {chat.id} via join request. Declining and banning.")
            try:
                await join_request.decline()
            except Exception as decline_err:
                logger.warning(f"Could not decline join request: {decline_err}")
            
            try:
                await context.bot.ban_chat_member(chat_id=chat.id, user_id=user.id)
            except Exception as ban_err:
                logger.error(f"Failed to ban blacklisted user {user.id} in {chat.id}: {ban_err}")

            # Log to activity log channel
            if bot_instance and hasattr(bot_instance, 'activity_logger') and bot_instance.activity_logger.enabled:
                try:
                    user_name = html.escape(user.first_name or "Unknown")
                    chat_title = html.escape(chat.title or "Unknown")
                    log_text = (
                        f"🚫 <b>Auto-Declined & Banned Blacklisted User (Join Request)</b>\n\n"
                        f"👤 User: {user_name} (<code>{user.id}</code>)\n"
                        f"📢 Channel: {chat_title} (<code>{chat.id}</code>)\n"
                        f"ℹ️ Reason: User is on global blacklist"
                    )
                    await context.bot.send_message(
                        chat_id=bot_instance.activity_logger.log_channel_id,
                        text=log_text,
                        parse_mode='HTML'
                    )
                except Exception as log_err:
                    logger.warning(f"⚠️ Could not log join-request rejection: {log_err}")
            return

        # Approve the join request
        await join_request.approve()

        logger.info(
            f"✅ Auto-approved join request: {user.first_name} (ID: {user.id}) "
            f"→ {chat.title} (ID: {chat.id})"
        )

        # Log to activity log channel
        if bot_instance and bot_instance.activity_logger.enabled:
            try:
                user_name = html.escape(user.first_name or "Unknown")
                chat_title = html.escape(chat.title or "Unknown")
                log_text = (
                    f"✅ <b>Auto-Approved Join Request</b>\n\n"
                    f"👤 User: {user_name} (<code>{user.id}</code>)\n"
                    f"📢 Channel: {chat_title} (<code>{chat.id}</code>)"
                )
                await context.bot.send_message(
                    chat_id=bot_instance.activity_logger.log_channel_id,
                    text=log_text,
                    parse_mode='HTML'
                )
            except Exception as log_err:
                logger.warning(f"⚠️ Could not log join-request approval: {log_err}")

    except Exception as e:
        logger.error(
            f"❌ Failed to process join request for user {join_request.from_user.id} "
            f"in chat {join_request.chat.id}: {e}"
        )

# ─── Session & Pending Request Commands ───────────────────────────
LOGIN_PHONE, LOGIN_OTP, LOGIN_PASSWORD = range(1, 4)

async def login_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Start Pyrogram interactive login"""
    if not is_admin(update.effective_user.id):
        await admin_only(update, context)
        return ConversationHandler.END

    bot_instance = context.bot_data['bot_instance']
    existing = bot_instance.session_manager.get_session_string()
    if existing:
        keyboard = InlineKeyboardMarkup([
            [InlineKeyboardButton("🚪 Logout", callback_data="logout_session")]
        ])
        await update.effective_message.reply_text(
            "✅ *User Session is active!*\n\n"
            "• `/pending` - Approve pending requests\n"
            "• `/applyreactions` - Sync permanent channel reactions\n"
            "• `/logout` - Remove saved session\n\n"
            "Tap below if you want to logout and change account.",
            parse_mode='Markdown',
            reply_markup=keyboard
        )
        return ConversationHandler.END

    await update.effective_message.reply_text(
        "📱 **Session Login**\n\n"
        "Please send your phone number with country code (e.g. +919876543210).\n"
        "Send /cancel to abort the login process.",
        parse_mode='Markdown'
    )
    return LOGIN_PHONE

async def login_phone(update: Update, context: ContextTypes.DEFAULT_TYPE):
    phone = update.effective_message.text.strip()
    bot_instance = context.bot_data['bot_instance']
    
    await update.effective_message.reply_text(f"📤 Sending OTP to {phone}...")
    success, msg = await bot_instance.session_manager.start_login(update.effective_user.id, phone)
    
    if success:
        await update.effective_message.reply_text(
            "✅ OTP sent to your Telegram app!\n\n"
            "Please enter the OTP. If it contains spaces or dashes, just send the numbers.\n"
            "Send /cancel to abort."
        )
        return LOGIN_OTP
    else:
        await update.effective_message.reply_text(f"❌ Failed to send OTP: {msg}\n\nOperation cancelled.")
        return ConversationHandler.END

async def login_otp(update: Update, context: ContextTypes.DEFAULT_TYPE):
    otp_code = update.effective_message.text.strip().replace(" ", "").replace("-", "")
    bot_instance = context.bot_data['bot_instance']
    
    await update.effective_message.reply_text("🔄 Verifying OTP...")
    
    try:
        await update.effective_message.delete()
    except:
        pass
        
    context.user_data['login_otp'] = otp_code
    success, msg = await bot_instance.session_manager.complete_login(update.effective_user.id, otp_code)
    
    if success:
        keyboard = InlineKeyboardMarkup([
            [InlineKeyboardButton("✅ Approve Pending", callback_data="approve_all_pending"),
             InlineKeyboardButton("🚪 Logout", callback_data="logout_session")]
        ])
        await update.effective_message.reply_text(
            "✅ *Session Created Successfully!*\n\nUse /pending to approve requests.",
            parse_mode='Markdown',
            reply_markup=keyboard
        )
        return ConversationHandler.END
    elif msg == "2FA_REQUIRED":
        await update.effective_message.reply_text(
            "🔐 **2FA Password Required**\n\n"
            "Your account has 2-step verification enabled.\n"
            "Please enter your 2FA password.\n"
            "Send /cancel to abort.",
            parse_mode='Markdown'
        )
        return LOGIN_PASSWORD
    else:
        if msg == "OTP_EXPIRED":
            await update.effective_message.reply_text(
                "⏰ *OTP Expired!*\n\n"
                "Telegram OTP codes expire in ~2 minutes.\n"
                "Please run /login again to get a fresh code.",
                parse_mode='Markdown'
            )
        elif msg == "OTP_INVALID":
            await update.effective_message.reply_text(
                "❌ *Wrong OTP!*\n\n"
                "The code you entered is incorrect.\n"
                "Please run /login again to try again.",
                parse_mode='Markdown'
            )
        else:
            await update.effective_message.reply_text(f"❌ Login failed: {msg}\n\nOperation cancelled.")
        return ConversationHandler.END

async def login_password(update: Update, context: ContextTypes.DEFAULT_TYPE):
    password = update.effective_message.text.strip()
    otp_code = context.user_data.get('login_otp')
    bot_instance = context.bot_data['bot_instance']
    
    await update.effective_message.reply_text("🔄 Verifying Password...")
    
    try:
        await update.effective_message.delete()
    except:
        pass
        
    success, msg = await bot_instance.session_manager.complete_login(update.effective_user.id, otp_code, password)
    
    if success:
        keyboard = InlineKeyboardMarkup([
            [InlineKeyboardButton("✅ Approve Pending", callback_data="approve_all_pending"),
             InlineKeyboardButton("🚪 Logout", callback_data="logout_session")]
        ])
        await update.effective_message.reply_text(
            "✅ *Session Created Successfully!*\n\nUse /pending to approve requests.",
            parse_mode='Markdown',
            reply_markup=keyboard
        )
    else:
        await update.effective_message.reply_text(f"❌ Login failed: {msg}")
        
    return ConversationHandler.END

async def login_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text("🚫 Login process cancelled.")
    return ConversationHandler.END

async def pending_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Approve pending join requests — /pending [channel_id]"""
    if not is_admin(update.effective_user.id):
        await admin_only(update, context)
        return

    bot_instance = context.bot_data['bot_instance']

    # Check if session exists
    if not bot_instance.session_manager.get_session_string():
        await update.effective_message.reply_text(
            "❌ No user session found!\n\n"
            "First login with: `/login`",
            parse_mode='Markdown'
        )
        return

    target_id = None
    if context.args:
        target_id = context.args[0]
    elif update.effective_chat.type in ['channel', 'group', 'supergroup']:
        target_id = str(update.effective_chat.id)

    if target_id:
        # Approve for specific channel
        await update.effective_message.reply_text(f"🔄 Approving pending requests for channel {target_id}...")
        result = await bot_instance.session_manager.approve_pending_requests(target_id)
        if result['success']:
            await update.effective_message.reply_text(
                f"✅ **Pending Requests Approved!**\n\n"
                f"📊 Total found: {result.get('total', 0)}\n"
                f"✅ Approved: {result['approved']}\n"
                f"❌ Failed: {result['failed']}",
                parse_mode='Markdown'
            )
        else:
            await update.effective_message.reply_text(f"❌ Error: {result.get('error', 'Unknown error')}")
    else:
        # Approve for ALL channels
        await update.effective_message.reply_text("🔄 Approving pending requests for **ALL** channels...\nThis may take a while.", parse_mode='Markdown')
        result = await bot_instance.session_manager.approve_all_channels_pending()
        if result['success']:
            msg = f"✅ **All Channels — Pending Requests Done!**\n\n"
            msg += f"📊 Total Approved: {result['total_approved']}\n"
            msg += f"❌ Total Failed: {result['total_failed']}\n\n"
            for ch_id, ch_result in result.get('channels', {}).items():
                name = ch_result.get('name', 'Unknown')
                approved = ch_result.get('approved', 0)
                total = ch_result.get('total', 0)
                if total > 0:
                    msg += f"• {name}: {approved}/{total} approved\n"
            await update.effective_message.reply_text(msg, parse_mode='Markdown')
        else:
            await update.effective_message.reply_text(f"❌ Error: {result.get('error', 'Unknown error')}")

async def logout_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Remove saved Pyrogram session — /logout"""
    if not is_admin(update.effective_user.id):
        await admin_only(update, context)
        return

    bot_instance = context.bot_data['bot_instance']

    if not bot_instance.session_manager.get_session_string():
        await update.effective_message.reply_text("ℹ️ No session found. Nothing to remove.")
        return

    bot_instance.session_manager.delete_session()
    await update.effective_message.reply_text(
        "✅ Session removed successfully!\n\n"
        "Use `/login` to login again.",
        parse_mode='Markdown'
    )

async def session_callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle inline button callbacks for logout and approve_all_pending"""
    query = update.callback_query
    if not is_admin(query.from_user.id):
        await query.answer("❌ You don't have permission!", show_alert=True)
        return
    await query.answer()

    bot_instance = context.bot_data['bot_instance']

    if query.data == "logout_session":
        if bot_instance.session_manager.get_session_string():
            bot_instance.session_manager.delete_session()
            await query.edit_message_text(
                "🚪 *Logged out successfully!*\n\nSession removed.\nUse /login to login again.",
                parse_mode='Markdown'
            )
        else:
            await query.edit_message_text("ℹ️ No session found. Nothing to remove.")

    elif query.data == "approve_all_pending":
        await query.edit_message_text("🔄 Approving pending requests for *ALL* channels...\nThis may take a while.", parse_mode='Markdown')
        result = await bot_instance.session_manager.approve_all_channels_pending()
        if result['success']:
            msg = f"✅ *All Channels — Pending Requests Done!*\n\n"
            msg += f"📊 Total Approved: {result['total_approved']}\n"
            msg += f"❌ Total Failed: {result['total_failed']}\n\n"
            for ch_id, ch_result in result.get('channels', {}).items():
                name = ch_result.get('name', 'Unknown')
                approved = ch_result.get('approved', 0)
                total = ch_result.get('total', 0)
                if total > 0:
                    msg += f"• {name}: {approved}/{total} approved\n"
            keyboard = InlineKeyboardMarkup([
                [InlineKeyboardButton("🚪 Logout", callback_data="logout_session")]
            ])
            await query.edit_message_text(msg, parse_mode='Markdown', reply_markup=keyboard)
        else:
            await query.edit_message_text(f"❌ Error: {result.get('error', 'Unknown error')}")

# ==================== Reaction Management Commands ====================
async def reactions_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Show currently configured permanent allowed reactions"""
    if not is_admin(update.effective_user.id):
        await admin_only(update, context)
        return

    bot_instance = context.bot_data['bot_instance']
    current_reactions = bot_instance.reaction_manager.get_configured_reactions()
    reaction_str = " ".join(current_reactions) if current_reactions else "None"
    has_session = bool(bot_instance.session_manager.get_session_string())
    session_status = "✅ Active" if has_session else "❌ Inactive (`/login` required)"

    keyboard = [
        [InlineKeyboardButton("🔄 Apply to All Channels Now", callback_data="reaction_apply_all")]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)

    msg = (
        "✨ **Permanent Channel Reactions**\n\n"
        f"**Currently Allowed Reactions:**\n`{reaction_str}` ({len(current_reactions)} reactions)\n\n"
        f"📱 **User Session:** {session_status}\n\n"
        "💡 **How it works:**\n"
        "• Whenever the bot is added to a new channel as Admin, these reactions are **permanently set** automatically.\n"
        "• Channel members will only be able to react with these allowed emojis.\n\n"
        "📝 **Available Commands:**\n"
        "• `/setreactions 👍 ❤️ 🔥 🎉 🥰` - Set default permanent reactions (up to 20)\n"
        "• `/applyreactions` - Sync reactions across all channels\n"
        "• `/setreactions_here 👍 ❤️ 🔥` - Set reactions for current channel\n"
        "• `/login` - Login user session (required to apply reactions)\n"
        "• `/logout` - Logout user session"
    )
    await update.effective_message.reply_text(msg, parse_mode='Markdown', reply_markup=reply_markup)

async def setreactions_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Set default permanent allowed reactions for channels"""
    if not is_admin(update.effective_user.id):
        await admin_only(update, context)
        return

    bot_instance = context.bot_data['bot_instance']
    args_text = " ".join(context.args) if context.args else ""

    if not args_text:
        await update.effective_message.reply_text(
            "❌ **Usage:** `/setreactions <emoji1> <emoji2> ...`\n\n"
            "**Example:**\n"
            "`/setreactions 👍 ❤️ 🔥 🎉 🥰 👏`\n\n"
            "Aap 1 se 20 emojis tak set kar sakte ho jo permanent rahenge.",
            parse_mode='Markdown'
        )
        return

    emojis = bot_instance.reaction_manager.parse_emojis(args_text)
    if not emojis:
        await update.effective_message.reply_text("❌ No valid emojis found. Please provide valid emojis.")
        return

    if len(emojis) > 20:
        await update.effective_message.reply_text("⚠️ Telegram allows a maximum of 20 reactions per chat. Please specify up to 20 emojis.")
        return

    success = bot_instance.reaction_manager.set_configured_reactions(emojis)
    if not success:
        await update.effective_message.reply_text("❌ Failed to save reactions to database.")
        return

    reaction_str = " ".join(emojis)
    keyboard = [
        [InlineKeyboardButton("🔄 Apply to All Channels Now", callback_data="reaction_apply_all")]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)

    await update.effective_message.reply_text(
        f"✅ **Permanent Reactions Updated!**\n\n"
        f"**New Allowed Reactions ({len(emojis)}):**\n`{reaction_str}`\n\n"
        "📌 *Abse jab bhi bot kisi naye channel me add hoga, ye reactions automatically permanent set ho jayengi.*\n\n"
        "Agar purane sabhi channels me bhi abhi update karna hai, toh neeche diye button par click karein ya `/applyreactions` run karein.",
        parse_mode='Markdown',
        reply_markup=reply_markup
    )

async def applyreactions_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Apply configured reactions to all registered channels"""
    if not is_admin(update.effective_user.id):
        await admin_only(update, context)
        return

    bot_instance = context.bot_data['bot_instance']
    status_msg = await update.effective_message.reply_text("⏳ Syncing permanent reactions across all registered channels, please wait...")

    res = await bot_instance.reaction_manager.apply_to_all_channels(context.bot)
    reactions_str = " ".join(res['reactions'])

    report = (
        "📊 **Reaction Sync Report**\n\n"
        f"**Reactions Applied:** `{reactions_str}`\n"
        f"**Total Channels:** {res['total']}\n"
        f"✅ **Successfully Updated:** {res['success']}\n"
        f"❌ **Failed:** {res['failed']}\n"
    )

    if res['failed_details']:
        report += "\n⚠️ **Failed Channels (User session account needs admin rights):**\n"
        for detail in res['failed_details'][:10]:
            report += f"{detail}\n"
        if len(res['failed_details']) > 10:
            report += f"...and {len(res['failed_details']) - 10} more\n"

    await status_msg.edit_text(report, parse_mode='Markdown')

async def setreactions_here_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Set reactions specifically for the current chat/channel"""
    if not is_admin(update.effective_user.id):
        await admin_only(update, context)
        return

    chat = update.effective_chat
    if chat.type == 'private':
        await update.effective_message.reply_text("❌ Yeh command channel ya group ke andar run karein.")
        return

    bot_instance = context.bot_data['bot_instance']
    args_text = " ".join(context.args) if context.args else ""

    if not args_text:
        await update.effective_message.reply_text(
            "❌ **Usage:** `/setreactions_here <emoji1> <emoji2> ...`\n"
            "Example: `/setreactions_here 👍 ❤️ 🔥`",
            parse_mode='Markdown'
        )
        return

    emojis = bot_instance.reaction_manager.parse_emojis(args_text)
    if not emojis:
        await update.effective_message.reply_text("❌ No valid emojis found.")
        return

    if len(emojis) > 20:
        await update.effective_message.reply_text("⚠️ Telegram allows a maximum of 20 reactions per chat. Please specify up to 20 emojis.")
        return

    ok, msg = await bot_instance.reaction_manager.apply_to_channel(context.bot, chat.id, emojis)
    if ok:
        await update.effective_message.reply_text(
            f"✅ **Reactions permanently set for this chat:**\n`{' '.join(emojis)}`",
            parse_mode='Markdown'
        )
    else:
        await update.effective_message.reply_text(f"❌ Failed: {msg}")

async def reaction_callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle reaction inline button callbacks"""
    query = update.callback_query
    if not is_admin(query.from_user.id):
        await query.answer("❌ You don't have permission!", show_alert=True)
        return
    await query.answer()

    if query.data == "reaction_apply_all":
        bot_instance = context.bot_data['bot_instance']
        await query.edit_message_text("⏳ Syncing permanent reactions across all registered channels, please wait...")
        res = await bot_instance.reaction_manager.apply_to_all_channels(context.bot)
        reactions_str = " ".join(res['reactions'])

        report = (
            "📊 **Reaction Sync Report**\n\n"
            f"**Reactions Applied:** `{reactions_str}`\n"
            f"**Total Channels:** {res['total']}\n"
            f"✅ **Successfully Updated:** {res['success']}\n"
            f"❌ **Failed:** {res['failed']}\n"
        )
        if res['failed_details']:
            report += "\n⚠️ **Failed Channels (User session account needs admin rights):**\n"
            for detail in res['failed_details'][:10]:
                report += f"{detail}\n"
            if len(res['failed_details']) > 10:
                report += f"...and {len(res['failed_details']) - 10} more\n"

        await query.edit_message_text(report, parse_mode='Markdown')

async def remove_bot_commands(application: Application):
    """Remove Telegram Menu button commands and start background worker"""
    try:
        await application.bot.delete_my_commands()
        try:
            await application.bot.set_chat_menu_button(menu_button=MenuButtonDefault())
        except Exception as e:
            logger.warning(f"Could not reset menu button: {e}")
        logger.info("✅ Telegram Menu button removed successfully")
    except Exception as e:
        logger.error(f"❌ Error removing Telegram Menu commands: {e}")

    try:
        # Start Scheduler & Auto-Delete background worker
        bot_instance = application.bot_data.get('bot_instance')
        if bot_instance and hasattr(bot_instance, 'schedule_manager'):
            asyncio.create_task(bot_instance.schedule_manager.start_worker(application.bot))
            logger.info("✅ Scheduler & Auto-Delete background worker started")
    except Exception as e:
        logger.error(f"❌ Error starting scheduler worker: {e}")

def main():
    """Start the bot"""
    max_retries = 3
    retry_delay = 5
    application = None
    
    # Start Flask server in a separate thread for uptimerobot
    flask_thread = Thread(target=run_flask)
    flask_thread.daemon = True
    flask_thread.start()
    logger.info(f"✅ Flask server started on port {PORT}")
    
    for attempt in range(max_retries):
        try:
            logger.info(f"🚀 Starting bot (attempt {attempt + 1}/{max_retries})...")
            
            # Create application and remove Menu commands via post_init
            application = Application.builder().token(BOT_TOKEN).post_init(remove_bot_commands).build()
            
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
            
            # Add clone conversation handler (must be before regular command handlers)
            clone_conv_handler = get_clone_conversation_handler(bot_instance.clone_manager)
            application.add_handler(clone_conv_handler)

            # Add handlers with protected commands
            application.add_handler(CommandHandler("start", start))
            application.add_handler(CommandHandler("help", help_command))
            application.add_handler(CommandHandler("list", list_channels))
            application.add_handler(CommandHandler("link", protected_link_command))
            application.add_handler(CommandHandler("newadmin", newadmin_command))
            application.add_handler(CommandHandler("removeadmin", removeadmin_command))
            application.add_handler(CommandHandler("addbotadmin", addbotadmin_command))
            application.add_handler(CommandHandler("delbotadmin", delbotadmin_command))
            application.add_handler(CommandHandler("update", update_channel_list_command))
            application.add_handler(CommandHandler("growth", protected_growth_command))
            application.add_handler(CommandHandler("top", protected_top_command))
            application.add_handler(CommandHandler("stats", protected_stats_command))
            application.add_handler(CommandHandler("member_update", manual_update_command))
            application.add_handler(CommandHandler("ban", protected_ban_command))
            application.add_handler(CommandHandler("unban", protected_unban_command))
            application.add_handler(CommandHandler("blacklist", protected_blacklist_command))
            application.add_handler(CommandHandler("unblacklist", protected_unblacklist_command))
            application.add_handler(CommandHandler("syncbans", protected_syncbans_command))
            application.add_handler(CommandHandler("broadcast", protected_broadcast_command))
            application.add_handler(CommandHandler("schedule", protected_schedule_command))
            application.add_handler(CommandHandler("schedules", protected_schedules_command))
            application.add_handler(CommandHandler("scheduled", protected_schedules_command))
            application.add_handler(CommandHandler("cancelschedule", protected_cancelschedule_command))
            application.add_handler(CommandHandler("delschedule", protected_cancelschedule_command))
            application.add_handler(CommandHandler("autodel", protected_autodel_command))
            application.add_handler(CommandHandler("cancelautodel", protected_cancelautodel_command))
            application.add_handler(CommandHandler("batch", protected_batch_command))
            application.add_handler(CommandHandler("del", protected_delete_command))
            application.add_handler(CommandHandler("rf", protected_rf_command))
            application.add_handler(CommandHandler("confirm_rf", protected_confirm_rf_command))
            application.add_handler(CommandHandler("forward", protected_forward_command))  # Forward command
            application.add_handler(CommandHandler("stop", protected_stop_command))        # Stop command
            application.add_handler(CommandHandler("tasks", protected_tasks_command))      # Tasks command
            application.add_handler(CommandHandler("fbroadcast", bot_instance.father_broadcast.fbroadcast))
            async def addbot_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
                if not is_admin(update.effective_user.id):
                    await admin_only(update, context)
                    return
                if not context.args:
                    await update.effective_message.reply_text("❌ Usage: /addbot <bot_token>")
                    return
                token = context.args[0].strip()
                if ":" not in token:
                    await update.effective_message.reply_text("❌ Invalid bot token format.")
                    return
                bot_inst = context.bot_data['bot_instance']
                bot_inst.db.add_bot_token(token, update.effective_user.id)
                try:
                    await update.effective_message.delete()
                except Exception:
                    pass
                await update.effective_message.reply_text(f"✅ Child bot token added: `{token[:6]}...{token[-4:]}`", parse_mode='Markdown')
            application.add_handler(CommandHandler("addbot", addbot_command))      # Father broadcast command

            # Reaction management commands
            application.add_handler(CommandHandler("reactions", reactions_command))
            application.add_handler(CommandHandler("setreactions", setreactions_command))
            application.add_handler(CommandHandler("applyreactions", applyreactions_command))
            application.add_handler(CommandHandler("syncreactions", applyreactions_command))
            application.add_handler(CommandHandler("setreactions_here", setreactions_here_command))

            # Session & Pending request commands
            login_conv_handler = ConversationHandler(
                entry_points=[CommandHandler('login', login_start)],
                states={
                    LOGIN_PHONE: [MessageHandler(filters.TEXT & ~filters.COMMAND, login_phone)],
                    LOGIN_OTP: [MessageHandler(filters.TEXT & ~filters.COMMAND, login_otp)],
                    LOGIN_PASSWORD: [MessageHandler(filters.TEXT & ~filters.COMMAND, login_password)],
                },
                fallbacks=[CommandHandler('cancel', login_cancel)]
            )
            application.add_handler(login_conv_handler)
            application.add_handler(CommandHandler("pending", pending_command))
            application.add_handler(CommandHandler("logout", logout_command))
            # Alias command for approving pending requests
            async def approve_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
                """Alias for /pending command"""
                return await pending_command(update, context)

            application.add_handler(CommandHandler("approve", approve_command))

            # Add callback query handler for pagination
            application.add_handler(CallbackQueryHandler(handle_page_callback, pattern="^page_"))
            # Add callback query handler for batch broadcast buttons
            async def protected_batch_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
                query = update.callback_query
                if not is_admin(query.from_user.id):
                    await query.answer("❌ You don't have permission!", show_alert=True)
                    return
                await batch_callback_handler(update, context)
            application.add_handler(CallbackQueryHandler(protected_batch_callback, pattern="^batch_"))
            # Add callback query handler for session buttons (logout, approve_all_pending)
            application.add_handler(CallbackQueryHandler(session_callback_handler, pattern="^(logout_session|approve_all_pending)$"))
            # Add callback query handler for reaction sync
            application.add_handler(CallbackQueryHandler(reaction_callback_handler, pattern="^reaction_apply_all$"))
            # Add callback query handler for link options (public / private / all)
            application.add_handler(CallbackQueryHandler(link_callback_handler, pattern="^link_"))
            
            # Intercept messages for batch broadcast collection in private chat (group -1 to run first)
            application.add_handler(MessageHandler(filters.ChatType.PRIVATE & ~filters.COMMAND, handle_batch_collect_message), group=-1)
            
            # Chat member handler
            application.add_handler(ChatMemberHandler(handle_bot_added_to_channel, ChatMemberHandler.MY_CHAT_MEMBER))
            application.add_handler(ChatMemberHandler(handle_user_join, ChatMemberHandler.CHAT_MEMBER))
            
            # Service message handler for group joins
            application.add_handler(MessageHandler(filters.StatusUpdate.NEW_CHAT_MEMBERS, handle_new_chat_members))
            
            # Auto ban blacklisted users who send messages in groups
            application.add_handler(MessageHandler(filters.ChatType.GROUPS & ~filters.COMMAND, handle_message_blacklist), group=1)
            
            # Auto approve join requests
            application.add_handler(ChatJoinRequestHandler(auto_approve_join_request))
            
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
