import logging
from telegram import Update
from telegram.ext import ContextTypes
import re
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

class MessageCleaner:
    def __init__(self, db):
        self.db = db
    
    async def delete_specific_message(self, update: Update, context: ContextTypes.DEFAULT_TYPE, message_link: str):
        """Delete specific message from the provided link"""
        try:
            # Parse the message link to extract channel and message ID
            channel_username, message_id = self._parse_message_link(message_link)
            
            if not channel_username or not message_id:
                await update.message.reply_text(
                    "❌ Invalid message link format.\n\n"
                    "Please provide a valid Telegram message link in format:\n"
                    "https://t.me/channel_username/message_id\n\n"
                    "Example: /rf https://t.me/CDSTAP2CRACK/6889"
                )
                return
            
            # Get all registered channels
            channels = self.db.get_registered_channels()
            if not channels:
                await update.message.reply_text("❌ No channels registered yet.")
                return
            
            # Find the target channel in registered channels
            target_channel = None
            for channel in channels:
                channel_id, name, username, reg_date, forward_count, last_activity, current_members = channel
                if username and username.lower() == channel_username.lower():
                    target_channel = channel
                    break
            
            if not target_channel:
                await update.message.reply_text(
                    f"❌ Channel @{channel_username} not found in registered channels.\n"
                    "Make sure the channel is registered with the bot."
                )
                return
            
            channel_id = target_channel[0]
            channel_name = target_channel[1] or channel_username
            
            # Check if bot has admin rights in the channel
            try:
                chat_member = await context.bot.get_chat_member(channel_id, context.bot.id)
                if not chat_member.status == 'administrator':
                    await update.message.reply_text(
                        f"❌ Bot is not an administrator in {channel_name}\n"
                        f"Please add the bot as admin with 'Delete Messages' permission."
                    )
                    return
                
                # Check if bot has delete messages permission
                if not chat_member.can_delete_messages:
                    await update.message.reply_text(
                        f"❌ Bot doesn't have 'Delete Messages' permission in {channel_name}\n"
                        f"Please grant 'Delete Messages' admin rights to the bot."
                    )
                    return
                    
            except Exception as e:
                logger.error(f"Error checking admin status: {e}")
                await update.message.reply_text(
                    f"❌ Cannot access channel {channel_name}\n"
                    f"Bot may have been removed from the channel."
                )
                return
            
            # Confirm deletion
            confirm_message = await update.message.reply_text(
                f"⚠️ **CONFIRMATION REQUIRED** ⚠️\n\n"
                f"Are you sure you want to delete this specific message?\n\n"
                f"**Channel:** {channel_name}\n"
                f"**Message ID:** {message_id}\n"
                f"**Link:** {message_link}\n\n"
                f"**This action cannot be undone!**\n\n"
                f"Type `/confirm_rf` to proceed or ignore to cancel."
            )
            
            # Store deletion info in context for confirmation
            context.user_data['pending_rf'] = {
                'channel_id': channel_id,
                'channel_username': channel_username,
                'channel_name': channel_name,
                'message_id': message_id,
                'message_link': message_link,
                'confirm_message_id': confirm_message.message_id
            }
            
        except Exception as e:
            logger.error(f"Error in delete_specific_message: {e}")
            await update.message.reply_text("❌ Error processing message link.")

    def _parse_message_link(self, message_link: str):
        """Parse Telegram message link to extract channel username and message ID"""
        try:
            # Remove any extra spaces
            message_link = message_link.strip()
            
            # Pattern for Telegram message links
            patterns = [
                r'https?://t\.me/([^/]+)/(\d+)',
                r'https?://telegram\.me/([^/]+)/(\d+)',
                r'https?://telegram\.dog/([^/]+)/(\d+)',
                r'@?([^/]+)/(\d+)'  # For username/message_id format without full URL
            ]
            
            for pattern in patterns:
                match = re.search(pattern, message_link)
                if match:
                    channel_username = match.group(1)
                    message_id = int(match.group(2))
                    return channel_username, message_id
            
            return None, None
            
        except Exception as e:
            logger.error(f"Error parsing message link: {e}")
            return None, None

    async def confirm_deletion(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Confirm and execute the deletion process"""
        try:
            pending_rf = context.user_data.get('pending_rf')
            if not pending_rf:
                await update.message.reply_text("❌ No pending deletion request found.")
                return
            
            channel_id = pending_rf['channel_id']
            channel_username = pending_rf['channel_username']
            channel_name = pending_rf['channel_name']
            message_id = pending_rf['message_id']
            message_link = pending_rf['message_link']
            confirm_message_id = pending_rf['confirm_message_id']
            
            # Delete the confirmation message
            try:
                await context.bot.delete_message(
                    chat_id=update.effective_chat.id,
                    message_id=confirm_message_id
                )
            except:
                pass
            
            # Start deletion process
            progress_msg = await update.message.reply_text(
                f"🔄 Attempting to delete message...\n"
                f"**Channel:** {channel_name}\n"
                f"**Message ID:** {message_id}\n\n"
                f"⏳ Please wait..."
            )
            
            try:
                # Double-check bot permissions
                try:
                    chat_member = await context.bot.get_chat_member(channel_id, context.bot.id)
                    if not chat_member.can_delete_messages:
                        await context.bot.edit_message_text(
                            chat_id=update.effective_chat.id,
                            message_id=progress_msg.message_id,
                            text=(
                                f"❌ **Permission Denied**\n\n"
                                f"**Channel:** {channel_name}\n"
                                f"**Message ID:** {message_id}\n\n"
                                f"Bot doesn't have 'Delete Messages' permission.\n"
                                f"Please grant this permission in channel admin settings."
                            )
                        )
                        return
                except Exception as perm_error:
                    logger.error(f"Permission check error: {perm_error}")
                
                # Try to delete the specific message
                await context.bot.delete_message(
                    chat_id=channel_id,
                    message_id=message_id
                )
                
                # Success message
                await context.bot.edit_message_text(
                    chat_id=update.effective_chat.id,
                    message_id=progress_msg.message_id,
                    text=(
                        f"✅ **Message Deleted Successfully**\n\n"
                        f"**Channel:** {channel_name}\n"
                        f"**Message ID:** {message_id}\n"
                        f"**Link:** {message_link}\n\n"
                        f"🗑️ The message has been permanently deleted from the channel."
                    )
                )
                
            except Exception as e:
                error_message = str(e).lower()
                
                if "message to delete not found" in error_message:
                    await context.bot.edit_message_text(
                        chat_id=update.effective_chat.id,
                        message_id=progress_msg.message_id,
                        text=(
                            f"❌ **Message Not Found**\n\n"
                            f"**Channel:** {channel_name}\n"
                            f"**Message ID:** {message_id}\n\n"
                            f"The specified message does not exist or has already been deleted."
                        )
                    )
                elif "message can't be deleted" in error_message:
                    # Try alternative method - check if it's a forwarded message
                    try:
                        # Get the message first to check its properties
                        message = await context.bot.get_message(chat_id=channel_id, message_id=message_id)
                        
                        # If it's a forwarded message, we might not be able to delete it
                        if message.forward_from or message.forward_from_chat:
                            await context.bot.edit_message_text(
                                chat_id=update.effective_chat.id,
                                message_id=progress_msg.message_id,
                                text=(
                                    f"❌ **Cannot Delete Forwarded Message**\n\n"
                                    f"**Channel:** {channel_name}\n"
                                    f"**Message ID:** {message_id}\n\n"
                                    f"This appears to be a forwarded message.\n"
                                    f"Forwarded messages can only be deleted by their original sender."
                                )
                            )
                        else:
                            await context.bot.edit_message_text(
                                chat_id=update.effective_chat.id,
                                message_id=progress_msg.message_id,
                                text=(
                                    f"❌ **Cannot Delete Message**\n\n"
                                    f"**Channel:** {channel_name}\n"
                                    f"**Message ID:** {message_id}\n\n"
                                    f"Possible reasons:\n"
                                    f"• Message is too old (48+ hours)\n"
                                    f"• Message was sent by another admin\n"
                                    f"• Bot doesn't have sufficient permissions\n"
                                    f"• It's a service message"
                                )
                            )
                    except Exception as detail_error:
                        # If we can't get message details, show generic error
                        await context.bot.edit_message_text(
                            chat_id=update.effective_chat.id,
                            message_id=progress_msg.message_id,
                            text=(
                                f"❌ **Cannot Delete Message**\n\n"
                                f"**Channel:** {channel_name}\n"
                                f"**Message ID:** {message_id}\n\n"
                                f"Telegram restriction: {str(e)}\n\n"
                                f"**Solutions:**\n"
                                f"1. Make sure bot has 'Delete Messages' permission\n"
                                f"2. Message should be less than 48 hours old\n"
                                f"3. Bot can only delete its own messages in channels"
                            )
                        )
                
                elif "chat not found" in error_message or "bot was kicked" in error_message:
                    await context.bot.edit_message_text(
                        chat_id=update.effective_chat.id,
                        message_id=progress_msg.message_id,
                        text=(
                            f"❌ **Bot Not in Channel**\n\n"
                            f"**Channel:** {channel_name}\n\n"
                            f"The bot is no longer an admin in this channel or has been removed."
                        )
                    )
                else:
                    await context.bot.edit_message_text(
                        chat_id=update.effective_chat.id,
                        message_id=progress_msg.message_id,
                        text=(
                            f"❌ **Deletion Failed**\n\n"
                            f"**Channel:** {channel_name}\n"
                            f"**Message ID:** {message_id}\n\n"
                            f"Error: {str(e)}"
                        )
                    )
            
            # Clear pending deletion data
            context.user_data.pop('pending_rf', None)
            
        except Exception as e:
            logger.error(f"Error in confirm_deletion: {e}")
            await update.message.reply_text("❌ Error during deletion process.")

# Command handler
async def rf_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Delete specific message from provided link"""
    if not context.args:
        await update.message.reply_text(
            "❌ **Usage:** /rf <message_link>\n\n"
            "**Example:**\n"
            "`/rf https://t.me/CDSTAP2CRACK/6889`\n\n"
            "This will delete the specific message from the provided link."
        )
        return
    
    message_link = context.args[0]
    bot_instance = context.bot_data['bot_instance']
    
    await bot_instance.message_cleaner.delete_specific_message(update, context, message_link)

async def confirm_rf_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Confirm and execute the RF deletion"""
    bot_instance = context.bot_data['bot_instance']
    await bot_instance.message_cleaner.confirm_deletion(update, context)
