use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::fmt;
use std::sync::atomic::{AtomicI64, Ordering};
use std::time::Duration;

#[derive(Debug, Clone)]
pub enum TelegramError {
    Forbidden(String),
    BadRequest(String),
    Api { error_code: i64, description: String },
    Network(String),
    InvalidResponse(String),
}

impl TelegramError {
    pub fn is_forbidden(&self) -> bool {
        matches!(self, TelegramError::Forbidden(_))
    }

    #[allow(dead_code)]
    pub fn is_bad_request(&self) -> bool {
        matches!(self, TelegramError::BadRequest(_))
    }

    pub fn is_temporary(&self) -> bool {
        match self {
            TelegramError::Network(_) => true,
            TelegramError::Api {
                error_code,
                description,
            } => {
                if *error_code == 429 || *error_code >= 500 {
                    return true;
                }
                let lower = description.to_lowercase();
                ["timed out", "timeout", "flood", "retry", "network", "connection", "too many requests"]
                    .iter()
                    .any(|k| lower.contains(k))
            }
            TelegramError::BadRequest(msg) => {
                let lower = msg.to_lowercase();
                ["timed out", "timeout", "flood", "retry", "network", "connection"]
                    .iter()
                    .any(|k| lower.contains(k))
            }
            _ => false,
        }
    }

    #[allow(dead_code)]
    pub fn description(&self) -> &str {
        match self {
            TelegramError::Forbidden(s)
            | TelegramError::BadRequest(s)
            | TelegramError::Network(s)
            | TelegramError::InvalidResponse(s) => s,
            TelegramError::Api { description, .. } => description,
        }
    }
}

impl fmt::Display for TelegramError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            TelegramError::Forbidden(msg) => write!(f, "Forbidden: {msg}"),
            TelegramError::BadRequest(msg) => write!(f, "BadRequest: {msg}"),
            TelegramError::Api {
                error_code,
                description,
            } => write!(f, "Telegram API error {error_code}: {description}"),
            TelegramError::Network(msg) => write!(f, "Network error: {msg}"),
            TelegramError::InvalidResponse(msg) => write!(f, "Invalid response: {msg}"),
        }
    }
}

impl std::error::Error for TelegramError {}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct User {
    pub id: i64,
    pub is_bot: bool,
    pub first_name: String,
    pub last_name: Option<String>,
    pub username: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Chat {
    pub id: i64,
    #[serde(rename = "type")]
    pub chat_type: String,
    pub title: Option<String>,
    pub username: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct MessageOrigin {
    #[serde(rename = "type")]
    pub origin_type: String,
    pub chat: Option<Chat>,
    pub sender_chat: Option<Chat>,
    pub sender_user: Option<User>,
    pub sender_user_name: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PhotoSize {
    pub file_id: String,
    pub file_unique_id: Option<String>,
    pub width: Option<i64>,
    pub height: Option<i64>,
    pub file_size: Option<i64>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct MediaFile {
    pub file_id: String,
    pub file_unique_id: Option<String>,
    pub file_name: Option<String>,
    pub mime_type: Option<String>,
    pub file_size: Option<i64>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Message {
    pub message_id: i64,
    pub from: Option<User>,
    pub chat: Chat,
    pub date: Option<i64>,
    pub text: Option<String>,
    pub caption: Option<String>,
    pub entities: Option<Vec<Value>>,
    pub caption_entities: Option<Vec<Value>>,
    pub reply_markup: Option<Value>,
    pub reply_to_message: Option<Box<Message>>,
    pub forward_origin: Option<MessageOrigin>,
    pub forward_from_chat: Option<Chat>,
    pub forward_sender_name: Option<String>,
    pub forward_date: Option<i64>,
    pub photo: Option<Vec<PhotoSize>>,
    pub video: Option<MediaFile>,
    pub document: Option<MediaFile>,
    pub voice: Option<MediaFile>,
    pub audio: Option<MediaFile>,
    pub animation: Option<MediaFile>,
    pub sticker: Option<MediaFile>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CallbackQuery {
    pub id: String,
    pub from: User,
    pub message: Option<Message>,
    pub data: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ChatMember {
    pub status: String,
    pub user: Option<User>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ChatMemberUpdated {
    pub chat: Chat,
    pub from: User,
    pub old_chat_member: ChatMember,
    pub new_chat_member: ChatMember,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Update {
    pub update_id: i64,
    pub message: Option<Message>,
    pub callback_query: Option<CallbackQuery>,
    pub my_chat_member: Option<ChatMemberUpdated>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct MessageIdResponse {
    pub message_id: i64,
}

#[derive(Debug, Deserialize)]
struct ApiResponse<T> {
    ok: bool,
    result: Option<T>,
    error_code: Option<i64>,
    description: Option<String>,
}

#[derive(Debug)]
pub struct TelegramClient {
    http: reqwest::Client,
    base_url: String,
    bot_id: AtomicI64,
}

impl TelegramClient {
    pub fn new(bot_token: &str) -> Self {
        let http = reqwest::Client::builder()
            .connect_timeout(Duration::from_secs(15))
            .timeout(Duration::from_secs(60))
            .build()
            .expect("Failed to build reqwest client");

        Self {
            http,
            base_url: format!("https://api.telegram.org/bot{bot_token}"),
            bot_id: AtomicI64::new(0),
        }
    }

    pub fn bot_id(&self) -> i64 {
        self.bot_id.load(Ordering::Relaxed)
    }

    pub fn set_bot_id(&self, id: i64) {
        self.bot_id.store(id, Ordering::Relaxed);
    }

    async fn call<T: serde::de::DeserializeOwned>(
        &self,
        method: &str,
        payload: Value,
    ) -> Result<T, TelegramError> {
        let url = format!("{}/{method}", self.base_url);
        let resp = self
            .http
            .post(&url)
            .json(&payload)
            .send()
            .await
            .map_err(|e| TelegramError::Network(e.to_string()))?;

        let status = resp.status().as_u16();
        let body = resp
            .text()
            .await
            .map_err(|e| TelegramError::Network(e.to_string()))?;

        let parsed: ApiResponse<T> = serde_json::from_str(&body)
            .map_err(|e| TelegramError::InvalidResponse(format!("{e}: {body}")))?;

        if parsed.ok {
            parsed
                .result
                .ok_or_else(|| TelegramError::InvalidResponse("Missing result field".into()))
        } else {
            let code = parsed.error_code.unwrap_or(status as i64);
            let desc = parsed
                .description
                .unwrap_or_else(|| format!("HTTP {status}"));
            match code {
                403 => Err(TelegramError::Forbidden(desc)),
                400 => Err(TelegramError::BadRequest(desc)),
                _ => Err(TelegramError::Api {
                    error_code: code,
                    description: desc,
                }),
            }
        }
    }

    pub async fn get_me(&self) -> Result<User, TelegramError> {
        let me: User = self.call("getMe", json!({})).await?;
        self.set_bot_id(me.id);
        Ok(me)
    }

    pub async fn get_updates(
        &self,
        offset: Option<i64>,
        timeout: u64,
        allowed_updates: &[&str],
    ) -> Result<Vec<Update>, TelegramError> {
        let mut payload = json!({
            "timeout": timeout,
            "allowed_updates": allowed_updates,
        });
        if let Some(off) = offset {
            payload["offset"] = json!(off);
        }
        self.call("getUpdates", payload).await
    }

    pub async fn delete_my_commands(&self) -> Result<bool, TelegramError> {
        self.call("deleteMyCommands", json!({})).await
    }

    pub async fn set_chat_menu_button_default(&self) -> Result<bool, TelegramError> {
        self.call(
            "setChatMenuButton",
            json!({
                "menu_button": { "type": "default" }
            }),
        )
        .await
    }

    pub async fn send_message(
        &self,
        chat_id: i64,
        text: &str,
        parse_mode: Option<&str>,
        disable_notification: bool,
    ) -> Result<Message, TelegramError> {
        self.send_message_full(chat_id, text, parse_mode, None, None, disable_notification, None)
            .await
    }

    #[allow(clippy::too_many_arguments)]
    pub async fn send_message_full(
        &self,
        chat_id: i64,
        text: &str,
        parse_mode: Option<&str>,
        entities: Option<&[Value]>,
        reply_markup: Option<&Value>,
        disable_notification: bool,
        reply_to_message_id: Option<i64>,
    ) -> Result<Message, TelegramError> {
        let mut payload = json!({
            "chat_id": chat_id,
            "text": text,
        });
        if let Some(pm) = parse_mode {
            payload["parse_mode"] = json!(pm);
        }
        if let Some(ent) = entities {
            payload["entities"] = json!(ent);
        }
        if let Some(rm) = reply_markup {
            payload["reply_markup"] = rm.clone();
        }
        if disable_notification {
            payload["disable_notification"] = json!(true);
        }
        if let Some(rid) = reply_to_message_id {
            payload["reply_to_message_id"] = json!(rid);
        }
        self.call("sendMessage", payload).await
    }

    pub async fn edit_message_text(
        &self,
        chat_id: i64,
        message_id: i64,
        text: &str,
        parse_mode: Option<&str>,
        reply_markup: Option<&Value>,
    ) -> Result<Value, TelegramError> {
        let mut payload = json!({
            "chat_id": chat_id,
            "message_id": message_id,
            "text": text,
        });
        if let Some(pm) = parse_mode {
            payload["parse_mode"] = json!(pm);
        }
        if let Some(rm) = reply_markup {
            payload["reply_markup"] = rm.clone();
        }
        self.call("editMessageText", payload).await
    }

    pub async fn answer_callback_query(
        &self,
        callback_query_id: &str,
        text: Option<&str>,
        show_alert: bool,
    ) -> Result<bool, TelegramError> {
        let mut payload = json!({
            "callback_query_id": callback_query_id,
        });
        if let Some(t) = text {
            payload["text"] = json!(t);
        }
        if show_alert {
            payload["show_alert"] = json!(true);
        }
        self.call("answerCallbackQuery", payload).await
    }

    pub async fn delete_message(
        &self,
        chat_id: i64,
        message_id: i64,
    ) -> Result<bool, TelegramError> {
        self.call(
            "deleteMessage",
            json!({
                "chat_id": chat_id,
                "message_id": message_id,
            }),
        )
        .await
    }

    pub async fn copy_message(
        &self,
        chat_id: i64,
        from_chat_id: i64,
        message_id: i64,
        reply_markup: Option<&Value>,
    ) -> Result<MessageIdResponse, TelegramError> {
        let mut payload = json!({
            "chat_id": chat_id,
            "from_chat_id": from_chat_id,
            "message_id": message_id,
        });
        if let Some(rm) = reply_markup {
            payload["reply_markup"] = rm.clone();
        }
        self.call("copyMessage", payload).await
    }

    pub async fn pin_chat_message(
        &self,
        chat_id: i64,
        message_id: i64,
        disable_notification: bool,
    ) -> Result<bool, TelegramError> {
        let mut payload = json!({
            "chat_id": chat_id,
            "message_id": message_id,
        });
        if disable_notification {
            payload["disable_notification"] = json!(true);
        }
        self.call("pinChatMessage", payload).await
    }

    pub async fn get_chat_member(
        &self,
        chat_id: i64,
        user_id: i64,
    ) -> Result<ChatMember, TelegramError> {
        self.call(
            "getChatMember",
            json!({
                "chat_id": chat_id,
                "user_id": user_id,
            }),
        )
        .await
    }

    pub async fn get_chat_member_count(&self, chat_id: i64) -> Result<i64, TelegramError> {
        self.call(
            "getChatMemberCount",
            json!({
                "chat_id": chat_id,
            }),
        )
        .await
    }

    #[allow(clippy::too_many_arguments)]
    async fn send_media(
        &self,
        method: &str,
        field: &str,
        chat_id: i64,
        file_id: &str,
        caption: Option<&str>,
        caption_entities: Option<&[Value]>,
        reply_markup: Option<&Value>,
        parse_mode: Option<&str>,
    ) -> Result<Message, TelegramError> {
        let mut payload = json!({
            "chat_id": chat_id,
        });
        payload[field] = json!(file_id);
        if let Some(cap) = caption {
            payload["caption"] = json!(cap);
        }
        if let Some(ce) = caption_entities {
            payload["caption_entities"] = json!(ce);
        }
        if let Some(rm) = reply_markup {
            payload["reply_markup"] = rm.clone();
        }
        if let Some(pm) = parse_mode {
            payload["parse_mode"] = json!(pm);
        }
        self.call(method, payload).await
    }

    pub async fn send_photo(
        &self,
        chat_id: i64,
        photo_file_id: &str,
        caption: Option<&str>,
        caption_entities: Option<&[Value]>,
        reply_markup: Option<&Value>,
        parse_mode: Option<&str>,
    ) -> Result<Message, TelegramError> {
        self.send_media(
            "sendPhoto",
            "photo",
            chat_id,
            photo_file_id,
            caption,
            caption_entities,
            reply_markup,
            parse_mode,
        )
        .await
    }

    pub async fn send_video(
        &self,
        chat_id: i64,
        video_file_id: &str,
        caption: Option<&str>,
        caption_entities: Option<&[Value]>,
        reply_markup: Option<&Value>,
        parse_mode: Option<&str>,
    ) -> Result<Message, TelegramError> {
        self.send_media(
            "sendVideo",
            "video",
            chat_id,
            video_file_id,
            caption,
            caption_entities,
            reply_markup,
            parse_mode,
        )
        .await
    }

    pub async fn send_document(
        &self,
        chat_id: i64,
        document_file_id: &str,
        caption: Option<&str>,
        caption_entities: Option<&[Value]>,
        reply_markup: Option<&Value>,
        parse_mode: Option<&str>,
    ) -> Result<Message, TelegramError> {
        self.send_media(
            "sendDocument",
            "document",
            chat_id,
            document_file_id,
            caption,
            caption_entities,
            reply_markup,
            parse_mode,
        )
        .await
    }

    pub async fn send_voice(
        &self,
        chat_id: i64,
        voice_file_id: &str,
        caption: Option<&str>,
        caption_entities: Option<&[Value]>,
        reply_markup: Option<&Value>,
        parse_mode: Option<&str>,
    ) -> Result<Message, TelegramError> {
        self.send_media(
            "sendVoice",
            "voice",
            chat_id,
            voice_file_id,
            caption,
            caption_entities,
            reply_markup,
            parse_mode,
        )
        .await
    }

    pub async fn send_audio(
        &self,
        chat_id: i64,
        audio_file_id: &str,
        caption: Option<&str>,
        caption_entities: Option<&[Value]>,
        reply_markup: Option<&Value>,
        parse_mode: Option<&str>,
    ) -> Result<Message, TelegramError> {
        self.send_media(
            "sendAudio",
            "audio",
            chat_id,
            audio_file_id,
            caption,
            caption_entities,
            reply_markup,
            parse_mode,
        )
        .await
    }

    pub async fn send_animation(
        &self,
        chat_id: i64,
        animation_file_id: &str,
        caption: Option<&str>,
        caption_entities: Option<&[Value]>,
        reply_markup: Option<&Value>,
        parse_mode: Option<&str>,
    ) -> Result<Message, TelegramError> {
        self.send_media(
            "sendAnimation",
            "animation",
            chat_id,
            animation_file_id,
            caption,
            caption_entities,
            reply_markup,
            parse_mode,
        )
        .await
    }

    pub async fn send_sticker(
        &self,
        chat_id: i64,
        sticker_file_id: &str,
    ) -> Result<Message, TelegramError> {
        self.call(
            "sendSticker",
            json!({
                "chat_id": chat_id,
                "sticker": sticker_file_id,
            }),
        )
        .await
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_telegram_error_classification() {
        let f = TelegramError::Forbidden("bot was kicked".into());
        assert!(f.is_forbidden());
        assert!(!f.is_bad_request());
        assert!(!f.is_temporary());
        assert_eq!(f.description(), "bot was kicked");

        let b = TelegramError::BadRequest("message to delete not found".into());
        assert!(b.is_bad_request());
        assert!(!b.is_temporary());

        let r429 = TelegramError::Api {
            error_code: 429,
            description: "Too Many Requests: retry after 5".into(),
        };
        assert!(r429.is_temporary());

        let net = TelegramError::Network("connection reset".into());
        assert!(net.is_temporary());
    }

    #[test]
    fn test_update_deserialization_forward_origin_and_legacy() {
        let raw = json!({
            "update_id": 1001,
            "message": {
                "message_id": 55,
                "from": {
                    "id": 42,
                    "is_bot": false,
                    "first_name": "Ankit"
                },
                "chat": {
                    "id": 42,
                    "type": "private"
                },
                "forward_origin": {
                    "type": "channel",
                    "chat": {
                        "id": -10012345,
                        "type": "channel",
                        "title": "My Channel",
                        "username": "mychan"
                    }
                },
                "entities": [{"type": "bold", "offset": 0, "length": 4}],
                "reply_markup": {"inline_keyboard": [[{"text": "Visit", "url": "https://example.com"}]]}
            }
        });
        let upd: Update = serde_json::from_value(raw).expect("valid update json");
        let msg = upd.message.unwrap();
        assert_eq!(msg.chat.chat_type, "private");
        assert_eq!(
            msg.forward_origin.unwrap().chat.unwrap().id,
            -10012345
        );
        assert_eq!(msg.entities.unwrap().len(), 1);
        assert!(msg.reply_markup.is_some());
    }
}
