<div align="center">
  <img src="app/static/images/logo_word.png" alt="GramDrive Logo" width="420"/>

  <p><strong>把 Telegram 频道变成可自托管的私有网盘与图床</strong></p>

  <p>
    <a href="https://github.com/ispace-top/GramDrive/releases"><img src="https://img.shields.io/github/v/release/ispace-top/GramDrive?style=flat-square" alt="Release"></a>
    <img src="https://img.shields.io/badge/python-3.11%2B-blue?style=flat-square" alt="Python">
    <a href="https://hub.docker.com/r/wapedkj/gramdrive"><img src="https://img.shields.io/docker/pulls/wapedkj/gramdrive?style=flat-square" alt="Docker Pulls"></a>
    <a href="LICENSE"><img src="https://img.shields.io/github/license/ispace-top/GramDrive?style=flat-square" alt="License"></a>
    <a href="https://github.com/ispace-top/GramDrive/stargazers"><img src="https://img.shields.io/github/stars/ispace-top/GramDrive?style=flat-square&color=e8b44c" alt="Stars"></a>
    <img src="https://img.shields.io/badge/platform-Linux%20%7C%20macOS%20%7C%20Windows-lightgrey?style=flat-square" alt="Platform">
  </p>

  <p>中文 · <a href="README.en.md">English</a></p>
</div>

---

## 📸 界面预览

<table>
  <tr>
    <td align="center"><img src="docs/screenshots/files.png" width="420" alt="文件管理"><br/><sub>文件管理：分类、搜索、批量操作</sub></td>
    <td align="center"><img src="docs/screenshots/image-host.png" width="420" alt="图床模式"><br/><sub>图床模式：缩略图与一键复制直链</sub></td>
  </tr>
  <tr>
    <td align="center"><img src="docs/screenshots/downloads.png" width="420" alt="下载管理"><br/><sub>下载管理：自动同步到本地</sub></td>
    <td align="center"><img src="docs/screenshots/stats.png" width="420" alt="数据统计"><br/><sub>数据统计：容量与下载概览</sub></td>
  </tr>
</table>

---

## 目录

- [界面预览](#-界面预览)
- [项目简介](#项目简介)
- [核心特性](#核心特性)
- [技术架构](#技术架构)
- [快速开始](#快速开始)
- [首次配置](#首次配置)
- [配置项](#配置项)
- [使用指南](#使用指南)
- [API 参考](#api-参考)
- [反向代理与运维](#反向代理与运维)
- [性能与限制](#性能与限制)
- [安全说明](#安全说明)
- [常见问题](#常见问题)
- [开发与测试](#开发与测试)
- [1.0.0 主要变更](#100-主要变更)
- [路线图](#路线图)
- [贡献、致谢与许可](#贡献致谢与许可)

---

## 项目简介

GramDrive 是一个基于 **FastAPI** 的轻量级文件服务：它把 **Telegram 频道**作为文件的实际存储后端，通过 Web 界面完成上传、分类、预览、分享与本地缓存。

它适合以下场景：

- 个人或小团队想要一个**零对象存储成本**的私有网盘；
- 用 Typora / PicGo 写 Markdown，希望图片自动上传并返回直链；
- 已经有 Telegram 频道，希望把里面的文件整理成可浏览、可搜索、可分享的网页；
- 想把频道文件**自动同步一份到本地**（NAS、VPS、树莓派均可）。

> **它不是**端到端加密网盘。文件保存在 Telegram 云端（私有频道仅成员可见），本项目的密码保护只作用于 Web 界面与 API；请勿将敏感数据交给任何第三方服务，包括 Telegram。

### 它如何工作

```
浏览器 / PicGo
      │  HTTP
      ▼
┌──────────────────────────────┐
│ FastAPI（本进程）             │
│ · 会话与 API Key 鉴权         │
│ · 上传 / 下载 / 缩略图        │
│ · 自动下载服务（后台协程）     │
└───────┬──────────────┬───────┘
        │              │
        ▼              ▼
   SQLite（元数据）   Telegram Bot API
   data/file_metadata.db   │
        │                  ▼
        │            Telegram 频道（文件实体）
        ▼
  downloads/（可选的本地缓存）
```

- **文件实体**始终在 Telegram 频道中，数据库只保存元数据与分享 ID；
- **19.5 MB 以上**的文件会被自动切分为多个分块 + 一个 `.manifest` 清单，下载时透明拼接；
- 开启自动下载后，文件会被同步到 `DOWNLOADS/类型/日期/文件名`，再次访问时优先走本地磁盘。

---

## 核心特性

| 分类 | 能力 | 说明 |
|------|------|------|
| 文件管理 | 多类型上传 | 图片、视频、音频、文档、压缩包等任意格式 |
| | 自动分类 | 按 MIME / 扩展名归类为 图片 / 视频 / 音频 / 文档 / 其他 |
| | 搜索与排序 | 文件名模糊搜索，按名称 / 大小 / 上传时间排序 |
| | 批量操作 | 多选删除、批量复制链接 |
| | 在线预览 | 图片、视频、音频、PDF、文本（依赖浏览器能力） |
| | 大文件分块 | ≥19.5 MB 自动分块，绕过 Bot API 20 MB 下载限制 |
| | 短链分享 | `/d/AbC123` 与 `/share/AbC123` |
| 图床 | 缩略图 | 150 / 300 / 600 三档，本地文件优先生成，磁盘缓存 |
| | 多格式复制 | URL、Markdown、HTML |
| | PicGo 集成 | 通过 `x-api-key` 上传 |
| 自动下载 | 频道同步 | 轮询数据库中的新文件并下载到本地 |
| | 过滤规则 | 类型、大小范围、并发数、重试次数 |
| | 目录组织 | `downloads/image/2026-01-30/photo.jpg` |
| | 重试 | 指数退避，默认最多 5 次 |
| | 实时进度 | SSE 推送，每个客户端独立订阅 |
| 统计 | 仪表板 | 文件数、总容量、类型分布、最近上传、热门下载、标签数 |
| 安全 | 会话认证 | HttpOnly / SameSite=Lax Cookie，HTTPS 下自动 Secure |
| | 密码存储 | PBKDF2-SHA256（26 万次迭代），兼容历史明文并自动升级 |
| | 登录限流 | 单 IP 5 分钟内最多 10 次失败 |
| | API Key | 恒定时间比较，用于程序化上传 |
| 工程 | 异步 I/O | FastAPI + httpx + python-telegram-bot |
| | SQLite WAL | 读写并发，写操作串行化 |
| | 容器化 | 多阶段构建、非 root 运行、健康检查、amd64/arm64 |

---

## 技术架构

### 技术栈

| 组件 | 版本 | 用途 |
|------|------|------|
| Python | 3.11+ | 运行环境 |
| FastAPI | 0.110+ | Web 框架与依赖注入 |
| Uvicorn | 0.29+ | ASGI 服务器 |
| python-telegram-bot | 20.x / 21.x | Telegram Bot API |
| httpx | 0.26+ | 异步 HTTP 客户端（下载 / 代理） |
| SQLite | 3.x | 元数据、配置、会话 |
| Jinja2 | 3.1+ | 服务端模板 |
| Pillow | 10+ | 缩略图 |
| sse-starlette | 1.5+ | Server-Sent Events |

### 关键设计

**1. 复合文件 ID**

Telegram 的 `file_id` 在 Bot 迁移或部分场景下会失效，而频道内的 `message_id` 永久有效。数据库中的 `file_id` 实际保存为：

```
{message_id}:{telegram_file_id}
```

这样即使 `file_id` 变化，也能通过消息 ID 重新定位/删除文件。

**2. 分块与清单**

- 阈值：`19.5 MiB`（`CHUNK_SIZE_BYTES`）；
- 每个分块以 `原文件名.partN` 上传，作为第一条消息的回复；
- 最后上传 `原文件名.manifest`，内容格式固定：

```
tgstate-blob
原始文件名
{msg_id}:{file_id}
{msg_id}:{file_id}
...
```

下载大文件时，服务端先读取清单，再按顺序拉取分块并拼接；删除时会并发删除清单与全部分块。

**3. 本地优先**

下载管理开启后，文件会落到本地目录。`/d/{id}` 与缩略图接口都会先检查数据库中的 `local_path`，命中本地文件时直接由磁盘提供（支持 Range），未命中才回源 Telegram。

**4. 事件总线**

`app/events.py` 提供基于 `asyncio.Queue` 的广播总线：

- `/api/file-updates`：文件新增、删除、下载状态变化；
- `/api/downloads/progress-stream`：下载进度；
- 每个订阅者拥有独立队列，慢客户端只会丢弃旧消息，不会影响其他客户端。

**5. 下载加速**

对支持 `Range` 的单文件，服务端会并发发起多个分段请求，按顺序输出，并使用容量受限的队列做背压，内存占用约为 `线程数 × 队列长度 × 64 KB`；服务端不支持 Range 时自动回退为单流下载。分块文件按顺序串行输出，暂不支持随机定位。

### 目录结构

```
GramDrive/
├── app/
│   ├── main.py                 # 应用入口、统一鉴权中间件
│   ├── database.py             # SQLite 访问层（WAL、迁移、统计）
│   ├── bot_handler.py          # Telegram 消息处理
│   ├── events.py               # 广播事件总线
│   ├── pages.py                # 页面路由
│   ├── version.py              # 唯一版本来源
│   ├── api/
│   │   ├── auth.py             # 登录 / 登出 / 限流
│   │   ├── upload.py           # 上传（会话 / API Key）
│   │   ├── files.py            # 文件列表、下载、删除
│   │   ├── downloads.py        # 自动下载配置、本地文件、进度 SSE
│   │   ├── thumbnail.py        # 缩略图接口
│   │   ├── tags.py             # 标签
│   │   ├── stats.py            # 统计
│   │   ├── settings.py         # 配置读取 / 保存 / 验证
│   │   ├── sse.py              # 文件变更 SSE
│   │   └── common.py           # 统一错误与上传鉴权
│   ├── core/
│   │   ├── config.py           # 配置优先级：数据库 > 环境变量 > 默认值
│   │   ├── security.py         # 密码哈希 / 恒定时间比较
│   │   ├── utils.py            # 文件名净化、路径校验、Range 解析
│   │   ├── http_client.py      # 生命周期、共享 HTTP 客户端
│   │   └── logging_config.py   # 统一日志
│   ├── services/
│   │   ├── telegram_service.py    # Telegram 上传 / 下载 / 删除
│   │   ├── download_service.py    # 自动下载后台服务
│   │   ├── download_accelerator.py# Range 并发下载
│   │   └── thumbnail_service.py   # 缩略图生成与缓存
│   ├── static/                 # ui.css / ui.js / main.js / 图片
│   └── templates/              # Jinja2 页面
├── tests/                      # pytest 单元测试
├── scripts/locustfile.py       # 压测脚本
├── Dockerfile
├── docker-compose.yml
├── requirements.txt            # 运行依赖
├── requirements-dev.txt        # 开发 / 测试依赖
└── pyproject.toml              # ruff / pytest 配置
```

---

## 快速开始

### 前置条件

- Docker 20.10+（推荐）或 Python 3.11+；
- 一个 Telegram Bot Token（[@BotFather](https://t.me/BotFather)）；
- 一个 Telegram 频道，并把 Bot 设为**管理员**（发送消息、删除消息、上传文件）。

### 方式一：Docker Compose（推荐）

```bash
git clone https://github.com/ispace-top/GramDrive.git
cd GramDrive

# 可选：预填配置（也可以启动后在网页里配置）
cp .env.example .env
# 编辑 .env，至少填写 BOT_TOKEN 与 CHANNEL_NAME

docker compose up -d --build
docker compose logs -f

# 或者直接使用预构建镜像（把 compose 中的 build 换成 image: wapedkj/gramdrive:latest）
docker pull wapedkj/gramdrive:latest
```

默认使用**命名卷**保存数据，容器以 UID 10001 运行，无需手动处理权限：

```
gramdrive-data       -> /app/data（SQLite、缩略图缓存）
gramdrive-downloads  -> /app/downloads（自动下载目录）
```

访问 `http://<服务器地址>:8000`。

> 想改成宿主机目录（方便备份/直接查看文件）时，需要让目录对 UID 10001 可写：
>
> ```bash
> mkdir -p ./data ./downloads
> sudo chown -R 10001:10001 ./data ./downloads
> ```
>
> 然后把 `docker-compose.yml` 中的卷替换为 `./data:/app/data` 与 `./downloads:/app/downloads`。

### 方式二：直接运行源码

```bash
git clone https://github.com/ispace-top/GramDrive.git
cd GramDrive

python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate

pip install -r requirements.txt

cp .env.example .env             # 可选，程序会自动读取项目根目录的 .env
mkdir -p data downloads

uvicorn app.main:app --host 0.0.0.0 --port 8000
```

开发时可用热重载：

```bash
uvicorn app.main:app --reload
```

> **不要使用 `--workers N`（N>1）**。Bot 长轮询、SSE 事件总线、下载队列、单例缓存都工作在单进程内，多 worker 会导致重复 Bot 实例、消息丢失与重复下载。需要扩容时请使用多容器 + 独立 Bot，或改用外部消息队列（当前版本未内置）。

### 环境变量

| 变量 | 必需 | 默认值 | 说明 |
|------|:----:|--------|------|
| `BOT_TOKEN` | 是 | - | Bot Token |
| `CHANNEL_NAME` | 是 | - | `@channel`、`-100...`，或纯数字用户 ID（Bot 私聊作为存储） |
| `PASS_WORD` | 建议 | - | 管理员密码；留空时应用处于未初始化状态，仅可访问 `/welcome` 引导页 |
| `PICGO_API_KEY` | 否 | - | 程序化上传密钥 |
| `BASE_URL` | 否 | `http://127.0.0.1:8000` | 生成分享链接的对外地址 |
| `DATA_DIR` | 否 | `/app/data`（Docker）/ `./data` | SQLite 与缩略图目录 |
| `DOWNLOAD_DIR` | 否 | `/app/downloads`（Docker）/ `./downloads` | 自动下载目录 |
| `LOG_LEVEL` | 否 | `INFO` | `DEBUG` / `INFO` / `WARNING` / `ERROR` |
| `LOG_FILE` | 否 | - | 同时写入日志文件 |

> 配置优先级：**数据库（网页保存） > 环境变量 > 代码默认值**。在网页保存过配置后，环境变量中同名字段会被数据库值覆盖；可通过“重置所有配置”恢复。

---

## 首次配置

1. 打开 `http://<地址>:8000`，未设置密码时会自动跳转 `/welcome`；
2. 设置管理员密码（至少 4 个字符）；
3. 进入「系统设置」，填写：
   - **Bot Token**；
   - **Channel Name**（`@public_channel`、私有频道 `-1001234567890`，或纯数字用户 ID）；
   - 可选：**Base URL**（例如 `https://drive.example.com`，用于生成正确的分享链接）；
   - 可选：**PicGo API Key**、下载线程数；
4. 点击「测试 Bot Token」确认连通；
5. 点击「保存并应用」，Bot 与自动下载服务会立即启动；
6. 回到「文件管理」上传第一个文件，或在频道中直接发送文件（Bot 会自动登记）。

> Bot 必须是频道管理员，否则会出现 `Chat not found` / `not enough rights`。

---

## 配置项

### 自动下载（「下载管理」页面）

| 配置 | 默认值 | 说明 |
|------|--------|------|
| 启用自动下载 | 开 | 关闭后不再扫描新文件 |
| 下载目录 | `/app/downloads` | 容器内路径；本地运行建议改为 `./downloads` |
| 文件类型 | `image,video` | 可选 `image,video,audio,document,other,all`，逗号分隔 |
| 最大文件大小 | 10 GiB | `0` 表示不限制；仅影响自动下载，不影响上传/分享 |
| 最小文件大小 | 0 | 字节 |
| 并发下载数 | 3 | 同时下载的文件数量，1-16 |
| 重试次数 | 5 | 失败后指数退避（30s、60s、120s…） |
| 轮询间隔 | 60s | 后台扫描数据库的间隔 |

下载目录结构：

```
downloads/
├── image/2026-01-30/photo_001.jpg
├── video/2026-01-30/demo.mp4
├── audio/2026-01-30/podcast.mp3
└── document/2026-01-29/contract.pdf
```

### 数据库存储

| 路径 | 内容 |
|------|------|
| `/app/data/file_metadata.db` | 文件元数据、配置、会话、标签 |
| `/app/data/thumbnails/` | 缩略图缓存 |
| `/app/downloads/` | 自动下载的文件 |

备份时只需备份 `/app/data` 与 `/app/downloads`；文件实体仍在 Telegram。

---

## 使用指南

### 文件管理（`/`）

- 点击「上传」选择或拖拽文件；大文件会自动分块；
- 点击文件行/卡片可在线预览；
- 顶部搜索框按文件名模糊搜索；
- 分类标签：全部 / 图片 / 视频 / 音频 / 文档 / 其他；
- 「本地/云端」切换可只看已缓存到本地的文件；
- 勾选多个文件后可批量复制链接或删除。

### 图床模式（`/image_hosting`）

- 只展示图片类型文件；
- 使用缩略图（`size=medium`）加载，点击可查看原图；
- 支持复制 URL / Markdown / HTML。

### 下载管理（`/downloads`）

- 查看正在下载、等待重试、下载失败的任务；
- 实时进度通过 SSE 推送；
- 可删除本地副本（不会删除 Telegram 上的文件）；
- 「清除下载标记」可让失败任务重新排队。

### 统计（`/stats`）

展示总文件数、总容量、下载次数、类型分布、近 7 天上传、Top 10 热门文件、本地缓存统计与标签数。

### 分享

| 形式 | 地址 | 是否需要登录 |
|------|------|:---:|
| 短链下载 | `/d/{short_id}` | 否 |
| 带文件名下载 | `/d/{short_id}/{filename}` | 否 |
| 分享页 | `/share/{short_id}` | 否 |

分享页会生成直链、Markdown、HTML 三种格式。直链无需登录即可下载，**请自行评估文件敏感度**；如需完全私有，请勿分享链接。

### PicGo / Typora

1. PicGo → 图床设置 → 自定义 Web 图床：

   | 字段 | 值 |
   |------|-----|
   | API 地址 | `https://your-domain/api/upload` |
   | POST 参数名 | `file` |
   | JSON 路径 | `url` |
   | 自定义 Header | `x-api-key: <PICGO_API_KEY>` |

2. 返回体同时包含 `url`（绝对地址）、`path`（相对地址）、`markdown`、`html`，可按客户端需要选择 JSON 路径。

> 当设置了网页密码时，PicGo 必须使用 `x-api-key` 请求头；仅把密钥放在表单字段中不会绕过登录校验。

---

## API 参考

### 认证规则

| 场景 | 行为 |
|------|------|
| 未设置密码 | 视为未完成初始化：除引导页与配置接口外，所有请求重定向到 `/welcome` |
| 已设置密码 | 除公开路径外，页面与接口都要求 `tgstate_session` 会话 |
| 公开路径 | `/login`、`/pwd`、`/welcome`、`/static/*`、`/d/*`、`/share/*`、`/api/auth/*` |
| 上传接口 | 额外允许 `x-api-key` / `Authorization: Bearer` |
| 已登录访问 `/login` | 重定向到 `/` |

登录：

```bash
curl -c cookies.txt -X POST http://127.0.0.1:8000/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"password":"your_password"}'
```

后续请求携带 Cookie：

```bash
curl -b cookies.txt http://127.0.0.1:8000/api/files
```

错误统一为：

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

登录接口本身返回 `{"status":"error","message":"密码错误"}`（401）或 429（限流）。

### 文件

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/files` | 文件列表 |
| DELETE | `/api/files/{file_id}` | 删除文件（同时删除分块与数据库记录） |
| POST | `/api/batch_delete` | 批量删除，Body `{"file_ids":[...]}` |
| GET/HEAD | `/d/{identifier}` | 下载（short_id 或 file_id） |
| GET/HEAD | `/d/{identifier}/{filename}` | 带文件名的下载链接 |
| GET | `/share/{short_id}` | 分享页 |

`GET /api/files` 参数：

| 参数 | 类型 | 说明 |
|------|------|------|
| `category` | string | `image` / `video` / `audio` / `document` / `other`（也接受中文） |
| `sort_by` | string | `filename` / `filesize` / `upload_date` |
| `sort_order` | string | `asc` / `desc` |
| `local_only` | bool | 仅返回已下载到本地的文件 |
| `search` | string | 文件名模糊搜索（`%`、`_` 会被转义） |

响应为数组，每项包含：`filename`、`file_id`、`filesize`、`upload_date`、`short_id`、`mime_type`、`local_path`、`retry_count`、`last_retry_time`、`download_status`。

`download_status` 取值：`pending` / `downloading` / `retrying` / `failed` / `completed`。

下载支持：

- `HEAD` 请求（返回元数据，不访问 Telegram）；
- 单文件 `Range: bytes=...`（返回 `206`，服务端会先探测 Telegram 是否支持 Range）；
- 分块文件完整下载（不支持按字节定位）。

### 上传

| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/api/upload` | `multipart/form-data`，字段名 `file` |

```bash
# 会话认证
curl -b cookies.txt -F "file=@photo.jpg" http://127.0.0.1:8000/api/upload

# API Key
curl -H "x-api-key: $PICGO_API_KEY" -F "file=@photo.jpg" http://127.0.0.1:8000/api/upload
```

响应：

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

### 缩略图

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/thumbnail/{id}?size=small\|medium\|large` | 获取缩略图（JPEG） |
| DELETE | `/api/thumbnail/{id}` | 清除该文件缓存 |
| POST | `/api/thumbnail/clear-all` | 清除全部缓存 |

非图片文件返回 `415`。缩略图优先使用本地文件，其次从 Telegram 拉取原图；结果缓存到 `DATA_DIR/thumbnails`。

### 自动下载

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/downloads/config` | 读取配置 |
| POST | `/api/downloads/config` | 保存配置（JSON） |
| GET | `/api/downloads/stats` | 本地缓存统计 |
| GET | `/api/downloads/local-files` | 本地文件列表（含文件是否存在） |
| DELETE | `/api/downloads/local-file` | 删除本地副本，Body `{"file_id":"..."}` |
| POST | `/api/downloads/clear-errors` | 清除下载占位符，重新排队 |
| GET | `/api/downloads/progress-stream` | 下载进度 SSE |

保存配置示例：

```bash
curl -b cookies.txt -X POST http://127.0.0.1:8000/api/downloads/config \
  -H "Content-Type: application/json" \
  -d '{
    "enabled": true,
    "download_dir": "/app/downloads",
    "file_types": "image,video",
    "max_size": 10737418240,
    "min_size": 0,
    "max_retries": 5
  }'
```

进度事件：

```json
{
  "task_id": "uuid",
  "file_id": "123:ABC",
  "filename": "movie.mp4",
  "status": "downloading",
  "downloaded": 10485760,
  "total_size": 104857600,
  "progress": 0.1,
  "speed": 2.35
}
```

`status` 取值：`starting` / `downloading` / `completed` / `error`。

### 文件变更 SSE

```bash
curl -N -b cookies.txt http://127.0.0.1:8000/api/file-updates
```

事件示例：

```json
{
  "action": "add",
  "file_id": "123:ABC",
  "short_id": "AbC123",
  "filename": "photo.jpg",
  "filesize": 1048576,
  "upload_date": "2026-01-30 12:34:56",
  "download_status": {"status": "pending", "label": "待下载"}
}
```

`action` 取值：`add` / `update` / `delete`。

### 标签

| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/api/tags/add` | Body `{"file_id":"...","tag":"work"}` |
| POST | `/api/tags/batch-add` | Body `{"file_id":"...","tags":["a","b"]}` |
| DELETE | `/api/tags/remove` | Body 同上（单个） |
| GET | `/api/tags/file/{file_id}` | 文件的标签 |
| GET | `/api/tags/all` | 全部标签及计数 |
| GET | `/api/tags/search/{tag}` | 按标签查文件 |

标签会被规范化为小写，允许字母、数字、下划线、连字符、中文与空格，长度 1-32。

### 统计

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/stats/dashboard` | 仪表板数据 |
| GET | `/api/stats/local-files` | 本地文件列表 |

### 配置与验证

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/app-config` | 读取配置状态（不返回明文密钥） |
| POST | `/api/app-config/save` | 仅保存，不重启 Bot |
| POST | `/api/app-config/apply` | 保存并应用（重启 Bot / 下载服务） |
| POST | `/api/set-password` | Body `{"password":"..."}` |
| POST | `/api/reset-config` | 重置全部配置 |
| POST | `/api/verify/bot` | 验证 Bot Token |
| POST | `/api/verify/channel` | 向频道发送并删除一条测试消息 |

---

## 可选：Local Bot API Server（支持大文件转发）

默认使用 Telegram 官方 Bot API，`getFile` 只能下载约 **20MB** 的文件。若需要自动下载/分享更大的转发文件，可以额外启动一个 **Local Bot API Server**（`--local` 模式），支持最大约 **2GB**。

> 这需要 Telegram 账号的 **API ID / API Hash**（从 <https://my.telegram.org/apps> 创建），不是 Bot Token。API ID/Hash 属于敏感凭证，不要提交到仓库。

### 部署

1. 在 [my.telegram.org/apps](https://my.telegram.org/apps) 创建应用，获取 `api_id` 和 `api_hash`；
2. 在 `.env` 中添加：

```bash
TELEGRAM_API_ID=123456
TELEGRAM_API_HASH=your_api_hash
```

3. 使用本地 Bot API 覆盖文件启动：

```bash
docker compose -f docker-compose.yml -f docker-compose.local.yml up -d --build
```

Compose 会额外启动 `telegram-bot-api` 容器，并让两个容器共享 `telegram-bot-api-data` 卷：

- Local Bot API Server 将文件写入 `/var/lib/telegram-bot-api`；
- GramDrive 以只读方式挂载同一路径，直接读取大文件；
- `telegram-bot-api` 的 8081 端口**不会**暴露到宿主机。

### 验证

```bash
docker compose -f docker-compose.yml -f docker-compose.local.yml ps
docker logs -f gramdrive-bot-api
```

向 Bot 私聊转发一个大于 20MB 的视频，Bot 应登记并自动下载；`/d/{short_id}` 也可以正常下载。

### 注意

- Local Bot API Server 需要能访问 Telegram 数据中心，首次下载大文件会先落到共享卷，再由 GramDrive 复制到 `DOWNLOADS`；
- 单文件上限默认 2GB，可通过 `TELEGRAM_LOCAL_MAX_FILE_SIZE` 调整；
- 不再需要 20MB 限制提示，但 Bot API 云模式仍保持该限制；
- 不使用本地服务器时，保持原来的 `docker-compose.yml` 即可。

## 反向代理与运维

### Nginx 示例

```nginx
server {
    listen 443 ssl http2;
    server_name drive.example.com;

    client_max_body_size 0;          # 不限制上传大小
    proxy_read_timeout 3600s;        # 大文件下载
    proxy_send_timeout 3600s;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    # SSE 需要关闭缓冲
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

配置 HTTPS 后，登录 Cookie 会自动带上 `Secure`；`X-Forwarded-Proto: https` 会被应用识别为安全连接。

### 常用运维命令

```bash
docker compose logs -f --tail=200          # 查看日志
docker compose restart                     # 重启
docker compose pull && docker compose up -d # 升级镜像
docker compose exec gramdrive sh           # 进入容器

# 备份
docker run --rm -v gramdrive_gramdrive-data:/data -v "$PWD":/backup alpine \
  tar czf /backup/gramdrive-data.tar.gz -C /data .
```

`BASE_URL` 必须与用户实际访问的协议和域名一致，否则分享链接与 Markdown 图片地址会指向错误地址。

### 忘记密码 / 重置

- 如果还能登录：在设置页修改密码（会注销其他会话）；
- 完全无法登录时，执行仓库根目录的 `reset_config.py`，它会清空配置与全部会话，但**保留文件元数据**：

```bash
DATA_DIR=./data python reset_config.py
```

> 直接删除 `DATA_DIR/file_metadata.db` 会连同文件元数据一起丢失，请先备份。

---

## 性能与限制

- **单进程**：SSE 总线、下载队列、Bot 轮询、单例缓存都在进程内，`--workers > 1` 会破坏行为；
- **Telegram Bot API 下载限制为 20 MB**：本项目用分块 + 清单绕过，但分块文件只能顺序下载，HTTP Range 对分块文件不生效（视频拖动进度条会受限）；
- **上传限制**：普通 Bot API 单文件上传上限为 50 MB，本项目在 19.5 MB 处切分，因此上限取决于磁盘与 Telegram 的频率限制；
- **SQLite**：适合单实例、十万级文件；写操作串行化，读操作使用 WAL 快照；
- **Telegram 频率限制**：批量删除 / 大量上传会触发 `Too Many Requests`，删除分块时已做 10 并发限制；
- **用户直发的超大文件**：Telegram Bot API 只能下载约 20MB 的文件；直接发到聊天/频道的超过 20MB 文件会被 Bot 跳过（不会登记），请通过网页或 PicGo 上传以启用自动分块。
- **自动下载不续传**：失败会按退避重试并从头下载；下载中的占位符超过 10 分钟会被视为陈旧并重新排队；
- **缩略图**：只处理图片；超大图片（>50 MB）会跳过；首次生成需要从 Telegram 拉取原图，较慢。

---

## 安全说明

- 密码使用 PBKDF2-SHA256 哈希存储；历史明文密码会在登录成功后自动升级；
- 会话 Cookie 为 `HttpOnly` + `SameSite=Lax`，HTTPS 下自动 `Secure`；默认 24 小时过期，每 6 小时清理一次；
- 登录失败限流：单 IP 5 分钟 10 次；
- 文件名会被净化，下载与删除本地文件时校验路径不越界；
- 前端所有动态文件名均已转义，避免存储型 XSS；
- 但请注意：
  - **Bot Token 以明文保存在 SQLite 中**，请保护 `DATA_DIR` 与备份文件；
  - **分享链接是公开的**，拿到 `/d/{short_id}` 的人无需登录即可下载；
  - **Telegram 云端不是端到端加密**，私有频道仅保证非成员不可见；
  - 本项目没有多用户 / 权限模型，只适合个人或可信团队使用。

---

## 常见问题

| 现象 | 可能原因 | 处理 |
|------|----------|------|
| `Conflict: terminated by other getUpdates request` | 同一个 Bot 被多个实例轮询 | 停止重复容器/进程，等待 10 秒再启动 |
| Bot 状态不是“就绪” | Token/频道错误，或 Bot 不是频道管理员 | 使用「测试 Bot Token」「验证频道」 |
| 上传成功但列表不显示 | 频道未授权 / 数据库写入失败 | 查看日志中 `【Bot】` 与 `【数据库】` |
| 下载 502 / 503 | Telegram 不可达、链接过期、未配置 Bot | 检查 `BOT_TOKEN` / `CHANNEL_NAME` 与网络 |
| 自动下载一直“待下载” | 未开启、类型/大小过滤、Bot 未就绪 | 检查下载配置与日志 `【下载服务】` |
| 自动下载失败 | 网络中断、链接过期、磁盘满 | 查看错误原因，修复后「清除下载标记」 |
| 缩略图 415 | 文件不是图片 | 正常行为 |
| 缩略图 500 | 原图损坏、格式不支持、Pillow 失败 | 清除缓存后重试，查看日志 |
| 分享页 404 | short_id 不存在或文件已删除 | 使用最新链接 |
| 视频无法拖动进度 | 分块文件不支持 Range | 等待自动下载完成后从本地播放 |
| 登录后一直跳登录页 | 反向代理未传递 HTTPS 或 Cookie 被清除 | 设置 `X-Forwarded-Proto`，检查浏览器 Cookie |
| 页面样式/接口 401 | 会话过期（24h） | 重新登录 |

排错时优先看日志：

```bash
docker compose logs --tail=200 gramdrive
# 只看错误
docker compose logs gramdrive 2>&1 | grep -E "ERROR|CRITICAL"
# 只看下载
docker compose logs gramdrive 2>&1 | grep "【下载服务】"
```

---

## 开发与测试

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt

# 代码检查与格式化
ruff check app tests
ruff format app tests

# 单元测试
pytest
```

测试使用临时目录，不会污染 `data/`；覆盖文件名净化、路径越界、Range 解析、密码哈希与数据库 CRUD/迁移/统计等逻辑。

压测：

```bash
locust -f scripts/locustfile.py --host http://127.0.0.1:8000
```

提交前请确认：

1. `ruff check app tests` 通过；
2. `pytest` 通过；
3. 不提交 `.env`、`data/`、`downloads/`；
4. 提交信息使用中文并遵循 Conventional Commits（`fix:`、`feat:`、`docs:` 等）。

---

## 1.1.2 设置页配置

- 系统设置 → Telegram 配置分组新增可选的 Local Bot API Server 参数：
  - Telegram API Base / File Base；
  - 是否启用 Local Bot API；
  - 本地文件根目录 / 挂载目录；
  - 单文件上限（MB）。
- 上述参数保存到数据库，优先级为数据库 > 环境变量 > 默认值；保存并应用后重启 Bot 与下载服务。
- 设置页的大段说明已移除，统一放在使用引导页的 Local Bot API 章节。
- 使用引导补充了 Web 配置入口说明。

## 1.1.1 文档与界面

- 系统设置页新增「大文件 / Local Bot API Server」状态卡片：
  - 当前 API 模式、单文件上限、API Base / File Base、共享卷路径；
  - API ID/Hash 配置步骤与重启命令。
- 使用引导新增 Local Bot API Server（最大约 2GB）部署、验证与注意事项章节。
- `/api/app-config` 增加 `telegram` 模式信息，页面不再依赖猜测当前限制。

## 1.1.0 新功能

- 新增 **Local Bot API Server（`--local`）** 支持，可下载并自动缓存最大约 2GB 的转发文件。
- GramDrive 可直接读取共享卷中的本地文件，支持直链服务、Range、缩略图与自动下载。
- 新增 `docker-compose.local.yml` 覆盖文件；官方 Bot API 模式保持 20MB 限制和提示。

## 1.0.1 修复

- 允许把**纯数字 Telegram 用户 ID** 作为 `CHANNEL_NAME`，可直接用 Bot 私聊作为存储目标（此前只接受 `@username` 或 `-100...`）。
- 修复小文件在文件列表中显示为 `0.00 MB` 的问题，改为 `B / KB / MB / GB` 自适应。
- 自动下载失败日志补充异常类型与堆栈，便于定位瞬时网络错误。
- 跳过超过 Bot API 20MB 下载限制的用户直发文件，避免出现无法下载的“幽灵记录”；私聊中会提示改走网页/PicGo 上传。
- 扩大 Telegram Bot HTTP 连接池，修复并发自动下载时出现 `Pool timeout` 的问题。

## 1.0.0 主要变更

本次版本对项目做了一次系统性审查与修复，重点包括：

**关键缺陷**

- 修复 `get_download_url()` 返回相对路径（`documents/file_1.pdf`）导致**所有 Telegram 下载与自动同步失败**的问题，现拼接 `https://api.telegram.org/file/bot<token>/...`；
- 修复 `get_file_by_id()` 未返回 `local_path` / `mime_type`，导致**本地文件优先、删除本地副本、缩略图本地生成全部失效**；
- 修复缩略图尺寸键为中文导致 `KeyError`、接口始终 500；
- 修复 `/share/{id}` 引用不存在的 `download.html` / `error.html` 导致分享页始终 500；
- 修复下载服务在读取配置异常时引用未绑定变量导致后台任务崩溃；
- 修复启动时强制把 `auto_download_enabled` 改回 1、忽略用户关闭的问题；
- 修复 `DOWNLOAD_MAX_RETRIES` 保存后被丢弃、`DOWNLOAD_THREADS` 被 Pydantic 忽略的问题；
- 修复 Bot 处理消息时错误地用“自动下载大小上限”过滤元数据，导致大文件无法登记。

**安全**

- 密码改为 PBKDF2 哈希，自动升级历史明文；登录增加限流与恒定时间比较；
- 上传、标签、缩略图写操作、SSE 等接口纳入统一鉴权；
- 文件名净化 + 路径越界校验，阻止目录穿越；
- 前端动态文件名统一转义，修复存储型 XSS；
- Cookie 根据协议自动设置 `Secure`。

**性能与稳定性**

- SQLite 启用 WAL、`busy_timeout`、外键与索引，读操作不再持锁；
- 配置读取增加 1 秒 TTL 缓存，登录校验跳过静态资源；
- 重写多线程下载加速器：有界内存、按序输出、失败回退；
- SSE 改为每客户端独立订阅，慢客户端不再抢消息；
- 日志去重，静态资源访问降为 DEBUG，第三方库降噪；
- 会话定期清理；
- 修复 Docker 绑定目录权限与健康检查。

**工程**

- 版本号统一到 `app/version.py`，移除重复且未被引用的 `version_auto.py`；
- 增加 pytest 测试、`requirements-dev.txt`、Locust 压测脚本；
- `.env` 现在会被真正加载；
- 开发/生产依赖拆分。

---

## 路线图

- [ ] 多用户与只读分享链接（带过期时间 / 密码）
- [ ] 自动下载断点续传（Range + 临时文件）
- [ ] 频道历史扫描与元数据重建（当前依赖 Bot 实时消息）
- [ ] WebDAV / S3 兼容层
- [ ] 标签批量管理与按标签筛选 UI
- [ ] 分块文件 Range 支持（播放器拖动进度）
- [ ] Prometheus 指标与结构化日志

---

## 贡献、致谢与许可

### 贡献

欢迎提交 Issue 与 PR：

1. Fork 并创建特性分支；
2. 保持现有代码风格（ruff，行宽 100，双引号）；
3. 补充或更新测试；
4. 提交信息使用中文，遵循 Conventional Commits。

### 致谢

感谢项目早期贡献者，以及以下开源项目：

[FastAPI](https://fastapi.tiangolo.com/) ·
[python-telegram-bot](https://github.com/python-telegram-bot/python-telegram-bot) ·
[httpx](https://www.python-httpx.org/) ·
[Pillow](https://python-pillow.org/) ·
[SQLite](https://www.sqlite.org/) ·
[Uvicorn](https://www.uvicorn.org/) ·
[Docker](https://www.docker.com/)

### 许可

[MIT License](LICENSE) © 2025 justhil · 2026 ispace

---

<p align="center">
  如果 GramDrive 帮到了你，欢迎点一个 ⭐ <a href="https://github.com/ispace-top/GramDrive/stargazers">Star</a>，或把问题与建议发到 <a href="https://github.com/ispace-top/GramDrive/issues">Issues</a>。
</p>

---

<div align="center">
  <p>
    <a href="https://github.com/ispace-top/GramDrive">主页</a> ·
    <a href="https://github.com/ispace-top/GramDrive/issues">问题反馈</a> ·
    <a href="https://github.com/ispace-top/GramDrive/releases">版本发布</a>
  </p>
  <sub>Built with FastAPI · Stored on Telegram</sub>
</div>
