# TubeArchivist Telegram Bot

A small Telegram bot that accepts YouTube URLs or IDs and queues them for download in
[TubeArchivist](https://github.com/tubearchivist/tubearchivist) through its REST API.

## Features

- Extracts YouTube video, playlist and channel URLs (including `youtu.be`, `/shorts/`,
  `/live/`, `/embed/`, `@handle`, `/channel/`, `/c/`, `/user/`) and bare IDs.
- Checks whether each video, playlist or channel already exists in TubeArchivist and
  skips the ones that do.
- Batches all links from one message into a single `POST /api/download/` request.
- Replies with the TubeArchivist `task_id` and optionally follows the task until it finishes.
- Whitelist of allowed Telegram user IDs.
- Commands: `/start`, `/help`, `/status`, `/task <id>`, `/rescan`, `/ping`, `/id`.
- HTML-safe replies, graceful shutdown, Docker healthcheck, non-root container.

## Configuration

Copy `.env.example` to `.env` and fill in the values:

| Variable | Required | Default | Description |
| --- | --- | --- | --- |
| `TELEGRAM_BOT_TOKEN` | yes | – | Token from [@BotFather](https://t.me/BotFather) |
| `TA_HOST` | yes | – | TubeArchivist base URL, e.g. `https://tube.example.com` |
| `TA_API_TOKEN` | yes | – | TubeArchivist API token (Settings → Application) |
| `ALLOWED_USER_IDS` | yes | – | Comma-separated Telegram user IDs allowed to use the bot |
| `TELEGRAM_API_BASE_URL` | no | `https://api.telegram.org/bot` | Override for a local Bot API server |
| `TA_TIMEOUT` | no | `30` | HTTP timeout in seconds |
| `TA_VERIFY_SSL` | no | `true` | Verify TubeArchivist TLS certificate |
| `TA_AUTOSTART` | no | `true` | Send `autostart=true` when queueing |
| `TA_FLAT` | no | `false` | Send `flat=true` (fast add) |
| `MAX_URLS_PER_REQUEST` | no | `20` | Maximum items per `POST /api/download/` |
| `TA_FOLLOW_TASK` | no | `true` | Send a follow-up message when the task finishes |
| `TA_FOLLOW_DOWNLOAD` | no | `true` | Also report the result of the `download_pending` task |
| `TA_FOLLOW_TIMEOUT` | no | `600` | Maximum seconds to follow a task |
| `TA_FOLLOW_INTERVAL` | no | `5` | Seconds between task polls |
| `LOG_LEVEL` | no | `INFO` | `CRITICAL`, `ERROR`, `WARNING`, `INFO` or `DEBUG` |
| `HEARTBEAT_FILE` | no | `/tmp/ta-bot-heartbeat` | File touched periodically for the Docker healthcheck |
| `DROP_PENDING_UPDATES` | no | `false` | Drop updates queued while the bot was offline |

## Running with Docker Compose

```bash
cp .env.example .env
chmod 600 .env
# edit .env
docker compose up -d --build
docker compose logs -f
```

The container runs as a non-root user, has a read-only root filesystem with a writable
`/tmp`, drops all capabilities and publishes no ports.

## Local development

```bash
python -m venv .venv
. .venv/bin/activate
pip install -r requirements-dev.txt
pytest
```

## How it works

### Outbound-only: long polling instead of webhooks

The bot uses Telegram's **long polling** (`getUpdates`), not webhooks. It opens an
outbound HTTPS request to `https://api.telegram.org/bot<token>/getUpdates` and holds
it open for up to ~30 seconds; Telegram returns as soon as a new update arrives (or an
empty list on timeout), and the bot immediately issues the next request.

```mermaid
sequenceDiagram
    participant Bot as Bot container (VM)
    participant TG as api.telegram.org
    Bot->>TG: HTTPS GET getUpdates (long poll, held open)
    Note over TG: You send a message
    TG-->>Bot: 200 OK with the update
    Bot->>TG: HTTPS POST sendMessage (reply)
    Bot->>TG: HTTPS GET getUpdates (next poll)
```

Every connection is initiated by the bot, so Telegram never connects to your host.
No ports need to be published, no public IP or TLS certificate is required, and the
bot works behind NAT and rootless Docker. The only outbound access needed is to
`api.telegram.org` and `TA_HOST`.

### Message flow

1. A whitelisted user sends a message containing one or more YouTube links or IDs.
2. The bot extracts and deduplicates the items.
3. Each item is checked against `GET /api/video/<id>/`, `/api/playlist/<id>/` or
   `/api/channel/<id>/`; items that already exist are reported and skipped.
4. Remaining items are sent to `POST {TA_HOST}/api/download/?autostart=true` in chunks of
   `MAX_URLS_PER_REQUEST` as `{"data": [{"youtube_id": ..., "status": "pending"}]}`.
5. The bot replies with the returned `task_id` and, if enabled, polls the task
   (`/api/task/by-id/<id>/`, falling back to `/api/task-id/<id>/` for older
   TubeArchivist versions) until it finishes.
6. When `TA_FOLLOW_DOWNLOAD` is enabled, the bot then watches
   `GET /api/task/by-name/download_pending/` (falling back to `/api/task-name/` on
   older versions) for a new download task and reports whether the download
   succeeded or failed (e.g. YouTube bot detection).

### Rescan subscriptions

`/rescan` starts the `update_subscribed` task via
`POST /api/task/by-name/update_subscribed/` (falling back to `/api/task-name/` on
older versions), which scans subscribed channels and playlists for missing videos
and adds them to the download queue.

## License

AGPL-3.0-or-later. See [LICENSE](LICENSE).
