"""GramDrive 版本信息（项目内唯一版本来源）。"""

__version__ = "1.1.2"
__author__ = "ispace"
__email__ = "kindom162@gmail.com"
__github__ = "https://github.com/ispace-top"
__repository__ = "https://github.com/ispace-top/GramDrive"
__license__ = "MIT"
__description__ = "基于 Telegram 的私有云存储与媒体中心"

# 版本历史（仅保留里程碑版本）
VERSION_HISTORY = [
    {
        "version": "1.1.2",
        "date": "2026-12",
        "changes": [
            "系统设置页将 Local Bot API 配置迁入 Telegram 配置分组，作为可选参数提供 Web 配置",
            "新增 Telegram API Base / File Base / Local Mode / 共享卷路径 / 单文件上限的数据库持久化",
            "使用引导补充 Web 配置入口；设置页移除大段说明，统一指向引导页",
        ],
    },
    {
        "version": "1.1.1",
        "date": "2026-12",
        "changes": [
            "系统设置页展示 Telegram API 模式、单文件上限、端点与共享卷路径",
            "使用引导新增 Local Bot API Server（最大 2GB）部署、验证与注意事项",
            "/api/app-config 返回 telegram 模式信息供页面展示",
        ],
    },
    {
        "version": "1.1.0",
        "date": "2026-12",
        "changes": [
            "新增 Local Bot API Server（--local）支持，可下载并缓存最大约 2GB 的转发文件",
            "支持共享卷本地文件直链、Range、缩略图与自动下载",
            "新增 docker-compose.local.yml，官方 Bot API 模式保持 20MB 限制提示",
        ],
    },
    {
        "version": "1.0.1",
        "date": "2026-12",
        "changes": [
            "允许将纯数字 Telegram 用户 ID 作为存储目标（此前仅接受 @username 或 -100...）",
            "修复小文件在列表中显示为 0.00 MB 的问题，改为 B/KB/MB/GB 自适应",
            "自动下载失败日志补充异常类型与堆栈，便于定位瞬时网络错误",
            "跳过超过 Bot API 20MB 下载限制的用户直发文件，避免登记后无法下载",
            "扩大 Telegram Bot HTTP 连接池，修复并发自动下载时的 Pool timeout",
        ],
    },
    {
        "version": "1.0.0",
        "date": "2026-12",
        "changes": [
            "修复 Telegram 下载链接为相对路径导致下载与自动同步全部失败的问题",
            "修复本地文件优先策略、缩略图尺寸映射与 /share 分享页缺失模板",
            "重写多线程下载加速器，内存占用有界并支持失败回退",
            "新增文件名与路径穿越防护、上传/标签/缩略图接口鉴权",
            "登录密码改为 PBKDF2 哈希存储，并加入失败限流与安全 Cookie",
            "SQLite 启用 WAL，读操作不再阻塞写操作，补齐迁移与索引",
            "补齐文件搜索、下载配置持久化与实时事件推送",
            "前端输出统一转义，修复存储型 XSS 风险",
        ],
    },
    {
        "version": "0.9.0",
        "date": "2026-01",
        "changes": [
            "自动下载与本地缓存",
            "统计仪表板、标签系统与图床页面",
            "PicGo API Key 上传支持",
        ],
    },
]
