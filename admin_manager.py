# admin_manager.py - Admin management functionality
import logging
from telegram import Update
from telegram.ext import ContextTypes
import html

logger = logging.getLogger(__name__)

class AdminManager:
    def __init__(self, db):
        self.db = db

    async def add_admin_to_channels(self, update: Update, context: ContextTypes.DEFAULT_TYPE, target_user_id: int):
        """Add user as admin to all registered channels"""
        try:
            # Get all registered channels
            channels = self.db.get_registered_channels()
            
            if not channels:
                await update.message.reply_text("❌ No channels registered yet.")
                return
            
            success_count = 0
            failed_channels = []
            
            await update.message.reply_text(f"🔄 Adding user {target_user_id} as admin to {len(channels)} channels...")
            
            for channel in channels:
                channel_id = channel[0]
                channel_name = channel[1] or f"Channel {channel_id}"
                
                try:
                    # Promote user to admin in the channel
                    await context.bot.promote_chat_member(
                        chat_id=channel_id,
                        user_id=target_user_id,
                        can_change_info=True,
                        can_post_messages=True,
                        can_edit_messages=True,
                        can_delete_messages=True,
                        can_invite_users=True,
                        can_restrict_members=True,
                        can_pin_messages=True,
                        can_promote_members=False,
                        can_manage_chat=True,
                        can_manage_video_chats=True
                    )
                    
                    success_count += 1
                    logger.info(f"✅ Successfully added user {target_user_id} as admin in channel {channel_name}")
                    
                except Exception as e:
                    error_msg = str(e)
                    logger.error(f"❌ Failed to add admin in channel {channel_name}: {error_msg}")
                    failed_channels.append(f"{channel_name} (ID: {channel_id}) - {error_msg}")
            
            # Prepare result message
            result_message = f"📊 Admin Addition Results:\n\n"
            result_message += f"✅ Successfully added to: {success_count} channels\n"
            result_message += f"❌ Failed to add to: {len(failed_channels)} channels\n"
            
            if failed_channels:
                result_message += f"\n📋 Failed Channels:\n"
                for i, failed_channel in enumerate(failed_channels[:10], 1):  # Show first 10 failures
                    result_message += f"{i}. {failed_channel}\n"
                
                if len(failed_channels) > 10:
                    result_message += f"... and {len(failed_channels) - 10} more channels\n"
            
            await update.message.reply_text(result_message)
            
            # Log the action
            bot_instance = context.bot_data.get('bot_instance')
            if bot_instance and hasattr(bot_instance, 'activity_logger'):
                await bot_instance.activity_logger.log_admin_addition(
                    context, 
                    update.effective_user.id, 
                    update.effective_user.username,
                    target_user_id,
                    success_count,
                    len(failed_channels)
                )
                    
        except Exception as e:
            logger.error(f"Error in add_admin_to_channels: {e}")
            await update.message.reply_text("❌ Error processing admin addition request.")

    async def remove_admin_from_channels(self, update: Update, context: ContextTypes.DEFAULT_TYPE, target_user_id: int):
        """Remove user as admin from all registered channels"""
        try:
            # Get all registered channels
            channels = self.db.get_registered_channels()
            
            if not channels:
                await update.message.reply_text("❌ No channels registered yet.")
                return
            
            success_count = 0
            failed_channels = []
            
            await update.message.reply_text(f"🔄 Removing admin rights for user {target_user_id} from {len(channels)} channels...")
            
            for channel in channels:
                channel_id = channel[0]
                channel_name = channel[1] or f"Channel {channel_id}"
                
                try:
                    # Demote user from admin in the channel
                    await context.bot.promote_chat_member(
                        chat_id=channel_id,
                        user_id=target_user_id,
                        can_change_info=False,
                        can_post_messages=False,
                        can_edit_messages=False,
                        can_delete_messages=False,
                        can_invite_users=False,
                        can_restrict_members=False,
                        can_pin_messages=False,
                        can_promote_members=False,
                        can_manage_chat=False,
                        can_manage_video_chats=False
                    )
                    
                    success_count += 1
                    logger.info(f"✅ Successfully removed admin rights for user {target_user_id} in channel {channel_name}")
                    
                except Exception as e:
                    error_msg = str(e)
                    logger.error(f"❌ Failed to remove admin rights in channel {channel_name}: {error_msg}")
                    failed_channels.append(f"{channel_name} (ID: {channel_id}) - {error_msg}")
            
            # Prepare result message
            result_message = f"📊 Admin Removal Results:\n\n"
            result_message += f"✅ Successfully removed from: {success_count} channels\n"
            result_message += f"❌ Failed to remove from: {len(failed_channels)} channels\n"
            
            if failed_channels:
                result_message += f"\n📋 Failed Channels:\n"
                for i, failed_channel in enumerate(failed_channels[:10], 1):
                    result_message += f"{i}. {failed_channel}\n"
                
                if len(failed_channels) > 10:
                    result_message += f"... and {len(failed_channels) - 10} more channels\n"
            
            await update.message.reply_text(result_message)
            
            # Log the action
            bot_instance = context.bot_data.get('bot_instance')
            if bot_instance and hasattr(bot_instance, 'activity_logger'):
                await bot_instance.activity_logger.log_admin_removal(
                    context, 
                    update.effective_user.id, 
                    update.effective_user.username,
                    target_user_id,
                    success_count,
                    len(failed_channels)
                )
                    
        except Exception as e:
            logger.error(f"Error in remove_admin_from_channels: {e}")
            await update.message.reply_text("❌ Error processing admin removal request.")
