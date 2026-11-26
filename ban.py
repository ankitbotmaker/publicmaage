# ban.py - User banning and unbanning functionality across all registered channels
import logging
# pyrefly: ignore [missing-import]
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes, CommandHandler
from telegram.error import BadRequest, Forbidden
import html
import asyncio
import time
from datetime import datetime, timedelta

logger = logging.getLogger(__name__)

class UserBanManager:
    def __init__(self, database):
        self.db = database
        # NOTE: No longer storing in memory — using MongoDB for persistence across restarts
    
    async def ban_user_from_all_channels(self, update: Update, context: ContextTypes.DEFAULT_TYPE, user_id: str):
        """Ban user from all registered channels"""
        try:
            # Validate user ID
            if not user_id.isdigit():
                await update.message.reply_text("❌ Invalid user ID. Please provide a valid numeric user ID.")
                return
            
            user_id_int = int(user_id)
            
            # Add to global banned list
            self.db.add_banned_user(user_id_int)
            
            # Get all registered channels
            channels = self.db.get_registered_channels()
            
            if not channels:
                await update.message.reply_text("❌ No channels registered yet.")
                return
            
            successful_bans = 0
            failed_bans = 0
            results = []
            
            # Ban user from each channel
            for channel in channels:
                channel_id, channel_name, channel_username, _, _, _, _ = channel  # Updated for 7-tuple
                
                try:
                    # Ban user from channel
                    await context.bot.ban_chat_member(
                        chat_id=channel_id,
                        user_id=user_id_int
                    )
                    
                    successful_bans += 1
                    results.append(f"✅ {channel_name} - Banned successfully")
                    logger.info(f"User {user_id_int} banned from channel {channel_id}")
                    
                except BadRequest as e:
                    if "user not found" in str(e).lower():
                        results.append(f"❌ {channel_name} - User not found in this channel")
                    elif "not enough rights" in str(e).lower():
                        results.append(f"❌ {channel_name} - Bot doesn't have ban rights")
                    elif "user is an administrator" in str(e).lower():
                        results.append(f"❌ {channel_name} - User is an administrator")
                    else:
                        results.append(f"❌ {channel_name} - Error: {str(e)[:50]}...")
                    failed_bans += 1
                    logger.warning(f"Failed to ban from {channel_id}: {e}")
                    
                except Forbidden:
                    results.append(f"❌ {channel_name} - Bot was kicked from channel")
                    failed_bans += 1
                    logger.warning(f"Bot not in channel {channel_id} anymore")
                
                except Exception as e:
                    results.append(f"❌ {channel_name} - Unexpected error")
                    failed_bans += 1
                    logger.error(f"Unexpected error banning from {channel_id}: {e}")
                
                await asyncio.sleep(0.05)
            
            # Prepare result message
            total_channels = len(channels)
            result_message = f"""
🔨 Ban Operation Completed

👤 User ID: {user_id}
📊 Results:
• Total Channels: {total_channels}
• ✅ Successful Bans: {successful_bans}
• ❌ Failed Bans: {failed_bans}

📋 Detailed Results:
"""
            
            # Add detailed results (limit to avoid message too long error)
            for i, result in enumerate(results[:15], 1):
                result_message += f"{i}. {result}\n"
            
            if len(results) > 15:
                result_message += f"\n... and {len(results) - 15} more channels"
            
            await update.message.reply_text(result_message)
            
            # Log ban operation to activity logger
            try:
                bot_instance = context.bot_data['bot_instance']
                if hasattr(bot_instance, 'activity_logger'):
                    await bot_instance.activity_logger.log_ban_operation(
                        context=context,
                        operation="ban",
                        user_id=user_id_int,
                        total_channels=total_channels,
                        successful=successful_bans,
                        failed=failed_bans,
                        admin_id=update.effective_user.id,
                        admin_username=update.effective_user.username
                    )
            except Exception as e:
                logger.error(f"Error logging ban operation: {e}")
            
        except ValueError:
            await update.message.reply_text("❌ Invalid user ID format. Please provide a valid numeric ID.")
        except Exception as e:
            logger.error(f"Ban operation error: {e}")
            await update.message.reply_text("❌ Error performing ban operation.")

    async def unban_user_from_all_channels(self, update: Update, context: ContextTypes.DEFAULT_TYPE, user_id: str):
        """Unban user from all registered channels"""
        try:
            # Validate user ID
            if not user_id.isdigit():
                await update.message.reply_text("❌ Invalid user ID. Please provide a valid numeric user ID.")
                return
            
            user_id_int = int(user_id)
            
            # Remove from global banned list
            self.db.remove_banned_user(user_id_int)
            
            # Get all registered channels
            channels = self.db.get_registered_channels()
            
            if not channels:
                await update.message.reply_text("❌ No channels registered yet.")
                return
            
            successful_unbans = 0
            failed_unbans = 0
            results = []
            
            # Unban user from each channel
            for channel in channels:
                channel_id, channel_name, channel_username, _, _, _, _ = channel  # Updated for 7-tuple
                
                try:
                    # Unban user from channel
                    await context.bot.unban_chat_member(
                        chat_id=channel_id,
                        user_id=user_id_int,
                        only_if_banned=True  # Only unban if currently banned
                    )
                    
                    successful_unbans += 1
                    results.append(f"✅ {channel_name} - Unbanned successfully")
                    logger.info(f"User {user_id_int} unbanned from channel {channel_id}")
                    
                except BadRequest as e:
                    if "user not found" in str(e).lower():
                        results.append(f"ℹ️ {channel_name} - User not found")
                    elif "not enough rights" in str(e).lower():
                        results.append(f"❌ {channel_name} - Bot doesn't have unban rights")
                    elif "user not banned" in str(e).lower():
                        results.append(f"ℹ️ {channel_name} - User not banned")
                    elif "chat not found" in str(e).lower():
                        results.append(f"❌ {channel_name} - Chat not found")
                    else:
                        results.append(f"❌ {channel_name} - Error: {str(e)[:50]}...")
                    failed_unbans += 1
                    logger.warning(f"Failed to unban from {channel_id}: {e}")
                    
                except Forbidden:
                    results.append(f"❌ {channel_name} - Bot was kicked from channel")
                    failed_unbans += 1
                    logger.warning(f"Bot not in channel {channel_id} anymore")
                
                except Exception as e:
                    results.append(f"❌ {channel_name} - Unexpected error")
                    failed_unbans += 1
                    logger.error(f"Unexpected error unbanning from {channel_id}: {e}")
                
                await asyncio.sleep(0.05)
            
            # Prepare result message
            total_channels = len(channels)
            result_message = f"""
🔓 Unban Operation Completed

👤 User ID: {user_id}
📊 Results:
• Total Channels: {total_channels}
• ✅ Successful Unbans: {successful_unbans}
• ❌ Failed Unbans: {failed_unbans}

📋 Detailed Results:
"""
            
            # Add detailed results (limit to avoid message too long error)
            for i, result in enumerate(results[:15], 1):
                result_message += f"{i}. {result}\n"
            
            if len(results) > 15:
                result_message += f"\n... and {len(results) - 15} more channels"
            
            await update.message.reply_text(result_message)
            
            # Log unban operation to activity logger
            try:
                bot_instance = context.bot_data['bot_instance']
                if hasattr(bot_instance, 'activity_logger'):
                    await bot_instance.activity_logger.log_ban_operation(
                        context=context,
                        operation="unban",
                        user_id=user_id_int,
                        total_channels=total_channels,
                        successful=successful_unbans,
                        failed=failed_unbans,
                        admin_id=update.effective_user.id,
                        admin_username=update.effective_user.username
                    )
            except Exception as e:
                logger.error(f"Error logging unban operation: {e}")
            
        except ValueError:
            await update.message.reply_text("❌ Invalid user ID format. Please provide a valid numeric ID.")
        except Exception as e:
            logger.error(f"Unban operation error: {e}")
            await update.message.reply_text("❌ Error performing unban operation.")

    async def broadcast_message(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Broadcast message to all registered channels"""
        try:
            # Check if message is a reply to the message to broadcast
            if not update.message.reply_to_message:
                await update.message.reply_text("""
📢 Broadcast Usage:

Reply to a message with /broadcast command to send it to all registered channels.

Options:
• /broadcast - Normal broadcast to all channels
• /broadcast -pin - Broadcast and pin the message (auto-cleans pin alert)
• /broadcast -pin -silent - Broadcast and pin silently without sound
• /broadcast -del <time> - Broadcast & auto-delete after timer (e.g. -del 1h, -del 30m)
• /broadcast -pin -del 2h - Broadcast, pin & auto-delete after 2 hours

Example:
1. Send your message in any chat
2. Reply to that message with /broadcast -del 1h
3. Message will be sent to all channels and deleted automatically after 1 hour!

Note: Supports all media types, buttons, animations, stickers, and text formatting.
""")
                return

            # Parse pin and auto-delete flags
            args = [arg.lower() for arg in (context.args or [])]
            should_pin = any(arg in ['-pin', 'pin', '--pin'] for arg in args)
            silent_pin = any(arg in ['-silent', 'silent', '--silent'] for arg in args)

            # Auto-delete timer flag (-del <time> or -timer <time>)
            from schedule_manager import parse_duration, format_duration
            from datetime import timedelta
            auto_delete_seconds = None
            auto_delete_str = None
            for i, arg in enumerate(args):
                if arg in ['-del', '--del', '-timer', '--timer']:
                    if i + 1 < len(args):
                        auto_delete_str = args[i + 1]
                        auto_delete_seconds = parse_duration(auto_delete_str)
                        break
                    elif '=' in arg:
                        auto_delete_str = arg.split('=', 1)[1]
                        auto_delete_seconds = parse_duration(auto_delete_str)
                        break

            # Get the message to broadcast
            message_to_broadcast = update.message.reply_to_message
            
            # Get all registered channels
            channels = self.db.get_registered_channels()
            
            if not channels:
                await update.message.reply_text("❌ No channels registered yet.")
                return

            pin_status_str = " (📌 with Pin)" if should_pin else ""
            # Send initial status
            status_message = await update.message.reply_text(f"🔄 Starting broadcast{pin_status_str}...")
            
            successful_broadcasts = 0
            failed_broadcasts = 0
            broadcast_results = {}
            
            # Generate broadcast ID before starting
            broadcast_id = f"broadcast_{int(time.time())}_{update.message.message_id}"
            
            # Store original message ID mapping (temporary, used after loop)
            original_message_id = message_to_broadcast.message_id
            
            # Broadcast to each channel
            for channel in channels:
                channel_id, channel_name, channel_username, _, _, _, _ = channel  # Updated for 7-tuple
                
                try:
                    sent_message = None
                    # Use copy_message first (preserves formatting, media, stickers, gifs & inline buttons)
                    try:
                        sent_message = await context.bot.copy_message(
                            chat_id=channel_id,
                            from_chat_id=message_to_broadcast.chat_id,
                            message_id=message_to_broadcast.message_id,
                            reply_markup=message_to_broadcast.reply_markup
                        )
                    except Exception as copy_exc:
                        logger.warning(f"copy_message failed for channel {channel_id}, using manual fallback: {copy_exc}")
                        # Fallback to manual send if copy_message encounters an issue
                        if message_to_broadcast.text:
                            sent_message = await context.bot.send_message(
                                chat_id=channel_id,
                                text=message_to_broadcast.text,
                                entities=message_to_broadcast.entities,
                                reply_markup=message_to_broadcast.reply_markup,
                                parse_mode=None
                            )
                        elif message_to_broadcast.caption:
                            if message_to_broadcast.photo:
                                sent_message = await context.bot.send_photo(
                                    chat_id=channel_id,
                                    photo=message_to_broadcast.photo[-1].file_id,
                                    caption=message_to_broadcast.caption,
                                    caption_entities=message_to_broadcast.caption_entities,
                                    reply_markup=message_to_broadcast.reply_markup,
                                    parse_mode=None
                                )
                            elif message_to_broadcast.video:
                                sent_message = await context.bot.send_video(
                                    chat_id=channel_id,
                                    video=message_to_broadcast.video.file_id,
                                    caption=message_to_broadcast.caption,
                                    caption_entities=message_to_broadcast.caption_entities,
                                    reply_markup=message_to_broadcast.reply_markup,
                                    parse_mode=None
                                )
                            elif message_to_broadcast.document:
                                sent_message = await context.bot.send_document(
                                    chat_id=channel_id,
                                    document=message_to_broadcast.document.file_id,
                                    caption=message_to_broadcast.caption,
                                    caption_entities=message_to_broadcast.caption_entities,
                                    reply_markup=message_to_broadcast.reply_markup,
                                    parse_mode=None
                                )
                            elif message_to_broadcast.voice:
                                sent_message = await context.bot.send_voice(
                                    chat_id=channel_id,
                                    voice=message_to_broadcast.voice.file_id,
                                    caption=message_to_broadcast.caption,
                                    caption_entities=message_to_broadcast.caption_entities,
                                    reply_markup=message_to_broadcast.reply_markup,
                                    parse_mode=None
                                )
                            elif message_to_broadcast.audio:
                                sent_message = await context.bot.send_audio(
                                    chat_id=channel_id,
                                    audio=message_to_broadcast.audio.file_id,
                                    caption=message_to_broadcast.caption,
                                    caption_entities=message_to_broadcast.caption_entities,
                                    reply_markup=message_to_broadcast.reply_markup,
                                    parse_mode=None
                                )
                            elif message_to_broadcast.animation:
                                sent_message = await context.bot.send_animation(
                                    chat_id=channel_id,
                                    animation=message_to_broadcast.animation.file_id,
                                    caption=message_to_broadcast.caption,
                                    caption_entities=message_to_broadcast.caption_entities,
                                    reply_markup=message_to_broadcast.reply_markup,
                                    parse_mode=None
                                )
                            else:
                                sent_message = await context.bot.send_message(
                                    chat_id=channel_id,
                                    text=message_to_broadcast.caption,
                                    entities=message_to_broadcast.caption_entities,
                                    reply_markup=message_to_broadcast.reply_markup,
                                    parse_mode=None
                                )
                        else:
                            if message_to_broadcast.photo:
                                sent_message = await context.bot.send_photo(
                                    chat_id=channel_id,
                                    photo=message_to_broadcast.photo[-1].file_id,
                                    reply_markup=message_to_broadcast.reply_markup
                                )
                            elif message_to_broadcast.video:
                                sent_message = await context.bot.send_video(
                                    chat_id=channel_id,
                                    video=message_to_broadcast.video.file_id,
                                    reply_markup=message_to_broadcast.reply_markup
                                )
                            elif message_to_broadcast.document:
                                sent_message = await context.bot.send_document(
                                    chat_id=channel_id,
                                    document=message_to_broadcast.document.file_id,
                                    reply_markup=message_to_broadcast.reply_markup
                                )
                            elif message_to_broadcast.voice:
                                sent_message = await context.bot.send_voice(
                                    chat_id=channel_id,
                                    voice=message_to_broadcast.voice.file_id,
                                    reply_markup=message_to_broadcast.reply_markup
                                )
                            elif message_to_broadcast.audio:
                                sent_message = await context.bot.send_audio(
                                    chat_id=channel_id,
                                    audio=message_to_broadcast.audio.file_id,
                                    reply_markup=message_to_broadcast.reply_markup
                                )
                            elif message_to_broadcast.animation:
                                sent_message = await context.bot.send_animation(
                                    chat_id=channel_id,
                                    animation=message_to_broadcast.animation.file_id,
                                    reply_markup=message_to_broadcast.reply_markup
                                )
                            elif message_to_broadcast.sticker:
                                sent_message = await context.bot.send_sticker(
                                    chat_id=channel_id,
                                    sticker=message_to_broadcast.sticker.file_id
                                )
                            else:
                                raise copy_exc

                    # Pin message if -pin flag was passed
                    if should_pin and sent_message:
                        try:
                            await context.bot.pin_chat_message(
                                chat_id=channel_id,
                                message_id=sent_message.message_id,
                                disable_notification=silent_pin
                            )

                        except Exception as pin_err:
                            logger.warning(f"Could not pin message in {channel_id}: {pin_err}")
                    
                    successful_broadcasts += 1
                    broadcast_results[channel_id] = {
                        'name': channel_name,
                        'status': 'success',
                        'message_id': sent_message.message_id
                    }
                    
                    await asyncio.sleep(0.5)
                    
                except BadRequest as e:
                    failed_broadcasts += 1
                    broadcast_results[channel_id] = {
                        'name': channel_name,
                        'status': 'failed',
                        'reason': f'BadRequest: {str(e)[:50]}'
                    }
                except Forbidden:
                    failed_broadcasts += 1
                    broadcast_results[channel_id] = {
                        'name': channel_name,
                        'status': 'failed',
                        'reason': 'Bot was kicked from channel'
                    }
                except Exception as e:
                    failed_broadcasts += 1
                    broadcast_results[channel_id] = {
                        'name': channel_name,
                        'status': 'failed',
                        'reason': f'Unexpected error: {str(e)[:50]}'
                    }

                # Update status periodically outside channel try/except
                if (successful_broadcasts + failed_broadcasts) % 5 == 0:
                    try:
                        await status_message.edit_text(
                            f"🔄 Broadcasting{pin_status_str}...\n"
                            f"✅ Successful: {successful_broadcasts}\n"
                            f"❌ Failed: {failed_broadcasts}\n"
                            f"📊 Progress: {successful_broadcasts + failed_broadcasts}/{len(channels)}"
                        )
                    except Exception:
                        pass

            # Calculate delete_at if auto_delete_seconds is set
            delete_at = (datetime.now() + timedelta(seconds=auto_delete_seconds)) if auto_delete_seconds else None

            # ✅ Save broadcast results to MongoDB (persists across bot restarts)
            self.db.save_broadcast(broadcast_id, broadcast_results, original_message_id, delete_at=delete_at)

            pin_info = "\n📌 Pinned: Yes (Service notification auto-deleted)" if should_pin else ""
            auto_del_info = f"\n🗑️ Auto-Delete: Set for {format_duration(auto_delete_seconds)} (will delete at {delete_at.strftime('%I:%M %p')})" if auto_delete_seconds else ""
            
            # Prepare final result message
            result_message = f"""
📢 Broadcast Completed

📊 Results:
• Total Channels: {len(channels)}
• ✅ Successful: {successful_broadcasts}
• ❌ Failed: {failed_broadcasts}{pin_info}{auto_del_info}

💾 Broadcast ID: `{broadcast_id}`

To delete this broadcast from all channels manually, use:
• `/del {broadcast_id}` - Using broadcast ID
• Or reply to the original message with `/del`
"""

            # Add failed channels details (first 5 only)
            failed_channels = [result for result in broadcast_results.values() if result['status'] == 'failed']
            if failed_channels:
                result_message += "\n❌ Failed Channels:\n"
                for i, failed in enumerate(failed_channels[:5], 1):
                    result_message += f"{i}. {failed['name']} - {failed['reason']}\n"
                if len(failed_channels) > 5:
                    result_message += f"... and {len(failed_channels) - 5} more"

            try:
                await status_message.edit_text(result_message)
            except Exception as edit_err:
                logger.warning(f"Could not edit status message with broadcast completion: {edit_err}")
                try:
                    await update.message.reply_text(result_message)
                except Exception:
                    pass

            # Log broadcast to activity logger - FIXED: Now broadcast_id will be properly logged
            try:
                bot_instance = context.bot_data['bot_instance']
                if hasattr(bot_instance, 'activity_logger'):
                    message_text = ""
                    if message_to_broadcast.text:
                        message_text = message_to_broadcast.text
                    elif message_to_broadcast.caption:
                        message_text = message_to_broadcast.caption
                    
                    # Ensure broadcast_id is passed correctly to the logger
                    await bot_instance.activity_logger.log_broadcast(
                        context=context,
                        broadcast_id=broadcast_id,  # This was missing/misplaced in the original code
                        message_text=message_text,
                        total_channels=len(channels),
                        successful=successful_broadcasts,
                        failed=failed_broadcasts,
                        user_id=update.effective_user.id,
                        username=update.effective_user.username
                    )
            except Exception as e:
                logger.error(f"Error logging broadcast: {e}")

        except Exception as e:
            logger.error(f"Broadcast error: {e}")
            await update.message.reply_text("❌ Error during broadcast operation.")

    async def delete_broadcast(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Delete broadcasted messages from all channels"""
        try:
            broadcast_id = None
            
            # Check if user provided broadcast ID as argument
            if context.args:
                broadcast_id = context.args[0]
            # Check if message is a reply to the original broadcast message
            elif update.message.reply_to_message:
                replied_message_id = update.message.reply_to_message.message_id
                # ✅ Look up from MongoDB instead of memory
                broadcast_id = self.db.get_broadcast_id_by_message(replied_message_id)
            
            if not broadcast_id:
                await update.message.reply_text("""
🗑️ Delete Broadcast Usage:

Option 1: Using Broadcast ID
/del <broadcast_id> - Delete messages from all channels

Option 2: Replying to original message
1. Find the original message you broadcasted
2. Reply to that message with /del
3. All broadcasted copies will be deleted

Example:
/del broadcast_123456789
or
Reply to original message with /del

To get broadcast ID, check the broadcast completion message.
""")
                return
            
            status_message = await update.message.reply_text("🔄 Starting deletion...")

            from schedule_manager import perform_broadcast_delete
            bot_instance = context.bot_data.get('bot_instance')
            session_mgr = getattr(bot_instance, 'session_manager', None) if bot_instance else None
            failed_reasons = []
            ok, msg, successful_deletes, failed_deletes = await perform_broadcast_delete(
                bot=context.bot,
                db=self.db,
                broadcast_id=broadcast_id,
                status_message=status_message,
                failed_details=failed_reasons,
                session_manager=session_mgr
            )

            if not ok:
                await status_message.edit_text(f"❌ {msg}")
                return

            total_target_messages = successful_deletes + failed_deletes
            result_message = f"""
🗑️ Deletion Completed

📊 Results:
• Total Messages: {total_target_messages}
• ✅ Successful Deletes: {successful_deletes}
• ❌ Failed Deletes: {failed_deletes}
"""
            if failed_reasons:
                result_message += "\n❌ Failed Reasons (Sample):\n"
                for idx, reason in enumerate(failed_reasons[:5], 1):
                    result_message += f"{idx}. {reason}\n"
                if len(failed_reasons) > 5:
                    result_message += f"... and {len(failed_reasons) - 5} more\n"
                if any("can't be deleted" in r.lower() or "not enough rights" in r.lower() for r in failed_reasons):
                    result_message += "\n💡 Note: Telegram 48 ghante (2 din) se purane messages ya bina 'Delete Messages' permission wale channels me bot ko delete karne se rokta hai."

            try:
                await status_message.edit_text(result_message)
            except Exception as edit_err:
                logger.warning(f"Could not edit status message with broadcast completion: {edit_err}")
                try:
                    await update.message.reply_text(result_message)
                except Exception:
                    pass

            # Log broadcast deletion to activity logger
            try:
                bot_instance = context.bot_data['bot_instance']
                if hasattr(bot_instance, 'activity_logger'):
                    await bot_instance.activity_logger.log_activity(
                        context=context,
                        activity_type="BROADCAST_DELETE",
                        details=f"Broadcast ID: {broadcast_id} - Deleted {successful_deletes}/{total_target_messages} messages",
                        user_id=update.effective_user.id,
                        username=update.effective_user.username
                    )
            except Exception as e:
                logger.error(f"Error logging broadcast deletion: {e}")

        except Exception as e:
            logger.error(f"Delete broadcast error: {e}")
            await update.message.reply_text("❌ Error during deletion operation.")

    async def start_batch(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Start interactive batch broadcast mode"""
        try:
            # Parse pin flags
            args = [arg.lower() for arg in (context.args or [])]
            should_pin = any(arg in ['-pin', 'pin', '--pin'] for arg in args)
            silent_pin = any(arg in ['-silent', 'silent', '--silent'] for arg in args)

            channels = self.db.get_registered_channels()
            if not channels:
                await update.message.reply_text("❌ No channels registered yet.")
                return

            context.user_data['batch_broadcast'] = {
                'active': True,
                'messages': [],  # list of dicts: {'chat_id': ..., 'message_id': ...}
                'should_pin': should_pin,
                'silent_pin': silent_pin,
                'panel_chat_id': update.effective_chat.id,
                'panel_message_id': None
            }

            pin_status = " (📌 Pin Active)" if should_pin else ""
            keyboard = [
                [InlineKeyboardButton("🚀 Send to All Channels (0)", callback_data="batch_send")],
                [InlineKeyboardButton("🗑️ Clear", callback_data="batch_clear"),
                 InlineKeyboardButton("❌ Cancel", callback_data="batch_cancel")]
            ]

            panel = await update.message.reply_text(
                f"📦 **Batch Broadcast Mode Active**{pin_status}\n\n"
                f"Aapko jo-jo messages broadcast karne hain, unhe yahan **send** ya **forward** karein (Text, Photos, Videos, Stickers, Buttons, etc.).\n\n"
                f"🎯 **Registered Channels:** {len(channels)}\n"
                f"📥 **Collected Messages: 0**\n\n"
                f"Jab saare messages bhej lein, toh neeche **'🚀 Send to All Channels'** dabayein.",
                reply_markup=InlineKeyboardMarkup(keyboard),
                parse_mode="Markdown"
            )
            context.user_data['batch_broadcast']['panel_message_id'] = panel.message_id

        except Exception as e:
            logger.error(f"Error starting batch broadcast: {e}")
            await update.message.reply_text("❌ Error starting batch broadcast mode.")

    async def collect_batch_message(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Collect messages sent by user while batch mode is active"""
        batch_data = context.user_data.get('batch_broadcast')
        if not batch_data or not batch_data.get('active'):
            return False

        if not update.message:
            return False

        # Ignore commands
        if update.message.text and update.message.text.startswith('/'):
            return False

        batch_data['messages'].append({
            'chat_id': update.effective_chat.id,
            'message_id': update.message.message_id
        })

        count = len(batch_data['messages'])
        keyboard = [
            [InlineKeyboardButton(f"🚀 Send to All Channels ({count})", callback_data="batch_send")],
            [InlineKeyboardButton("🗑️ Clear", callback_data="batch_clear"),
             InlineKeyboardButton("❌ Cancel", callback_data="batch_cancel")]
        ]
        pin_status = " (📌 Pin Active)" if batch_data.get('should_pin') else ""

        try:
            await context.bot.edit_message_text(
                chat_id=batch_data['panel_chat_id'],
                message_id=batch_data['panel_message_id'],
                text=f"📦 **Batch Broadcast Mode Active**{pin_status}\n\n"
                     f"📥 **Collected Messages: {count}**\n\n"
                     f"✅ Message #{count} queued!\n"
                     f"Aur messages send karein ya broadcast karne ke liye neeche click karein.",
                reply_markup=InlineKeyboardMarkup(keyboard),
                parse_mode="Markdown"
            )
        except Exception as e:
            logger.debug(f"Could not edit batch panel: {e}")

        return True

    async def handle_batch_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle inline button clicks on batch panel"""
        query = update.callback_query
        data = query.data

        batch_data = context.user_data.get('batch_broadcast')
        if data == "batch_cancel":
            context.user_data.pop('batch_broadcast', None)
            await query.answer("Batch broadcast cancelled")
            await query.edit_message_text("❌ **Batch broadcast cancelled.**")
            return

        if not batch_data:
            await query.answer("⚠️ Batch session expired. Please start again with /batch", show_alert=True)
            return

        if data == "batch_clear":
            batch_data['messages'] = []
            keyboard = [
                [InlineKeyboardButton("🚀 Send to All Channels (0)", callback_data="batch_send")],
                [InlineKeyboardButton("🗑️ Clear", callback_data="batch_clear"),
                 InlineKeyboardButton("❌ Cancel", callback_data="batch_cancel")]
            ]
            pin_status = " (📌 Pin Active)" if batch_data.get('should_pin') else ""
            await query.answer("Messages cleared")
            await query.edit_message_text(
                f"📦 **Batch Broadcast Mode Active**{pin_status}\n\n"
                f"📥 **Collected Messages: 0**\n\n"
                f"🗑️ Messages cleared. Send new messages to broadcast.",
                reply_markup=InlineKeyboardMarkup(keyboard),
                parse_mode="Markdown"
            )
            return

        if data == "batch_send":
            messages = batch_data.get('messages', [])
            if not messages:
                await query.answer("⚠️ Pehle kam se kam 1 message send karein!", show_alert=True)
                return

            await query.answer("Starting broadcast...")
            session_data = context.user_data.pop('batch_broadcast')
            await self.send_batch_broadcast(update, context, session_data)

    async def send_batch_broadcast(self, update: Update, context: ContextTypes.DEFAULT_TYPE, batch_data: dict):
        """Execute the batch broadcast to all registered channels"""
        try:
            channels = self.db.get_registered_channels()
            messages = batch_data.get('messages', [])
            should_pin = batch_data.get('should_pin', False)
            silent_pin = batch_data.get('silent_pin', False)

            status_msg = await update.effective_message.reply_text(
                f"🔄 Starting batch broadcast: {len(messages)} messages to {len(channels)} channels..."
            )

            successful_broadcasts = 0
            failed_broadcasts = 0
            broadcast_results = {}
            broadcast_id = f"batch_{int(time.time())}"

            for channel in channels:
                channel_id, channel_name, channel_username, _, _, _, _ = channel
                channel_sent_ids = []

                for msg_info in messages:
                    try:
                        sent_msg = await context.bot.copy_message(
                            chat_id=channel_id,
                            from_chat_id=msg_info['chat_id'],
                            message_id=msg_info['message_id']
                        )
                        channel_sent_ids.append(sent_msg.message_id)

                        if should_pin:
                            try:
                                await context.bot.pin_chat_message(
                                    chat_id=channel_id,
                                    message_id=sent_msg.message_id,
                                    disable_notification=silent_pin
                                )

                            except Exception as pin_err:
                                logger.warning(f"Pin failed in {channel_id}: {pin_err}")

                        await asyncio.sleep(0.3)
                    except Exception as e:
                        logger.error(f"Error sending batch msg to {channel_id}: {e}")

                if channel_sent_ids:
                    successful_broadcasts += 1
                    broadcast_results[channel_id] = {
                        'name': channel_name,
                        'status': 'success',
                        'message_ids': channel_sent_ids
                    }
                else:
                    failed_broadcasts += 1
                    broadcast_results[channel_id] = {
                        'name': channel_name,
                        'status': 'failed',
                        'reason': 'All messages failed'
                    }

                # Update progress periodically
                if (successful_broadcasts + failed_broadcasts) % 3 == 0 or (successful_broadcasts + failed_broadcasts) == len(channels):
                    try:
                        await status_msg.edit_text(
                            f"🔄 Batch Broadcasting...\n"
                            f"✅ Successful Channels: {successful_broadcasts}\n"
                            f"❌ Failed Channels: {failed_broadcasts}\n"
                            f"📊 Progress: {successful_broadcasts + failed_broadcasts}/{len(channels)}"
                        )
                    except Exception:
                        pass

            # Save to MongoDB
            original_message_ids = [m['message_id'] for m in messages]
            self.db.save_broadcast(
                broadcast_id,
                broadcast_results,
                original_message_id=original_message_ids,
                completion_message_id=status_msg.message_id
            )

            pin_info = "\n📌 Pinned: Yes (Service alerts auto-deleted)" if should_pin else ""
            result_message = f"""
📢 **Batch Broadcast Completed**

📊 Results:
• Total Channels: {len(channels)}
• Messages per Channel: {len(messages)}
• Total Messages Sent: {successful_broadcasts * len(messages)}
• ✅ Successful Channels: {successful_broadcasts}
• ❌ Failed Channels: {failed_broadcasts}{pin_info}

💾 Broadcast ID: `{broadcast_id}`

To delete ALL these messages from all channels:
• `/del {broadcast_id}` - Using broadcast ID
• Or reply to this message with `/del`
"""
            try:
                await status_msg.edit_text(result_message)
            except Exception as edit_err:
                logger.warning(f"Could not edit batch status message: {edit_err}")
                try:
                    await update.effective_message.reply_text(result_message)
                except Exception:
                    pass

        except Exception as e:
            logger.error(f"Batch broadcast execution error: {e}")
            await update.effective_message.reply_text("❌ Error during batch broadcast execution.")

async def ban_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /ban command"""
    try:
        # Check if user provided user ID
        if not context.args:
            await update.message.reply_text("""
🔨 Ban Command Usage:

/ban <user_id> - Ban user from all registered channels

Example:
/ban 123456789
/ban 987654321

Note: The bot must be admin in all channels with ban permissions.
""")
            return
        
        user_id = context.args[0]
        bot_instance = context.bot_data['bot_instance']
        
        # Check if ban manager exists, if not create one
        if not hasattr(bot_instance, 'ban_manager'):
            bot_instance.ban_manager = UserBanManager(bot_instance.db)
        
        await bot_instance.ban_manager.ban_user_from_all_channels(update, context, user_id)
        
    except Exception as e:
        logger.error(f"Ban command error: {e}")
        await update.message.reply_text("❌ Error processing ban command.")

async def unban_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /unban command"""
    try:
        # Check if user provided user ID
        if not context.args:
            await update.message.reply_text("""
🔓 Unban Command Usage:

/unban <user_id> - Unban user from all registered channels

Example:
/unban 123456789
/unban 987654321

Note: The bot must be admin in all channels with unban permissions.
""")
            return
        
        user_id = context.args[0]
        bot_instance = context.bot_data['bot_instance']
        
        # Check if ban manager exists, if not create one
        if not hasattr(bot_instance, 'ban_manager'):
            bot_instance.ban_manager = UserBanManager(bot_instance.db)
        
        await bot_instance.ban_manager.unban_user_from_all_channels(update, context, user_id)
        
    except Exception as e:
        logger.error(f"Unban command error: {e}")
        await update.message.reply_text("❌ Error processing unban command.")

async def broadcast_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /broadcast command"""
    try:
        bot_instance = context.bot_data['bot_instance']
        
        # Check if ban manager exists, if not create one
        if not hasattr(bot_instance, 'ban_manager'):
            bot_instance.ban_manager = UserBanManager(bot_instance.db)
        
        await bot_instance.ban_manager.broadcast_message(update, context)
        
    except Exception as e:
        logger.error(f"Broadcast command error: {e}")
        await update.message.reply_text("❌ Error processing broadcast command.")

async def delete_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /del command"""
    try:
        bot_instance = context.bot_data['bot_instance']
        
        # Check if ban manager exists, if not create one
        if not hasattr(bot_instance, 'ban_manager'):
            bot_instance.ban_manager = UserBanManager(bot_instance.db)
        
        await bot_instance.ban_manager.delete_broadcast(update, context)
        
    except Exception as e:
        logger.error(f"Delete command error: {e}")
        await update.message.reply_text("❌ Error processing delete command.")

async def blacklist_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /blacklist command (adds to DB and applies bans across all channels)"""
    try:
        if not context.args:
            await update.message.reply_text("❌ Usage: /blacklist <user_id>")
            return
        
        user_id_str = context.args[0]
        if not user_id_str.isdigit():
            await update.message.reply_text("❌ Invalid user ID. Must be numeric.")
            return
            
        user_id = int(user_id_str)
        bot_instance = context.bot_data['bot_instance']
        
        # Add to DB
        bot_instance.db.add_banned_user(user_id)
        
        if not hasattr(bot_instance, 'ban_manager'):
            bot_instance.ban_manager = UserBanManager(bot_instance.db)
            
        # Ban across all channels
        await bot_instance.ban_manager.ban_user_from_all_channels(update, context, user_id_str)
        
    except Exception as e:
        logger.error(f"Blacklist command error: {e}")
        await update.message.reply_text("❌ Error processing blacklist command.")

async def unblacklist_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /unblacklist command"""
    try:
        if not context.args:
            await update.message.reply_text("❌ Usage: /unblacklist <user_id>")
            return
            
        user_id_str = context.args[0]
        if not user_id_str.isdigit():
            await update.message.reply_text("❌ Invalid user ID.")
            return
            
        user_id = int(user_id_str)
        bot_instance = context.bot_data['bot_instance']
        
        bot_instance.db.remove_banned_user(user_id)
        await update.message.reply_text(f"✅ User {user_id} removed from the global blacklist database.")
        
    except Exception as e:
        logger.error(f"Unblacklist command error: {e}")
        await update.message.reply_text("❌ Error processing unblacklist command.")

async def syncbans_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /syncbans command to ban all DB users from all channels"""
    try:
        bot_instance = context.bot_data['bot_instance']
        banned_users = bot_instance.db.get_all_banned_users()
        channels = bot_instance.db.get_registered_channels()
        
        if not banned_users:
            await update.message.reply_text("ℹ️ No users in the global blacklist database.")
            return
            
        if not channels:
            await update.message.reply_text("ℹ️ No registered channels found.")
            return
            
        status_msg = await update.message.reply_text(f"🔄 Syncing {len(banned_users)} banned users across {len(channels)} channels...")
        
        successful_bans = 0
        failed_bans = 0
        
        for user_id in banned_users:
            for channel in channels:
                channel_id = channel[0]
                try:
                    await context.bot.ban_chat_member(chat_id=channel_id, user_id=user_id)
                    successful_bans += 1
                except Exception:
                    failed_bans += 1
                await asyncio.sleep(0.1) # Prevent rate limits
                
        await status_msg.edit_text(f"✅ Sync complete!\n\nSuccessful bans: {successful_bans}\nFailed/Already Banned: {failed_bans}")
        
    except Exception as e:
        logger.error(f"Syncbans command error: {e}")
        await update.message.reply_text("❌ Error processing syncbans command.")

async def batch_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /batch command"""
    try:
        bot_instance = context.bot_data['bot_instance']
        if not hasattr(bot_instance, 'ban_manager'):
            bot_instance.ban_manager = UserBanManager(bot_instance.db)
        await bot_instance.ban_manager.start_batch(update, context)
    except Exception as e:
        logger.error(f"Batch command error: {e}")
        await update.message.reply_text("❌ Error processing batch command.")

async def batch_callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle batch broadcast inline buttons"""
    try:
        bot_instance = context.bot_data['bot_instance']
        if not hasattr(bot_instance, 'ban_manager'):
            bot_instance.ban_manager = UserBanManager(bot_instance.db)
        await bot_instance.ban_manager.handle_batch_callback(update, context)
    except Exception as e:
        logger.error(f"Batch callback error: {e}")

