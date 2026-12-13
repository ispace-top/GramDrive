"""密码哈希与校验。

数据库中的 ``PASS_WORD`` 现在以 PBKDF2-SHA256 形式保存，
同时兼容历史版本中保存的明文密码：校验成功后由调用方重新写入哈希。
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import secrets

_ALGORITHM = "pbkdf2_sha256"
_ITERATIONS = 260_000
_SALT_BYTES = 16


def _b64encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64decode(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(value + padding)


def is_password_hash(value: str | None) -> bool:
    """判断字符串是否为本模块生成的密码哈希。"""
    return bool(value) and value.startswith(f"{_ALGORITHM}$")


def hash_password(password: str) -> str:
    """使用随机盐对密码做 PBKDF2-SHA256 哈希。"""
    salt = secrets.token_bytes(_SALT_BYTES)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _ITERATIONS)
    return f"{_ALGORITHM}${_ITERATIONS}${_b64encode(salt)}${_b64encode(digest)}"


def verify_password(password: str, stored: str | None) -> tuple[bool, bool]:
    """校验密码。

    Returns:
        ``(是否匹配, 是否需要重新哈希)``。当 ``stored`` 是明文时，
        匹配成功会返回 ``(True, True)``，调用方应写入新的哈希。
    """
    candidate = (password or "").strip()
    stored = (stored or "").strip()

    if not candidate or not stored:
        return False, False

    if not is_password_hash(stored):
        matched = hmac.compare_digest(candidate, stored)
        return matched, matched

    parts = stored.split("$")
    if len(parts) != 4:
        return False, False

    _, iterations_str, salt_str, digest_str = parts
    try:
        iterations = int(iterations_str)
        salt = _b64decode(salt_str)
        expected = _b64decode(digest_str)
    except (ValueError, TypeError, binascii.Error):
        return False, False

    try:
        actual = hashlib.pbkdf2_hmac("sha256", candidate.encode("utf-8"), salt, iterations)
    except (ValueError, OverflowError):
        return False, False

    matched = hmac.compare_digest(actual, expected)
    # 迭代次数提升后自动升级哈希
    return matched, matched and iterations < _ITERATIONS


def constant_time_equals(left: str | None, right: str | None) -> bool:
    """恒定时间字符串比较，用于 API Key 等密钥校验。"""
    if not left or not right:
        return False
    return hmac.compare_digest(str(left), str(right))
