# schedule_manager.py - Broadcast Scheduler and Auto-Delete Timer Manager
import logging
import asyncio
import re
import time
from datetime import datetime, timedelta
from telegram import Update, Bot, InlineKeyboardMarkup, InlineKeyboardButton
from telegram.ext import ContextTypes
from telegram.error import BadRequest, Forbidden, TelegramError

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

    # Matches components like: 1d, 2h, 30m, 15s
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

    # Plain digits default to minutes
    if s.isdigit():
        return int(s) * 60

    return None


def parse_schedule_time(s: str, now: datetime = None) -> tuple[datetime | None, str | None]:
    """
    Parse a user-provided schedule time string into a future datetime.
    Supports:
      - Relative: 10m, 2h, 1d, 45s, 1h30m
      - 12h clock: 6:30pm, 6pm, 09:15am
      - 24h clock: 18:30, 09:15
      - Full date: 2026-10-07 18:30 or 07/10 18:30 or 07-10 18:30
    """
    if not s:
        return None, "Empty time provided."
    if now is None:
        now = datetime.now()
    s = s.strip().lower()

    # 1. Relative duration (e.g. 10m, 2h, 1d)
    dur_sec = parse_duration(s)
    if dur_sec:
        return now + timedelta(seconds=dur_sec), None

    # 2. 12-hour clock (e.g. 6:30pm, 6pm, 9am)
    m12 = re.match(r'^(\d{1,2})(?::(\d{2}))?\s*(am|pm)$', s)
    if m12:
        hour = int(m12.group(1))
        minute = int(m12.group(2) or 0)
        meridiem = m12.group(3)
        if 1 <= hour <= 12 and 0 <= minute < 60:
            if meridiem == 'pm' and hour != 12:
                hour += 12
            elif meridiem == 'am' and hour == 12:
                hour = 0
            target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if target <= now:
                target += timedelta(days=1)
            return target, None

    # 3. 24-hour clock (e.g. 18:30, 09:15)
    m24 = re.match(r'^(\d{1,2}):(\d{2})$', s)
    if m24:
        hour = int(m24.group(1))
        minute = int(m24.group(2))
        if 0 <= hour < 24 and 0 <= minute < 60:
            target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if target <= now:
                target += timedelta(days=1)
            return target, None

    # 4. Explicit dates
    date_formats = [
        "%Y-%m-%d %H:%M",
        "%d-%m-%Y %H:%M",
        "%d/%m/%Y %H:%M",
        "%d-%m %H:%M",
        "%d/%m %H:%M",
    ]
    for fmt in date_formats:
        try:
            parsed = datetime.strptime(s, fmt)
            if "%Y" not in fmt:
                parsed = parsed.replace(year=now.year)
            if parsed <= now:
                return None, f"Specified time `{s}` is already in the past."
            return parsed, None
        except ValueError:
            continue

    return None, f"Invalid time format: `{s}`. Examples: `30m`, `2h`, `18:30`, `6:30pm`."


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


def time_until_str(target: datetime) -> str:
    """Format remaining time until target datetime."""
    now = datetime.now()
    diff = target - now
    if diff.total_seconds() <= 0:
        return "Due now"
    total_sec = int(diff.total_seconds())
    dur_str = format_duration(total_sec)
    time_clock = target.strftime('%I:%M %p')
    return f"in {dur_str} (at {time_clock})"


def extract_message_data(message) -> dict:
    """Extract metadata and media references from a message so it can be restored if needed."""
    data = {
        'text': message.text,
        'caption': message.caption,
        'reply_markup': message.reply_markup.to_dict() if message.reply_markup else None,
        'media_type': None,
        'file_id': None
    }
    if message.photo:
        data['media_type'] = 'photo'
        data['file_id'] = message.photo[-1].file_id
    elif message.video:
        data['media_type'] = 'video'
        data['file_id'] = message.video.file_id
    elif message.document:
        data['media_type'] = 'document'
        data['file_id'] = message.document.file_id
    elif message.audio:
        data['media_type'] = 'audio'
        data['file_id'] = message.audio.file_id
    elif message.voice:
        data['media_type'] = 'voice'
        data['file_id'] = message.voice.file_id
    elif message.animation:
        data['media_type'] = 'animation'
        data['file_id'] = message.animation.file_id
    elif message.sticker:
        data['media_type'] = 'sticker'
        data['file_id'] = message.sticker.file_id
    elif message.text:
        data['media_type'] = 'text'
    return data


async def perform_broadcast_delete(bot: Bot, db, broadcast_id: str, status_message=None, failed_details: list = None, session_manager=None):
    """Delete all messages belonging to a broadcast_id across all registered channels."""
    broadcast_results = db.get_broadcast(broadcast_id)
    if not broadcast_results:
        return False, "Broadcast ID not found or already deleted.", 0, 0

    successful_deletes = 0
    failed_deletes = 0
    total_target_messages = 0
    pending_fallback = []  # list of (channel_id, channel_name, mid, err_str)

    for channel_id, channel_data in broadcast_results.items():
        if channel_data.get('status') == 'success':
            msg_ids = channel_data.get('message_ids') or ([channel_data.get('message_id')] if channel_data.get('message_id') else [])
            total_target_messages += len(msg_ids)

    for channel_id, channel_data in broadcast_results.items():
        if channel_data.get('status') == 'success':
            channel_name = channel_data.get('name', str(channel_id))
            msg_ids = channel_data.get('message_ids') or ([channel_data.get('message_id')] if channel_data.get('message_id') else [])
            for mid in msg_ids:
                try:
                    await bot.delete_message(chat_id=int(channel_id), message_id=mid)
                    successful_deletes += 1
                except Exception as e:
                    err_str = str(e)
                    logger.warning(f"Delete error in {channel_id} (msg {mid}): {err_str}")
                    pending_fallback.append((channel_id, channel_name, mid, err_str))

                if status_message and (successful_deletes + len(pending_fallback)) % 5 == 0:
                    try:
                        await status_message.edit_text(
                            f"🔄 Deleting...\n"
                            f"✅ Successful: {successful_deletes}\n"
                            f"❌ Failed: {len(pending_fallback)}\n"
                            f"📊 Progress: {successful_deletes + len(pending_fallback)}/{total_target_messages}"
                        )
                    except Exception:
                        pass

                await asyncio.sleep(0.15)

    # Optional Pyrogram user-session fallback for 48h+ or bot-permission failures
    still_failed = []
    if pending_fallback and session_manager and session_manager.get_session_string():
        recoverable = [
            item for item in pending_fallback
            if any(k in item[3].lower() for k in ("can't be deleted", "not enough rights", "chat_admin_required"))
        ]
        non_recoverable = [item for item in pending_fallback if item not in recoverable]
        still_failed.extend(non_recoverable)

        if recoverable:
            client = await session_manager.get_client()
            if client:
                try:
                    # Group message IDs by channel_id
                    by_channel = {}
                    for cid, cname, mid, err in recoverable:
                        by_channel.setdefault(cid, (cname, [], err))
                        by_channel[cid][1].append(mid)

                    for cid, (cname, mids, orig_err) in by_channel.items():
                        try:
                            await client.delete_messages(chat_id=int(cid), message_ids=mids)
                            successful_deletes += len(mids)
                        except Exception as pyro_err:
                            for mid in mids:
                                still_failed.append((cid, cname, mid, f"{orig_err} | Session: {pyro_err}"))
                finally:
                    try:
                        await client.stop()
                    except Exception:
                        pass
            else:
                still_failed.extend(recoverable)
    else:
        still_failed = pending_fallback

    failed_deletes = len(still_failed)
    if failed_details is not None:
        for cid, cname, mid, err in still_failed:
            failed_details.append(f"{cname} - {err[:60]}")

    # Delete DB record if any succeeded or all failures are "not found" (already deleted)
    all_not_found = bool(still_failed) and all("not found" in item[3].lower() for item in still_failed)
    if successful_deletes > 0 or all_not_found or not still_failed:
        db.delete_broadcast(broadcast_id)

    return True, "Deletion completed.", successful_deletes, failed_deletes

class ScheduleManager:
    """Manages scheduled broadcasts, auto-delete timers, and background workers."""

    def __init__(self, database):
        self.db = database
        self._worker_running = False

    async def schedule_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """
        Handle /schedule command.
        Usage: Reply to any message with /schedule <time> [-pin] [-del <time>]
        """
        try:
            if not update.message.reply_to_message:
                await update.message.reply_text("""⏰ <b>Schedule Broadcast Usage:</b>

Reply to any message with <code>/schedule &lt;time&gt; [options]</code> to schedule it for future broadcast.

<b>Options:</b>
• <code>/schedule 30m</code> - Broadcast in 30 minutes
• <code>/schedule 2h</code> - Broadcast in 2 hours
• <code>/schedule 18:30</code> - Broadcast today at 18:30 (or tomorrow if passed)
• <code>/schedule 2h -pin</code> - Broadcast in 2h and pin to all channels
• <code>/schedule 30m -del 1h</code> - Broadcast in 30m & auto-delete 1h after broadcast
• <code>/schedule 1h -pin -del 2h</code> - Schedule with both pin & auto-delete

<b>Manage Schedules:</b>
• <code>/schedules</code> - View all pending scheduled broadcasts
• <code>/cancelschedule &lt;id&gt;</code> - Cancel a scheduled broadcast
• <code>/del</code> - Delete broadcast anytime manually""", parse_mode='HTML')
                return

            args = list(context.args or [])
            if not args:
                await update.message.reply_text("❌ Please specify time. Example: <code>/schedule 30m</code> or <code>/schedule 2h -del 1h</code>", parse_mode='HTML')
                return

            # Parse flags
            should_pin = any(arg.lower() in ['-pin', 'pin', '--pin'] for arg in args)
            silent_pin = any(arg.lower() in ['-silent', 'silent', '--silent'] for arg in args)

            # Extract auto-delete flag (-del <time> or -timer <time>)
            auto_delete_seconds = None
            auto_delete_str = None
            cleaned_args = []
            skip_next = False
            for i, arg in enumerate(args):
                if skip_next:
                    skip_next = False
                    continue
                arg_lower = arg.lower()
                if arg_lower in ['-pin', 'pin', '--pin', '-silent', 'silent', '--silent']:
                    continue
                if arg_lower in ['-del', '--del', '-timer', '--timer', 'del', 'timer']:
                    if i + 1 < len(args):
                        auto_delete_str = args[i + 1]
                        auto_delete_seconds = parse_duration(auto_delete_str)
                        skip_next = True
                        continue
                    elif '=' in arg:
                        auto_delete_str = arg.split('=', 1)[1]
                        auto_delete_seconds = parse_duration(auto_delete_str)
                        continue
                cleaned_args.append(arg)

            if not cleaned_args:
                await update.message.reply_text("❌ Missing scheduled time. Example: <code>/schedule 30m</code>", parse_mode='HTML')
                return

            time_input = " ".join(cleaned_args)
            target_time, err = parse_schedule_time(time_input)
            if err:
                await update.message.reply_text(f"❌ {err}", parse_mode='HTML')
                return

            # Check channels exist
            channels = self.db.get_registered_channels()
            if not channels:
                await update.message.reply_text("❌ No registered channels found to broadcast to.")
                return

            src_msg = update.message.reply_to_message
            schedule_id = f"sched_{int(time.time())}_{src_msg.message_id}"
            msg_data = extract_message_data(src_msg)

            schedule_doc = {
                'schedule_id': schedule_id,
                'source_chat_id': src_msg.chat_id,
                'source_message_id': src_msg.message_id,
                'message_data': msg_data,
                'should_pin': should_pin,
                'silent_pin': silent_pin,
                'auto_delete_seconds': auto_delete_seconds,
                'auto_delete_str': auto_delete_str,
                'schedule_time': target_time,
                'status': 'pending',
                'scheduled_by': update.effective_user.id,
                'scheduled_by_user': update.effective_user.username or update.effective_user.first_name,
                'reply_chat_id': update.effective_chat.id,
                'created_at': datetime.now(),
                'preview': (src_msg.text or src_msg.caption or f"[{msg_data.get('media_type', 'Media')}]")[:60]
            }

            self.db.save_scheduled_broadcast(schedule_doc)

            pin_status = "Yes (📌)" if should_pin else "No"
            autodel_status = f"Yes (in {format_duration(auto_delete_seconds)} after broadcast)" if auto_delete_seconds else "No (Manual delete via /del)"

            reply_msg = (
                f"⏰ <b>Broadcast Scheduled Successfully!</b>\n\n"
                f"📅 <b>Scheduled Time:</b> {time_until_str(target_time)}\n"
                f"📢 <b>Target Channels:</b> {len(channels)}\n"
                f"📌 <b>Pin Message:</b> {pin_status}\n"
                f"🗑️ <b>Auto-Delete:</b> {autodel_status}\n"
                f"🆔 <b>Schedule ID:</b> <code>{schedule_id}</code>\n\n"
                f"💡 <b>To Cancel Anytime:</b>\n"
                f"<code>/cancelschedule {schedule_id}</code>"
            )
            await update.message.reply_text(reply_msg, parse_mode='HTML')

        except Exception as e:
            logger.error(f"Schedule command error: {e}")
            await update.message.reply_text(f"❌ Error scheduling broadcast: {str(e)[:100]}")

    async def schedules_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """List all pending scheduled broadcasts."""
        try:
            pending = self.db.get_all_pending_scheduled_broadcasts()
            if not pending:
                await update.message.reply_text("ℹ️ No pending scheduled broadcasts.\n\nTo schedule one, reply to any message with <code>/schedule &lt;time&gt;</code>.", parse_mode='HTML')
                return

            text_lines = [f"📋 <b>Active Scheduled Broadcasts ({len(pending)}):</b>\n"]
            for idx, item in enumerate(pending, 1):
                sched_id = item.get('schedule_id')
                sched_time = item.get('schedule_time')
                preview = item.get('preview', '[Message]')
                pin = "📌 Pin" if item.get('should_pin') else ""
                autodel = f"🗑️ Auto-Del ({item.get('auto_delete_str')})" if item.get('auto_delete_seconds') else ""
                flags = " | ".join(filter(None, [pin, autodel]))
                flags_str = f" ({flags})" if flags else ""

                text_lines.append(
                    f"<b>{idx}.</b> <code>{sched_id}</code>{flags_str}\n"
                    f"   ⏰ <b>Time:</b> {time_until_str(sched_time)}\n"
                    f"   📝 <i>Preview:</i> {preview}\n"
                    f"   ❌ <i>Cancel:</i> <code>/cancelschedule {sched_id}</code>\n"
                )

            await update.message.reply_text("\n".join(text_lines), parse_mode='HTML')

        except Exception as e:
            logger.error(f"Schedules command error: {e}")
            await update.message.reply_text("❌ Error retrieving scheduled broadcasts.")

    async def cancelschedule_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Cancel a pending scheduled broadcast."""
        try:
            if not context.args:
                await update.message.reply_text("❌ Usage: <code>/cancelschedule &lt;schedule_id&gt;</code>\nUse <code>/schedules</code> to find IDs.", parse_mode='HTML')
                return

            schedule_id = context.args[0].strip()
            ok = self.db.cancel_scheduled_broadcast(schedule_id)
            if ok:
                await update.message.reply_text(f"✅ Scheduled broadcast <code>{schedule_id}</code> has been cancelled.", parse_mode='HTML')
            else:
                await update.message.reply_text(f"❌ Schedule ID <code>{schedule_id}</code> not found or already executed.", parse_mode='HTML')

        except Exception as e:
            logger.error(f"Cancel schedule error: {e}")
            await update.message.reply_text("❌ Error cancelling scheduled broadcast.")

    async def autodel_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """
        Set or update auto-delete timer on an existing broadcast.
        Usage: /autodel <time> (by reply) or /autodel <broadcast_id> <time>
        """
        try:
            broadcast_id = None
            time_str = None

            if update.message.reply_to_message:
                # Check reply message
                replied_id = update.message.reply_to_message.message_id
                broadcast_id = self.db.get_broadcast_id_by_message(replied_id)
                if context.args:
                    time_str = context.args[0]
            elif context.args and len(context.args) >= 2:
                broadcast_id = context.args[0]
                time_str = context.args[1]

            if not broadcast_id or not time_str:
                await update.message.reply_text("""🗑️ <b>Auto-Delete Timer Usage:</b>

Option 1: Reply to broadcast completion or original message:
<code>/autodel &lt;time&gt;</code> (e.g. <code>/autodel 1h</code> or <code>/autodel 30m</code>)

Option 2: Using broadcast ID:
<code>/autodel &lt;broadcast_id&gt; &lt;time&gt;</code>

Example:
<code>/autodel broadcast_12345 2h</code>

To cancel auto-delete timer:
<code>/cancelautodel &lt;broadcast_id&gt;</code>""", parse_mode='HTML')
                return

            seconds = parse_duration(time_str)
            if not seconds:
                await update.message.reply_text(f"❌ Invalid time format: `{time_str}`. Use `30m`, `1h`, `2h`, etc.", parse_mode='Markdown')
                return

            delete_at = datetime.now() + timedelta(seconds=seconds)
            ok = self.db.set_broadcast_delete_at(broadcast_id, delete_at)
            if ok:
                await update.message.reply_text(
                    f"✅ <b>Auto-Delete Timer Set!</b>\n\n"
                    f"💾 <b>Broadcast ID:</b> <code>{broadcast_id}</code>\n"
                    f"⏳ <b>Timer:</b> in {format_duration(seconds)} (at {delete_at.strftime('%I:%M %p')})\n\n"
                    f"The broadcast will be automatically deleted from all channels when timer expires.\n"
                    f"You can also delete manually anytime using <code>/del {broadcast_id}</code>.",
                    parse_mode='HTML'
                )
            else:
                await update.message.reply_text("❌ Broadcast ID not found or already deleted.")

        except Exception as e:
            logger.error(f"Auto-del command error: {e}")
            await update.message.reply_text("❌ Error setting auto-delete timer.")

    async def cancelautodel_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Cancel auto-delete timer on an existing broadcast."""
        try:
            broadcast_id = None
            if update.message.reply_to_message:
                replied_id = update.message.reply_to_message.message_id
                broadcast_id = self.db.get_broadcast_id_by_message(replied_id)
            elif context.args:
                broadcast_id = context.args[0]

            if not broadcast_id:
                await update.message.reply_text("❌ Usage: <code>/cancelautodel &lt;broadcast_id&gt;</code> or reply to broadcast message with <code>/cancelautodel</code>", parse_mode='HTML')
                return

            ok = self.db.remove_broadcast_delete_at(broadcast_id)
            if ok:
                await update.message.reply_text(f"✅ Auto-delete timer removed for broadcast <code>{broadcast_id}</code>. Messages will remain until manual <code>/del</code>.", parse_mode='HTML')
            else:
                await update.message.reply_text("❌ Broadcast not found.")

        except Exception as e:
            logger.error(f"Cancel auto-del error: {e}")
            await update.message.reply_text("❌ Error removing auto-delete timer.")

    # ─────────────────── EXECUTION WORKERS ───────────────────

    async def execute_scheduled_broadcast(self, bot: Bot, schedule_doc: dict):
        """Execute a due scheduled broadcast across all registered channels."""
        schedule_id = schedule_doc['schedule_id']
        source_chat_id = schedule_doc.get('source_chat_id')
        source_msg_id = schedule_doc.get('source_message_id')
        msg_data = schedule_doc.get('message_data', {})
        should_pin = schedule_doc.get('should_pin', False)
        silent_pin = schedule_doc.get('silent_pin', False)
        auto_del_seconds = schedule_doc.get('auto_delete_seconds')
        reply_chat_id = schedule_doc.get('reply_chat_id')

        channels = self.db.get_registered_channels()
        if not channels:
            logger.warning(f"No channels registered for scheduled broadcast {schedule_id}")
            self.db.update_scheduled_broadcast_status(schedule_id, 'failed', error_msg="No channels registered")
            return

        broadcast_id = f"broadcast_{schedule_id}"
        successful_broadcasts = 0
        failed_broadcasts = 0
        broadcast_results = {}

        for ch in channels:
            channel_id, channel_name, channel_username, _, _, _, _ = ch
            sent_message = None

            try:
                # 1. Primary: Try copy_message
                try:
                    sent_message = await bot.copy_message(
                        chat_id=channel_id,
                        from_chat_id=source_chat_id,
                        message_id=source_msg_id
                    )
                except Exception as copy_err:
                    logger.info(f"copy_message fallback for {channel_id}: {copy_err}")
                    # 2. Fallback: Send from stored metadata
                    media_type = msg_data.get('media_type')
                    file_id = msg_data.get('file_id')
                    caption = msg_data.get('caption')
                    text = msg_data.get('text')

                    if media_type == 'photo' and file_id:
                        sent_message = await bot.send_photo(chat_id=channel_id, photo=file_id, caption=caption)
                    elif media_type == 'video' and file_id:
                        sent_message = await bot.send_video(chat_id=channel_id, video=file_id, caption=caption)
                    elif media_type == 'document' and file_id:
                        sent_message = await bot.send_document(chat_id=channel_id, document=file_id, caption=caption)
                    elif media_type == 'audio' and file_id:
                        sent_message = await bot.send_audio(chat_id=channel_id, audio=file_id, caption=caption)
                    elif media_type == 'voice' and file_id:
                        sent_message = await bot.send_voice(chat_id=channel_id, voice=file_id, caption=caption)
                    elif media_type == 'animation' and file_id:
                        sent_message = await bot.send_animation(chat_id=channel_id, animation=file_id, caption=caption)
                    elif media_type == 'sticker' and file_id:
                        sent_message = await bot.send_sticker(chat_id=channel_id, sticker=file_id)
                    elif text:
                        sent_message = await bot.send_message(chat_id=channel_id, text=text)
                    else:
                        raise copy_err

                # Pin if requested
                if should_pin and sent_message:
                    try:
                        await bot.pin_chat_message(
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

                await asyncio.sleep(0.4)

            except Exception as ch_err:
                failed_broadcasts += 1
                broadcast_results[channel_id] = {
                    'name': channel_name,
                    'status': 'failed',
                    'reason': str(ch_err)[:50]
                }

        # Calculate delete_at if auto_del_seconds was set
        delete_at = (datetime.now() + timedelta(seconds=auto_del_seconds)) if auto_del_seconds else None

        # Save to broadcasts DB
        self.db.save_broadcast(
            broadcast_id=broadcast_id,
            broadcast_results=broadcast_results,
            original_message_id=source_msg_id,
            delete_at=delete_at
        )

        # Mark scheduled broadcast as completed
        self.db.update_scheduled_broadcast_status(schedule_id, 'completed', broadcast_id=broadcast_id)

        # Send completion report to admin chat
        if reply_chat_id:
            try:
                autodel_info = f"\n🗑️ <b>Auto-Delete:</b> in {format_duration(auto_del_seconds)} ({delete_at.strftime('%I:%M %p')})" if auto_del_seconds else ""
                report = (
                    f"📢 <b>Scheduled Broadcast Executed!</b>\n\n"
                    f"📊 <b>Results:</b>\n"
                    f"• Total Channels: {len(channels)}\n"
                    f"• ✅ Successful: {successful_broadcasts}\n"
                    f"• ❌ Failed: {failed_broadcasts}"
                    f"{autodel_info}\n\n"
                    f"💾 <b>Broadcast ID:</b> <code>{broadcast_id}</code>\n"
                    f"To delete all copies manually anytime: <code>/del {broadcast_id}</code>"
                )
                await bot.send_message(chat_id=reply_chat_id, text=report, parse_mode='HTML')
            except Exception as notify_err:
                logger.warning(f"Could not notify admin of completed scheduled broadcast: {notify_err}")

    async def execute_auto_delete(self, bot: Bot, broadcast_doc: dict):
        """Execute due auto-delete of a broadcast across all registered channels."""
        broadcast_id = broadcast_doc.get('broadcast_id')
        if not broadcast_id:
            return

        logger.info(f"🗑️ Starting auto-delete timer execution for broadcast: {broadcast_id}")
        ok, msg, succ, fail = await perform_broadcast_delete(bot, self.db, broadcast_id)
        logger.info(f"✅ Auto-delete completed for {broadcast_id}: {succ} deleted, {fail} failed")

    async def check_due_tasks(self, bot: Bot):
        """Scan MongoDB and execute any due scheduled broadcasts and auto-deletes."""
        # 1. Check due scheduled broadcasts
        due_schedules = self.db.get_due_scheduled_broadcasts()
        for sched in due_schedules:
            try:
                # Mark as processing to avoid duplicate execution
                self.db.update_scheduled_broadcast_status(sched['schedule_id'], 'processing')
                await self.execute_scheduled_broadcast(bot, sched)
            except Exception as e:
                logger.error(f"Error executing scheduled broadcast {sched.get('schedule_id')}: {e}")
                self.db.update_scheduled_broadcast_status(sched['schedule_id'], 'failed', error_msg=str(e)[:100])

        # 2. Check due auto-deletes
        due_deletes = self.db.get_due_auto_delete_broadcasts()
        for b_doc in due_deletes:
            try:
                await self.execute_auto_delete(bot, b_doc)
            except Exception as e:
                logger.error(f"Error executing auto-delete for {b_doc.get('broadcast_id')}: {e}")

    async def start_worker(self, bot: Bot):
        """Continuous background worker loop checking every 10 seconds."""
        if self._worker_running:
            return
        self._worker_running = True
        logger.info("🚀 Scheduler & Auto-Delete background worker started")

        while self._worker_running:
            try:
                await self.check_due_tasks(bot)
            except Exception as e:
                logger.error(f"Scheduler worker loop exception: {e}")
            await asyncio.sleep(10)
