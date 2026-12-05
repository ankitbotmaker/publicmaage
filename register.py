# register.py - Multi-user channel registration and health check logic
import asyncio
import logging
from datetime import datetime
from telegram import Update
from telegram.ext import ContextTypes
from telegram.error import BadRequest, Forbidden
from config import ADMIN_IDS

logger = logging.getLogger(__name__)


class ChannelRegistration:
    def __init__(self, database):
        self.db = database

    async def _verify_bot_and_user_admin(self, context: ContextTypes.DEFAULT_TYPE, channel_id: int, user_id: int, chat_type: str):
        """
        Verify both the bot is present in the chat (admin for channels)
        and the registering user is an administrator or creator of that chat.
        Returns (ok: bool, error_message: str | None).
        """
        try:
            bot_member = await context.bot.get_chat_member(channel_id, context.bot.id)
            if chat_type == 'channel' and bot_member.status != 'administrator':
                return False, "❌ Bot must be an Administrator in this channel first."
            if bot_member.status not in ('administrator', 'member'):
                return False, "❌ Please add the bot to this channel/group as an Admin first."
        except (BadRequest, Forbidden) as e:
            return False, f"❌ Bot cannot access this chat. Please add the bot as Admin first. ({str(e)[:40]})"
        except Exception as e:
            return False, f"❌ Could not verify bot status: {str(e)[:50]}"

        try:
            user_member = await context.bot.get_chat_member(channel_id, user_id)
            if user_member.status not in ('administrator', 'creator'):
                return False, "❌ Only an Admin or Owner of this channel/group can register it."
        except (BadRequest, Forbidden):
            return False, "❌ Could not verify your admin status in this channel/group."
        except Exception as e:
            return False, f"❌ Error verifying your admin status: {str(e)[:50]}"

        return True, None

    async def handle_forwarded_message(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle forwarded messages to register channels/groups for the forwarding user."""
        message = update.message
        user = update.effective_user
        if not message or not user or user.is_bot:
            return

        try:
            forward_chat = None
            is_hidden_forward = False

            if hasattr(message, 'forward_origin') and message.forward_origin:
                forward_origin = message.forward_origin
                if hasattr(forward_origin, 'chat'):
                    forward_chat = forward_origin.chat
                elif hasattr(forward_origin, 'sender_name') or hasattr(forward_origin, 'sender_user_name'):
                    is_hidden_forward = True
            elif getattr(message, 'forward_from_chat', None):
                forward_chat = message.forward_from_chat
            elif getattr(message, 'forward_sender_name', None):
                is_hidden_forward = True
            else:
                return

            if is_hidden_forward:
                await message.reply_text(
                    "⚠️ Forward Origin Hidden\n\n"
                    "This message was forwarded from a hidden user. Channel information not available.\n\n"
                    "Please forward a message directly from your channel."
                )
                return

            if forward_chat and forward_chat.type in ['channel', 'supergroup', 'group']:
                channel_id = forward_chat.id
                channel_name = forward_chat.title
                channel_username = forward_chat.username
                chat_type = forward_chat.type

                # Verify both bot and user are admins in the forwarded chat
                ok, err_msg = await self._verify_bot_and_user_admin(context, channel_id, user.id, chat_type)
                if not ok:
                    await message.reply_text(err_msg)
                    return

                is_new, status_message = self.db.register_channel(
                    user.id, channel_id, channel_name, channel_username
                )

                member_count = 0
                try:
                    chat_member_count = await context.bot.get_chat_member_count(channel_id)
                    self.db.update_channel_member_count(user.id, channel_id, chat_member_count)
                    member_info = f"\n👥 Current Members: {chat_member_count}"
                    member_count = chat_member_count
                except Exception as e:
                    member_info = "\n⚠️ Member count unavailable"
                    logger.warning(f"Could not get member count for {channel_id}: {e}")

                type_label = "Group" if chat_type in ("group", "supergroup") else "Channel"

                if is_new:
                    response = (
                        f"🎉 {type_label} Registered Successfully!\n\n"
                        f"📋 {type_label} Details:\n"
                        f"• Name: {channel_name or 'Unknown'}\n"
                        f"• ID: {channel_id}\n"
                        f"• Username: @{channel_username if channel_username else 'None'}"
                        f"{member_info}\n\n"
                        f"✅ Added to YOUR channel list! Use /broadcast to send and /del to delete."
                    )
                else:
                    response = (
                        f"📊 {type_label} Activity Updated!\n\n"
                        f"📋 {type_label}: {channel_name or 'Unknown'}"
                        f"{member_info}\n"
                        f"🔄 Status: {status_message}"
                    )

                await message.reply_text(response)
                logger.info(f"User {user.id} registered {chat_type} via forward: {channel_id}")

                try:
                    bot_instance = context.bot_data.get('bot_instance')
                    if bot_instance and hasattr(bot_instance, 'activity_logger'):
                        await bot_instance.activity_logger.log_channel_registration(
                            context=context,
                            channel_id=str(channel_id),
                            channel_name=channel_name or "Unknown",
                            is_new=is_new,
                            user_id=user.id,
                            username=user.username,
                            channel_username=channel_username,
                            member_count=member_count,
                            method="Forwarded Message",
                        )
                except Exception as e:
                    logger.error(f"Error logging {chat_type} registration: {e}")

            elif forward_chat and forward_chat.type == 'private':
                await message.reply_text(
                    "⚠️ Only Channels & Groups Supported\n\n"
                    "This bot registers Telegram Channels and Groups, not Private Chats.\n\n"
                    "Please forward a message from your Channel or Group."
                )

        except Exception as e:
            logger.error(f"Forwarded message error: {e}")
            await message.reply_text(
                "❌ Error Processing Message\n\n"
                "Please try:\n"
                "• Adding bot to channel as admin\n"
                "• Forwarding a message directly from channel"
            )

    async def handle_bot_added_to_channel(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle when bot is added to or removed from a channel."""
        try:
            if not update.my_chat_member:
                return

            chat_member = update.my_chat_member
            chat = chat_member.chat
            from_user = chat_member.from_user

            if chat.type not in ['channel', 'supergroup', 'group']:
                return

            new_status = chat_member.new_chat_member.status

            if new_status in ['administrator', 'member']:
                if not from_user or from_user.is_bot:
                    return

                channel_id = chat.id
                channel_name = chat.title
                channel_username = chat.username

                # For groups, confirm the user adding the bot is an admin/creator
                if chat.type in ('group', 'supergroup'):
                    try:
                        adder = await context.bot.get_chat_member(channel_id, from_user.id)
                        if adder.status not in ('administrator', 'creator'):
                            logger.info(f"Non-admin {from_user.id} added bot to group {channel_id}; skipping auto-register")
                            return
                    except Exception as e:
                        logger.warning(f"Could not check adder status in group {channel_id}: {e}")
                        return

                is_new, status_message = self.db.register_channel(
                    from_user.id, channel_id, channel_name, channel_username
                )

                member_count = 0
                try:
                    chat_member_count = await context.bot.get_chat_member_count(channel_id)
                    self.db.update_channel_member_count(from_user.id, channel_id, chat_member_count)
                    member_info = f"\n👥 Current Members: {chat_member_count}"
                    member_count = chat_member_count
                except Exception as e:
                    member_info = "\n⚠️ Member count unavailable"
                    logger.warning(f"Could not get member count for {channel_id}: {e}")

                logger.info(f"User {from_user.id} added bot to channel: {channel_id} - {channel_name}")

                try:
                    if is_new:
                        confirmation_msg = (
                            f"✅ {channel_name or 'Unknown Channel'} is now registered under your account!"
                            f"{member_info}\n\n"
                            f"Use /broadcast (reply to a message) to send to your channels and /del to delete."
                        )
                    else:
                        confirmation_msg = (
                            f"✅ {channel_name or 'Unknown Channel'} is already registered in your list."
                            f"{member_info}\n\nStatus: {status_message}"
                        )
                    await context.bot.send_message(chat_id=from_user.id, text=confirmation_msg)
                except Exception as e:
                    logger.warning(f"Could not send confirmation message to {from_user.id}: {e}")

                try:
                    bot_instance = context.bot_data.get('bot_instance')
                    if bot_instance and hasattr(bot_instance, 'activity_logger'):
                        await bot_instance.activity_logger.log_channel_registration(
                            context=context,
                            channel_id=str(channel_id),
                            channel_name=channel_name or "Unknown",
                            is_new=is_new,
                            user_id=from_user.id,
                            username=from_user.username,
                            channel_username=channel_username,
                            member_count=member_count,
                            method="Bot Added as Admin",
                        )
                except Exception as e:
                    logger.error(f"Error logging channel registration: {e}")

            elif new_status in ['kicked', 'left']:
                channel_id = chat.id
                channel_name = chat.title
                logger.info(f"Bot removed from channel: {channel_id} - {channel_name}")
                self.db.remove_channel_everywhere(channel_id)

        except Exception as e:
            logger.error(f"Bot added error: {e}")

    async def perform_health_check(self, context, channel_id, channel_name):
        """Perform health check by sending and deleting a test message."""
        try:
            health_message = await context.bot.send_message(
                chat_id=channel_id,
                text="🔄 Bot health check... (This message will auto-delete)",
                disable_notification=True,
            )
            await asyncio.sleep(0.5)
            await context.bot.delete_message(
                chat_id=channel_id,
                message_id=health_message.message_id,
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

        except Forbidden:
            return False, "Bot was kicked/banned from channel"

        except Exception as e:
            err_lower = str(e).lower()
            if any(k in err_lower for k in ("timed out", "timeout", "flood", "retry", "network", "connection")):
                return True, f"Skipped removal (temporary error: {str(e)[:40]})"
            return False, f"Error: {str(e)[:50]}..."

    async def update_channel_list(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Health check all channels belonging to the calling user only."""
        msg = update.effective_message
        user = update.effective_user
        if not user:
            await msg.reply_text("❌ Please run this command from your account.")
            return

        try:
            user_id = user.id
            is_master = user_id in ADMIN_IDS
            logger.info(f"User {user_id} initiated channel list update with health check (master={is_master})")

            progress_msg = await msg.reply_text("🔄 Starting channel health check...\n\nChecking registered channels...")

            all_channels = (
                self.db.get_all_channels_global()
                if is_master
                else self.db.get_all_channels(owner_id=user_id)
            )
            total_channels = len(all_channels)

            if total_channels == 0:
                await progress_msg.edit_text("❌ You have no registered channels yet.")
                return

            removed_count = 0
            active_count = 0
            errors = []
            removed_channels = []
            active_channels = []

            await progress_msg.edit_text(
                f"🔄 Performing health checks...\n\n0/{total_channels} checked\n✅ Active: 0\n❌ Removed: 0"
            )

            for index, channel in enumerate(all_channels):
                channel_id = channel['channel_id']
                target_owner_id = channel.get('owner_id') or user_id
                channel_name = channel.get('channel_name', 'Unknown Channel')
                channel_username = channel.get('channel_username', 'None')

                try:
                    # 1. Check bot membership
                    try:
                        bot_member = await context.bot.get_chat_member(channel_id, context.bot.id)
                        if bot_member.status not in ['administrator', 'member']:
                            self.db.remove_channel(target_owner_id, channel_id)
                            removed_count += 1
                            removed_channels.append({
                                'name': channel_name,
                                'username': channel_username,
                                'reason': f'Bot not in channel (Status: {bot_member.status})',
                            })
                            continue
                    except (BadRequest, Forbidden) as e:
                        self.db.remove_channel(target_owner_id, channel_id)
                        removed_count += 1
                        removed_channels.append({
                            'name': channel_name,
                            'username': channel_username,
                            'reason': f'Bot not in channel: {str(e)[:50]}...',
                        })
                        continue

                    # 2. Check that the channel's registered owner is still admin/creator
                    try:
                        owner_member = await context.bot.get_chat_member(channel_id, target_owner_id)
                        if owner_member.status not in ('administrator', 'creator'):
                            self.db.remove_channel(target_owner_id, channel_id)
                            removed_count += 1
                            removed_channels.append({
                                'name': channel_name,
                                'username': channel_username,
                                'reason': 'Registered owner is no longer an admin in this channel',
                            })
                            continue
                    except (BadRequest, Forbidden):
                        self.db.remove_channel(target_owner_id, channel_id)
                        removed_count += 1
                        removed_channels.append({
                            'name': channel_name,
                            'username': channel_username,
                            'reason': 'Could not verify owner admin status',
                        })
                        continue

                    # 3. Send & delete test message health check
                    is_healthy, health_result = await self.perform_health_check(context, channel_id, channel_name)

                    if is_healthy:
                        active_count += 1
                        active_channels.append({
                            'name': channel_name,
                            'username': channel_username,
                            'health': health_result,
                        })
                        try:
                            member_count = await context.bot.get_chat_member_count(channel_id)
                            self.db.update_channel_member_count(target_owner_id, channel_id, member_count)
                        except Exception:
                            pass
                    else:
                        self.db.remove_channel(target_owner_id, channel_id)
                        removed_count += 1
                        removed_channels.append({
                            'name': channel_name,
                            'username': channel_username,
                            'reason': f'Health check failed: {health_result}',
                        })

                    await asyncio.sleep(1)

                except Exception as e:
                    errors.append(f"{channel_name}: {str(e)[:100]}")
                    logger.error(f"Error checking channel {channel_id} for user {user_id}: {e}")

                if (index + 1) % 3 == 0 or (index + 1) == total_channels:
                    try:
                        await progress_msg.edit_text(
                            f"🔄 Performing health checks...\n\n"
                            f"{index + 1}/{total_channels} checked\n"
                            f"✅ Active: {active_count}\n"
                            f"❌ Removed: {removed_count}"
                        )
                    except Exception:
                        pass

            result_message = (
                f"✅ Channel Health Check Complete!\n\n"
                f"📊 Results:\n"
                f"• Total Channels Checked: {total_channels}\n"
                f"• ✅ Active Channels: {active_count}\n"
                f"• ❌ Removed Channels: {removed_count}\n"
            )

            if active_channels:
                result_message += f"\n✅ Active Channels ({active_count}):\n"
                for i, channel in enumerate(active_channels[:5], 1):
                    name = channel['name'] or 'Unknown'
                    username = f"@{channel['username']}" if channel['username'] and channel['username'] != 'None' else 'No Username'
                    result_message += f"{i}. {name} ({username})\n"
                if len(active_channels) > 5:
                    result_message += f"• ... and {len(active_channels) - 5} more active channels\n"

            if removed_channels:
                result_message += f"\n🗑️ Removed Channels ({removed_count}):\n"
                for i, channel in enumerate(removed_channels[:8], 1):
                    name = channel['name'] or 'Unknown'
                    result_message += f"{i}. {name}\n   📝 {channel['reason']}\n"
                if len(removed_channels) > 8:
                    result_message += f"• ... and {len(removed_channels) - 8} more channels\n"

            if errors:
                result_message += f"\n⚠️ Errors encountered: {len(errors)}"
                for error in errors[:3]:
                    result_message += f"\n• {error}"

            result_message += f"\n\n⏰ Check completed at: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
            await progress_msg.edit_text(result_message)

        except Exception as e:
            logger.error(f"Channel health check error: {e}")
            await msg.reply_text(f"❌ Error during health check: {str(e)[:200]}")
