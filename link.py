# link.py - Channel link generation functionality
import logging
from telegram import Update
from telegram.ext import ContextTypes
import html

logger = logging.getLogger(__name__)

class LinkGenerator:
    def __init__(self, db):
        self.db = db
    
    async def generate_channel_links(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Generate links for all registered channels"""
        try:
            await update.message.reply_text("🔗 Generating channel links...")
            
            # Get all registered channels
            channels = self.db.get_registered_channels()
            
            if not channels:
                await update.message.reply_text("❌ No channels registered yet.")
                return
            
            # Counters for statistics
            total_channels = len(channels)
            public_channels = 0
            private_channels = 0
            links_generated = 0
            
            # Prepare links message
            links_message = "🔗 <b>Channel Links</b>\n\n"
            
            for i, channel in enumerate(channels, 1):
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
                        # Try to create invite link via bot
                        chat = await context.bot.get_chat(channel_id)
                        if chat.invite_link:
                            channel_link = chat.invite_link
                        else:
                            # Create new invite link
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
                
                # Send in chunks to avoid message length limits
                if i % 5 == 0 or i == total_channels:
                    try:
                        await update.message.reply_text(
                            links_message, 
                            disable_web_page_preview=True
                        )
                        links_message = ""  # Reset for next chunk
                    except Exception as e:
                        logger.error(f"Error sending links message: {e}")
                        await update.message.reply_text(
                            f"❌ Error sending links for channels {i-4}-{i}"
                        )
            
            # Send summary
            summary_message = (
                f"📊 <b>Links Summary</b>\n\n"
                f"• Total Channels: {total_channels}\n"
                f"• 🌐 Public Channels: {public_channels}\n"
                f"• 🔒 Private Channels: {private_channels}\n"
                f"• ✅ Links Generated: {links_generated}\n"
                f"• 🚫 Errors: {total_channels - links_generated}"
            )
            
            await update.message.reply_text(summary_message)
            
        except Exception as e:
            logger.error(f"Error in generate_channel_links: {e}")
            await update.message.reply_text("❌ Error generating channel links.")

    async def get_single_channel_link(self, channel_id: int, context: ContextTypes.DEFAULT_TYPE) -> str:
        """Get link for a single channel"""
        try:
            channel_data = self.db.get_channel(channel_id)
            if not channel_data:
                return None
            
            channel_id, name, username, reg_date, forward_count, last_activity, current_members = channel_data
            
            if username:
                # Public channel
                return f"https://t.me/{username}"
            else:
                # Private channel - create invite link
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
    """Handle /link command"""
    bot_instance = context.bot_data['bot_instance']
    await bot_instance.link_generator.generate_channel_links(update, context)
