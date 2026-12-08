use std::collections::{HashMap, HashSet};
use std::str::FromStr;
use std::time::Duration;

use anyhow::Context;
use chrono::{DateTime, Utc};
use serde::{Deserialize, Serialize};
use sqlx::{
    postgres::{PgConnectOptions, PgPoolOptions, PgRow},
    FromRow, PgPool, Row,
};
use tracing::{error, info};

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ChannelRecord {
    pub owner_id: Option<i64>,
    pub channel_id: String,
    pub channel_name: String,
    pub channel_username: String,
    pub current_members: i64,
    pub is_active: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct BroadcastChannelResult {
    pub name: String,
    pub status: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub message_id: Option<i64>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub message_ids: Option<Vec<i64>>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub reason: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DueBroadcast {
    pub broadcast_id: String,
    pub owner_id: Option<i64>,
}

impl<'r> FromRow<'r, PgRow> for DueBroadcast {
    fn from_row(row: &'r PgRow) -> Result<Self, sqlx::Error> {
        Ok(Self {
            broadcast_id: row.try_get("broadcast_id")?,
            owner_id: row.try_get("owner_id")?,
        })
    }
}

struct ChannelRow {
    owner_id: Option<i64>,
    channel_id: String,
    channel_name: Option<String>,
    channel_username: Option<String>,
    current_members: i64,
    is_active: bool,
}

impl<'r> FromRow<'r, PgRow> for ChannelRow {
    fn from_row(row: &'r PgRow) -> Result<Self, sqlx::Error> {
        Ok(Self {
            owner_id: row.try_get("owner_id")?,
            channel_id: row.try_get("channel_id")?,
            channel_name: row.try_get("channel_name")?,
            channel_username: row.try_get("channel_username")?,
            current_members: row.try_get("current_members")?,
            is_active: row.try_get("is_active")?,
        })
    }
}

impl From<ChannelRow> for ChannelRecord {
    fn from(row: ChannelRow) -> Self {
        Self {
            owner_id: row.owner_id,
            channel_id: row.channel_id,
            channel_name: row.channel_name.unwrap_or_default(),
            channel_username: row.channel_username.unwrap_or_default(),
            current_members: row.current_members,
            is_active: row.is_active,
        }
    }
}

#[derive(Debug, Clone)]
pub struct Database {
    pool: PgPool,
}

impl Database {
    /// Connect to Lakebase/PostgreSQL on Neon:
    /// - Runs schema DDL via direct `database_url_unpooled` when provided (fallback: `database_url`).
    /// - Creates runtime `PgPool` on pooled `database_url` tuned for Neon scale-to-zero & PgBouncer.
    pub async fn connect(
        database_url: &str,
        database_url_unpooled: Option<&str>,
    ) -> anyhow::Result<Self> {
        let migration_url = database_url_unpooled.unwrap_or(database_url);
        let migration_opts = PgConnectOptions::from_str(migration_url)
            .context("Failed to parse PostgreSQL migration URI")?;
        let migration_pool = PgPoolOptions::new()
            .max_connections(2)
            .acquire_timeout(Duration::from_secs(15))
            .connect_with(migration_opts)
            .await
            .context("Failed to connect to PostgreSQL for schema setup")?;

        let schema_statements = [
            r#"
            CREATE TABLE IF NOT EXISTS channels (
                id BIGSERIAL PRIMARY KEY,
                owner_id BIGINT NOT NULL,
                channel_id TEXT NOT NULL,
                channel_name TEXT,
                channel_username TEXT,
                registered_date TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                is_active BOOLEAN NOT NULL DEFAULT TRUE,
                forward_count BIGINT NOT NULL DEFAULT 0,
                last_activity TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                current_members BIGINT NOT NULL DEFAULT 0,
                UNIQUE (owner_id, channel_id)
            )
            "#,
            "CREATE INDEX IF NOT EXISTS idx_channels_channel_id ON channels (channel_id)",
            "CREATE INDEX IF NOT EXISTS idx_channels_owner_active ON channels (owner_id, is_active, registered_date DESC)",
            r#"
            CREATE TABLE IF NOT EXISTS broadcasts (
                id BIGSERIAL PRIMARY KEY,
                owner_id BIGINT,
                broadcast_id TEXT NOT NULL,
                results JSONB NOT NULL,
                original_message_id BIGINT,
                completion_message_id BIGINT,
                chat_id BIGINT,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                delete_at TIMESTAMPTZ,
                UNIQUE (owner_id, broadcast_id)
            )
            "#,
            "CREATE INDEX IF NOT EXISTS idx_broadcasts_broadcast_id ON broadcasts (broadcast_id)",
            "CREATE INDEX IF NOT EXISTS idx_broadcasts_delete_at ON broadcasts (delete_at) WHERE delete_at IS NOT NULL",
            "CREATE INDEX IF NOT EXISTS idx_broadcasts_msg_lookup ON broadcasts (owner_id, original_message_id, completion_message_id)",
        ];

        for stmt in schema_statements {
            sqlx::query(stmt)
                .execute(&migration_pool)
                .await
                .with_context(|| format!("Failed executing schema statement: {stmt}"))?;
        }
        migration_pool.close().await;

        let runtime_opts = PgConnectOptions::from_str(database_url)
            .context("Failed to parse PostgreSQL runtime URI")?;
        let pool = PgPoolOptions::new()
            .max_connections(10)
            .acquire_timeout(Duration::from_secs(15))
            .idle_timeout(Some(Duration::from_secs(240)))
            .test_before_acquire(true)
            .connect_with(runtime_opts)
            .await
            .context("Failed to connect to PostgreSQL runtime pool")?;

        info!("✅ PostgreSQL initialized successfully (multi-user mode)");

        Ok(Self { pool })
    }

    /// Register or update a channel scoped to a specific owner_id.
    pub async fn register_channel(
        &self,
        owner_id: i64,
        channel_id: i64,
        channel_name: Option<&str>,
        channel_username: Option<&str>,
    ) -> (bool, String) {
        let channel_id_str = channel_id.to_string();

        let existing: Result<Option<(Option<String>, Option<String>)>, _> = sqlx::query_as(
            "SELECT channel_name, channel_username FROM channels WHERE owner_id = $1 AND channel_id = $2",
        )
        .bind(owner_id)
        .bind(&channel_id_str)
        .fetch_optional(&self.pool)
        .await;

        match existing {
            Ok(Some((existing_name, existing_username))) => {
                let resolved_name = match channel_name {
                    Some(name) if !name.is_empty() => Some(name.to_string()),
                    _ => existing_name,
                };
                let resolved_username = match channel_username {
                    Some(uname) => Some(uname.to_string()),
                    None => existing_username,
                };

                if let Err(e) = sqlx::query(
                    "UPDATE channels
                     SET channel_name = $1, channel_username = $2, last_activity = NOW(), is_active = TRUE
                     WHERE owner_id = $3 AND channel_id = $4",
                )
                .bind(resolved_name)
                .bind(resolved_username)
                .bind(owner_id)
                .bind(&channel_id_str)
                .execute(&self.pool)
                .await
                {
                    error!("❌ Registration update error: {e}");
                    return (false, format!("❌ Registration failed: {e}"));
                }

                info!("📊 Channel updated for user {owner_id}: {channel_id_str}");
                (
                    false,
                    "Channel already registered in your list. Activity updated!".to_string(),
                )
            }
            Ok(None) => {
                if let Err(e) = sqlx::query(
                    "INSERT INTO channels (owner_id, channel_id, channel_name, channel_username)
                     VALUES ($1, $2, $3, $4)",
                )
                .bind(owner_id)
                .bind(&channel_id_str)
                .bind(channel_name)
                .bind(channel_username)
                .execute(&self.pool)
                .await
                {
                    error!("❌ Registration insert error: {e}");
                    return (false, format!("❌ Registration failed: {e}"));
                }

                info!(
                    "✅ New channel registered for user {owner_id}: {channel_id_str} - {}",
                    channel_name.unwrap_or("Unknown")
                );
                (true, "✅ Channel registered successfully!".to_string())
            }
            Err(e) => {
                error!("❌ Registration error: {e}");
                (false, format!("❌ Registration failed: {e}"))
            }
        }
    }

    /// Get all active registered channels belonging to owner_id.
    pub async fn get_registered_channels(&self, owner_id: i64) -> Vec<ChannelRecord> {
        match sqlx::query_as::<_, ChannelRow>(
            "SELECT owner_id, channel_id, channel_name, channel_username, current_members, is_active
             FROM channels
             WHERE owner_id = $1 AND is_active = TRUE
             ORDER BY registered_date DESC",
        )
        .bind(owner_id)
        .fetch_all(&self.pool)
        .await
        {
            Ok(rows) => rows.into_iter().map(ChannelRecord::from).collect(),
            Err(e) => {
                error!("❌ Get channels error: {e}");
                Vec::new()
            }
        }
    }

    /// Get all registered channels with full details for owner_id.
    pub async fn get_all_channels(&self, owner_id: i64) -> Vec<ChannelRecord> {
        match sqlx::query_as::<_, ChannelRow>(
            "SELECT owner_id, channel_id, channel_name, channel_username, current_members, is_active
             FROM channels
             WHERE owner_id = $1
             ORDER BY registered_date DESC",
        )
        .bind(owner_id)
        .fetch_all(&self.pool)
        .await
        {
            Ok(rows) => rows.into_iter().map(ChannelRecord::from).collect(),
            Err(e) => {
                error!("❌ Get all channels error: {e}");
                Vec::new()
            }
        }
    }

    /// Get all unique active channels across all users (for master owner),
    /// deduplicated by channel_id and sorted by registered_date descending.
    pub async fn get_all_active_channels_global(&self) -> Vec<ChannelRecord> {
        let rows = match sqlx::query_as::<_, ChannelRow>(
            "SELECT owner_id, channel_id, channel_name, channel_username, current_members, is_active
             FROM channels
             WHERE is_active = TRUE
             ORDER BY registered_date DESC",
        )
        .fetch_all(&self.pool)
        .await
        {
            Ok(r) => r,
            Err(e) => {
                error!("❌ Get global active channels error: {e}");
                return Vec::new();
            }
        };

        let mut seen = HashSet::new();
        let mut result = Vec::with_capacity(rows.len());
        for row in rows {
            let rec = ChannelRecord::from(row);
            if seen.insert(rec.channel_id.clone()) {
                result.push(rec);
            }
        }
        result
    }

    /// Get all channel records across all users (for master owner health check).
    pub async fn get_all_channels_global(&self) -> Vec<ChannelRecord> {
        match sqlx::query_as::<_, ChannelRow>(
            "SELECT owner_id, channel_id, channel_name, channel_username, current_members, is_active
             FROM channels
             ORDER BY registered_date DESC",
        )
        .fetch_all(&self.pool)
        .await
        {
            Ok(rows) => rows.into_iter().map(ChannelRecord::from).collect(),
            Err(e) => {
                error!("❌ Get global all channels error: {e}");
                Vec::new()
            }
        }
    }

    /// Remove a channel belonging to owner_id from database.
    pub async fn remove_channel(&self, owner_id: i64, channel_id: &str) -> bool {
        match sqlx::query("DELETE FROM channels WHERE owner_id = $1 AND channel_id = $2")
            .bind(owner_id)
            .bind(channel_id)
            .execute(&self.pool)
            .await
        {
            Ok(res) if res.rows_affected() > 0 => {
                info!("✅ Channel removed for user {owner_id}: {channel_id}");
                true
            }
            Ok(_) => false,
            Err(e) => {
                error!("❌ Remove channel error: {e}");
                false
            }
        }
    }

    /// Remove all records of a channel when the bot itself is kicked/left.
    pub async fn remove_channel_everywhere(&self, channel_id: &str) -> u64 {
        match sqlx::query("DELETE FROM channels WHERE channel_id = $1")
            .bind(channel_id)
            .execute(&self.pool)
            .await
        {
            Ok(res) => {
                let count = res.rows_affected();
                if count > 0 {
                    info!("🗑️ Removed {count} record(s) for kicked/left channel: {channel_id}");
                }
                count
            }
            Err(e) => {
                error!("❌ Remove channel everywhere error: {e}");
                0
            }
        }
    }

    /// Update current member count for owner_id's channel.
    pub async fn update_channel_member_count(
        &self,
        owner_id: i64,
        channel_id: &str,
        member_count: i64,
    ) {
        if let Err(e) = sqlx::query(
            "UPDATE channels
             SET current_members = $1, last_activity = NOW()
             WHERE owner_id = $2 AND channel_id = $3",
        )
        .bind(member_count)
        .bind(owner_id)
        .bind(channel_id)
        .execute(&self.pool)
        .await
        {
            error!("Member count update error: {e}");
        }
    }

    /// Save broadcast data scoped to owner_id.
    #[allow(clippy::too_many_arguments)]
    pub async fn save_broadcast(
        &self,
        owner_id: Option<i64>,
        broadcast_id: &str,
        results: &HashMap<String, BroadcastChannelResult>,
        original_message_id: Option<i64>,
        completion_message_id: Option<i64>,
        chat_id: Option<i64>,
        delete_at: Option<DateTime<Utc>>,
    ) {
        let results_json = match serde_json::to_value(results) {
            Ok(val) => val,
            Err(e) => {
                error!("❌ Failed to serialize broadcast results: {e}");
                return;
            }
        };

        if let Err(e) = sqlx::query(
            "INSERT INTO broadcasts (
                owner_id, broadcast_id, results, original_message_id,
                completion_message_id, chat_id, created_at, delete_at
             )
             VALUES ($1, $2, $3, $4, $5, $6, NOW(), $7)
             ON CONFLICT (owner_id, broadcast_id)
             DO UPDATE SET
                results = EXCLUDED.results,
                original_message_id = EXCLUDED.original_message_id,
                completion_message_id = EXCLUDED.completion_message_id,
                chat_id = EXCLUDED.chat_id,
                created_at = NOW(),
                delete_at = EXCLUDED.delete_at",
        )
        .bind(owner_id)
        .bind(broadcast_id)
        .bind(sqlx::types::Json(results_json))
        .bind(original_message_id)
        .bind(completion_message_id)
        .bind(chat_id)
        .bind(delete_at)
        .execute(&self.pool)
        .await
        {
            error!("❌ Save broadcast error: {e}");
        } else {
            info!("✅ Broadcast saved for user {:?}: {broadcast_id}", owner_id);
        }
    }

    /// Get broadcast results. If owner_id is given, enforces ownership.
    pub async fn get_broadcast(
        &self,
        broadcast_id: &str,
        owner_id: Option<i64>,
    ) -> Option<HashMap<String, BroadcastChannelResult>> {
        type BroadcastResultsRow = (sqlx::types::Json<HashMap<String, BroadcastChannelResult>>,);
        let row: Result<Option<BroadcastResultsRow>, sqlx::Error> =
            match owner_id {
                Some(oid) => {
                    sqlx::query_as(
                        "SELECT results FROM broadcasts WHERE broadcast_id = $1 AND owner_id = $2 LIMIT 1",
                    )
                    .bind(broadcast_id)
                    .bind(oid)
                    .fetch_optional(&self.pool)
                    .await
                }
                None => {
                    sqlx::query_as(
                        "SELECT results FROM broadcasts WHERE broadcast_id = $1 LIMIT 1",
                    )
                    .bind(broadcast_id)
                    .fetch_optional(&self.pool)
                    .await
                }
            };

        match row {
            Ok(Some((json_map,))) => Some(json_map.0),
            Ok(None) => None,
            Err(e) => {
                error!("❌ Get broadcast error: {e}");
                None
            }
        }
    }

    /// Find broadcast_id owned by owner_id matching original or completion message ID.
    pub async fn get_broadcast_id_by_message(
        &self,
        message_id: i64,
        owner_id: i64,
        chat_id: Option<i64>,
    ) -> Option<String> {
        let row: Result<Option<(String,)>, _> = sqlx::query_as(
            "SELECT broadcast_id
             FROM broadcasts
             WHERE owner_id = $1
               AND (original_message_id = $2 OR completion_message_id = $2)
               AND ($3::BIGINT IS NULL OR chat_id IS NULL OR chat_id = $3)
             ORDER BY created_at DESC
             LIMIT 1",
        )
        .bind(owner_id)
        .bind(message_id)
        .bind(chat_id)
        .fetch_optional(&self.pool)
        .await;

        match row {
            Ok(Some((bid,))) => Some(bid),
            Ok(None) => None,
            Err(e) => {
                error!("❌ Get broadcast by message error: {e}");
                None
            }
        }
    }

    /// Delete broadcast record from PostgreSQL after deletion.
    pub async fn delete_broadcast(&self, broadcast_id: &str, owner_id: Option<i64>) {
        let res = match owner_id {
            Some(oid) => {
                sqlx::query("DELETE FROM broadcasts WHERE broadcast_id = $1 AND owner_id = $2")
                    .bind(broadcast_id)
                    .bind(oid)
                    .execute(&self.pool)
                    .await
            }
            None => {
                sqlx::query("DELETE FROM broadcasts WHERE broadcast_id = $1")
                    .bind(broadcast_id)
                    .execute(&self.pool)
                    .await
            }
        };

        match res {
            Ok(_) => info!("🗑️ Broadcast deleted from DB: {broadcast_id}"),
            Err(e) => error!("❌ Delete broadcast error: {e}"),
        }
    }

    /// Unset delete_at so unrecoverable auto-delete tasks do not retry infinitely.
    pub async fn clear_broadcast_delete_at(&self, broadcast_id: &str, owner_id: Option<i64>) {
        let res = match owner_id {
            Some(oid) => {
                sqlx::query(
                    "UPDATE broadcasts SET delete_at = NULL WHERE broadcast_id = $1 AND owner_id = $2",
                )
                .bind(broadcast_id)
                .bind(oid)
                .execute(&self.pool)
                .await
            }
            None => {
                sqlx::query("UPDATE broadcasts SET delete_at = NULL WHERE broadcast_id = $1")
                    .bind(broadcast_id)
                    .execute(&self.pool)
                    .await
            }
        };

        if let Err(e) = res {
            error!("❌ Clear broadcast delete_at error: {e}");
        }
    }

    /// Get all broadcasts whose delete_at <= current UTC time.
    pub async fn get_due_auto_delete_broadcasts(&self) -> Vec<DueBroadcast> {
        match sqlx::query_as::<_, DueBroadcast>(
            "SELECT broadcast_id, owner_id
             FROM broadcasts
             WHERE delete_at IS NOT NULL AND delete_at <= NOW()",
        )
        .fetch_all(&self.pool)
        .await
        {
            Ok(due) => due,
            Err(e) => {
                error!("❌ Get due auto delete broadcasts error: {e}");
                Vec::new()
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::config::Config;

    #[tokio::test]
    #[ignore = "Requires live Neon DATABASE_URL in .env.local"]
    async fn test_neon_postgres_end_to_end() {
        let cfg = Config::from_env();
        let db = Database::connect(&cfg.database_url, cfg.database_url_unpooled.as_deref())
            .await
            .expect("Failed to connect to Neon Postgres");

        let test_owner = 999_888_777_i64;
        let test_cid = -100_999_888_777_i64;
        let test_cid_str = test_cid.to_string();
        let test_bid = "broadcast_e2e_test_1";

        // 1. Register & read channel
        let (is_new, _) = db
            .register_channel(test_owner, test_cid, Some("Neon E2E Channel"), Some("neon_e2e"))
            .await;
        assert!(is_new);
        db.update_channel_member_count(test_owner, &test_cid_str, 42).await;

        let list = db.get_registered_channels(test_owner).await;
        assert_eq!(list.len(), 1);
        assert_eq!(list[0].channel_id, test_cid_str);
        assert_eq!(list[0].current_members, 42);

        // 2. Save broadcast with past delete_at, query due, lookup by message, clear, delete
        let mut results = HashMap::new();
        results.insert(
            test_cid_str.clone(),
            BroadcastChannelResult {
                name: "Neon E2E Channel".to_string(),
                status: "success".to_string(),
                message_id: Some(555),
                message_ids: None,
                reason: None,
            },
        );
        let past = Utc::now() - chrono::Duration::seconds(5);
        db.save_broadcast(
            Some(test_owner),
            test_bid,
            &results,
            Some(101),
            Some(102),
            Some(test_owner),
            Some(past),
        )
        .await;

        let fetched = db.get_broadcast(test_bid, Some(test_owner)).await.unwrap();
        assert_eq!(fetched.get(&test_cid_str).unwrap().message_id, Some(555));

        let by_msg = db
            .get_broadcast_id_by_message(101, test_owner, Some(test_owner))
            .await;
        assert_eq!(by_msg.as_deref(), Some(test_bid));

        let due = db.get_due_auto_delete_broadcasts().await;
        assert!(due.iter().any(|d| d.broadcast_id == test_bid));

        db.clear_broadcast_delete_at(test_bid, Some(test_owner)).await;
        let due_after = db.get_due_auto_delete_broadcasts().await;
        assert!(!due_after.iter().any(|d| d.broadcast_id == test_bid));

        // 3. Clean up test rows
        db.delete_broadcast(test_bid, Some(test_owner)).await;
        assert!(db.get_broadcast(test_bid, Some(test_owner)).await.is_none());
        assert!(db.remove_channel(test_owner, &test_cid_str).await);
        assert!(db.get_registered_channels(test_owner).await.is_empty());
    }
}
