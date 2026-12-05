# main.py - Public Multi-User Channel Broadcast & Delete Bot
import asyncio
import logging
import time
from threading import Thread

from flask import Flask
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, MenuButtonDefault, Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    ChatMemberHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from broadcast import BroadcastManager, broadcast_command, delete_command
from config import ADMIN_IDS, BOT_TOKEN, LOG_CHANNEL_ID, PORT
from logger import ActivityLogger
from mongodb_database import MongoDBDatabase
from register import ChannelRegistration

# Flask app for uptimerobot / Render health checks
app = Flask(__name__)


@app.route('/')
def home():
    return "Bot is running!"


@app.route('/health')
def health():
    return "OK"


def run_flask():
    app.run(host='0.0.0.0', port=PORT)


logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO,
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler('bot.log', encoding='utf-8'),
    ],
)
logger = logging.getLogger(__name__)


class ChannelRegistrationBot:
    def __init__(self):
        self.db = MongoDBDatabase()
        self.registration = ChannelRegistration(self.db)
        self.activity_logger = ActivityLogger(LOG_CHANNEL_ID)
        self.broadcast_manager = BroadcastManager(self.db)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Start command (public for all users)."""
    user = update.effective_user
    if not user or user.is_bot:
        return

    welcome_message = (
        "🤖 *Channel Broadcast & Delete Bot*\n\n"
        "Har user apne channels add karke sirf *apne* channels me broadcast aur delete kar sakta hai.\n\n"
        "*Kaise use karein:*\n"
        "1. Mujhe apne channel me *Admin* banakar add karein\n"
        "2. Ya apne channel ka koi post yahan forward karein (aapka channel admin hona zaroori hai)\n\n"
        "📋 *Available Commands:*\n"
        "• /help - Full usage guide\n"
        "• /broadcast - Apne channels me broadcast karein (`-pin`, `-silent`, `-del 1h`)\n"
        "• /del - Apna broadcast sabhi channels se delete karein\n"
        "• /list - Apne registered channels dekhein\n"
        "• /update - Apne channels ka health check karein"
    )
    await update.effective_message.reply_text(welcome_message, parse_mode='Markdown')


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Help command (public for all users)."""
    user = update.effective_user
    if not user or user.is_bot:
        return

    help_text = (
        "📖 <b>Bot Commands Guide (/help)</b>\n\n"
        "<b>📌 Apne Channels Register Karein:</b>\n"
        "1. Bot ko apne channel/group me Admin add karein\n"
        "2. Ya us channel/group ka koi message bot ko forward karein\n"
        "<i>(Sirf wahi channels register honge jahan aap aur bot dono Admin honge)</i>\n\n"
        "<b>📣 Broadcast &amp; Delete (Sirf Aapke Channels):</b>\n"
        "• <code>/broadcast</code> - Kisi message par reply karke broadcast karein\n"
        "• <code>/broadcast -pin</code> - Broadcast &amp; pin message\n"
        "• <code>/broadcast -pin -silent</code> - Broadcast &amp; pin silently\n"
        "• <code>/broadcast -del 1h</code> - Broadcast &amp; auto-delete after timer (e.g. 30m, 1h, 2d)\n"
        "• <code>/broadcast -pin -del 2h</code> - Broadcast, pin &amp; auto-delete\n"
        "• <code>/del &lt;broadcast_id&gt;</code> - Apna broadcast delete karein\n"
        "• Original/status message par reply karke <code>/del</code> likhein\n\n"
        "<b>📢 Apne Channels Manage Karein:</b>\n"
        "• <code>/list</code> - Apne registered channels dekhein\n"
        "• <code>/update</code> - Apne channels ka health check &amp; cleanup karein\n\n"
        "<b>🔒 Privacy:</b> Har user ke channels aur broadcasts alag-alag rehte hain, koi clash nahi hota."
    )
    await update.effective_message.reply_text(help_text, parse_mode='HTML')


async def list_channels(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Show registered channels belonging to the calling user with pagination."""
    user = update.effective_user
    if not user or user.is_bot:
        if update.effective_message:
            await update.effective_message.reply_text("❌ Please run /list from your personal account (in bot DM).")
        return

    bot_instance = context.bot_data['bot_instance']
    is_master = user.id in ADMIN_IDS
    channels = (
        bot_instance.db.get_all_active_channels_global()
        if is_master
        else bot_instance.db.get_registered_channels(owner_id=user.id)
    )
    if not channels:
        await update.effective_message.reply_text(
            "❌ You have no channels registered yet.\n\n"
            "Add me as Admin to your channel or forward a message from your channel here!"
        )
        return

    context.user_data['all_channels'] = channels
    context.user_data['current_page'] = 0
    await send_channel_page(update, context)


async def send_channel_page(update: Update, context: ContextTypes.DEFAULT_TYPE, is_callback=False):
    """Send or update a paginated list of registered channels."""
    channels = context.user_data.get('all_channels', [])
    current_page = context.user_data.get('current_page', 0)

    if not channels:
        if is_callback:
            await context.bot.answer_callback_query(update.callback_query.id, "❌ No channels available.")
        else:
            await update.effective_message.reply_text("❌ No channels available.")
        return

    CHANNELS_PER_PAGE = 10
    total_pages = (len(channels) + CHANNELS_PER_PAGE - 1) // CHANNELS_PER_PAGE
    current_page = max(0, min(current_page, total_pages - 1))
    start_index = current_page * CHANNELS_PER_PAGE
    page_channels = channels[start_index:start_index + CHANNELS_PER_PAGE]

    message = f"📋 Registered Channels (Page {current_page + 1}/{total_pages})\n\n"
    for i, channel in enumerate(page_channels, 1):
        channel_id, name = channel[0], channel[1]
        current_members = channel[6]
        name_display = name or "Unknown"
        actual_sr_no = start_index + i
        message += f"{actual_sr_no}. {name_display}\n"
        message += f"   👥 Members: {current_members}"
        if len(channel) > 7 and channel[7]:
            message += f" | 👤 Owner: {channel[7]}"
        message += f"\n   🆔 {channel_id}\n\n"

    message += f"📊 Total Channels: {len(channels)}"

    keyboard = []
    if current_page > 0:
        keyboard.append(InlineKeyboardButton("⬅️ Previous", callback_data=f"page_{current_page - 1}"))
    if current_page < total_pages - 1:
        keyboard.append(InlineKeyboardButton("Next ➡️", callback_data=f"page_{current_page + 1}"))
    reply_markup = InlineKeyboardMarkup([keyboard]) if keyboard else None

    if is_callback:
        try:
            await context.bot.edit_message_text(
                chat_id=update.callback_query.message.chat_id,
                message_id=update.callback_query.message.message_id,
                text=message,
                reply_markup=reply_markup,
            )
            await context.bot.answer_callback_query(update.callback_query.id)
        except Exception as e:
            logger.error(f"Error editing message: {e}")
            await context.bot.answer_callback_query(update.callback_query.id, "❌ Error updating page.")
    else:
        await update.effective_message.reply_text(message, reply_markup=reply_markup)


async def handle_page_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle pagination callback queries."""
    query = update.callback_query

    if query.data.startswith("page_"):
        try:
            page_number = int(query.data.split("_")[1])
            if not context.user_data.get('all_channels'):
                bot_instance = context.bot_data['bot_instance']
                uid = query.from_user.id
                context.user_data['all_channels'] = (
                    bot_instance.db.get_all_active_channels_global()
                    if uid in ADMIN_IDS
                    else bot_instance.db.get_registered_channels(owner_id=uid)
                )
            context.user_data['current_page'] = page_number
            await send_channel_page(update, context, is_callback=True)
        except (ValueError, IndexError) as e:
            logger.error(f"Error parsing callback data: {e}")
            await context.bot.answer_callback_query(query.id, "❌ Error changing page.")


async def handle_forwarded_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle forwarded messages for per-user channel registration."""
    if not update.effective_user or update.effective_user.is_bot:
        return
    bot_instance = context.bot_data['bot_instance']
    await bot_instance.registration.handle_forwarded_message(update, context)


async def handle_bot_added_to_channel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle when bot is added to or removed from a channel."""
    bot_instance = context.bot_data['bot_instance']
    await bot_instance.registration.handle_bot_added_to_channel(update, context)


async def public_broadcast_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /broadcast command."""
    user = update.effective_user
    if not user or user.is_bot:
        if update.effective_message:
            await update.effective_message.reply_text("❌ Please send /broadcast from your personal account (in bot DM).")
        return

    await broadcast_command(update, context)


async def public_delete_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /del command."""
    user = update.effective_user
    if not user or user.is_bot:
        if update.effective_message:
            await update.effective_message.reply_text("❌ Please send /del from your personal account (in bot DM).")
        return

    await delete_command(update, context)


async def update_channel_list_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Health check and remove inactive channels."""
    user = update.effective_user
    if not user or user.is_bot:
        if update.effective_message:
            await update.effective_message.reply_text("❌ Please run /update from your personal account (in bot DM).")
        return

    bot_instance = context.bot_data['bot_instance']
    await bot_instance.registration.update_channel_list(update, context)


async def post_init(application: Application):
    """Remove Telegram Menu commands and start auto-delete background worker."""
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
        bot_instance = application.bot_data.get('bot_instance')
        if bot_instance and hasattr(bot_instance, 'broadcast_manager'):
            asyncio.create_task(
                bot_instance.broadcast_manager.start_auto_delete_worker(application.bot)
            )
    except Exception as e:
        logger.error(f"❌ Error starting auto-delete worker: {e}")


def main():
    """Start the bot."""
    max_retries = 3
    retry_delay = 5
    application = None

    flask_thread = Thread(target=run_flask)
    flask_thread.daemon = True
    flask_thread.start()
    logger.info(f"✅ Flask server started on port {PORT}")

    for attempt in range(max_retries):
        try:
            logger.info(f"🚀 Starting bot (attempt {attempt + 1}/{max_retries})...")

            application = Application.builder().token(BOT_TOKEN).post_init(post_init).build()
            bot_instance = ChannelRegistrationBot()
            application.bot_data['bot_instance'] = bot_instance

            if bot_instance.activity_logger.enabled:
                logger.info(f"✅ Activity logging enabled for channel: {LOG_CHANNEL_ID}")
            else:
                logger.warning("⚠️ Activity logging disabled - LOG_CHANNEL_ID not set")

            application.add_handler(CommandHandler("start", start))
            application.add_handler(CommandHandler("help", help_command))
            application.add_handler(CommandHandler("list", list_channels))
            application.add_handler(CommandHandler("update", update_channel_list_command))
            application.add_handler(CommandHandler("broadcast", public_broadcast_command))
            application.add_handler(CommandHandler("del", public_delete_command))

            application.add_handler(CallbackQueryHandler(handle_page_callback, pattern="^page_"))
            application.add_handler(ChatMemberHandler(handle_bot_added_to_channel, ChatMemberHandler.MY_CHAT_MEMBER))
            application.add_handler(MessageHandler(filters.ChatType.PRIVATE & filters.FORWARDED, handle_forwarded_message))

            logger.info("Bot is running! Press Ctrl+C to stop.")
            print("Bot is running! Press Ctrl+C to stop.")

            application.run_polling(
                allowed_updates=Update.ALL_TYPES,
                drop_pending_updates=True,
                close_loop=False,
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
            if application and 'bot_instance' in application.bot_data:
                bot_inst = application.bot_data['bot_instance']
                if hasattr(bot_inst, 'broadcast_manager'):
                    bot_inst.broadcast_manager._worker_running = False
                bot_inst.db.close()


if __name__ == '__main__':
    main()
