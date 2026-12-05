# broadcast.py - Multi-user Broadcast and Delete with Auto-Delete Timer
import asyncio
import html
import logging
import re
import time
from datetime import datetime, timedelta
from telegram import Update, Bot
from telegram.ext import ContextTypes
from telegram.error import BadRequest, Forbidden
from config import ADMIN_IDS

logger = logging.getLogger(__name__)


def parse_duration(s: str) -> int | None:
    """
    Parse a duration string into total seconds.
    Supports: 30s, 10m, 2h, 1d, 1h30m, 45mins, etc.
    Plain digits are treated as minutes (e.g. '10' -> 600s).
    """
    if not s:
        return None
    s = s.strip().lower()

    pattern = r'(\d+)\s*(d|day|days|h|hr|hrs|hour|hours|m|min|mins|minute|minutes|s|sec|secs|second|seconds)'
    matches = re.findall(pattern, s)
    if matches:
        total_sec = 0
        for val_str, unit in matches:
            val = int(val_str)
            if unit.startswith('d'):
                total_sec += val * 86400
            elif unit.startswith('h'):
                total_sec += val * 3600
            elif unit.startswith('m'):
                total_sec += val * 60
            elif unit.startswith('s'):
                total_sec += val
        return total_sec if total_sec > 0 else None

    if s.isdigit():
        val = int(s) * 60
        return val if val > 0 else None

    return None


def format_duration(seconds: int) -> str:
    """Format seconds into readable string (e.g. '1h 30m', '45m', '1d')."""
    if not seconds:
        return "0s"
    days = seconds // 86400
    hours = (seconds % 86400) // 3600
    minutes = (seconds % 3600) // 60
    secs = seconds % 60

    parts = []
    if days > 0:
        parts.append(f"{days}d")
    if hours > 0:
        parts.append(f"{hours}h")
    if minutes > 0:
        parts.append(f"{minutes}m")
    if secs > 0 and not parts:
        parts.append(f"{secs}s")
    return " ".join(parts) if parts else "0s"


async def perform_broadcast_delete(
    bot: Bot,
    db,
    broadcast_id: str,
    owner_id: int | None = None,
    status_message=None,
    failed_details: list = None,
):
    """Delete all messages belonging to a broadcast_id (scoped to owner_id if given)."""
    broadcast_results = db.get_broadcast(broadcast_id, owner_id=owner_id)
    if not broadcast_results:
        return False, "Broadcast ID not found or you don't have permission to delete it.", 0, 0

    successful_deletes = 0
    failed_items = []
    total_target_messages = 0

    for _, channel_data in broadcast_results.items():
        if channel_data.get('status') == 'success':
            msg_ids = channel_data.get('message_ids') or (
                [channel_data.get('message_id')] if channel_data.get('message_id') else []
            )
            total_target_messages += len(msg_ids)

    for channel_id, channel_data in broadcast_results.items():
        if channel_data.get('status') == 'success':
            channel_name = channel_data.get('name', str(channel_id))
            msg_ids = channel_data.get('message_ids') or (
                [channel_data.get('message_id')] if channel_data.get('message_id') else []
            )
            for mid in msg_ids:
                try:
                    await bot.delete_message(chat_id=int(channel_id), message_id=mid)
                    successful_deletes += 1
                except Exception as e:
                    err_str = str(e)
                    logger.warning(f"Delete error in {channel_id} (msg {mid}): {err_str}")
                    failed_items.append((channel_id, channel_name, mid, err_str))

                processed = successful_deletes + len(failed_items)
                if status_message and processed % 5 == 0:
                    try:
                        await status_message.edit_text(
                            f"🔄 Deleting...\n"
                            f"✅ Successful: {successful_deletes}\n"
                            f"❌ Failed: {len(failed_items)}\n"
                            f"📊 Progress: {processed}/{total_target_messages}"
                        )
                    except Exception:
                        pass

                await asyncio.sleep(0.15)

    failed_deletes = len(failed_items)
    if failed_details is not None:
        for _, cname, _, err in failed_items:
            failed_details.append(f"{cname} - {err[:60]}")

    all_not_found = bool(failed_items) and all("not found" in item[3].lower() for item in failed_items)
    if successful_deletes > 0 or all_not_found or not failed_items:
        db.delete_broadcast(broadcast_id, owner_id=owner_id)

    return True, "Deletion completed.", successful_deletes, failed_deletes


class BroadcastManager:
    def __init__(self, database):
        self.db = database
        self._worker_running = False

    async def _send_fallback(self, bot: Bot, channel_id, msg):
        """Fallback manual send if copy_message fails."""
        if msg.text:
            return await bot.send_message(
                chat_id=channel_id,
                text=msg.text,
                entities=msg.entities,
                reply_markup=msg.reply_markup,
                parse_mode=None,
            )
        if msg.photo:
            return await bot.send_photo(
                chat_id=channel_id,
                photo=msg.photo[-1].file_id,
                caption=msg.caption,
                caption_entities=msg.caption_entities,
                reply_markup=msg.reply_markup,
                parse_mode=None,
            )
        if msg.video:
            return await bot.send_video(
                chat_id=channel_id,
                video=msg.video.file_id,
                caption=msg.caption,
                caption_entities=msg.caption_entities,
                reply_markup=msg.reply_markup,
                parse_mode=None,
            )
        if msg.document:
            return await bot.send_document(
                chat_id=channel_id,
                document=msg.document.file_id,
                caption=msg.caption,
                caption_entities=msg.caption_entities,
                reply_markup=msg.reply_markup,
                parse_mode=None,
            )
        if msg.voice:
            return await bot.send_voice(
                chat_id=channel_id,
                voice=msg.voice.file_id,
                caption=msg.caption,
                caption_entities=msg.caption_entities,
                reply_markup=msg.reply_markup,
                parse_mode=None,
            )
        if msg.audio:
            return await bot.send_audio(
                chat_id=channel_id,
                audio=msg.audio.file_id,
                caption=msg.caption,
                caption_entities=msg.caption_entities,
                reply_markup=msg.reply_markup,
                parse_mode=None,
            )
        if msg.animation:
            return await bot.send_animation(
                chat_id=channel_id,
                animation=msg.animation.file_id,
                caption=msg.caption,
                caption_entities=msg.caption_entities,
                reply_markup=msg.reply_markup,
                parse_mode=None,
            )
        if msg.sticker:
            return await bot.send_sticker(
                chat_id=channel_id,
                sticker=msg.sticker.file_id,
            )
        if msg.caption:
            return await bot.send_message(
                chat_id=channel_id,
                text=msg.caption,
                entities=msg.caption_entities,
                reply_markup=msg.reply_markup,
                parse_mode=None,
            )
        return None

    async def broadcast_message(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Broadcast message only to channels registered by the calling user."""
        msg = update.effective_message
        user = update.effective_user
        if not user:
            await msg.reply_text("❌ Please send /broadcast from your personal account (in bot DM).")
            return

        try:
            if not msg.reply_to_message:
                await msg.reply_text(
                    "📢 <b>Broadcast Usage:</b>\n\n"
                    "Reply to a message with <code>/broadcast</code> to send it to <b>your</b> registered channels.\n\n"
                    "<b>Options:</b>\n"
                    "• <code>/broadcast</code> - Normal broadcast to your channels\n"
                    "• <code>/broadcast -pin</code> - Broadcast and pin the message\n"
                    "• <code>/broadcast -pin -silent</code> - Broadcast and pin silently\n"
                    "• <code>/broadcast -del 1h</code> - Broadcast &amp; auto-delete after timer (e.g. 30m, 1h, 2d)\n"
                    "• <code>/broadcast -pin -del 2h</code> - Broadcast, pin &amp; auto-delete after 2 hours\n\n"
                    "<b>Note:</b> Supports all media types, buttons, animations, stickers, and text formatting.",
                    parse_mode="HTML",
                )
                return

            args = [arg.lower() for arg in (context.args or [])]
            should_pin = any(arg in ['-pin', 'pin', '--pin'] for arg in args)
            silent_pin = any(arg in ['-silent', 'silent', '--silent'] for arg in args)

            auto_delete_seconds = None
            del_flag_used = False
            del_arg_raw = None
            for i, arg in enumerate(args):
                if arg in ['-del', '--del', '-timer', '--timer']:
                    del_flag_used = True
                    if i + 1 < len(args):
                        del_arg_raw = args[i + 1]
                        auto_delete_seconds = parse_duration(del_arg_raw)
                    break
                elif any(arg.startswith(p + '=') for p in ['-del', '--del', '-timer', '--timer']):
                    del_flag_used = True
                    del_arg_raw = arg.split('=', 1)[1]
                    auto_delete_seconds = parse_duration(del_arg_raw)
                    break

            if del_flag_used and not auto_delete_seconds:
                await msg.reply_text(
                    f"❌ Invalid or missing auto-delete duration{f': <code>{html.escape(del_arg_raw)}</code>' if del_arg_raw else ''}.\n\n"
                    "Use a valid duration like: <code>30m</code>, <code>1h</code>, <code>2d</code>\n"
                    "Example: <code>/broadcast -del 1h</code>",
                    parse_mode="HTML",
                )
                return

            message_to_broadcast = msg.reply_to_message
            is_master = user.id in ADMIN_IDS
            channels = (
                self.db.get_all_active_channels_global()
                if is_master
                else self.db.get_registered_channels(owner_id=user.id)
            )

            if not channels:
                await msg.reply_text(
                    "❌ You have no channels registered yet.\n\n"
                    "Add me as Admin to your channel or forward a message from your channel here first!"
                )
                return

            pin_status_str = " (📌 with Pin)" if should_pin else ""
            status_message = await msg.reply_text(f"🔄 Starting broadcast{pin_status_str}...")

            successful_broadcasts = 0
            failed_broadcasts = 0
            broadcast_results = {}
            broadcast_id = f"broadcast_{user.id}_{int(time.time())}_{msg.message_id}"
            original_message_id = message_to_broadcast.message_id

            for channel in channels:
                channel_id, channel_name = channel[0], channel[1]

                try:
                    sent_message = None
                    try:
                        sent_message = await context.bot.copy_message(
                            chat_id=channel_id,
                            from_chat_id=message_to_broadcast.chat_id,
                            message_id=message_to_broadcast.message_id,
                            reply_markup=message_to_broadcast.reply_markup,
                        )
                    except Forbidden:
                        raise
                    except Exception as copy_exc:
                        logger.warning(f"copy_message failed for channel {channel_id}, using manual fallback: {copy_exc}")
                        sent_message = await self._send_fallback(context.bot, channel_id, message_to_broadcast)
                        if not sent_message:
                            raise copy_exc

                    if should_pin and sent_message:
                        try:
                            await context.bot.pin_chat_message(
                                chat_id=channel_id,
                                message_id=sent_message.message_id,
                                disable_notification=silent_pin,
                            )
                        except Exception as pin_err:
                            logger.warning(f"Could not pin message in {channel_id}: {pin_err}")

                    successful_broadcasts += 1
                    broadcast_results[channel_id] = {
                        'name': channel_name,
                        'status': 'success',
                        'message_id': sent_message.message_id,
                    }
                    await asyncio.sleep(0.5)

                except BadRequest as e:
                    failed_broadcasts += 1
                    broadcast_results[channel_id] = {
                        'name': channel_name,
                        'status': 'failed',
                        'reason': f'BadRequest: {str(e)[:50]}',
                    }
                except Forbidden:
                    failed_broadcasts += 1
                    broadcast_results[channel_id] = {
                        'name': channel_name,
                        'status': 'failed',
                        'reason': 'Bot was kicked from channel',
                    }
                except Exception as e:
                    failed_broadcasts += 1
                    broadcast_results[channel_id] = {
                        'name': channel_name,
                        'status': 'failed',
                        'reason': f'Unexpected error: {str(e)[:50]}',
                    }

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

            delete_at = (datetime.now() + timedelta(seconds=auto_delete_seconds)) if auto_delete_seconds else None

            self.db.save_broadcast(
                owner_id=user.id,
                broadcast_id=broadcast_id,
                broadcast_results=broadcast_results,
                original_message_id=original_message_id,
                completion_message_id=status_message.message_id,
                chat_id=msg.chat_id,
                delete_at=delete_at,
            )

            pin_info = "\n📌 Pinned: Yes" if should_pin else ""
            auto_del_info = (
                f"\n🗑️ Auto-Delete: Set for {format_duration(auto_delete_seconds)} (at {delete_at.strftime('%I:%M %p')})"
                if auto_delete_seconds
                else ""
            )

            result_message = (
                f"📢 <b>Broadcast Completed</b>\n\n"
                f"📊 <b>Results:</b>\n"
                f"• Your Channels: {len(channels)}\n"
                f"• ✅ Successful: {successful_broadcasts}\n"
                f"• ❌ Failed: {failed_broadcasts}{pin_info}{auto_del_info}\n\n"
                f"💾 <b>Broadcast ID:</b> <code>{broadcast_id}</code>\n\n"
                f"To delete this broadcast from your channels manually, use:\n"
                f"• <code>/del {broadcast_id}</code> - Using broadcast ID\n"
                f"• Or reply to the original/status message with <code>/del</code>"
            )

            failed_channels = [r for r in broadcast_results.values() if r['status'] == 'failed']
            if failed_channels:
                result_message += "\n\n❌ <b>Failed Channels:</b>\n"
                for i, failed in enumerate(failed_channels[:5], 1):
                    name = html.escape(failed['name'] or 'Unknown')
                    reason = html.escape(failed['reason'])
                    result_message += f"{i}. {name} - {reason}\n"
                if len(failed_channels) > 5:
                    result_message += f"... and {len(failed_channels) - 5} more"

            try:
                await status_message.edit_text(result_message, parse_mode="HTML")
            except Exception as edit_err:
                logger.warning(f"Could not edit status message with broadcast completion: {edit_err}")
                try:
                    await msg.reply_text(result_message, parse_mode="HTML")
                except Exception:
                    pass

        except Exception as e:
            logger.error(f"Broadcast error: {e}")
            await msg.reply_text("❌ Error during broadcast operation.")

    async def delete_broadcast(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Delete broadcasted messages owned by the calling user."""
        msg = update.effective_message
        user = update.effective_user
        if not user:
            await msg.reply_text("❌ Please send /del from your personal account (in bot DM).")
            return

        try:
            broadcast_id = None

            if context.args:
                broadcast_id = context.args[0].strip()
            elif msg.reply_to_message:
                replied_message_id = msg.reply_to_message.message_id
                broadcast_id = self.db.get_broadcast_id_by_message(
                    replied_message_id, owner_id=user.id, chat_id=msg.chat_id
                )

            if not broadcast_id:
                await msg.reply_text(
                    "🗑️ <b>Delete Broadcast Usage:</b>\n\n"
                    "<b>Option 1:</b> Using Broadcast ID\n"
                    "<code>/del &lt;broadcast_id&gt;</code> - Delete your broadcast from your channels\n\n"
                    "<b>Option 2:</b> Replying to original or completion message\n"
                    "1. Find the original message you broadcasted (or its completion message)\n"
                    "2. Reply to that message with <code>/del</code>\n\n"
                    "<b>Example:</b>\n"
                    "<code>/del broadcast_123456_1700000000_12</code>",
                    parse_mode="HTML",
                )
                return

            status_message = await msg.reply_text("🔄 Starting deletion...")

            is_master = user.id in ADMIN_IDS
            owner_filter = None if is_master else user.id
            failed_reasons = []
            ok, err_msg, successful_deletes, failed_deletes = await perform_broadcast_delete(
                bot=context.bot,
                db=self.db,
                broadcast_id=broadcast_id,
                owner_id=owner_filter,
                status_message=status_message,
                failed_details=failed_reasons,
            )

            if not ok:
                await status_message.edit_text(f"❌ {err_msg}")
                return

            total_target_messages = successful_deletes + failed_deletes
            result_message = (
                f"🗑️ <b>Deletion Completed</b>\n\n"
                f"📊 <b>Results:</b>\n"
                f"• Total Messages: {total_target_messages}\n"
                f"• ✅ Successful Deletes: {successful_deletes}\n"
                f"• ❌ Failed Deletes: {failed_deletes}"
            )
            if failed_reasons:
                result_message += "\n\n❌ <b>Failed Reasons (Sample):</b>\n"
                for idx, reason in enumerate(failed_reasons[:5], 1):
                    result_message += f"{idx}. {html.escape(reason)}\n"
                if len(failed_reasons) > 5:
                    result_message += f"... and {len(failed_reasons) - 5} more\n"
                if any("can't be deleted" in r.lower() or "not enough rights" in r.lower() for r in failed_reasons):
                    result_message += "\n💡 Note: Telegram restricts bots from deleting messages older than 48 hours or in channels without 'Delete Messages' permission."

            try:
                await status_message.edit_text(result_message, parse_mode="HTML")
            except Exception as edit_err:
                logger.warning(f"Could not edit status message with deletion completion: {edit_err}")
                try:
                    await msg.reply_text(result_message, parse_mode="HTML")
                except Exception:
                    pass

        except Exception as e:
            logger.error(f"Delete broadcast error: {e}")
            await msg.reply_text("❌ Error during deletion operation.")

    async def check_due_auto_deletes(self, bot: Bot):
        """Execute any due auto-delete timers from MongoDB."""
        due_deletes = self.db.get_due_auto_delete_broadcasts()
        for b_doc in due_deletes:
            broadcast_id = b_doc.get('broadcast_id')
            owner_id = b_doc.get('owner_id')
            if not broadcast_id:
                continue
            try:
                logger.info(f"🗑️ Starting auto-delete for broadcast: {broadcast_id} (owner: {owner_id})")
                ok, _, succ, fail = await perform_broadcast_delete(
                    bot, self.db, broadcast_id, owner_id=owner_id
                )
                # If record still remains (e.g. 48h+ limit or kicked), clear delete_at to avoid infinite retries
                if not ok or self.db.get_broadcast(broadcast_id, owner_id=owner_id) is not None:
                    self.db.clear_broadcast_delete_at(broadcast_id, owner_id=owner_id)
                logger.info(f"✅ Auto-delete completed for {broadcast_id}: {succ} deleted, {fail} failed")
            except Exception as e:
                logger.error(f"Error executing auto-delete for {broadcast_id}: {e}")

    async def start_auto_delete_worker(self, bot: Bot):
        """Background loop checking due auto-delete broadcasts every 10 seconds."""
        if self._worker_running:
            return
        self._worker_running = True
        logger.info("🚀 Auto-delete background worker started")

        while self._worker_running:
            try:
                await self.check_due_auto_deletes(bot)
            except Exception as e:
                logger.error(f"Auto-delete worker exception: {e}")
            await asyncio.sleep(10)


async def broadcast_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /broadcast command."""
    try:
        bot_instance = context.bot_data['bot_instance']
        await bot_instance.broadcast_manager.broadcast_message(update, context)
    except Exception as e:
        logger.error(f"Broadcast command error: {e}")
        if update.effective_message:
            await update.effective_message.reply_text("❌ Error processing broadcast command.")


async def delete_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /del command."""
    try:
        bot_instance = context.bot_data['bot_instance']
        await bot_instance.broadcast_manager.delete_broadcast(update, context)
    except Exception as e:
        logger.error(f"Delete command error: {e}")
        if update.effective_message:
            await update.effective_message.reply_text("❌ Error processing delete command.")
