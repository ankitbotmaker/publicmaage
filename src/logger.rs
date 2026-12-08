use chrono::Utc;
use tracing::error;

use crate::telegram::TelegramClient;

/// Escape HTML special characters for Telegram HTML parse mode.
pub fn html_escape(s: &str) -> String {
    let mut escaped = String::with_capacity(s.len());
    for ch in s.chars() {
        match ch {
            '&' => escaped.push_str("&amp;"),
            '<' => escaped.push_str("&lt;"),
            '>' => escaped.push_str("&gt;"),
            '"' => escaped.push_str("&quot;"),
            '\'' => escaped.push_str("&#x27;"),
            _ => escaped.push(ch),
        }
    }
    escaped
}

#[derive(Debug, Clone)]
pub struct ActivityLogger {
    pub log_channel_id: Option<i64>,
    pub enabled: bool,
}

impl ActivityLogger {
    pub fn new(log_channel_id: Option<i64>) -> Self {
        let valid_id = log_channel_id.filter(|&id| id != 0);
        Self {
            log_channel_id: valid_id,
            enabled: valid_id.is_some(),
        }
    }

    /// Send a log message to `log_channel_id` only when a new channel is added (`is_new == true`).
    #[allow(clippy::too_many_arguments)]
    pub async fn log_channel_registration(
        &self,
        bot: &TelegramClient,
        channel_id: &str,
        channel_name: &str,
        is_new: bool,
        user_id: Option<i64>,
        username: Option<&str>,
        channel_username: Option<&str>,
        member_count: i64,
        method: Option<&str>,
    ) {
        if !self.enabled || !is_new {
            return;
        }
        let Some(log_chat_id) = self.log_channel_id else {
            return;
        };

        let timestamp = Utc::now().format("%Y-%m-%d %H:%M:%S");
        let mut user_line = match user_id {
            Some(uid) => format!("👤 Added By: <code>{uid}</code>"),
            None => "👤 Added By: Unknown".to_string(),
        };
        if let Some(uname) = username.filter(|u| !u.is_empty()) {
            user_line.push_str(&format!(" (@{})", html_escape(uname)));
        }

        let ch_user_line = match channel_username.filter(|u| !u.is_empty()) {
            Some(uname) => format!("\n🔗 Username: @{}", html_escape(uname)),
            None => String::new(),
        };
        let members_line = if member_count != 0 {
            format!("\n👥 Members: {member_count}")
        } else {
            String::new()
        };
        let method_line = match method.filter(|m| !m.is_empty()) {
            Some(m) => format!("\n📌 Source: {}", html_escape(m)),
            None => String::new(),
        };

        let display_name = if channel_name.is_empty() {
            "Unknown"
        } else {
            channel_name
        };

        let log_message = format!(
            "📺 <b>New Channel Added</b>\n\n\
             📝 Name: {}\n\
             🆔 Channel ID: <code>{}</code>{}{}{}\n\
             {}\n\
             ⏰ Time: {}",
            html_escape(display_name),
            html_escape(channel_id),
            ch_user_line,
            members_line,
            method_line,
            user_line,
            timestamp
        );

        if let Err(e) = bot
            .send_message(log_chat_id, &log_message, Some("HTML"), false)
            .await
        {
            error!("Error logging channel addition: {e}");
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_html_escape_special_chars() {
        assert_eq!(
            html_escape(r#"<script>alert("a & 'b'")</script>"#),
            "&lt;script&gt;alert(&quot;a &amp; &#x27;b&#x27;&quot;)&lt;/script&gt;"
        );
    }

    #[test]
    fn test_html_escape_plain_and_unicode() {
        assert_eq!(html_escape("My Channel 123"), "My Channel 123");
        assert_eq!(html_escape("📺 News & Updates"), "📺 News &amp; Updates");
        assert_eq!(html_escape(""), "");
    }

    #[test]
    fn test_activity_logger_enabled_filtering() {
        assert!(!ActivityLogger::new(None).enabled);
        assert!(!ActivityLogger::new(Some(0)).enabled);
        let enabled = ActivityLogger::new(Some(-1003871271302));
        assert!(enabled.enabled);
        assert_eq!(enabled.log_channel_id, Some(-1003871271302));
    }
}
