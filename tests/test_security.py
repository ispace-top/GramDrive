"""密码哈希与常量时间比较测试。"""

from app.core.security import (
    constant_time_equals,
    hash_password,
    is_password_hash,
    verify_password,
)


def test_hash_roundtrip():
    hashed = hash_password("s3cret!")
    assert is_password_hash(hashed)
    assert "s3cret!" not in hashed
    assert verify_password("s3cret!", hashed) == (True, False)
    assert verify_password("wrong", hashed) == (False, False)


def test_same_password_different_salt():
    assert hash_password("abc123") != hash_password("abc123")


def test_legacy_plaintext_needs_rehash():
    assert verify_password("plain", "plain") == (True, True)
    assert verify_password("plain", "other") == (False, False)


def test_empty_values():
    assert verify_password("", "x") == (False, False)
    assert verify_password("x", "") == (False, False)


def test_malformed_hash():
    assert verify_password("x", "pbkdf2_sha256$bad") == (False, False)


def test_constant_time_equals():
    assert constant_time_equals("token", "token")
    assert not constant_time_equals("token", "other")
    assert not constant_time_equals(None, "token")
