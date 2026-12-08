use std::time::Duration;

use chrono::Local;
use tracing::{error, info, warn};

use crate::config::Config;
use crate::db::Database;
use crate::logger::ActivityLogger;
use crate::telegram::{Chat, ChatMemberUpdated, Message, TelegramClient, TelegramError};

fn truncate_chars(s: &str, max_chars: usize) -> String {
    s.chars().take(max_chars).collect()
}

fn classify_health_error(err: &TelegramError) -> (bool, String) {
    match err {
        TelegramError::BadRequest(msg) => {
            let lower = msg.to_lowercase();
            if lower.contains("not enough rights") {
                (
                    false,
                    "Bot doesn't have permission to send/delete messages".to_string(),
                )
            } else if lower.contains("can't send") || lower.contains("cannot send") {
                (
                    false,
                    "Cannot send messages (copyright/spam restriction)".to_string(),
                )
            } else if lower.contains("message to delete not found") {
                (
                    true,
                    "Message sent but already deleted (still active)".to_string(),
                )
            } else if lower.contains("chat not found") {
                (
                    false,
                    "Chat not found (channel deleted or doesn't exist)".to_string(),
                )
            } else {
                (false, format!("BadRequest: {}...", truncate_chars(msg, 50)))
            }
        }
        TelegramError::Forbidden(_) => (false, "Bot was kicked/banned from channel".to_string()),
        other => {
            if other.is_temporary() {
                (
                    true,
                    format!(
                        "Skipped removal (temporary error: {})",
                        truncate_chars(&other.to_string(), 40)
                    ),
                )
            } else {
                (
                    false,
                    format!("Error: {}...", truncate_chars(&other.to_string(), 50)),
                )
            }
        }
    }
}

#[derive(Clone)]
pub struct ChannelRegistration {
    db: Database,
    activity_logger: ActivityLogger,
    config: Config,
}

impl ChannelRegistration {
    pub fn new(db: Database, activity_logger: ActivityLogger, config: Config) -> Self {
        Self {
            db,
            activity_logger,
            config,
        }
    }

    async fn resolve_bot_id(&self, bot: &TelegramClient) -> Result<i64, TelegramError> {
        let id = bot.bot_id();
        if id != 0 {
            return Ok(id);
        }
        let me = bot.get_me().await?;
        Ok(me.id)
    }

    async fn verify_bot_and_user_admin(
        &self,
        bot: &TelegramClient,
        channel_id: i64,
        user_id: i64,
        chat_type: &str,
    ) -> Result<(), String> {
        let bot_id = self
            .resolve_bot_id(bot)
            .await
            .map_err(|e| format!("❌ Could not verify bot status: {}", truncate_chars(&e.to_string(), 50)))?;

        match bot.get_chat_member(channel_id, bot_id).await {
            Ok(bot_member) => {
                if chat_type == "channel" && bot_member.status != "administrator" {
                    return Err("❌ Bot must be an Administrator in this channel first.".to_string());
                }
                if bot_member.status != "administrator" && bot_member.status != "member" {
                    return Err(
                        "❌ Please add the bot to this channel/group as an Admin first.".to_string(),
                    );
                }
            }
            Err(e @ (TelegramError::BadRequest(_) | TelegramError::Forbidden(_))) => {
                return Err(format!(
                    "❌ Bot cannot access this chat. Please add the bot as Admin first. ({})",
                    truncate_chars(&e.to_string(), 40)
                ));
            }
            Err(e) => {
                return Err(format!(
                    "❌ Could not verify bot status: {}",
                    truncate_chars(&e.to_string(), 50)
                ));
            }
        }

        match bot.get_chat_member(channel_id, user_id).await {
            Ok(user_member) => {
                if user_member.status != "administrator" && user_member.status != "creator" {
                    return Err(
                        "❌ Only an Admin or Owner of this channel/group can register it."
                            .to_string(),
                    );
                }
            }
            Err(TelegramError::BadRequest(_) | TelegramError::Forbidden(_)) => {
                return Err(
                    "❌ Could not verify your admin status in this channel/group.".to_string(),
                );
            }
            Err(e) => {
                return Err(format!(
                    "❌ Error verifying your admin status: {}",
                    truncate_chars(&e.to_string(), 50)
                ));
            }
        }

        Ok(())
    }

    pub async fn handle_forwarded_message(&self, bot: &TelegramClient, message: &Message) {
        if message.chat.chat_type != "private" {
            return;
        }
        let Some(user) = &message.from else {
            return;
        };
        if user.is_bot {
            return;
        }

        let mut forward_chat: Option<&Chat> = None;
        let mut is_hidden_forward = false;

        if let Some(origin) = &message.forward_origin {
            if let Some(chat) = origin.chat.as_ref().or(origin.sender_chat.as_ref()) {
                forward_chat = Some(chat);
            } else if origin.sender_user_name.is_some() || origin.origin_type == "hidden_user" {
                is_hidden_forward = true;
            }
        } else if let Some(chat) = &message.forward_from_chat {
            forward_chat = Some(chat);
        } else if message.forward_sender_name.is_some() {
            is_hidden_forward = true;
        } else {
            return;
        }

        if is_hidden_forward {
            let _ = bot
                .send_message_full(
                    message.chat.id,
                    "⚠️ Forward Origin Hidden\n\n\
                     This message was forwarded from a hidden user. Channel information not available.\n\n\
                     Please forward a message directly from your channel.",
                    None,
                    None,
                    None,
                    false,
                    Some(message.message_id),
                )
                .await;
            return;
        }

        let Some(fc) = forward_chat else {
            return;
        };

        if matches!(fc.chat_type.as_str(), "channel" | "supergroup" | "group") {
            let channel_id = fc.id;
            let channel_name = fc.title.as_deref();
            let channel_username = fc.username.as_deref();
            let chat_type = fc.chat_type.as_str();

            if let Err(err_msg) = self
                .verify_bot_and_user_admin(bot, channel_id, user.id, chat_type)
                .await
            {
                let _ = bot
                    .send_message_full(
                        message.chat.id,
                        &err_msg,
                        None,
                        None,
                        None,
                        false,
                        Some(message.message_id),
                    )
                    .await;
                return;
            }

            let (is_new, status_message) = self
                .db
                .register_channel(user.id, channel_id, channel_name, channel_username)
                .await;

            let mut member_count = 0_i64;
            let member_info = match bot.get_chat_member_count(channel_id).await {
                Ok(cnt) => {
                    self.db
                        .update_channel_member_count(user.id, &channel_id.to_string(), cnt)
                        .await;
                    member_count = cnt;
                    format!("\n👥 Current Members: {cnt}")
                }
                Err(e) => {
                    warn!("Could not get member count for {channel_id}: {e}");
                    "\n⚠️ Member count unavailable".to_string()
                }
            };

            let type_label = if chat_type == "group" || chat_type == "supergroup" {
                "Group"
            } else {
                "Channel"
            };
            let display_name = channel_name.unwrap_or("Unknown");
            let uname_display = channel_username
                .filter(|u| !u.is_empty())
                .map(|u| format!("@{u}"))
                .unwrap_or_else(|| "None".to_string());

            let response = if is_new {
                format!(
                    "🎉 {type_label} Registered Successfully!\n\n\
                     📋 {type_label} Details:\n\
                     • Name: {display_name}\n\
                     • ID: {channel_id}\n\
                     • Username: {uname_display}{member_info}\n\n\
                     ✅ Added to YOUR channel list! Use /broadcast to send and /del to delete."
                )
            } else {
                format!(
                    "📊 {type_label} Activity Updated!\n\n\
                     📋 {type_label}: {display_name}{member_info}\n\
                     🔄 Status: {status_message}"
                )
            };

            if let Err(e) = bot
                .send_message_full(
                    message.chat.id,
                    &response,
                    None,
                    None,
                    None,
                    false,
                    Some(message.message_id),
                )
                .await
            {
                error!("Failed to reply on forwarded registration: {e}");
            }

            info!(
                "User {} registered {chat_type} via forward: {channel_id}",
                user.id
            );

            self.activity_logger
                .log_channel_registration(
                    bot,
                    &channel_id.to_string(),
                    display_name,
                    is_new,
                    Some(user.id),
                    user.username.as_deref(),
                    channel_username,
                    member_count,
                    Some("Forwarded Message"),
                )
                .await;
        } else if fc.chat_type == "private" {
            let _ = bot
                .send_message_full(
                    message.chat.id,
                    "⚠️ Only Channels & Groups Supported\n\n\
                     This bot registers Telegram Channels and Groups, not Private Chats.\n\n\
                     Please forward a message from your Channel or Group.",
                    None,
                    None,
                    None,
                    false,
                    Some(message.message_id),
                )
                .await;
        }
    }

    pub async fn handle_bot_added_to_channel(
        &self,
        bot: &TelegramClient,
        chat_member: &ChatMemberUpdated,
    ) {
        let chat = &chat_member.chat;
        if !matches!(chat.chat_type.as_str(), "channel" | "supergroup" | "group") {
            return;
        }

        let new_status = chat_member.new_chat_member.status.as_str();
        if matches!(new_status, "administrator" | "member") {
            let from_user = &chat_member.from;
            if from_user.is_bot {
                return;
            }

            let channel_id = chat.id;
            let channel_name = chat.title.as_deref();
            let channel_username = chat.username.as_deref();

            if matches!(chat.chat_type.as_str(), "group" | "supergroup") {
                match bot.get_chat_member(channel_id, from_user.id).await {
                    Ok(adder) => {
                        if adder.status != "administrator" && adder.status != "creator" {
                            info!(
                                "Non-admin {} added bot to group {channel_id}; skipping auto-register",
                                from_user.id
                            );
                            return;
                        }
                    }
                    Err(e) => {
                        warn!("Could not check adder status in group {channel_id}: {e}");
                        return;
                    }
                }
            }

            let (is_new, status_message) = self
                .db
                .register_channel(from_user.id, channel_id, channel_name, channel_username)
                .await;

            let mut member_count = 0_i64;
            let member_info = match bot.get_chat_member_count(channel_id).await {
                Ok(cnt) => {
                    self.db
                        .update_channel_member_count(from_user.id, &channel_id.to_string(), cnt)
                        .await;
                    member_count = cnt;
                    format!("\n👥 Current Members: {cnt}")
                }
                Err(e) => {
                    warn!("Could not get member count for {channel_id}: {e}");
                    "\n⚠️ Member count unavailable".to_string()
                }
            };

            let display_name = channel_name.unwrap_or("Unknown Channel");
            info!(
                "User {} added bot to channel: {channel_id} - {display_name}",
                from_user.id
            );

            let confirmation_msg = if is_new {
                format!(
                    "✅ {display_name} is now registered under your account!{member_info}\n\n\
                     Use /broadcast (reply to a message) to send to your channels and /del to delete."
                )
            } else {
                format!(
                    "✅ {display_name} is already registered in your list.{member_info}\n\n\
                     Status: {status_message}"
                )
            };

            if let Err(e) = bot
                .send_message(from_user.id, &confirmation_msg, None, false)
                .await
            {
                warn!(
                    "Could not send confirmation message to {}: {e}",
                    from_user.id
                );
            }

            self.activity_logger
                .log_channel_registration(
                    bot,
                    &channel_id.to_string(),
                    channel_name.unwrap_or("Unknown"),
                    is_new,
                    Some(from_user.id),
                    from_user.username.as_deref(),
                    channel_username,
                    member_count,
                    Some("Bot Added as Admin"),
                )
                .await;
        } else if matches!(new_status, "kicked" | "left") {
            let channel_id = chat.id;
            let channel_name = chat.title.as_deref().unwrap_or("Unknown");
            info!("Bot removed from channel: {channel_id} - {channel_name}");
            self.db
                .remove_channel_everywhere(&channel_id.to_string())
                .await;
        }
    }

    pub async fn perform_health_check(
        &self,
        bot: &TelegramClient,
        channel_id: i64,
        _channel_name: &str,
    ) -> (bool, String) {
        let health_message = match bot
            .send_message(
                channel_id,
                "🔄 Bot health check... (This message will auto-delete)",
                None,
                true,
            )
            .await
        {
            Ok(msg) => msg,
            Err(e) => return classify_health_error(&e),
        };

        tokio::time::sleep(Duration::from_millis(500)).await;

        match bot
            .delete_message(channel_id, health_message.message_id)
            .await
        {
            Ok(_) => (
                true,
                "Health check passed - Message sent and deleted successfully".to_string(),
            ),
            Err(e) => classify_health_error(&e),
        }
    }

    pub async fn update_channel_list(&self, bot: &TelegramClient, msg: &Message) {
        let Some(user) = &msg.from else {
            let _ = bot
                .send_message_full(
                    msg.chat.id,
                    "❌ Please run this command from your account.",
                    None,
                    None,
                    None,
                    false,
                    Some(msg.message_id),
                )
                .await;
            return;
        };

        let user_id = user.id;
        let is_master = self.config.is_master(user_id);
        info!("User {user_id} initiated channel list update with health check (master={is_master})");

        let progress_msg = match bot
            .send_message_full(
                msg.chat.id,
                "🔄 Starting channel health check...\n\nChecking registered channels...",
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
                error!("Could not send progress message in /update: {e}");
                return;
            }
        };

        let all_channels = if is_master {
            self.db.get_all_channels_global().await
        } else {
            self.db.get_all_channels(user_id).await
        };

        let total_channels = all_channels.len();
        if total_channels == 0 {
            let _ = bot
                .edit_message_text(
                    msg.chat.id,
                    progress_msg.message_id,
                    "❌ You have no registered channels yet.",
                    None,
                    None,
                )
                .await;
            return;
        }

        let bot_id = match self.resolve_bot_id(bot).await {
            Ok(id) => id,
            Err(e) => {
                let _ = bot
                    .edit_message_text(
                        msg.chat.id,
                        progress_msg.message_id,
                        &format!(
                            "❌ Error during health check: {}",
                            truncate_chars(&e.to_string(), 200)
                        ),
                        None,
                        None,
                    )
                    .await;
                return;
            }
        };

        let _ = bot
            .edit_message_text(
                msg.chat.id,
                progress_msg.message_id,
                &format!(
                    "🔄 Performing health checks...\n\n0/{total_channels} checked\n✅ Active: 0\n❌ Removed: 0"
                ),
                None,
                None,
            )
            .await;

        struct ActiveInfo {
            name: String,
            username: String,
        }
        struct RemovedInfo {
            name: String,
            reason: String,
        }

        let mut removed_count = 0_usize;
        let mut active_count = 0_usize;
        let mut errors: Vec<String> = Vec::new();
        let mut removed_channels: Vec<RemovedInfo> = Vec::new();
        let mut active_channels: Vec<ActiveInfo> = Vec::new();

        for (index, channel) in all_channels.iter().enumerate() {
            let target_owner_id = channel.owner_id.unwrap_or(user_id);
            let channel_name = if channel.channel_name.is_empty() {
                "Unknown Channel".to_string()
            } else {
                channel.channel_name.clone()
            };
            let channel_username = channel.channel_username.clone();

            let Ok(cid) = channel.channel_id.parse::<i64>() else {
                errors.push(format!("{channel_name}: invalid channel_id"));
                continue;
            };

            // 1. Check bot membership
            match bot.get_chat_member(cid, bot_id).await {
                Ok(bot_member) => {
                    if bot_member.status != "administrator" && bot_member.status != "member" {
                        self.db
                            .remove_channel(target_owner_id, &channel.channel_id)
                            .await;
                        removed_count += 1;
                        removed_channels.push(RemovedInfo {
                            name: channel_name,
                            reason: format!("Bot not in channel (Status: {})", bot_member.status),
                        });
                        continue;
                    }
                }
                Err(e @ (TelegramError::BadRequest(_) | TelegramError::Forbidden(_))) => {
                    self.db
                        .remove_channel(target_owner_id, &channel.channel_id)
                        .await;
                    removed_count += 1;
                    removed_channels.push(RemovedInfo {
                        name: channel_name,
                        reason: format!(
                            "Bot not in channel: {}...",
                            truncate_chars(&e.to_string(), 50)
                        ),
                    });
                    continue;
                }
                Err(e) => {
                    errors.push(format!(
                        "{channel_name}: {}",
                        truncate_chars(&e.to_string(), 100)
                    ));
                    error!(
                        "Error checking bot membership for {} (user {user_id}): {e}",
                        channel.channel_id
                    );
                    continue;
                }
            }

            // 2. Check that the channel's registered owner is still admin/creator
            match bot.get_chat_member(cid, target_owner_id).await {
                Ok(owner_member) => {
                    if owner_member.status != "administrator" && owner_member.status != "creator" {
                        self.db
                            .remove_channel(target_owner_id, &channel.channel_id)
                            .await;
                        removed_count += 1;
                        removed_channels.push(RemovedInfo {
                            name: channel_name,
                            reason: "Registered owner is no longer an admin in this channel"
                                .to_string(),
                        });
                        continue;
                    }
                }
                Err(TelegramError::BadRequest(_) | TelegramError::Forbidden(_)) => {
                    self.db
                        .remove_channel(target_owner_id, &channel.channel_id)
                        .await;
                    removed_count += 1;
                    removed_channels.push(RemovedInfo {
                        name: channel_name,
                        reason: "Could not verify owner admin status".to_string(),
                    });
                    continue;
                }
                Err(e) => {
                    errors.push(format!(
                        "{channel_name}: {}",
                        truncate_chars(&e.to_string(), 100)
                    ));
                    error!(
                        "Error checking owner status for {} (user {user_id}): {e}",
                        channel.channel_id
                    );
                    continue;
                }
            }

            // 3. Send & delete test message health check
            let (is_healthy, health_result) =
                self.perform_health_check(bot, cid, &channel_name).await;

            if is_healthy {
                active_count += 1;
                active_channels.push(ActiveInfo {
                    name: channel_name,
                    username: channel_username,
                });
                if let Ok(member_count) = bot.get_chat_member_count(cid).await {
                    self.db
                        .update_channel_member_count(
                            target_owner_id,
                            &channel.channel_id,
                            member_count,
                        )
                        .await;
                }
            } else {
                self.db
                    .remove_channel(target_owner_id, &channel.channel_id)
                    .await;
                removed_count += 1;
                removed_channels.push(RemovedInfo {
                    name: channel_name,
                    reason: format!("Health check failed: {health_result}"),
                });
            }

            tokio::time::sleep(Duration::from_secs(1)).await;

            if (index + 1) % 3 == 0 || (index + 1) == total_channels {
                let _ = bot
                    .edit_message_text(
                        msg.chat.id,
                        progress_msg.message_id,
                        &format!(
                            "🔄 Performing health checks...\n\n\
                             {}/{total_channels} checked\n\
                             ✅ Active: {active_count}\n\
                             ❌ Removed: {removed_count}",
                            index + 1
                        ),
                        None,
                        None,
                    )
                    .await;
            }
        }

        let mut result_message = format!(
            "✅ Channel Health Check Complete!\n\n\
             📊 Results:\n\
             • Total Channels Checked: {total_channels}\n\
             • ✅ Active Channels: {active_count}\n\
             • ❌ Removed Channels: {removed_count}\n"
        );

        if !active_channels.is_empty() {
            result_message.push_str(&format!("\n✅ Active Channels ({active_count}):\n"));
            for (i, ch) in active_channels.iter().take(5).enumerate() {
                let name = if ch.name.is_empty() { "Unknown" } else { &ch.name };
                let username = if !ch.username.is_empty() && ch.username != "None" {
                    format!("@{}", ch.username)
                } else {
                    "No Username".to_string()
                };
                result_message.push_str(&format!("{}. {name} ({username})\n", i + 1));
            }
            if active_channels.len() > 5 {
                result_message.push_str(&format!(
                    "• ... and {} more active channels\n",
                    active_channels.len() - 5
                ));
            }
        }

        if !removed_channels.is_empty() {
            result_message.push_str(&format!("\n🗑️ Removed Channels ({removed_count}):\n"));
            for (i, ch) in removed_channels.iter().take(8).enumerate() {
                let name = if ch.name.is_empty() { "Unknown" } else { &ch.name };
                result_message.push_str(&format!("{}. {name}\n   📝 {}\n", i + 1, ch.reason));
            }
            if removed_channels.len() > 8 {
                result_message.push_str(&format!(
                    "• ... and {} more channels\n",
                    removed_channels.len() - 8
                ));
            }
        }

        if !errors.is_empty() {
            result_message.push_str(&format!("\n⚠️ Errors encountered: {}", errors.len()));
            for err in errors.iter().take(3) {
                result_message.push_str(&format!("\n• {err}"));
            }
        }

        result_message.push_str(&format!(
            "\n\n⏰ Check completed at: {}",
            Local::now().format("%Y-%m-%d %H:%M:%S")
        ));

        let _ = bot
            .edit_message_text(
                msg.chat.id,
                progress_msg.message_id,
                &result_message,
                None,
                None,
            )
            .await;
    }
}
