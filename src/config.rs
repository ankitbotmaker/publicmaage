#[derive(Debug, Clone)]
pub struct Config {
    pub bot_token: String,
    pub database_url: String,
    pub database_url_unpooled: Option<String>,
    pub admin_ids: Vec<i64>,
    pub log_channel_id: Option<i64>,
    pub port: u16,
}

impl Config {
    pub fn from_env() -> Self {
        // Load .env.local first (written by `neon init` / `neon deploy`), then .env.
        // Existing OS environment variables always take precedence.
        dotenvy::from_filename(".env.local").ok();
        dotenvy::dotenv().ok();

        let bot_token = std::env::var("BOT_TOKEN").unwrap_or_else(|_| {
            "9058448728:AAHNtlx-oVfjrNWqHv54NjH4YtaRMDRoSTw".to_string()
        });

        let database_url = std::env::var("DATABASE_URL")
            .or_else(|_| std::env::var("POSTGRES_URL"))
            .unwrap_or_else(|_| {
                "postgresql://neondb_owner:npg_xrFA6yM9GgiX@ep-billowing-shadow-beim5lxk-pooler.c-9.us-east-2.aws.neon.tech/neondb?channel_binding=require&sslmode=require".to_string()
            });

        let database_url_unpooled = Some(
            std::env::var("DATABASE_URL_UNPOOLED")
                .ok()
                .map(|s| s.trim().to_string())
                .filter(|s| !s.is_empty())
                .unwrap_or_else(|| {
                    "postgresql://neondb_owner:npg_xrFA6yM9GgiX@ep-billowing-shadow-beim5lxk.c-9.us-east-2.aws.neon.tech/neondb?channel_binding=require&sslmode=require".to_string()
                }),
        );

        let admin_ids = std::env::var("ADMIN_IDS")
            .unwrap_or_else(|_| "8121559051".to_string())
            .split(',')
            .filter(|s| !s.trim().is_empty())
            .filter_map(|s| s.trim().parse::<i64>().ok())
            .collect();

        let log_channel_id = match std::env::var("LOG_CHANNEL_ID") {
            Ok(val) => {
                let trimmed = val.trim();
                if trimmed.is_empty() {
                    None
                } else {
                    trimmed.parse::<i64>().ok().filter(|&id| id != 0)
                }
            }
            Err(_) => Some(-1003871271302),
        };

        let port = std::env::var("PORT")
            .ok()
            .and_then(|s| s.trim().parse::<u16>().ok())
            .unwrap_or(8000);

        Self {
            bot_token,
            database_url,
            database_url_unpooled,
            admin_ids,
            log_channel_id,
            port,
        }
    }

    pub fn is_master(&self, user_id: i64) -> bool {
        self.admin_ids.contains(&user_id)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_is_master() {
        let cfg = Config {
            bot_token: "token".to_string(),
            database_url: "postgres://localhost/test".to_string(),
            database_url_unpooled: None,
            admin_ids: vec![8121559051, 12345],
            log_channel_id: Some(-1003871271302),
            port: 8000,
        };
        assert!(cfg.is_master(8121559051));
        assert!(cfg.is_master(12345));
        assert!(!cfg.is_master(99999));
    }
}
