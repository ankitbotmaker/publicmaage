mod broadcast;
mod config;
mod db;
mod logger;
mod register;
mod telegram;

use std::collections::HashMap;
use std::net::SocketAddr;
use std::sync::Arc;
use std::time::Duration;

use axum::{routing::get, Router};
use serde_json::{json, Value};
use tokio::sync::RwLock;
use tracing::{error, info, warn};
use tracing_subscriber::EnvFilter;

use crate::broadcast::BroadcastManager;
use crate::config::Config;
use crate::db::{ChannelRecord, Database};
use crate::logger::ActivityLogger;
use crate::register::ChannelRegistration;
use crate::telegram::{CallbackQuery, Message, TelegramClient, Update};

#[derive(Debug, Clone)]
pub struct PaginationState {
    pub channels: Vec<ChannelRecord>,
    pub current_page: usize,
}

pub type PaginationMap = Arc<RwLock<HashMap<i64, PaginationState>>>;

#[derive(Clone)]
struct AppState {
    config: Config,
    db: Database,
    bot: Arc<TelegramClient>,
    registration: ChannelRegistration,
    broadcast_manager: BroadcastManager,
    pagination: PaginationMap,
}

pub fn parse_command(text: &str) -> Option<(String, Vec<String>)> {
    let trimmed = text.trim();
    if !trimmed.starts_with('/') {
        return None;
    }
    let mut parts = trimmed.split_whitespace();
    let cmd_token = parts.next()?;
    let cmd_name = cmd_token
        .trim_start_matches('/')
        .split('@')
        .next()?
        .to_lowercase();
    if cmd_name.is_empty() {
        return None;
    }
    let args: Vec<String> = parts.map(String::from).collect();
    Some((cmd_name, args))
}

pub fn clamp_page(requested_page: usize, total_items: usize, per_page: usize) -> (usize, usize) {
    let total_pages = if total_items == 0 || per_page == 0 {
        1
    } else {
        total_items.div_ceil(per_page)
    };
    let current_page = requested_page.min(total_pages - 1);
    (current_page, total_pages)
}

pub fn format_channel_page(
    channels: &[ChannelRecord],
    requested_page: usize,
    show_owner: bool,
) -> (String, Option<Value>) {
    const CHANNELS_PER_PAGE: usize = 10;
    let (current_page, total_pages) = clamp_page(requested_page, channels.len(), CHANNELS_PER_PAGE);
    let start_index = current_page * CHANNELS_PER_PAGE;
    let end_index = (start_index + CHANNELS_PER_PAGE).min(channels.len());
    let page_channels = &channels[start_index..end_index];

    let mut message = format!(
        "📋 Registered Channels (Page {}/{total_pages})\n\n",
        current_page + 1
    );

    for (i, channel) in page_channels.iter().enumerate() {
        let name_display = if channel.channel_name.is_empty() {
            "Unknown"
        } else {
            &channel.channel_name
        };
        let actual_sr_no = start_index + i + 1;
        message.push_str(&format!("{actual_sr_no}. {name_display}\n"));
        message.push_str(&format!("   👥 Members: {}", channel.current_members));
        if show_owner {
            if let Some(oid) = channel.owner_id {
                message.push_str(&format!(" | 👤 Owner: {oid}"));
            }
        }
        message.push_str(&format!("\n   🆔 {}\n\n", channel.channel_id));
    }

    message.push_str(&format!("📊 Total Channels: {}", channels.len()));

    let mut buttons = Vec::new();
    if current_page > 0 {
        buttons.push(json!({
            "text": "⬅️ Previous",
            "callback_data": format!("page_{}", current_page - 1),
        }));
    }
    if current_page + 1 < total_pages {
        buttons.push(json!({
            "text": "Next ➡️",
            "callback_data": format!("page_{}", current_page + 1),
        }));
    }

    let reply_markup = if buttons.is_empty() {
        None
    } else {
        Some(json!({ "inline_keyboard": [buttons] }))
    };

    (message, reply_markup)
}

fn is_forwarded_message(msg: &Message) -> bool {
    msg.forward_origin.is_some()
        || msg.forward_from_chat.is_some()
        || msg.forward_sender_name.is_some()
        || msg.forward_date.is_some()
}

async fn handle_start(bot: &TelegramClient, msg: &Message) {
    let Some(user) = &msg.from else { return; };
    if user.is_bot {
        return;
    }

    let welcome_message = "🤖 *Channel Broadcast & Delete Bot*\n\n\
        Har user apne channels add karke sirf *apne* channels me broadcast aur delete kar sakta hai.\n\n\
        *Kaise use karein:*\n\
        1. Mujhe apne channel me *Admin* banakar add karein\n\
        2. Ya apne channel ka koi post yahan forward karein (aapka channel admin hona zaroori hai)\n\n\
        📋 *Available Commands:*\n\
        • /help - Full usage guide\n\
        • /broadcast - Apne channels me broadcast karein (`-pin`, `-silent`, `-del 1h`)\n\
        • /del - Apna broadcast sabhi channels se delete karein\n\
        • /list - Apne registered channels dekhein\n\
        • /update - Apne channels ka health check karein";

    if let Err(e) = bot
        .send_message_full(
            msg.chat.id,
            welcome_message,
            Some("Markdown"),
            None,
            None,
            false,
            Some(msg.message_id),
        )
        .await
    {
        error!("Error sending /start response: {e}");
    }
}

async fn handle_help(bot: &TelegramClient, msg: &Message) {
    let Some(user) = &msg.from else { return; };
    if user.is_bot {
        return;
    }

    let help_text = "📖 <b>Bot Commands Guide (/help)</b>\n\n\
        <b>📌 Apne Channels Register Karein:</b>\n\
        1. Bot ko apne channel/group me Admin add karein\n\
        2. Ya us channel/group ka koi message bot ko forward karein\n\
        <i>(Sirf wahi channels register honge jahan aap aur bot dono Admin honge)</i>\n\n\
        <b>📣 Broadcast &amp; Delete (Sirf Aapke Channels):</b>\n\
        • <code>/broadcast</code> - Kisi message par reply karke broadcast karein\n\
        • <code>/broadcast -pin</code> - Broadcast &amp; pin message\n\
        • <code>/broadcast -pin -silent</code> - Broadcast &amp; pin silently\n\
        • <code>/broadcast -del 1h</code> - Broadcast &amp; auto-delete after timer (e.g. 30m, 1h, 2d)\n\
        • <code>/broadcast -pin -del 2h</code> - Broadcast, pin &amp; auto-delete\n\
        • <code>/del &lt;broadcast_id&gt;</code> - Apna broadcast delete karein\n\
        • Original/status message par reply karke <code>/del</code> likhein\n\n\
        <b>📢 Apne Channels Manage Karein:</b>\n\
        • <code>/list</code> - Apne registered channels dekhein\n\
        • <code>/update</code> - Apne channels ka health check &amp; cleanup karein\n\n\
        <b>🔒 Privacy:</b> Har user ke channels aur broadcasts alag-alag rehte hain, koi clash nahi hota.";

    if let Err(e) = bot
        .send_message_full(
            msg.chat.id,
            help_text,
            Some("HTML"),
            None,
            None,
            false,
            Some(msg.message_id),
        )
        .await
    {
        error!("Error sending /help response: {e}");
    }
}

async fn handle_list(state: &AppState, msg: &Message) {
    let Some(user) = msg.from.as_ref().filter(|u| !u.is_bot) else {
        let _ = state
            .bot
            .send_message_full(
                msg.chat.id,
                "❌ Please run /list from your personal account (in bot DM).",
                None,
                None,
                None,
                false,
                Some(msg.message_id),
            )
            .await;
        return;
    };

    let is_master = state.config.is_master(user.id);
    let channels = if is_master {
        state.db.get_all_active_channels_global().await
    } else {
        state.db.get_registered_channels(user.id).await
    };

    if channels.is_empty() {
        let _ = state
            .bot
            .send_message_full(
                msg.chat.id,
                "❌ You have no channels registered yet.\n\n\
                 Add me as Admin to your channel or forward a message from your channel here!",
                None,
                None,
                None,
                false,
                Some(msg.message_id),
            )
            .await;
        return;
    }

    let (text, reply_markup) = format_channel_page(&channels, 0, is_master);
    {
        let mut guard = state.pagination.write().await;
        guard.insert(
            user.id,
            PaginationState {
                channels,
                current_page: 0,
            },
        );
    }

    if let Err(e) = state
        .bot
        .send_message_full(
            msg.chat.id,
            &text,
            None,
            None,
            reply_markup.as_ref(),
            false,
            Some(msg.message_id),
        )
        .await
    {
        error!("Error sending /list page: {e}");
    }
}

async fn handle_page_callback(state: &AppState, query: &CallbackQuery) {
    let Some(ref data) = query.data else {
        return;
    };
    let Some(page_str) = data.strip_prefix("page_") else {
        return;
    };

    let Ok(parsed_page) = page_str.parse::<isize>() else {
        error!("Error parsing callback data: {data}");
        let _ = state
            .bot
            .answer_callback_query(&query.id, Some("❌ Error changing page."), false)
            .await;
        return;
    };
    let requested_page = parsed_page.max(0) as usize;
    let uid = query.from.id;
    let is_master = state.config.is_master(uid);

    let channels = {
        let existing = {
            let guard = state.pagination.read().await;
            guard.get(&uid).map(|s| s.channels.clone())
        };
        match existing {
            Some(chs) if !chs.is_empty() => chs,
            _ => {
                if is_master {
                    state.db.get_all_active_channels_global().await
                } else {
                    state.db.get_registered_channels(uid).await
                }
            }
        }
    };

    if channels.is_empty() {
        let _ = state
            .bot
            .answer_callback_query(&query.id, Some("❌ No channels available."), false)
            .await;
        return;
    }

    let (text, reply_markup) = format_channel_page(&channels, requested_page, is_master);
    let (clamped_page, _) = clamp_page(requested_page, channels.len(), 10);

    {
        let mut guard = state.pagination.write().await;
        guard.insert(
            uid,
            PaginationState {
                channels,
                current_page: clamped_page,
            },
        );
    }

    if let Some(ref msg) = query.message {
        match state
            .bot
            .edit_message_text(msg.chat.id, msg.message_id, &text, None, reply_markup.as_ref())
            .await
        {
            Ok(_) => {
                let _ = state.bot.answer_callback_query(&query.id, None, false).await;
            }
            Err(e) => {
                error!("Error editing pagination message: {e}");
                let _ = state
                    .bot
                    .answer_callback_query(&query.id, Some("❌ Error updating page."), false)
                    .await;
            }
        }
    } else {
        let _ = state.bot.answer_callback_query(&query.id, None, false).await;
    }
}

async fn handle_update(state: AppState, update: Update) {
    if let Some(ref mcm) = update.my_chat_member {
        state
            .registration
            .handle_bot_added_to_channel(&state.bot, mcm)
            .await;
    }

    if let Some(ref cq) = update.callback_query {
        handle_page_callback(&state, cq).await;
    }

    if let Some(ref msg) = update.message {
        if msg.chat.chat_type == "private" && is_forwarded_message(msg) {
            if msg.from.as_ref().is_some_and(|u| !u.is_bot) {
                state
                    .registration
                    .handle_forwarded_message(&state.bot, msg)
                    .await;
            }
            return;
        }

        if let Some(ref text) = msg.text {
            if let Some((cmd, args)) = parse_command(text) {
                let is_valid_user = msg.from.as_ref().is_some_and(|u| !u.is_bot);
                match cmd.as_str() {
                    "start" => handle_start(&state.bot, msg).await,
                    "help" => handle_help(&state.bot, msg).await,
                    "list" => handle_list(&state, msg).await,
                    "update" => {
                        if !is_valid_user {
                            let _ = state
                                .bot
                                .send_message_full(
                                    msg.chat.id,
                                    "❌ Please run /update from your personal account (in bot DM).",
                                    None,
                                    None,
                                    None,
                                    false,
                                    Some(msg.message_id),
                                )
                                .await;
                            return;
                        }
                        state
                            .registration
                            .update_channel_list(&state.bot, msg)
                            .await;
                    }
                    "broadcast" => {
                        if !is_valid_user {
                            let _ = state
                                .bot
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
                        }
                        state
                            .broadcast_manager
                            .broadcast_message(&state.bot, msg, &args)
                            .await;
                    }
                    "del" => {
                        if !is_valid_user {
                            let _ = state
                                .bot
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
                        }
                        state
                            .broadcast_manager
                            .delete_broadcast(&state.bot, msg, &args)
                            .await;
                    }
                    _ => {}
                }
            }
        }
    }
}

async fn drop_pending_updates(bot: &TelegramClient, allowed_updates: &[&str]) -> Option<i64> {
    let mut offset: Option<i64> = None;
    loop {
        match bot.get_updates(offset, 0, allowed_updates).await {
            Ok(updates) if updates.is_empty() => break,
            Ok(updates) => {
                if let Some(last) = updates.last() {
                    offset = Some(last.update_id + 1);
                } else {
                    break;
                }
            }
            Err(e) => {
                warn!("Failed to drain pending updates on startup: {e}");
                break;
            }
        }
    }
    offset
}

async fn start_http_server(port: u16) {
    let app = Router::new()
        .route("/", get(|| async { "Bot is running!" }))
        .route("/health", get(|| async { "OK" }));

    let addr = SocketAddr::from(([0, 0, 0, 0], port));
    match tokio::net::TcpListener::bind(addr).await {
        Ok(listener) => {
            info!("✅ HTTP health server started on port {port}");
            if let Err(e) = axum::serve(listener, app).await {
                error!("HTTP health server error: {e}");
            }
        }
        Err(e) => {
            error!("Failed to bind HTTP health server on {addr}: {e}");
        }
    }
}

#[tokio::main]
async fn main() {
    tracing_subscriber::fmt()
        .with_env_filter(
            EnvFilter::try_from_default_env().unwrap_or_else(|_| EnvFilter::new("info")),
        )
        .init();

    let config = Config::from_env();
    tokio::spawn(start_http_server(config.port));

    let max_retries = 3;
    let retry_delay = Duration::from_secs(5);

    for attempt in 1..=max_retries {
        info!("🚀 Starting bot (attempt {attempt}/{max_retries})...");

        let db = match Database::connect(
            &config.database_url,
            config.database_url_unpooled.as_deref(),
        )
        .await
        {
            Ok(db) => db,
            Err(e) => {
                error!("❌ Startup DB error (attempt {attempt}): {e}");
                if attempt < max_retries {
                    info!("🔄 Retrying in {} seconds...", retry_delay.as_secs());
                    tokio::time::sleep(retry_delay).await;
                    continue;
                } else {
                    error!("❌ Failed to start bot after all retries");
                    return;
                }
            }
        };

        let bot = Arc::new(TelegramClient::new(&config.bot_token));
        match bot.get_me().await {
            Ok(me) => {
                info!(
                    "🤖 Logged in as @{} (id={})",
                    me.username.as_deref().unwrap_or("unknown"),
                    me.id
                );
            }
            Err(e) => {
                error!("❌ Startup getMe error (attempt {attempt}): {e}");
                if attempt < max_retries {
                    info!("🔄 Retrying in {} seconds...", retry_delay.as_secs());
                    tokio::time::sleep(retry_delay).await;
                    continue;
                } else {
                    error!("❌ Failed to start bot after all retries");
                    return;
                }
            }
        }

        let activity_logger = ActivityLogger::new(config.log_channel_id);
        if activity_logger.enabled {
            info!(
                "✅ Activity logging enabled for channel: {:?}",
                config.log_channel_id
            );
        } else {
            warn!("⚠️ Activity logging disabled - LOG_CHANNEL_ID not set");
        }

        if let Err(e) = bot.delete_my_commands().await {
            error!("❌ Error removing Telegram Menu commands: {e}");
        } else {
            if let Err(e) = bot.set_chat_menu_button_default().await {
                warn!("Could not reset menu button: {e}");
            }
            info!("✅ Telegram Menu button removed successfully");
        }

        let registration =
            ChannelRegistration::new(db.clone(), activity_logger, config.clone());
        let broadcast_manager = BroadcastManager::new(db.clone(), config.clone());

        let allowed_updates = ["message", "callback_query", "my_chat_member"];
        let mut offset = drop_pending_updates(&bot, &allowed_updates).await;

        let worker_bm = broadcast_manager.clone();
        let worker_bot = bot.clone();
        let worker_handle = tokio::spawn(async move {
            worker_bm.start_auto_delete_worker(worker_bot).await;
        });

        let state = AppState {
            config: config.clone(),
            db,
            bot: bot.clone(),
            registration,
            broadcast_manager: broadcast_manager.clone(),
            pagination: Arc::new(RwLock::new(HashMap::new())),
        };

        info!("Bot is running! Press Ctrl+C to stop.");

        loop {
            tokio::select! {
                _ = tokio::signal::ctrl_c() => {
                    info!("Shutdown signal received, stopping...");
                    broadcast_manager.stop_worker();
                    worker_handle.abort();
                    return;
                }
                res = bot.get_updates(offset, 30, &allowed_updates) => {
                    match res {
                        Ok(updates) => {
                            for update in updates {
                                offset = Some(update.update_id + 1);
                                let st = state.clone();
                                tokio::spawn(async move {
                                    handle_update(st, update).await;
                                });
                            }
                        }
                        Err(e) => {
                            error!("Polling error: {e}");
                            tokio::time::sleep(Duration::from_secs(3)).await;
                        }
                    }
                }
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sample_channels(count: usize) -> Vec<ChannelRecord> {
        (1..=count)
            .map(|i| ChannelRecord {
                owner_id: Some(1000 + i as i64),
                channel_id: format!("-100{i}"),
                channel_name: format!("Channel {i}"),
                channel_username: format!("chan_{i}"),
                current_members: i as i64 * 10,
                is_active: true,
            })
            .collect()
    }

    #[test]
    fn test_parse_command() {
        assert_eq!(
            parse_command("/start"),
            Some(("start".to_string(), vec![]))
        );
        assert_eq!(
            parse_command("  /Broadcast@MyBot -pin -del 1h  "),
            Some((
                "broadcast".to_string(),
                vec!["-pin".to_string(), "-del".to_string(), "1h".to_string()]
            ))
        );
        assert_eq!(parse_command("hello world"), None);
        assert_eq!(parse_command("/"), None);
        assert_eq!(parse_command("/@bot"), None);
    }

    #[test]
    fn test_clamp_page() {
        assert_eq!(clamp_page(0, 0, 10), (0, 1));
        assert_eq!(clamp_page(5, 0, 10), (0, 1));
        assert_eq!(clamp_page(0, 10, 10), (0, 1));
        assert_eq!(clamp_page(3, 10, 10), (0, 1));
        assert_eq!(clamp_page(1, 25, 10), (1, 3));
        assert_eq!(clamp_page(99, 25, 10), (2, 3));
    }

    #[test]
    fn test_format_channel_page_pagination_and_owner() {
        let channels = sample_channels(25);

        let (p0, mk0) = format_channel_page(&channels, 0, false);
        assert!(p0.contains("Page 1/3"));
        assert!(p0.contains("1. Channel 1"));
        assert!(p0.contains("10. Channel 10"));
        assert!(!p0.contains("11. Channel 11"));
        assert!(!p0.contains("Owner:"));
        let btns0 = mk0.unwrap()["inline_keyboard"][0].as_array().unwrap().clone();
        assert_eq!(btns0.len(), 1);
        assert_eq!(btns0[0]["callback_data"], "page_1");

        let (p1, mk1) = format_channel_page(&channels, 1, true);
        assert!(p1.contains("Page 2/3"));
        assert!(p1.contains("11. Channel 11"));
        assert!(p1.contains("Owner: 1011"));
        let btns1 = mk1.unwrap()["inline_keyboard"][0].as_array().unwrap().clone();
        assert_eq!(btns1.len(), 2);
        assert_eq!(btns1[0]["callback_data"], "page_0");
        assert_eq!(btns1[1]["callback_data"], "page_2");

        let (p_clamped, mk2) = format_channel_page(&channels, 99, false);
        assert!(p_clamped.contains("Page 3/3"));
        assert!(p_clamped.contains("21. Channel 21"));
        assert!(p_clamped.contains("25. Channel 25"));
        let btns2 = mk2.unwrap()["inline_keyboard"][0].as_array().unwrap().clone();
        assert_eq!(btns2.len(), 1);
        assert_eq!(btns2[0]["callback_data"], "page_1");
    }

    #[test]
    fn test_format_channel_page_single_page_no_keyboard() {
        let channels = sample_channels(3);
        let (text, markup) = format_channel_page(&channels, 0, false);
        assert!(text.contains("Page 1/1"));
        assert!(text.contains("Total Channels: 3"));
        assert!(markup.is_none());
    }
}
