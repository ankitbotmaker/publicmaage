# register.py - Channel registration logic
import logging
from datetime import datetime
import html
from telegram import Update
from telegram.ext import ContextTypes
from telegram.error import BadRequest, Forbidden, TelegramError
import asyncio

logger = logging.getLogger(__name__)

class ChannelRegistration:
    def __init__(self, database):
        self.db = database
    
    async def handle_forwarded_message(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle forwarded messages"""
        message = update.message
        
        try:
            # Check if message is forwarded
            if not hasattr(message, 'forward_origin') or not message.forward_origin:
                return
            
            forward_origin = message.forward_origin
            forward_chat = None
            
            # Get forward chat information
            if hasattr(forward_origin, 'chat'):
                forward_chat = forward_origin.chat
            elif hasattr(forward_origin, 'sender_name'):
                # Hidden user - can't get channel info
                await message.reply_text("""
⚠️ Forward Origin Hidden

This message was forwarded from a hidden user. Channel information not available.

Please forward a message directly from your channel.
""")
                return
            
            # Process channel forward
            if forward_chat and forward_chat.type in ['channel', 'supergroup']:
                channel_id = forward_chat.id
                channel_name = forward_chat.title
                channel_username = forward_chat.username
                
                # Register channel
                is_new, status_message = self.db.register_channel(
                    channel_id, channel_name, channel_username
                )
                
                # Try to get member count if bot is admin in the channel
                member_count = 0
                try:
                    chat_member_count = await context.bot.get_chat_member_count(channel_id)
                    self.db.update_channel_member_count(channel_id, chat_member_count)
                    member_info = f"\n👥 Current Members: {chat_member_count}"
                    member_count = chat_member_count
                except Exception as e:
                    member_info = "\n⚠️ Member count unavailable (bot needs admin rights)"
                    logger.warning(f"Could not get member count for {channel_id}: {e}")
                
                # Send response to user (not to channel)
                if is_new:
                    response = f"""
🎉 Channel Registered Successfully!

📋 Channel Details:
• Name: {html.escape(channel_name) if channel_name else 'Unknown'}
• ID: {channel_id}
• Username: @{html.escape(channel_username) if channel_username else 'None'}
{member_info}

✅ Your channel is now registered and being tracked!
"""
                else:
                    response = f"""
📊 Channel Activity Updated!

📋 Channel: {html.escape(channel_name) if channel_name else 'Unknown'}
{member_info}
🔄 Status: {status_message}
"""
                
                await message.reply_text(response)
                logger.info(f"Handled forwarded message from channel: {channel_id}")
                
                # Log channel registration to activity logger
                try:
                    bot_instance = context.bot_data['bot_instance']
                    if hasattr(bot_instance, 'activity_logger'):
                        await bot_instance.activity_logger.log_channel_registration(
                            context=context,
                            channel_id=str(channel_id),
                            channel_name=channel_name,
                            is_new=is_new,
                            user_id=update.effective_user.id,
                            username=update.effective_user.username
                        )
                        
                        # Also log member count if available
                        if member_count > 0:
                            await bot_instance.activity_logger.log_activity(
                                context=context,
                                activity_type="MEMBER_COUNT_UPDATE",
                                details=f"Channel: {channel_name} - Members: {member_count}",
                                user_id=update.effective_user.id,
                                username=update.effective_user.username
                            )
                except Exception as e:
                    logger.error(f"Error logging channel registration: {e}")
            
            elif forward_chat and forward_chat.type in ['group', 'private']:
                # Only channels supported
                await message.reply_text("""
⚠️ Only Channels Supported

This bot only registers Telegram Channels, not Groups or Private Chats.

Please forward a message from your Channel.
""")
            
        except Exception as e:
            logger.error(f"Forwarded message error: {e}")
            await message.reply_text("""
❌ Error Processing Message

There was an error processing the forwarded message.

Please try:
• Adding bot to channel as admin
• Forwarding a message directly from channel
""")

    async def handle_bot_added_to_channel(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle when bot is added to a channel"""
        try:
            if update.my_chat_member:
                chat_member = update.my_chat_member
                chat = chat_member.chat
                
                # Only process channels
                if chat.type in ['channel', 'supergroup']:
                    new_status = chat_member.new_chat_member.status
                    
                    # If bot was added as admin/member
                    if new_status in ['administrator', 'member']:
                        channel_id = chat.id
                        channel_name = chat.title
                        channel_username = chat.username
                        
                        # Register channel
                        is_new, status_message = self.db.register_channel(
                            channel_id, channel_name, channel_username
                        )
                        
                        # Get member count
                        member_count = 0
                        try:
                            chat_member_count = await context.bot.get_chat_member_count(channel_id)
                            self.db.update_channel_member_count(channel_id, chat_member_count)
                            member_info = f"\n👥 Current Members: {chat_member_count}"
                            member_count = chat_member_count
                        except Exception as e:
                            member_info = "\n⚠️ Member count unavailable"
                            logger.warning(f"Could not get member count for {channel_id}: {e}")
                        
                        logger.info(f"Bot added to channel: {channel_id} - {channel_name}")
                        
                        # Send confirmation message to user who added bot (not to channel)
                        try:
                            user_id = chat_member.from_user.id
                            if is_new:
                                confirmation_msg = f"""
                                
✅ {html.escape(channel_name) if channel_name else 'Unknown Channel'} is now registered!
{member_info}

"""
                            else:
                                confirmation_msg = f"""
                                
✅ {html.escape(channel_name) if channel_name else 'Unknown Channel'} is already registered.
{member_info}

Status: {status_message}
"""
                            await context.bot.send_message(chat_id=user_id, text=confirmation_msg)
                        except Exception as e:
                            logger.warning(f"Could not send confirmation message: {e}")
                        
                        # Log channel registration to activity logger
                        try:
                            bot_instance = context.bot_data['bot_instance']
                            if hasattr(bot_instance, 'activity_logger'):
                                await bot_instance.activity_logger.log_channel_registration(
                                    context=context,
                                    channel_id=str(channel_id),
                                    channel_name=channel_name,
                                    is_new=is_new,
                                    user_id=chat_member.from_user.id,
                                    username=chat_member.from_user.username
                                )
                                
                                # Also log member count if available
                                if member_count > 0:
                                    await bot_instance.activity_logger.log_activity(
                                        context=context,
                                        activity_type="MEMBER_COUNT_UPDATE",
                                        details=f"Channel: {channel_name} - Members: {member_count}",
                                        user_id=chat_member.from_user.id,
                                        username=chat_member.from_user.username
                                    )
                                    
                                # Log bot addition to channel
                                await bot_instance.activity_logger.log_activity(
                                    context=context,
                                    activity_type="BOT_ADDED_TO_CHANNEL",
                                    details=f"Channel: {channel_name} - Status: {new_status}",
                                    user_id=chat_member.from_user.id,
                                    username=chat_member.from_user.username
                                )
                        except Exception as e:
                            logger.error(f"Error logging channel registration: {e}")
                    
                    # If bot was removed from channel
                    elif new_status in ['kicked', 'left']:
                        channel_id = chat.id
                        channel_name = chat.title
                        
                        # Log bot removal from channel
                        try:
                            bot_instance = context.bot_data['bot_instance']
                            if hasattr(bot_instance, 'activity_logger'):
                                await bot_instance.activity_logger.log_activity(
                                    context=context,
                                    activity_type="BOT_REMOVED_FROM_CHANNEL",
                                    details=f"Channel: {channel_name} - Status: {new_status}",
                                    user_id=chat_member.from_user.id,
                                    username=chat_member.from_user.username
                                )
                        except Exception as e:
                            logger.error(f"Error logging bot removal: {e}")
                        
                        logger.info(f"Bot removed from channel: {channel_id} - {channel_name}")
                            
        except Exception as e:
            logger.error(f"Bot added error: {e}")
            
            # Log error to activity logger
            try:
                bot_instance = context.bot_data['bot_instance']
                if hasattr(bot_instance, 'activity_logger'):
                    await bot_instance.activity_logger.log_error(
                        context=context,
                        error_message=str(e),
                        command="bot_added_to_channel",
                        user_id=update.effective_user.id if update.effective_user else None
                    )
            except Exception as log_error:
                logger.error(f"Error logging error: {log_error}")

    async def perform_health_check(self, context, channel_id, channel_name):
        """Perform health check by sending and deleting a test message"""
        try:
            # Send test message
            health_message = await context.bot.send_message(
                chat_id=channel_id,
                text="🔄 Bot health check... (This message will auto-delete)",
                disable_notification=True
            )
            
            # Immediately delete the test message
            await asyncio.sleep(0.5)  # Small delay
            await context.bot.delete_message(
                chat_id=channel_id,
                message_id=health_message.message_id
            )
            
            return True, "Health check passed - Message sent and deleted successfully"
            
        except BadRequest as e:
            error_msg = str(e).lower()
            if "not enough rights" in error_msg:
                return False, "Bot doesn't have permission to send/delete messages"
            elif "can't send" in error_msg or "cannot send" in error_msg:
                return False, "Cannot send messages (copyright/spam restriction)"
            elif "message to delete not found" in error_msg:
                return True, "Message sent but already deleted (still active)"
            elif "chat not found" in error_msg:
                return False, "Chat not found (channel deleted or doesn't exist)"
            else:
                return False, f"BadRequest: {str(e)[:50]}..."
                
        except Forbidden as e:
            return False, "Bot was kicked/banned from channel"
            
        except Exception as e:
            return False, f"Error: {str(e)[:50]}..."

    async def update_channel_list(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Update channel list - perform health check on all channels"""
        try:
            user_id = update.effective_user.id
            logger.info(f"User {user_id} initiated channel list update with health check")
            
            # Send initial message
            progress_msg = await update.message.reply_text("🔄 Starting channel health check...\n\nChecking all registered channels...")
            
            # Get all registered channels from database
            all_channels = self.db.get_all_channels()
            total_channels = len(all_channels)
            
            if total_channels == 0:
                await progress_msg.edit_text("❌ No channels found in database.")
                return
            
            removed_count = 0
            active_count = 0
            errors = []
            removed_channels = []  # List to store removed channel details
            active_channels = []   # List to store active channel details
            
            await progress_msg.edit_text(f"🔄 Performing health checks...\n\n0/{total_channels} checked\n✅ Active: 0\n❌ Removed: 0")
            
            # Check each channel
            for index, channel in enumerate(all_channels):
                channel_id = channel['channel_id']
                channel_name = channel.get('channel_name', 'Unknown Channel')
                channel_username = channel.get('channel_username', 'None')
                
                try:
                    # Step 1: Basic check - Is bot in channel?
                    try:
                        bot_member = await context.bot.get_chat_member(channel_id, context.bot.id)
                        if bot_member.status not in ['administrator', 'member']:
                            # Bot not in channel
                            self.db.remove_channel(channel_id)
                            removed_count += 1
                            removed_channels.append({
                                'name': channel_name,
                                'username': channel_username,
                                'reason': f'Bot not in channel (Status: {bot_member.status})'
                            })
                            logger.info(f"Channel {channel_id} ({channel_name}) - Bot status: {bot_member.status} - REMOVED")
                            continue
                    except (BadRequest, Forbidden) as e:
                        # Bot not in channel or channel doesn't exist
                        self.db.remove_channel(channel_id)
                        removed_count += 1
                        removed_channels.append({
                            'name': channel_name,
                            'username': channel_username,
                            'reason': f'Bot not in channel: {str(e)[:50]}...'
                        })
                        logger.info(f"Channel {channel_id} ({channel_name}) - Not in channel - REMOVED")
                        continue
                    
                    # Step 2: Perform health check - Send and delete test message
                    is_healthy, health_result = await self.perform_health_check(context, channel_id, channel_name)
                    
                    if is_healthy:
                        active_count += 1
                        active_channels.append({
                            'name': channel_name,
                            'username': channel_username,
                            'health': health_result
                        })
                        logger.info(f"Channel {channel_id} ({channel_name}) - Health check PASSED")
                    else:
                        # Health check failed - remove channel
                        self.db.remove_channel(channel_id)
                        removed_count += 1
                        removed_channels.append({
                            'name': channel_name,
                            'username': channel_username,
                            'reason': f'Health check failed: {health_result}'
                        })
                        logger.info(f"Channel {channel_id} ({channel_name}) - Health check FAILED: {health_result}")
                    
                    # Small delay to avoid rate limits
                    await asyncio.sleep(1)
                    
                except Exception as e:
                    errors.append(f"{html.escape(channel_name)}: {html.escape(str(e)[:100])}")
                    logger.error(f"Error checking channel {channel_id}: {e}")
                
                # Update progress message every 3 channels
                if (index + 1) % 3 == 0 or (index + 1) == total_channels:
                    progress_text = (
                        f"🔄 Performing health checks...\n\n"
                        f"{index + 1}/{total_channels} checked\n"
                        f"✅ Active: {active_count}\n"
                        f"❌ Removed: {removed_count}"
                    )
                    
                    try:
                        await progress_msg.edit_text(progress_text)
                    except Exception as e:
                        logger.warning(f"Could not update progress message: {e}")
            
            # Prepare final result message
            result_message = f"""
✅ Channel Health Check Complete!

📊 Results:
• Total Channels Checked: {total_channels}
• ✅ Active Channels: {active_count}
• ❌ Removed Channels: {removed_count}

💡 Health Check Method:
1. Bot checks if it's still in channel
2. Sends a test message
3. Immediately deletes the test message
4. If any step fails, channel is removed
"""

            # Show active channels summary (first 5 only)
            if active_channels:
                result_message += f"\n✅ Active Channels ({active_count}):\n"
                for i, channel in enumerate(active_channels[:5], 1):
                    name = html.escape(channel['name']) if channel['name'] else 'Unknown'
                    username = f"@{html.escape(channel['username'])}" if channel['username'] and channel['username'] != 'None' else 'No Username'
                    result_message += f"{i}. {name} ({username})\n"
                
                if len(active_channels) > 5:
                    result_message += f"• ... and {len(active_channels) - 5} more active channels\n"

            # Show removed channels with reasons
            if removed_channels:
                result_message += f"\n🗑️ Removed Channels ({removed_count}):\n"
                for i, channel in enumerate(removed_channels[:8], 1):  # Show first 8
                    name = html.escape(channel['name']) if channel['name'] else 'Unknown'
                    username = f"@{html.escape(channel['username'])}" if channel['username'] and channel['username'] != 'None' else 'No Username'
                    reason = channel['reason']
                    result_message += f"{i}. {name}\n   📝 {reason}\n"
                
                if len(removed_channels) > 8:
                    result_message += f"• ... and {len(removed_channels) - 8} more channels\n"

            if errors:
                result_message += f"\n⚠️ Errors encountered: {len(errors)}"
                for error in errors[:3]:  # Show first 3 errors only
                    result_message += f"\n• {error}"
                if len(errors) > 3:
                    result_message += f"\n• ... and {len(errors) - 3} more errors"
            
            result_message += f"\n\n⏰ Check completed at: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
            
            await progress_msg.edit_text(result_message)
            
            # Log the update activity
            try:
                bot_instance = context.bot_data['bot_instance']
                if hasattr(bot_instance, 'activity_logger'):
                    await bot_instance.activity_logger.log_activity(
                        context=context,
                        activity_type="CHANNEL_HEALTH_CHECK",
                        details=f"Channels checked: {total_channels}, Active: {active_count}, Removed: {removed_count}",
                        user_id=user_id,
                        username=update.effective_user.username
                    )
                    
                    # Log removed channels
                    if removed_channels:
                        removed_details = ", ".join([f"{ch['name']}" for ch in removed_channels[:10]])
                        if len(removed_channels) > 10:
                            removed_details += f" and {len(removed_channels) - 10} more"
                        
                        await bot_instance.activity_logger.log_activity(
                            context=context,
                            activity_type="CHANNELS_REMOVED_HEALTH_CHECK",
                            details=f"Removed {removed_count} channels: {removed_details}",
                            user_id=user_id,
                            username=update.effective_user.username
                        )
                        
            except Exception as e:
                logger.error(f"Error logging health check: {e}")
                
        except Exception as e:
            logger.error(f"Channel health check error: {e}")
            error_msg = f"❌ Error during health check: {html.escape(str(e))}"
            await update.message.reply_text(error_msg)
            
            # Log error
            try:
                bot_instance = context.bot_data['bot_instance']
                if hasattr(bot_instance, 'activity_logger'):
                    await bot_instance.activity_logger.log_error(
                        context=context,
                        error_message=str(e),
                        command="update_channel_list",
                        user_id=update.effective_user.id
                    )
            except Exception as log_error:
                logger.error(f"Error logging error: {log_error}")
