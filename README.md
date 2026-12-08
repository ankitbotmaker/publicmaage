# Public Manage Bot (Rust)

Multi-user Telegram Channel Broadcast & Delete Bot ported to Rust (`tokio` + `axum` + `sqlx` PostgreSQL + `reqwest`).

## Features

- **Per-user channel isolation**: Each user registers and manages their own channels/groups via forwarded messages or adding the bot as admin.
- **Broadcast & Auto-Delete**: Reply with `/broadcast` (`-pin`, `-silent`, `-del <duration>` / `-timer <duration>`). Background worker auto-deletes expired broadcasts every 10s.
- **Manual Delete**: `/del <broadcast_id>` or reply to original/status message with `/del`.
- **Health Checks**: `/update` verifies bot membership, owner admin status, and send/delete permissions.
- **Paginated List**: `/list` shows registered channels (10 per page).
- **HTTP Health Server**: Axum server on `0.0.0.0:$PORT` exposing `/` and `/health`.

## Configuration

Set via environment variables or `.env`:

- `BOT_TOKEN` - Telegram Bot API token
- `DATABASE_URL` - PostgreSQL connection string (Heroku Postgres / Neon / Supabase, also accepts `POSTGRES_URL`)
- `ADMIN_IDS` - Comma-separated master owner Telegram user IDs
- `LOG_CHANNEL_ID` - Optional Telegram channel ID for new channel registration logs (`0` or empty to disable)
- `PORT` - HTTP health check server port (default: `8000`)

## Build & Run

```bash
cargo build --release
cargo run --release
```

## Tests

```bash
cargo test
```
