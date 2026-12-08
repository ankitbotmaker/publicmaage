use std::collections::HashMap;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, OnceLock};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use chrono::{Local, Utc};
use regex::Regex;
use tracing::{error, info, warn};

use crate::config::Config;
use crate::db::{BroadcastChannelResult, Database};
use crate::logger::html_escape;
use crate::telegram::{Message, TelegramClient, TelegramError};

fn duration_regex() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| {
        Regex::new(
            r"(\d+)\s*(days|day|d|hours|hour|hrs|hr|h|minutes|minute|mins|min|m|seconds|second|secs|sec|s)",
        )
        .expect("Invalid duration regex")
    })
}

fn truncate_chars(s: &str, max_chars: usize) -> String {
    s.chars().take(max_chars).collect()
}

/// Parse a duration string into total seconds.
/// Supports: `30s`, `10m`, `2h`, `1d`, `1h30m`, `45mins`, etc.
/// Plain digits are treated as minutes (e.g. `"10"` -> 600s).
pub fn parse_duration(s: &str) -> Option<i64> {
    let trimmed = s.trim().to_lowercase();
    if trimmed.is_empty() {
        return None;
    }

    let re = duration_regex();
    let mut matched = false;
    let mut total_sec: i64 = 0;

    for caps in re.captures_iter(&trimmed) {
        matched = true;
        let val: i64 = caps.get(1)?.as_str().parse().ok()?;
        let unit = caps.get(2)?.as_str();
        let mult: i64 = if unit.starts_with('d') {
            86400
        } else if unit.starts_with('h') {
            3600
        } else if unit.starts_with('m') {
            60
        } else {
            1
        };
        total_sec = total_sec.checked_add(val.checked_mul(mult)?)?;
    }

    if matched {
        return if total_sec > 0 { Some(total_sec) } else { None };
    }

    if trimmed.bytes().all(|b| b.is_ascii_digit()) {
        let val: i64 = trimmed.parse::<i64>().ok()?.checked_mul(60)?;
        return if val > 0 { Some(val) } else { None };
    }

    None
}

/// Format seconds into readable string (e.g. `"1h 30m"`, `"45m"`, `"1d"`).
pub fn format_duration(seconds: i64) -> String {
    if seconds <= 0 {
        return "0s".to_string();
    }
    let days = seconds / 86400;
    let hours = (seconds % 86400) / 3600;
    let minutes = (seconds % 3600) / 60;
    let secs = seconds % 60;

    let mut parts = Vec::new();
    if days > 0 {
        parts.push(format!("{days}d"));
    }
    if hours > 0 {
        parts.push(format!("{hours}h"));
    }
    if minutes > 0 {
        parts.push(format!("{minutes}m"));
    }
    if secs > 0 && parts.is_empty() {
        parts.push(format!("{secs}s"));
    }
    if parts.is_empty() {
        "0s".to_string()
    } else {
        parts.join(" ")
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct BroadcastFlags {
    pub should_pin: bool,
    pub silent_pin: bool,
    pub del_flag_used: bool,
    pub del_arg_raw: Option<String>,
    pub auto_delete_seconds: Option<i64>,
}

pub fn parse_broadcast_flags(args: &[String]) -> BroadcastFlags {
    let lower_args: Vec<String> = args.iter().map(|a| a.to_lowercase()).collect();
    let should_pin = lower_args
        .iter()
        .any(|a| matches!(a.as_str(), "-pin" | "pin" | "--pin"));
    let silent_pin = lower_args
        .iter()
        .any(|a| matches!(a.as_str(), "-silent" | "silent" | "--silent"));

    let mut del_flag_used = false;
    let mut del_arg_raw: Option<String> = None;
    let mut auto_delete_seconds: Option<i64> = None;

    for (i, arg) in lower_args.iter().enumerate() {
        if matches!(arg.as_str(), "-del" | "--del" | "-timer" | "--timer") {
            del_flag_used = true;
            if let Some(next_val) = lower_args.get(i + 1) {
                del_arg_raw = Some(next_val.clone());
                auto_delete_seconds = parse_duration(next_val);
            }
            break;
        } else if ["-del=", "--del=", "-timer=", "--timer="]
            .iter()
            .any(|p| arg.starts_with(p))
        {
            del_flag_used = true;
            if let Some((_, val)) = arg.split_once('=') {
                del_arg_raw = Some(val.to_string());
                auto_delete_seconds = parse_duration(val);
            }
            break;
        }
    }

    BroadcastFlags {
        should_pin,
        silent_pin,
        del_flag_used,
        del_arg_raw,
        auto_delete_seconds,
    }
}

fn extract_message_ids(data: &BroadcastChannelResult) -> Vec<i64> {
    if let Some(ref mids) = data.message_ids {
        if !mids.is_empty() {
            return mids.clone();
        }
    }
    if let Some(mid) = data.message_id {
        vec![mid]
    } else {
        Vec::new()
    }
}

/// Delete all messages belonging to a `broadcast_id` (scoped to `owner_id` if given).
#[allow(clippy::manual_is_multiple_of)]
pub async fn perform_broadcast_delete(
    bot: &TelegramClient,
    db: &Database,
    broadcast_id: &str,
    owner_id: Option<i64>,
    status_message: Option<(i64, i64)>,
    mut failed_details: Option<&mut Vec<String>>,
) -> (bool, String, usize, usize) {
    let Some(broadcast_results) = db.get_broadcast(broadcast_id, owner_id).await else {
        return (
            false,
            "Broadcast ID not found or you don't have permission to delete it.".to_string(),
            0,
            0,
        );
    };

    let mut total_target_messages = 0_usize;
    for channel_data in broadcast_results.values() {
        if channel_data.status == "success" {
            total_target_messages += extract_message_ids(channel_data).len();
        }
    }

    let mut successful_deletes = 0_usize;
    let mut failed_items: Vec<(String, String, i64, String)> = Vec::new();

    for (channel_id_str, channel_data) in &broadcast_results {
        if channel_data.status != "success" {
            continue;
        }
        let channel_name = if channel_data.name.is_empty() {
            channel_id_str.clone()
        } else {
            channel_data.name.clone()
        };
        let msg_ids = extract_message_ids(channel_data);
        let parsed_cid = channel_id_str.parse::<i64>();

        for mid in msg_ids {
            match &parsed_cid {
                Ok(cid) => match bot.delete_message(*cid, mid).await {
                    Ok(_) => {
                        successful_deletes += 1;
                    }
                    Err(e) => {
                        let err_str = e.to_string();
                        warn!("Delete error in {channel_id_str} (msg {mid}): {err_str}");
                        failed_items.push((
                            channel_id_str.clone(),
                            channel_name.clone(),
                            mid,
                            err_str,
                        ));
                    }
                },
                Err(e) => {
                    let err_str = format!("Invalid channel_id: {e}");
                    warn!("Delete error in {channel_id_str} (msg {mid}): {err_str}");
                    failed_items.push((
                        channel_id_str.clone(),
                        channel_name.clone(),
                        mid,
                        err_str,
                    ));
                }
            }

            let processed = successful_deletes + failed_items.len();
            if let Some((status_chat_id, status_msg_id)) = status_message {
                if processed % 5 == 0 {
                    let _ = bot
                        .edit_message_text(
                            status_chat_id,
                            status_msg_id,
                            &format!(
                                "🔄 Deleting...\n\
                                 ✅ Successful: {successful_deletes}\n\
                                 ❌ Failed: {}\n\
                                 📊 Progress: {processed}/{total_target_messages}",
                                failed_items.len()
                            ),
                            None,
                            None,
                        )
                        .await;
                }
            }

            tokio::time::sleep(Duration::from_millis(150)).await;
        }
    }

    let failed_deletes = failed_items.len();
    if let Some(ref mut details) = failed_details {
        for (_, cname, _, err) in &failed_items {
            details.push(format!("{cname} - {}", truncate_chars(err, 60)));
        }
    }

    let all_not_found = !failed_items.is_empty()
        && failed_items
            .iter()
            .all(|(_, _, _, err)| err.to_lowercase().contains("not found"));

    if successful_deletes > 0 || all_not_found || failed_items.is_empty() {
        db.delete_broadcast(broadcast_id, owner_id).await;
    }

    (
        true,
        "Deletion completed.".to_string(),
        successful_deletes,
        failed_deletes,
    )
}

#[derive(Clone)]
pub struct BroadcastManager {
    db: Database,
    config: Config,
    worker_running: Arc<AtomicBool>,
}

impl BroadcastManager {
    pub fn new(db: Database, config: Config) -> Self {
        Self {
            db,
            config,
            worker_running: Arc::new(AtomicBool::new(false)),
        }
    }

    async fn send_fallback(
        &self,
        bot: &TelegramClient,
        channel_id: i64,
        msg: &Message,
    ) -> Result<Option<i64>, TelegramError> {
        let rm = msg.reply_markup.as_ref();
        let cap = msg.caption.as_deref();
        let cap_ent = msg.caption_entities.as_deref();

        if let Some(ref text) = msg.text {
            let sent = bot
                .send_message_full(
                    channel_id,
                    text,
                    None,
                    msg.entities.as_deref(),
                    rm,
                    false,
                    None,
                )
                .await?;
            return Ok(Some(sent.message_id));
        }
        if let Some(ref photos) = msg.photo {
            if let Some(largest) = photos.last() {
                let sent = bot
                    .send_photo(channel_id, &largest.file_id, cap, cap_ent, rm, None)
                    .await?;
                return Ok(Some(sent.message_id));
            }
        }
        if let Some(ref video) = msg.video {
            let sent = bot
                .send_video(channel_id, &video.file_id, cap, cap_ent, rm, None)
                .await?;
            return Ok(Some(sent.message_id));
        }
        if let Some(ref doc) = msg.document {
            let sent = bot
                .send_document(channel_id, &doc.file_id, cap, cap_ent, rm, None)
                .await?;
            return Ok(Some(sent.message_id));
        }
        if let Some(ref voice) = msg.voice {
            let sent = bot
                .send_voice(channel_id, &voice.file_id, cap, cap_ent, rm, None)
                .await?;
            return Ok(Some(sent.message_id));
        }
        if let Some(ref audio) = msg.audio {
            let sent = bot
                .send_audio(channel_id, &audio.file_id, cap, cap_ent, rm, None)
                .await?;
            return Ok(Some(sent.message_id));
        }
        if let Some(ref anim) = msg.animation {
            let sent = bot
                .send_animation(channel_id, &anim.file_id, cap, cap_ent, rm, None)
                .await?;
            return Ok(Some(sent.message_id));
        }
        if let Some(ref sticker) = msg.sticker {
            let sent = bot.send_sticker(channel_id, &sticker.file_id).await?;
            return Ok(Some(sent.message_id));
        }
        if let Some(caption) = cap {
            let sent = bot
                .send_message_full(channel_id, caption, None, cap_ent, rm, false, None)
                .await?;
            return Ok(Some(sent.message_id));
        }
        Ok(None)
    }

    #[allow(clippy::manual_is_multiple_of)]
    pub async fn broadcast_message(
        &self,
        bot: &TelegramClient,
        msg: &Message,
        args: &[String],
    ) {
        let Some(user) = &msg.from else {
            let _ = bot
                .send_message_full(
                    msg.chat.id,
                    "❌ Please send /broadcast from your personal account (in bot DM).",
                    None,
                    None,
                    None,
                    false,
                    Some(msg.message_id),
                )
                .await;
            return;
        };

        let Some(ref message_to_broadcast) = msg.reply_to_message else {
            let _ = bot
                .send_message_full(
                    msg.chat.id,
                    "📢 <b>Broadcast Usage:</b>\n\n\
                     Reply to a message with <code>/broadcast</code> to send it to <b>your</b> registered channels.\n\n\
                     <b>Options:</b>\n\
                     • <code>/broadcast</code> - Normal broadcast to your channels\n\
                     • <code>/broadcast -pin</code> - Broadcast and pin the message\n\
                     • <code>/broadcast -pin -silent</code> - Broadcast and pin silently\n\
                     • <code>/broadcast -del 1h</code> - Broadcast &amp; auto-delete after timer (e.g. 30m, 1h, 2d)\n\
                     • <code>/broadcast -pin -del 2h</code> - Broadcast, pin &amp; auto-delete after 2 hours\n\n\
                     <b>Note:</b> Supports all media types, buttons, animations, stickers, and text formatting.",
                    Some("HTML"),
                    None,
                    None,
                    false,
                    Some(msg.message_id),
                )
                .await;
            return;
        };

        let flags = parse_broadcast_flags(args);
        if flags.del_flag_used && flags.auto_delete_seconds.is_none() {
            let invalid_part = match flags.del_arg_raw.as_deref().filter(|s| !s.is_empty()) {
                Some(raw) => format!(": <code>{}</code>", html_escape(raw)),
                None => String::new(),
            };
            let _ = bot
                .send_message_full(
                    msg.chat.id,
                    &format!(
                        "❌ Invalid or missing auto-delete duration{invalid_part}.\n\n\
                         Use a valid duration like: <code>30m</code>, <code>1h</code>, <code>2d</code>\n\
                         Example: <code>/broadcast -del 1h</code>"
                    ),
                    Some("HTML"),
                    None,
                    None,
                    false,
                    Some(msg.message_id),
                )
                .await;
            return;
        }

        let is_master = self.config.is_master(user.id);
        let channels = if is_master {
            self.db.get_all_active_channels_global().await
        } else {
            self.db.get_registered_channels(user.id).await
        };

        if channels.is_empty() {
            let _ = bot
                .send_message_full(
                    msg.chat.id,
                    "❌ You have no channels registered yet.\n\n\
                     Add me as Admin to your channel or forward a message from your channel here first!",
                    None,
                    None,
                    None,
                    false,
                    Some(msg.message_id),
                )
                .await;
            return;
        }

        let pin_status_str = if flags.should_pin { " (📌 with Pin)" } else { "" };
        let status_message = match bot
            .send_message_full(
                msg.chat.id,
                &format!("🔄 Starting broadcast{pin_status_str}..."),
                None,
                None,
                None,
                false,
                Some(msg.message_id),
            )
            .await
        {
            Ok(m) => m,
            Err(e) => {
                error!("Failed to send broadcast status message: {e}");
                return;
            }
        };

        let mut successful_broadcasts = 0_usize;
        let mut failed_broadcasts = 0_usize;
        let mut broadcast_results: HashMap<String, BroadcastChannelResult> = HashMap::new();
        let now_ts = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|d| d.as_secs())
            .unwrap_or(0);
        let broadcast_id = format!("broadcast_{}_{now_ts}_{}", user.id, msg.message_id);
        let original_message_id = message_to_broadcast.message_id;

        for channel in &channels {
            let channel_id_str = &channel.channel_id;
            let channel_name = channel.channel_name.clone();

            let Ok(cid) = channel_id_str.parse::<i64>() else {
                failed_broadcasts += 1;
                broadcast_results.insert(
                    channel_id_str.clone(),
                    BroadcastChannelResult {
                        name: channel_name,
                        status: "failed".to_string(),
                        message_id: None,
                        message_ids: None,
                        reason: Some("Unexpected error: invalid channel_id".to_string()),
                    },
                );
                continue;
            };

            let send_outcome: Result<i64, TelegramError> = match bot
                .copy_message(
                    cid,
                    message_to_broadcast.chat.id,
                    message_to_broadcast.message_id,
                    message_to_broadcast.reply_markup.as_ref(),
                )
                .await
            {
                Ok(resp) => Ok(resp.message_id),
                Err(e) if e.is_forbidden() => Err(e),
                Err(copy_err) => {
                    warn!(
                        "copy_message failed for channel {channel_id_str}, using manual fallback: {copy_err}"
                    );
                    match self.send_fallback(bot, cid, message_to_broadcast).await {
                        Ok(Some(mid)) => Ok(mid),
                        Ok(None) => Err(copy_err),
                        Err(fb_err) => Err(fb_err),
                    }
                }
            };

            match send_outcome {
                Ok(sent_mid) => {
                    if flags.should_pin {
                        if let Err(pin_err) = bot
                            .pin_chat_message(cid, sent_mid, flags.silent_pin)
                            .await
                        {
                            warn!("Could not pin message in {channel_id_str}: {pin_err}");
                        }
                    }
                    successful_broadcasts += 1;
                    broadcast_results.insert(
                        channel_id_str.clone(),
                        BroadcastChannelResult {
                            name: channel_name,
                            status: "success".to_string(),
                            message_id: Some(sent_mid),
                            message_ids: None,
                            reason: None,
                        },
                    );
                    tokio::time::sleep(Duration::from_millis(500)).await;
                }
                Err(TelegramError::Forbidden(_)) => {
                    failed_broadcasts += 1;
                    broadcast_results.insert(
                        channel_id_str.clone(),
                        BroadcastChannelResult {
                            name: channel_name,
                            status: "failed".to_string(),
                            message_id: None,
                            message_ids: None,
                            reason: Some("Bot was kicked from channel".to_string()),
                        },
                    );
                }
                Err(TelegramError::BadRequest(desc)) => {
                    failed_broadcasts += 1;
                    broadcast_results.insert(
                        channel_id_str.clone(),
                        BroadcastChannelResult {
                            name: channel_name,
                            status: "failed".to_string(),
                            message_id: None,
                            message_ids: None,
                            reason: Some(format!("BadRequest: {}", truncate_chars(&desc, 50))),
                        },
                    );
                }
                Err(other) => {
                    failed_broadcasts += 1;
                    broadcast_results.insert(
                        channel_id_str.clone(),
                        BroadcastChannelResult {
                            name: channel_name,
                            status: "failed".to_string(),
                            message_id: None,
                            message_ids: None,
                            reason: Some(format!(
                                "Unexpected error: {}",
                                truncate_chars(&other.to_string(), 50)
                            )),
                        },
                    );
                }
            }

            let processed = successful_broadcasts + failed_broadcasts;
            if processed % 5 == 0 {
                let _ = bot
                    .edit_message_text(
                        msg.chat.id,
                        status_message.message_id,
                        &format!(
                            "🔄 Broadcasting{pin_status_str}...\n\
                             ✅ Successful: {successful_broadcasts}\n\
                             ❌ Failed: {failed_broadcasts}\n\
                             📊 Progress: {processed}/{}",
                            channels.len()
                        ),
                        None,
                        None,
                    )
                    .await;
            }
        }

        let delete_at = flags
            .auto_delete_seconds
            .map(|secs| Utc::now() + chrono::Duration::seconds(secs));

        self.db
            .save_broadcast(
                Some(user.id),
                &broadcast_id,
                &broadcast_results,
                Some(original_message_id),
                Some(status_message.message_id),
                Some(msg.chat.id),
                delete_at,
            )
            .await;

        let pin_info = if flags.should_pin {
            "\n📌 Pinned: Yes"
        } else {
            ""
        };
        let auto_del_info = match flags.auto_delete_seconds {
            Some(secs) => {
                let local_del = Local::now() + chrono::Duration::seconds(secs);
                format!(
                    "\n🗑️ Auto-Delete: Set for {} (at {})",
                    format_duration(secs),
                    local_del.format("%I:%M %p")
                )
            }
            None => String::new(),
        };

        let mut result_message = format!(
            "📢 <b>Broadcast Completed</b>\n\n\
             📊 <b>Results:</b>\n\
             • Your Channels: {}\n\
             • ✅ Successful: {successful_broadcasts}\n\
             • ❌ Failed: {failed_broadcasts}{pin_info}{auto_del_info}\n\n\
             💾 <b>Broadcast ID:</b> <code>{broadcast_id}</code>\n\n\
             To delete this broadcast from your channels manually, use:\n\
             • <code>/del {broadcast_id}</code> - Using broadcast ID\n\
             • Or reply to the original/status message with <code>/del</code>",
            channels.len()
        );

        let failed_channels: Vec<&BroadcastChannelResult> = broadcast_results
            .values()
            .filter(|r| r.status == "failed")
            .collect();
        if !failed_channels.is_empty() {
            result_message.push_str("\n\n❌ <b>Failed Channels:</b>\n");
            for (i, failed) in failed_channels.iter().take(5).enumerate() {
                let name = if failed.name.is_empty() {
                    "Unknown"
                } else {
                    &failed.name
                };
                let reason = failed.reason.as_deref().unwrap_or("Unknown error");
                result_message.push_str(&format!(
                    "{}. {} - {}\n",
                    i + 1,
                    html_escape(name),
                    html_escape(reason)
                ));
            }
            if failed_channels.len() > 5 {
                result_message.push_str(&format!("... and {} more", failed_channels.len() - 5));
            }
        }

        if let Err(edit_err) = bot
            .edit_message_text(
                msg.chat.id,
                status_message.message_id,
                &result_message,
                Some("HTML"),
                None,
            )
            .await
        {
            warn!("Could not edit status message with broadcast completion: {edit_err}");
            let _ = bot
                .send_message_full(
                    msg.chat.id,
                    &result_message,
                    Some("HTML"),
                    None,
                    None,
                    false,
                    Some(msg.message_id),
                )
                .await;
        }
    }

    pub async fn delete_broadcast(&self, bot: &TelegramClient, msg: &Message, args: &[String]) {
        let Some(user) = &msg.from else {
            let _ = bot
                .send_message_full(
                    msg.chat.id,
                    "❌ Please send /del from your personal account (in bot DM).",
                    None,
                    None,
                    None,
                    false,
                    Some(msg.message_id),
                )
                .await;
            return;
        };

        let mut broadcast_id: Option<String> = None;
        if let Some(first_arg) = args.first() {
            let trimmed = first_arg.trim();
            if !trimmed.is_empty() {
                broadcast_id = Some(trimmed.to_string());
            }
        } else if let Some(ref replied) = msg.reply_to_message {
            broadcast_id = self
                .db
                .get_broadcast_id_by_message(replied.message_id, user.id, Some(msg.chat.id))
                .await;
        }

        let Some(bid) = broadcast_id else {
            let _ = bot
                .send_message_full(
                    msg.chat.id,
                    "🗑️ <b>Delete Broadcast Usage:</b>\n\n\
                     <b>Option 1:</b> Using Broadcast ID\n\
                     <code>/del &lt;broadcast_id&gt;</code> - Delete your broadcast from your channels\n\n\
                     <b>Option 2:</b> Replying to original or completion message\n\
                     1. Find the original message you broadcasted (or its completion message)\n\
                     2. Reply to that message with <code>/del</code>\n\n\
                     <b>Example:</b>\n\
                     <code>/del broadcast_123456_1700000000_12</code>",
                    Some("HTML"),
                    None,
                    None,
                    false,
                    Some(msg.message_id),
                )
                .await;
            return;
        };

        let status_message = match bot
            .send_message_full(
                msg.chat.id,
                "🔄 Starting deletion...",
                None,
                None,
                None,
                false,
                Some(msg.message_id),
            )
            .await
        {
            Ok(m) => m,
            Err(e) => {
                error!("Failed to send deletion status message: {e}");
                return;
            }
        };

        let is_master = self.config.is_master(user.id);
        let owner_filter = if is_master { None } else { Some(user.id) };
        let mut failed_reasons = Vec::new();

        let (ok, err_msg, successful_deletes, failed_deletes) = perform_broadcast_delete(
            bot,
            &self.db,
            &bid,
            owner_filter,
            Some((msg.chat.id, status_message.message_id)),
            Some(&mut failed_reasons),
        )
        .await;

        if !ok {
            let _ = bot
                .edit_message_text(
                    msg.chat.id,
                    status_message.message_id,
                    &format!("❌ {err_msg}"),
                    None,
                    None,
                )
                .await;
            return;
        }

        let total_target_messages = successful_deletes + failed_deletes;
        let mut result_message = format!(
            "🗑️ <b>Deletion Completed</b>\n\n\
             📊 <b>Results:</b>\n\
             • Total Messages: {total_target_messages}\n\
             • ✅ Successful Deletes: {successful_deletes}\n\
             • ❌ Failed Deletes: {failed_deletes}"
        );

        if !failed_reasons.is_empty() {
            result_message.push_str("\n\n❌ <b>Failed Reasons (Sample):</b>\n");
            for (idx, reason) in failed_reasons.iter().take(5).enumerate() {
                result_message.push_str(&format!("{}. {}\n", idx + 1, html_escape(reason)));
            }
            if failed_reasons.len() > 5 {
                result_message.push_str(&format!("... and {} more\n", failed_reasons.len() - 5));
            }
            if failed_reasons.iter().any(|r| {
                let lower = r.to_lowercase();
                lower.contains("can't be deleted") || lower.contains("not enough rights")
            }) {
                result_message.push_str(
                    "\n💡 Note: Telegram restricts bots from deleting messages older than 48 hours or in channels without 'Delete Messages' permission.",
                );
            }
        }

        if let Err(edit_err) = bot
            .edit_message_text(
                msg.chat.id,
                status_message.message_id,
                &result_message,
                Some("HTML"),
                None,
            )
            .await
        {
            warn!("Could not edit status message with deletion completion: {edit_err}");
            let _ = bot
                .send_message_full(
                    msg.chat.id,
                    &result_message,
                    Some("HTML"),
                    None,
                    None,
                    false,
                    Some(msg.message_id),
                )
                .await;
        }
    }

    pub async fn check_due_auto_deletes(&self, bot: &TelegramClient) {
        let due_deletes = self.db.get_due_auto_delete_broadcasts().await;
        for b_doc in due_deletes {
            let broadcast_id = b_doc.broadcast_id;
            let owner_id = b_doc.owner_id;
            if broadcast_id.is_empty() {
                continue;
            }
            info!(
                "🗑️ Starting auto-delete for broadcast: {broadcast_id} (owner: {:?})",
                owner_id
            );
            let (ok, _, succ, fail) =
                perform_broadcast_delete(bot, &self.db, &broadcast_id, owner_id, None, None).await;

            // If record still remains (e.g. 48h+ limit or kicked), clear delete_at to avoid infinite retries
            if !ok
                || self
                    .db
                    .get_broadcast(&broadcast_id, owner_id)
                    .await
                    .is_some()
            {
                self.db
                    .clear_broadcast_delete_at(&broadcast_id, owner_id)
                    .await;
            }
            info!("✅ Auto-delete completed for {broadcast_id}: {succ} deleted, {fail} failed");
        }
    }

    pub async fn start_auto_delete_worker(self, bot: Arc<TelegramClient>) {
        if self
            .worker_running
            .compare_exchange(false, true, Ordering::SeqCst, Ordering::SeqCst)
            .is_err()
        {
            return;
        }
        info!("🚀 Auto-delete background worker started");

        while self.worker_running.load(Ordering::Relaxed) {
            self.check_due_auto_deletes(&bot).await;
            tokio::time::sleep(Duration::from_secs(10)).await;
        }
    }

    pub fn stop_worker(&self) {
        self.worker_running.store(false, Ordering::SeqCst);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_parse_duration_units_and_combinations() {
        assert_eq!(parse_duration("30s"), Some(30));
        assert_eq!(parse_duration("10m"), Some(600));
        assert_eq!(parse_duration("2h"), Some(7200));
        assert_eq!(parse_duration("1d"), Some(86400));
        assert_eq!(parse_duration("1h30m"), Some(5400));
        assert_eq!(parse_duration("1h 30m 15s"), Some(5415));
        assert_eq!(parse_duration("45mins"), Some(2700));
        assert_eq!(parse_duration("2 days 3 hours"), Some(2 * 86400 + 3 * 3600));
        assert_eq!(parse_duration("10"), Some(600));
        assert_eq!(parse_duration("  2H  "), Some(7200));
    }

    #[test]
    fn test_parse_duration_invalid_and_zero() {
        assert_eq!(parse_duration(""), None);
        assert_eq!(parse_duration("   "), None);
        assert_eq!(parse_duration("0"), None);
        assert_eq!(parse_duration("0s"), None);
        assert_eq!(parse_duration("0m"), None);
        assert_eq!(parse_duration("abc"), None);
        assert_eq!(parse_duration("-pin"), None);
    }

    #[test]
    fn test_format_duration() {
        assert_eq!(format_duration(0), "0s");
        assert_eq!(format_duration(-5), "0s");
        assert_eq!(format_duration(45), "45s");
        assert_eq!(format_duration(60), "1m");
        assert_eq!(format_duration(2700), "45m");
        assert_eq!(format_duration(5400), "1h 30m");
        assert_eq!(format_duration(86400), "1d");
        assert_eq!(format_duration(86400 + 3600 + 60 + 5), "1d 1h 1m");
    }

    #[test]
    fn test_parse_broadcast_flags_variants() {
        let f1 = parse_broadcast_flags(&[
            "-pin".into(),
            "-silent".into(),
            "-del".into(),
            "1h30m".into(),
        ]);
        assert!(f1.should_pin);
        assert!(f1.silent_pin);
        assert!(f1.del_flag_used);
        assert_eq!(f1.del_arg_raw.as_deref(), Some("1h30m"));
        assert_eq!(f1.auto_delete_seconds, Some(5400));

        let f2 = parse_broadcast_flags(&["--PIN".into(), "--timer=2d".into()]);
        assert!(f2.should_pin);
        assert!(!f2.silent_pin);
        assert!(f2.del_flag_used);
        assert_eq!(f2.del_arg_raw.as_deref(), Some("2d"));
        assert_eq!(f2.auto_delete_seconds, Some(172800));

        let f3 = parse_broadcast_flags(&["-del".into()]);
        assert!(f3.del_flag_used);
        assert_eq!(f3.del_arg_raw, None);
        assert_eq!(f3.auto_delete_seconds, None);

        let f4 = parse_broadcast_flags(&["-del".into(), "invalid".into()]);
        assert!(f4.del_flag_used);
        assert_eq!(f4.del_arg_raw.as_deref(), Some("invalid"));
        assert_eq!(f4.auto_delete_seconds, None);

        let f5 = parse_broadcast_flags(&[]);
        assert!(!f5.should_pin);
        assert!(!f5.silent_pin);
        assert!(!f5.del_flag_used);
        assert_eq!(f5.auto_delete_seconds, None);
    }
}
