# 兼容性说明

为保证已有部署升级后不丢失登录状态、主题设置或已上传的分块文件，以下标识符保留历史命名，请勿随意修改。

## Cookie：`tgstate_session`

- 位置：`app/api/auth.py`、`app/main.py`
- 用途：Web 会话 Cookie
- 修改后果：所有已登录用户会被强制退出，需要重新登录

## 本地存储：`tgstate_theme_pref`

- 位置：`app/templates/base.html`、`app/static/ui.js`、`app/templates/download.html`
- 用途：保存用户的亮色/暗色主题偏好
- 修改后果：现有用户的主题设置会重置

## 分块清单头：`tgstate-blob`

- 位置：`app/services/telegram_service.py`
- 用途：标识大文件分块上传后生成的 `.manifest` 清单文件
- 修改后果：已上传的大文件将无法被识别、拼接和下载

## 如果需要重命名

1. **Cookie**：新旧名称双读一段时间，登录时写入新名称并删除旧 Cookie，过渡期结束后再移除旧名称。
2. **localStorage**：读取时回退到旧键，写入时同时写入新键，下一版本再只保留新键。
3. **分块清单头**：历史文件无法批量迁移，读取逻辑必须长期兼容旧头；不建议修改。

> 这些是协议与持久化标识，不属于品牌展示内容。
