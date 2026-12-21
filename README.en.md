<div align="center">
  <img src="app/static/images/logo_word.png" alt="GramDrive Logo" width="420"/>

  <p><strong>Turn a Telegram channel into a self-hosted private drive and image host</strong></p>

  <p>
    <a href="https://github.com/ispace-top/GramDrive/releases"><img src="https://img.shields.io/github/v/release/ispace-top/GramDrive?style=flat-square" alt="Release"></a>
    <img src="https://img.shields.io/badge/python-3.11%2B-blue?style=flat-square" alt="Python">
    <a href="https://hub.docker.com/r/wapedkj/gramdrive"><img src="https://img.shields.io/docker/pulls/wapedkj/gramdrive?style=flat-square" alt="Docker Pulls"></a>
    <a href="LICENSE"><img src="https://img.shields.io/github/license/ispace-top/GramDrive?style=flat-square" alt="License"></a>
    <a href="https://github.com/ispace-top/GramDrive/stargazers"><img src="https://img.shields.io/github/stars/ispace-top/GramDrive?style=flat-square&color=e8b44c" alt="Stars"></a>
    <img src="https://img.shields.io/badge/platform-Linux%20%7C%20macOS%20%7C%20Windows-lightgrey?style=flat-square" alt="Platform">
  </p>

  <p><a href="README.md">中文</a> · English</p>
</div>

---

## 📸 Screenshots

<table>
  <tr>
    <td align="center"><img src="docs/screenshots/files.png" width="420" alt="File manager"><br/><sub>File manager: categories, search, batch actions</sub></td>
    <td align="center"><img src="docs/screenshots/image-host.png" width="420" alt="Image hosting"><br/><sub>Image host: thumbnails and one-click direct links</sub></td>
  </tr>
  <tr>
    <td align="center"><img src="docs/screenshots/downloads.png" width="420" alt="Download manager"><br/><sub>Download manager: automatic local sync</sub></td>
    <td align="center"><img src="docs/screenshots/stats.png" width="420" alt="Statistics"><br/><sub>Statistics: storage and downloads at a glance</sub></td>
  </tr>
</table>

---

## Contents

- [Screenshots](#-screenshots)
- [Overview](#overview)
- [Features](#features)
- [Architecture](#architecture)
- [Quick Start](#quick-start)
- [First-Time Setup](#first-time-setup)
- [Configuration](#configuration)
- [Using GramDrive](#using-gramdrive)
- [API Reference](#api-reference)
- [Reverse Proxy & Operations](#reverse-proxy--operations)
- [Performance & Limits](#performance--limits)
- [Security Notes](#security-notes)
- [Troubleshooting](#troubleshooting)
- [Development & Testing](#development--testing)
- [What's New in 1.0.0](#whats-new-in-100)
- [Roadmap](#roadmap)
- [Contributing, Credits & License](#contributing-credits--license)

---

## Overview

GramDrive is a small **FastAPI** service that stores files in a **Telegram channel** and exposes them through a web UI: upload, classify, preview, share, and optionally cache them locally.

It fits:

- Individuals or small teams who want a **private drive with no object-storage bill**;
- Markdown writers using Typora / PicGo who want automatic image uploads with direct links;
- People who already have a Telegram channel and want a browsable, searchable web front-end;
- Homelabs / NAS / VPS owners who want channel files **automatically mirrored to local disk**.

> **This is not an end-to-end encrypted drive.** Files live in Telegram's cloud (a private channel hides them from non-members). The web password only protects the UI and API. Do not treat Telegram as a confidential storage provider.

### How it works

```
Browser / PicGo
      │  HTTP
      ▼
┌──────────────────────────────┐
│ FastAPI (single process)      │
│ · session & API-key auth      │
│ · upload / download / thumbs  │
│ · background auto-download    │
└───────┬──────────────┬───────┘
        │              │
        ▼              ▼
  SQLite (metadata)   Telegram Bot API
  data/file_metadata.db   │
        │                 ▼
        │           Telegram channel (file blobs)
        ▼
  downloads/ (optional local cache)
```

- File blobs always live in the channel; the database stores metadata, settings, sessions and share IDs.
- Files **≥ 19.5 MB** are split into chunks plus a `.manifest` file and reassembled transparently on download.
- With auto-download enabled, files are mirrored to `DOWNLOADS/type/date/filename` and served from disk on later requests.

---

## Features

| Area | Capability | Notes |
|------|------------|-------|
| Files | Any file type | Images, video, audio, documents, archives… |
| | Auto classification | image / video / audio / document / other |
| | Search & sort | Filename search; sort by name, size, upload date |
| | Batch actions | Multi-select delete, copy links |
| | Inline preview | Images, video, audio, PDF, text (browser-dependent) |
| | Large-file chunking | ≥19.5 MB split to bypass the 20 MB Bot API download limit |
| | Short links | `/d/AbC123` and `/share/AbC123` |
| Image host | Thumbnails | 150 / 300 / 600 px, local-first, disk-cached |
| | Copy formats | URL, Markdown, HTML |
| | PicGo | Upload with `x-api-key` |
| Auto-download | Channel sync | Polls metadata and downloads new files |
| | Filters | Type, size range, concurrency, retries |
| | Layout | `downloads/image/2026-01-30/photo.jpg` |
| | Retry | Exponential backoff, 5 attempts by default |
| | Live progress | SSE, one queue per client |
| Stats | Dashboard | Count, size, type split, recent uploads, top downloads, tags |
| Security | Sessions | HttpOnly / SameSite=Lax cookie, `Secure` on HTTPS |
| | Password hashing | PBKDF2-SHA256, 260k iterations, legacy plaintext auto-upgrade |
| | Login throttling | 10 failures per IP per 5 minutes |
| | API key | Constant-time comparison |
| Engineering | Async I/O | FastAPI + httpx + python-telegram-bot |
| | SQLite WAL | Concurrent reads, serialized writes |
| | Containers | Non-root, healthcheck, amd64/arm64 |

---

## Architecture

### Stack

| Component | Version | Role |
|-----------|---------|------|
| Python | 3.11+ | Runtime |
| FastAPI | 0.110+ | Web framework |
| Uvicorn | 0.29+ | ASGI server |
| python-telegram-bot | 20.x / 21.x | Telegram Bot API |
| httpx | 0.26+ | Async HTTP (proxy / downloads) |
| SQLite | 3.x | Metadata, settings, sessions |
| Jinja2 | 3.1+ | Server-rendered pages |
| Pillow | 10+ | Thumbnails |
| sse-starlette | 1.5+ | Server-Sent Events |

### Design notes

**Composite file IDs.** Telegram `file_id`s can become invalid, while channel `message_id`s are permanent. Rows store `file_id` as `{message_id}:{telegram_file_id}` so files can be re-located or deleted later.

**Chunking and manifests.** At 19.5 MiB the uploader sends `name.partN` documents as replies to the first message, then a `name.manifest`:

```
tgstate-blob
original-name.ext
{msg_id}:{file_id}
{msg_id}:{file_id}
...
```

Downloads read the manifest and stream chunks in order; deletes remove the manifest and every chunk (10 concurrent deletes).

**Local-first serving.** Both `/d/{id}` and thumbnails check `local_path` first and serve from disk (with Range support); Telegram is only contacted on a miss.

**Event bus.** `app/events.py` broadcasts file changes (`/api/file-updates`) and download progress (`/api/downloads/progress-stream`) to per-subscriber queues, so slow clients cannot steal or block messages.

**Download acceleration.** For single files that support `Range`, the proxy issues parallel range requests, yields them in order, and applies backpressure through bounded queues (`threads × queue × 64 KB`). If Range is unsupported it falls back to a single stream. Chunked files are streamed sequentially.

### Layout

```
GramDrive/
├── app/
│   ├── main.py                 # app entry, unified auth middleware
│   ├── database.py             # SQLite layer (WAL, migrations, stats)
│   ├── bot_handler.py          # Telegram update handlers
│   ├── events.py               # broadcast event bus
│   ├── pages.py                # page routes
│   ├── version.py              # single source of version truth
│   ├── api/                    # auth, upload, files, downloads, thumbnails,
│   │                           # tags, stats, settings, SSE, common
│   ├── core/                   # config, security, utils, http client, logging
│   ├── services/               # telegram, auto-download, accelerator, thumbnails
│   ├── static/                 # css / js / images
│   └── templates/              # Jinja2 pages
├── tests/                      # pytest suite
├── scripts/locustfile.py       # load test
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
├── requirements-dev.txt
└── pyproject.toml
```

---

## Quick Start

### Prerequisites

- Docker 20.10+ (recommended) or Python 3.11+;
- A Bot Token from [@BotFather](https://t.me/BotFather);
- A Telegram channel where the bot is an **administrator** (send, delete, upload).

### Option 1: Docker Compose

```bash
git clone https://github.com/ispace-top/GramDrive.git
cd GramDrive

cp .env.example .env
# edit .env: at least BOT_TOKEN and CHANNEL_NAME

docker compose up -d --build
docker compose logs -f
```

The compose file uses **named volumes** so the non-root user (UID 10001) can write without extra steps:

```
gramdrive-data       -> /app/data (SQLite, thumbnail cache)
gramdrive-downloads  -> /app/downloads (auto-downloaded files)
```

Open `http://<host>:8000`.

> To use host directories instead, make them writable by UID 10001 first:
>
> ```bash
> mkdir -p ./data ./downloads
> sudo chown -R 10001:10001 ./data ./downloads
> ```
>
> Then replace the volumes with `./data:/app/data` and `./downloads:/app/downloads`.

### Option 2: Run from source

```bash
git clone https://github.com/ispace-top/GramDrive.git
cd GramDrive

python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate

pip install -r requirements.txt

cp .env.example .env             # optional; .env is loaded automatically
mkdir -p data downloads

uvicorn app.main:app --host 0.0.0.0 --port 8000
```

For development:

```bash
uvicorn app.main:app --reload
```

> **Do not use `--workers N` with N > 1.** Bot polling, SSE buses, the download queue and caches are process-local. Multiple workers mean duplicate bots, lost events and duplicated downloads. Scale with separate containers/bots or an external queue (not built in yet).

### Environment variables

| Variable | Required | Default | Description |
|----------|:--------:|---------|-------------|
| `BOT_TOKEN` | yes | - | Bot token |
| `CHANNEL_NAME` | yes | - | `@channel`, `-100...`, or a numeric user ID (bot DM as storage) |
| `PASS_WORD` | recommended | - | Admin password; empty keeps the app uninitialized and only `/welcome` is reachable |
| `PICGO_API_KEY` | no | - | Key for programmatic uploads |
| `BASE_URL` | no | `http://127.0.0.1:8000` | Public base URL for share links |
| `DATA_DIR` | no | `/app/data` (Docker) / `./data` | SQLite + thumbnail cache |
| `DOWNLOAD_DIR` | no | `/app/downloads` (Docker) / `./downloads` | Auto-download directory |
| `LOG_LEVEL` | no | `INFO` | `DEBUG` / `INFO` / `WARNING` / `ERROR` |
| `LOG_FILE` | no | - | Also write logs to a file |

> Precedence: **database (saved in UI) > environment > defaults**. Once you save settings in the UI, same-named environment variables are overridden until you reset the configuration.

---

## First-Time Setup

1. Open `http://<host>:8000`; without a password you are redirected to `/welcome`.
2. Set an admin password (minimum 4 characters).
3. Go to **Settings** and fill in:
   - **Bot Token**;
   - **Channel Name** (`@public_channel`, `-1001234567890`, or a numeric user ID);
   - optional **Base URL** (e.g. `https://drive.example.com`);
   - optional **PicGo API Key** and download concurrency.
4. Click **Test Bot Token**.
5. Click **Save & Apply** — the bot and auto-download service start immediately.
6. Upload a file from **Files**, or send one in the channel (the bot records it).

> The bot must be a channel administrator; otherwise you will see `Chat not found` or `not enough rights`.

---

## Configuration

### Auto-download (Downloads page)

| Setting | Default | Description |
|---------|---------|-------------|
| Enabled | on | Stops scanning when off |
| Download dir | `/app/downloads` | Use `./downloads` for local runs |
| File types | `image,video` | `image,video,audio,document,other,all` |
| Max size | 10 GiB | `0` = unlimited; affects auto-download only |
| Min size | 0 | Bytes |
| Concurrency | 3 | Simultaneous files, 1-16 |
| Max retries | 5 | Backoff: 30s, 60s, 120s… |
| Poll interval | 60s | Background scan interval |

```
downloads/
├── image/2026-01-30/photo_001.jpg
├── video/2026-01-30/demo.mp4
├── audio/2026-01-30/podcast.mp3
└── document/2026-01-29/contract.pdf
```

### Data locations

| Path | Contents |
|------|----------|
| `/app/data/file_metadata.db` | Metadata, settings, sessions, tags |
| `/app/data/thumbnails/` | Thumbnail cache |
| `/app/downloads/` | Auto-downloaded files |

Back up `/app/data` and `/app/downloads`; the blobs themselves stay in Telegram.

---

## Using GramDrive

### Files (`/`)

Upload via button or drag & drop; preview by clicking a row/card; search by filename; filter by type; toggle local/cloud; multi-select for batch copy/delete.

### Image host (`/image_hosting`)

Shows images only, loads `size=medium` thumbnails, copies URL/Markdown/HTML.

### Downloads (`/downloads`)

Live SSE progress, retry/failed tasks, delete local copies (Telegram copies remain), and “clear download markers” to re-queue failures.

### Stats (`/stats`)

Totals, type split, 7-day uploads, top 10 downloads, local cache size and tag count.

### Sharing

| Form | URL | Login required |
|------|-----|:---:|
| Short link | `/d/{short_id}` | no |
| With filename | `/d/{short_id}/{filename}` | no |
| Share page | `/share/{short_id}` | no |

The share page exposes direct URL, Markdown and HTML. **Anyone with the link can download** — treat shared links as public.

### PicGo / Typora

PicGo → Custom Web Upload:

| Field | Value |
|-------|-------|
| API URL | `https://your-domain/api/upload` |
| POST field | `file` |
| JSON path | `url` |
| Header | `x-api-key: <PICGO_API_KEY>` |

The response also contains `path`, `markdown` and `html`.

> With a web password set, PicGo must send the key in the `x-api-key` header; a form field alone will not bypass session auth.

---

## API Reference

### Auth rules

| Situation | Behavior |
|-----------|----------|
| No password | Treated as not initialized: everything except the welcome/config endpoints redirects to `/welcome` |
| Password set | All pages and APIs require the `tgstate_session` cookie except public paths |
| Public paths | `/login`, `/pwd`, `/welcome`, `/static/*`, `/d/*`, `/share/*`, `/api/auth/*` |
| Upload | Also accepts `x-api-key` or `Authorization: Bearer` |
| Authenticated on `/login` | Redirects to `/` |

```bash
curl -c cookies.txt -X POST http://127.0.0.1:8000/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"password":"your_password"}'

curl -b cookies.txt http://127.0.0.1:8000/api/files
```

Error shape:

```json
{
  "detail": {
    "status": "error",
    "code": "login_required",
    "message": "需要网页登录",
    "details": null
  }
}
```

### Files

| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/files` | List files |
| DELETE | `/api/files/{file_id}` | Delete file (chunks + DB row) |
| POST | `/api/batch_delete` | Body `{"file_ids":[...]}` |
| GET/HEAD | `/d/{identifier}` | Download by short_id or file_id |
| GET/HEAD | `/d/{identifier}/{filename}` | Download with filename |
| GET | `/share/{short_id}` | Share page |

`GET /api/files` query: `category` (`image|video|audio|document|other`, Chinese accepted), `sort_by` (`filename|filesize|upload_date`), `sort_order` (`asc|desc`), `local_only` (bool), `search` (string, `%`/`_` escaped).

Each item: `filename`, `file_id`, `filesize`, `upload_date`, `short_id`, `mime_type`, `local_path`, `retry_count`, `last_retry_time`, `download_status` (`pending|downloading|retrying|failed|completed`).

Download behavior: `HEAD` is answered from the database; single-file `Range` returns `206` after verifying Telegram supports it; chunked files are served in full sequentially (no byte seeking).

### Upload

```bash
curl -b cookies.txt -F "file=@photo.jpg" http://127.0.0.1:8000/api/upload
curl -H "x-api-key: $PICGO_API_KEY" -F "file=@photo.jpg" http://127.0.0.1:8000/api/upload
```

Response:

```json
{
  "file_id": "AbC123",
  "short_id": "AbC123",
  "download_path": "/d/AbC123",
  "path": "/d/AbC123",
  "url": "https://your-domain/d/AbC123",
  "filename": "photo.jpg",
  "size": 123456,
  "markdown": "![photo.jpg](https://your-domain/d/AbC123)",
  "html": "<img src=\"https://your-domain/d/AbC123\" alt=\"photo.jpg\">"
}
```

### Thumbnails

| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/thumbnail/{id}?size=small\|medium\|large` | JPEG thumbnail |
| DELETE | `/api/thumbnail/{id}` | Clear one file's cache |
| POST | `/api/thumbnail/clear-all` | Clear all |

Non-images return `415`. Thumbnails prefer local files, then Telegram, and are cached in `DATA_DIR/thumbnails`.

### Auto-download

| Method | Path | Description |
|--------|------|-------------|
| GET/POST | `/api/downloads/config` | Read / save config |
| GET | `/api/downloads/stats` | Cache stats |
| GET | `/api/downloads/local-files` | Local files with existence flags |
| DELETE | `/api/downloads/local-file` | Body `{"file_id":"..."}` |
| POST | `/api/downloads/clear-errors` | Re-queue failures |
| GET | `/api/downloads/progress-stream` | Progress SSE |

```bash
curl -b cookies.txt -X POST http://127.0.0.1:8000/api/downloads/config \
  -H "Content-Type: application/json" \
  -d '{"enabled":true,"download_dir":"/app/downloads","file_types":"image,video",
       "max_size":10737418240,"min_size":0,"max_retries":5}'
```

Progress event:

```json
{"task_id":"uuid","file_id":"123:ABC","filename":"movie.mp4",
 "status":"downloading","downloaded":10485760,"total_size":104857600,
 "progress":0.1,"speed":2.35}
```

`status`: `starting|downloading|completed|error`.

### File-change SSE

```bash
curl -N -b cookies.txt http://127.0.0.1:8000/api/file-updates
```

```json
{"action":"add","file_id":"123:ABC","short_id":"AbC123","filename":"photo.jpg",
 "filesize":1048576,"upload_date":"2026-01-30 12:34:56",
 "download_status":{"status":"pending","label":"待下载"}}
```

`action`: `add|update|delete`.

### Tags

| Method | Path | Description |
|--------|------|-------------|
| POST | `/api/tags/add` | `{"file_id":"...","tag":"work"}` |
| POST | `/api/tags/batch-add` | `{"file_id":"...","tags":["a","b"]}` |
| DELETE | `/api/tags/remove` | Same body (single) |
| GET | `/api/tags/file/{file_id}` | Tags of a file |
| GET | `/api/tags/all` | All tags with counts |
| GET | `/api/tags/search/{tag}` | Files by tag |

Tags are lower-cased; letters, digits, `_`, `-`, Chinese and spaces; 1-32 chars.

### Stats

| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/stats/dashboard` | Dashboard payload |
| GET | `/api/stats/local-files` | Local file list |

### Settings & verification

| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/app-config` | Status (secrets never returned) |
| POST | `/api/app-config/save` | Save without restarting the bot |
| POST | `/api/app-config/apply` | Save and apply (restart bot / downloader) |
| POST | `/api/set-password` | `{"password":"..."}` |
| POST | `/api/reset-config` | Reset everything |
| POST | `/api/verify/bot` | Validate a bot token |
| POST | `/api/verify/channel` | Send and delete a test message |

---

## Optional: Local Bot API Server (large forwarded files)

The official Bot API limits `getFile` downloads to about **20MB**. To auto-download and share larger forwarded files, run a **Local Bot API Server** in `--local` mode, which supports up to about **2GB**.

> This requires a Telegram account **API ID / API hash** from <https://my.telegram.org/apps>, not the bot token. Keep them secret and out of the repository.

### Deployment

1. Create an application at [my.telegram.org/apps](https://my.telegram.org/apps) and copy `api_id` / `api_hash`;
2. Add them to `.env`:

```bash
TELEGRAM_API_ID=123456
TELEGRAM_API_HASH=your_api_hash
```

3. Start with the local override:

```bash
docker compose -f docker-compose.yml -f docker-compose.local.yml up -d --build
```

The override starts a `telegram-bot-api` container and shares the `telegram-bot-api-data` volume:

- the local Bot API server writes files to `/var/lib/telegram-bot-api`;
- GramDrive mounts the same path read-only and serves/downloads large files directly;
- port 8081 is **not** published to the host.

### Verify

```bash
docker compose -f docker-compose.yml -f docker-compose.local.yml ps
docker logs -f gramdrive-bot-api
```

Forward a video larger than 20MB to the bot; it should be registered and auto-downloaded, and `/d/{short_id}` should work.

### Notes

- The local server must reach Telegram data centers; large files land in the shared volume first, then GramDrive copies them into `DOWNLOADS`;
- Default per-file limit is 2GB, configurable via `TELEGRAM_LOCAL_MAX_FILE_SIZE`;
- The official Bot API mode still enforces the ~20MB download limit.

## Reverse Proxy & Operations

### Nginx

```nginx
server {
    listen 443 ssl http2;
    server_name drive.example.com;

    client_max_body_size 0;
    proxy_read_timeout 3600s;
    proxy_send_timeout 3600s;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    location ~ ^/api/(file-updates|downloads/progress-stream)$ {
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_buffering off;
        proxy_cache off;
        add_header X-Accel-Buffering no;
    }
}
```

With HTTPS, login cookies become `Secure`; `X-Forwarded-Proto: https` is honored.

### Operations

```bash
docker compose logs -f --tail=200
docker compose restart
docker compose pull && docker compose up -d
docker compose exec gramdrive sh
```

`BASE_URL` must match the real scheme/domain; otherwise share links and Markdown image URLs point to the wrong host.

### Forgot password / reset

If you can still log in, change it in Settings (this invalidates other sessions). Otherwise run the reset helper with the same `DATA_DIR`:

```bash
DATA_DIR=./data python reset_config.py
```

It clears configuration and all sessions but **keeps file metadata**.

> Deleting `DATA_DIR/file_metadata.db` outright also removes file metadata — back it up first.

---

## Performance & Limits

- **Single process**: SSE buses, download queue, bot polling and caches are in-process. `--workers > 1` breaks behavior.
- **20 MB Bot API download limit**: handled by chunking, but chunked files are sequential and do not support HTTP Range (video seeking is limited).
- **Uploads**: Bot API supports up to 50 MB per document; this project splits at 19.5 MB, so practical limits depend on disk and Telegram rate limits.
- **SQLite**: great for a single instance and up to ~100k files; writes are serialized, reads use WAL snapshots.
- **Telegram rate limits**: mass deletes/uploads can hit `Too Many Requests`; chunk deletion is capped at 10 concurrent calls.
- **Oversized user-sent files**: the Bot API can only download files up to ~20MB. Files larger than that sent directly to a chat/channel are skipped by the bot; upload through the web UI or PicGo to enable chunking.
- **No resume for auto-download**: failures restart from byte 0 with backoff; a `__downloading_` marker older than 10 minutes is treated as stale and re-queued.
- **Thumbnails**: images only; sources over 50 MB are skipped; the first request may download the original from Telegram.

---

## Security Notes

- Passwords are stored as PBKDF2-SHA256 hashes; legacy plaintext is upgraded on successful login.
- Session cookies are `HttpOnly`, `SameSite=Lax` and `Secure` on HTTPS; they expire after 24 hours and are cleaned periodically (every 6 hours).
- Login failures are throttled per IP (10 / 5 minutes).
- Filenames are sanitized and local paths are checked for traversal on download/delete.
- All dynamic filenames are HTML-escaped in the frontend to prevent stored XSS.
- Still be aware:
  - **The bot token is stored in plaintext** in SQLite — protect `DATA_DIR` and backups.
  - **Share links are public**; anyone with `/d/{short_id}` can download without logging in.
  - **Telegram cloud storage is not end-to-end encrypted**; a private channel only hides content from non-members.
  - There is no multi-user or role model; this is a personal / trusted-team tool.

---

## Troubleshooting

| Symptom | Likely cause | Fix |
|---------|--------------|-----|
| `Conflict: terminated by other getUpdates request` | Same bot polled by two instances | Stop duplicates, wait ~10s, restart |
| Bot not “ready” | Bad token/channel, bot not admin | Use Test Bot Token / Verify Channel |
| Upload works but file not listed | Channel unauthorized / DB failure | Check `【Bot】` and `【数据库】` logs |
| Download 502/503 | Telegram unreachable, expired link, missing token | Check config and network |
| Auto-download stuck at pending | Disabled, filtered out by type/size, bot not ready | Check download config and `【下载服务】` logs |
| Auto-download fails | Network, expired URL, full disk | Fix cause, then “clear download markers” |
| Thumbnail 415 | Not an image | Expected |
| Thumbnail 500 | Corrupt/unsupported image, Pillow error | Clear cache, check logs |
| Share page 404 | Unknown short_id or deleted file | Use a fresh link |
| Video cannot seek | Chunked file has no Range support | Wait for local download, then play locally |
| Login redirect loop | Proxy missing HTTPS headers or cookies blocked | Set `X-Forwarded-Proto`, check cookies |
| API 401 | Session expired (24h) | Log in again |

```bash
docker compose logs --tail=200 gramdrive
docker compose logs gramdrive 2>&1 | grep -E "ERROR|CRITICAL"
docker compose logs gramdrive 2>&1 | grep "【下载服务】"
```

---

## Development & Testing

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt

ruff check app tests
ruff format app tests

pytest
```

Tests use temporary directories, so `data/` is untouched. They cover filename sanitization, path traversal, Range parsing, password hashing, and database CRUD/migrations/statistics.

Load testing:

```bash
locust -f scripts/locustfile.py --host http://127.0.0.1:8000
```

Before committing:

1. `ruff check app tests` passes;
2. `pytest` passes;
3. Never commit `.env`, `data/` or `downloads/`;
4. Use Conventional Commits (`fix:`, `feat:`, `docs:`…).

---

## What's New in 1.1.2

- The Settings → Telegram group now exposes optional Local Bot API Server fields: API base, File base, local mode toggle, local file root/mount and per-file limit (MB).
- These values are stored in the database with precedence **database > environment > defaults**; “Save & Apply” restarts the bot and downloader.
- Long explanatory text was removed from Settings and consolidated in the Guide's Local Bot API section.

## What's New in 1.1.1

- The Settings page now shows a **Large files / Local Bot API Server** status card: current API mode, per-file limit, API/File base URLs and shared-volume paths, plus setup steps and the restart command.
- The Guide page now covers Local Bot API Server (up to ~2GB): deployment, verification and caveats.
- `/api/app-config` now exposes `telegram` mode details for the UI.

## What's New in 1.1.0

- Added **Local Bot API Server (`--local`)** support for forwarded files up to about 2GB.
- GramDrive can read shared-volume local files directly, including direct serving, Range, thumbnails and auto-download.
- Added `docker-compose.local.yml`; official Bot API mode keeps the 20MB limit and explanation.

## What's New in 1.0.1

- Allow a **numeric Telegram user ID** as `CHANNEL_NAME`, so a bot DM can be used as the storage target (previously only `@username` or `-100...` were accepted).
- Fix small files showing as `0.00 MB`; sizes now adapt between `B / KB / MB / GB`.
- Add exception type and traceback to auto-download failure logs for easier diagnosis of transient network errors.
- Skip user-sent files above the ~20MB Bot API download limit so they no longer leave undownloadable records; in private chats the bot now explains the web/PicGo alternative.
- Increase the Telegram Bot HTTP connection pool to prevent `Pool timeout` during concurrent auto-downloads.

## What's New in 1.0.0

This release is the result of a full review and stabilization pass.

**Critical fixes**

- `get_download_url()` returned a relative `file_path`, breaking **all Telegram downloads and auto-sync**; it now builds `https://api.telegram.org/file/bot<token>/...`.
- `get_file_by_id()` omitted `local_path` / `mime_type`, which silently disabled **local-first serving, local-copy deletion and local thumbnails**.
- Thumbnail size keys were Chinese while the API used `small/medium/large`, causing `KeyError` and HTTP 500.
- `/share/{id}` referenced missing `download.html` / `error.html` templates, so every share page failed.
- The download loop could reference an unbound `settings` variable and kill the background task.
- Startup forced `auto_download_enabled = 1`, overriding a user's choice to disable it.
- `DOWNLOAD_MAX_RETRIES` was dropped on save and `DOWNLOAD_THREADS` was ignored by the settings model.
- Bot metadata registration was wrongly filtered by the auto-download size limit, hiding large files.

**Security**

- PBKDF2 password hashing with legacy upgrade; login throttling; constant-time comparisons.
- Uploads, tags, thumbnail mutations and SSE now follow one auth policy.
- Filename sanitization + path containment checks stop directory traversal.
- Frontend escaping eliminates stored XSS via filenames.
- Cookies set `Secure` automatically on HTTPS.

**Performance & stability**

- SQLite WAL, `busy_timeout`, foreign keys and indexes; reads no longer take the global lock.
- 1-second settings cache; session checks skipped for static assets.
- Rewritten download accelerator: bounded memory, ordered output, graceful fallback.
- SSE uses per-client queues, so slow clients cannot steal events.
- De-duplicated logging, quieter third-party loggers, static access at DEBUG.
- Periodic session cleanup.
- Fixed Docker bind-mount permissions and added healthchecks.

**Engineering**

- Single version source in `app/version.py`; removed unused `version_auto.py`.
- Added pytest suite, `requirements-dev.txt` and a Locust script.
- `.env` is now actually loaded.
- Runtime and dev dependencies are separated.

---

## Roadmap

- [ ] Multi-user accounts and expiring/read-only share links
- [ ] Resumable auto-download (Range + temp files)
- [ ] Channel history scan and metadata rebuild
- [ ] WebDAV / S3-compatible layer
- [ ] Tag management UI and tag filters
- [ ] Range support for chunked files (video seeking)
- [ ] Prometheus metrics and structured logs

---

## Contributing, Credits & License

### Contributing

1. Fork and create a feature branch;
2. Keep ruff style (line length 100, double quotes);
3. Add/update tests;
4. Use Conventional Commits.

### Credits

Thanks to the early contributors and:

[FastAPI](https://fastapi.tiangolo.com/) ·
[python-telegram-bot](https://github.com/python-telegram-bot/python-telegram-bot) ·
[httpx](https://www.python-httpx.org/) ·
[Pillow](https://python-pillow.org/) ·
[SQLite](https://www.sqlite.org/) ·
[Uvicorn](https://www.uvicorn.org/) ·
[Docker](https://www.docker.com/)

### License

[MIT License](LICENSE) © 2025 justhil · 2026 ispace

---

<p align="center">
  If GramDrive is useful to you, consider giving it a ⭐ <a href="https://github.com/ispace-top/GramDrive/stargazers">Star</a> or opening an <a href="https://github.com/ispace-top/GramDrive/issues">issue</a> with feedback.
</p>

---

<div align="center">
  <p>
    <a href="https://github.com/ispace-top/GramDrive">Home</a> ·
    <a href="https://github.com/ispace-top/GramDrive/issues">Issues</a> ·
    <a href="https://github.com/ispace-top/GramDrive/releases">Releases</a>
  </p>
  <sub>Built with FastAPI · Stored on Telegram</sub>
</div>
