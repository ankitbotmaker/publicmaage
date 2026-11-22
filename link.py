# link.py - Channel link generation functionality
import logging
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes
import html

logger = logging.getLogger(__name__)

class LinkGenerator:
    def __init__(self, db):
        self.db = db
    
    async def show_link_options(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Display options to select public, private, or all channel links"""
        try:
            channels = self.db.get_registered_channels()
            if not channels:
                await update.effective_message.reply_text("❌ No channels registered yet.")
                return

            public_count = sum(1 for c in channels if c[2])  # c[2] is username
            private_count = len(channels) - public_count

            keyboard = [
                [
                    InlineKeyboardButton(f"🌐 Public Channels ({public_count})", callback_data="link_public"),
                    InlineKeyboardButton(f"🔒 Private Channels ({private_count})", callback_data="link_private")
                ],
                [
                    InlineKeyboardButton(f"📋 All Channels ({len(channels)})", callback_data="link_all")
                ]
            ]
            reply_markup = InlineKeyboardMarkup(keyboard)

            text = (
                "🔗 <b>Channel Links Selection</b>\n\n"
                "Aapko kaunse channels ke links chahiye? Option choose karein:\n\n"
                f"• 🌐 <b>Public Channels:</b> {public_count}\n"
                f"• 🔒 <b>Private Channels:</b> {private_count}\n"
                f"• 📋 <b>Total Channels:</b> {len(channels)}"
            )

            await update.effective_message.reply_text(
                text,
                reply_markup=reply_markup,
                parse_mode='HTML'
            )
        except Exception as e:
            logger.error(f"Error in show_link_options: {e}")
            await update.effective_message.reply_text("❌ Error displaying link options.")

    async def generate_channel_links(self, update: Update, context: ContextTypes.DEFAULT_TYPE, filter_type: str = "all"):
        """Generate links for registered channels (filter_type: 'public', 'private', or 'all')"""
        try:
            chat_id = update.effective_chat.id

            if update.callback_query:
                type_title = "🌐 Public" if filter_type == "public" else ("🔒 Private" if filter_type == "private" else "📋 All")
                try:
                    await update.callback_query.edit_message_text(
                        f"⏳ Generating {type_title} channel links, please wait...",
                        parse_mode='HTML'
                    )
                except Exception:
                    pass
            else:
                await update.effective_message.reply_text("🔗 Generating channel links...")

            # Get all registered channels
            channels = self.db.get_registered_channels()
            
            if not channels:
                await context.bot.send_message(chat_id=chat_id, text="❌ No channels registered yet.")
                return

            # Filter channels based on filter_type
            if filter_type == "public":
                channels_to_process = [c for c in channels if c[2]]
                type_name = "Public"
            elif filter_type == "private":
                channels_to_process = [c for c in channels if not c[2]]
                type_name = "Private"
            else:
                channels_to_process = channels
                type_name = "All"

            total_channels = len(channels_to_process)
            if total_channels == 0:
                await context.bot.send_message(
                    chat_id=chat_id,
                    text=f"❌ No {type_name.lower()} channels registered yet."
                )
                return

            # Counters for statistics
            public_channels = 0
            private_channels = 0
            links_generated = 0
            
            # Prepare links message
            links_message = f"🔗 <b>{type_name} Channel Links ({total_channels})</b>\n\n"
            
            for i, channel in enumerate(channels_to_process, 1):
                channel_id, name, username, reg_date, forward_count, last_activity, current_members = channel
                
                # Escape HTML characters in name
                name_display = html.escape(name) if name else f"Channel_{i}"
                
                # Generate link based on whether channel has username (public) or not (private)
                if username:
                    # Public channel with username
                    channel_link = f"https://t.me/{username}"
                    link_type = "🌐 Public"
                    public_channels += 1
                else:
                    # Private channel - create invite link
                    try:
                        chat = await context.bot.get_chat(channel_id)
                        if chat.invite_link:
                            channel_link = chat.invite_link
                        else:
                            invite_link = await context.bot.create_chat_invite_link(
                                chat_id=channel_id,
                                name=f"Bot_Invite_Link_{i}",
                                creates_join_request=False
                            )
                            channel_link = invite_link.invite_link
                        link_type = "🔒 Private"
                        private_channels += 1
                    except Exception as e:
                        logger.error(f"Error creating invite link for {channel_id}: {e}")
                        channel_link = "❌ Unable to generate link"
                        link_type = "🚫 Error"
                
                # Add channel to message
                links_message += f"{i}. <b>{name_display}</b>\n"
                links_message += f"   {link_type}\n"
                links_message += f"   👥 Members: {current_members}\n"
                links_message += f"   🔗 Link: {channel_link}\n"
                links_message += f"   🆔 ID: <code>{channel_id}</code>\n\n"
                
                links_generated += 1
                
                # Send in chunks of 5 to avoid message length limits
                if i % 5 == 0 or i == total_channels:
                    try:
                        await context.bot.send_message(
                            chat_id=chat_id,
                            text=links_message, 
                            disable_web_page_preview=True,
                            parse_mode='HTML'
                        )
                        links_message = ""  # Reset for next chunk
                    except Exception as e:
                        logger.error(f"Error sending links message: {e}")
                        await context.bot.send_message(
                            chat_id=chat_id,
                            text=f"❌ Error sending links chunk around item {i}"
                        )
                        links_message = ""
            
            # Send summary
            summary_message = (
                f"📊 <b>{type_name} Links Summary</b>\n\n"
                f"• Total {type_name} Channels: {total_channels}\n"
                f"• 🌐 Public Channels: {public_channels}\n"
                f"• 🔒 Private Channels: {private_channels}\n"
                f"• ✅ Links Generated: {links_generated}\n"
                f"• 🚫 Errors: {total_channels - links_generated}"
            )
            
            await context.bot.send_message(
                chat_id=chat_id,
                text=summary_message,
                parse_mode='HTML'
            )
            
        except Exception as e:
            logger.error(f"Error in generate_channel_links: {e}")
            await context.bot.send_message(
                chat_id=update.effective_chat.id,
                text="❌ Error generating channel links."
            )

    async def get_single_channel_link(self, channel_id: int, context: ContextTypes.DEFAULT_TYPE) -> str:
        """Get link for a single channel"""
        try:
            channel_data = self.db.get_channel(channel_id)
            if not channel_data:
                return None
            
            channel_id, name, username, reg_date, forward_count, last_activity, current_members = channel_data
            
            if username:
                return f"https://t.me/{username}"
            else:
                try:
                    chat = await context.bot.get_chat(channel_id)
                    if chat.invite_link:
                        return chat.invite_link
                    else:
                        invite_link = await context.bot.create_chat_invite_link(
                            chat_id=channel_id,
                            name="Bot_Generated_Link",
                            creates_join_request=False
                        )
                        return invite_link.invite_link
                except Exception as e:
                    logger.error(f"Error creating invite link for {channel_id}: {e}")
                    return None
                    
        except Exception as e:
            logger.error(f"Error in get_single_channel_link: {e}")
            return None

# Command handler
async def link_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /link command - shows option buttons or generates direct if arg provided"""
    bot_instance = context.bot_data['bot_instance']
    args = context.args or []
    if args:
        arg = args[0].lower()
        if arg in ['public', 'pub']:
            await bot_instance.link_generator.generate_channel_links(update, context, filter_type="public")
            return
        elif arg in ['private', 'priv', 'pvt']:
            await bot_instance.link_generator.generate_channel_links(update, context, filter_type="private")
            return
        elif arg in ['all']:
            await bot_instance.link_generator.generate_channel_links(update, context, filter_type="all")
            return

    await bot_instance.link_generator.show_link_options(update, context)
