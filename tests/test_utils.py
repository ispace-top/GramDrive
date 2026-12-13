"""通用工具函数测试。"""

import pytest

from app.core.utils import (
    RangeNotSatisfiable,
    ensure_unique_path,
    format_size,
    parse_range_header,
    safe_join,
    sanitize_filename,
)


class TestSanitizeFilename:
    def test_keeps_normal_name(self):
        assert sanitize_filename("report.pdf") == "report.pdf"

    def test_keeps_chinese(self):
        assert sanitize_filename("年度报告 2026.docx") == "年度报告 2026.docx"

    def test_strips_directories(self):
        assert sanitize_filename("../../etc/passwd") == "passwd"
        assert sanitize_filename("C:\\Windows\\system32\\cmd.exe") == "cmd.exe"

    def test_replaces_reserved_chars(self):
        assert sanitize_filename('a<b>c:d"e|f?g*h.txt') == "a_b_c_d_e_f_g_h.txt"

    def test_removes_leading_dots(self):
        assert sanitize_filename(".hidden") == "hidden"

    def test_empty_fallback(self):
        assert sanitize_filename("   ") == "file"
        assert sanitize_filename(None) == "file"

    def test_truncates_long_names(self):
        result = sanitize_filename("x" * 500 + ".txt")
        assert len(result.encode("utf-8")) <= 180
        assert result.endswith(".txt")


class TestSafeJoin:
    def test_inside_base(self, tmp_path):
        result = safe_join(str(tmp_path), "sub", "file.txt")
        assert result == str(tmp_path / "sub" / "file.txt")

    def test_rejects_traversal(self, tmp_path):
        assert safe_join(str(tmp_path), "..", "outside.txt") is None

    def test_rejects_sibling_prefix(self, tmp_path):
        sibling = tmp_path.parent / f"{tmp_path.name}-evil"
        assert safe_join(str(tmp_path), "..", sibling.name, "x.txt") is None

    def test_empty_base(self):
        assert safe_join("", "file.txt") is None


class TestEnsureUniquePath:
    def test_appends_suffix(self, tmp_path):
        first = tmp_path / "photo.jpg"
        first.write_bytes(b"x")
        second = ensure_unique_path(str(tmp_path), "photo.jpg")
        assert second == str(tmp_path / "photo_1.jpg")

        (tmp_path / "photo_1.jpg").write_bytes(b"x")
        assert ensure_unique_path(str(tmp_path), "photo.jpg") == str(tmp_path / "photo_2.jpg")


class TestParseRangeHeader:
    def test_none(self):
        assert parse_range_header(None, 100) is None

    def test_normal_range(self):
        assert parse_range_header("bytes=0-99", 100) == (0, 99)

    def test_open_ended(self):
        assert parse_range_header("bytes=10-", 100) == (10, 99)

    def test_clamps_end(self):
        assert parse_range_header("bytes=0-999", 100) == (0, 99)

    def test_suffix_range(self):
        assert parse_range_header("bytes=-20", 100) == (80, 99)

    def test_multi_range_is_ignored(self):
        assert parse_range_header("bytes=0-1,5-6", 100) is None

    def test_invalid_unit(self):
        assert parse_range_header("items=0-1", 100) is None

    def test_out_of_bounds(self):
        with pytest.raises(RangeNotSatisfiable):
            parse_range_header("bytes=100-", 100)

    def test_empty_file(self):
        assert parse_range_header("bytes=0-0", 0) is None


def test_format_size():
    assert format_size(None) == "0 B"
    assert format_size(0) == "0 B"
    assert format_size(512) == "512 B"
    assert format_size(1024) == "1.00 KB"
    assert format_size(1536) == "1.50 KB"
    assert format_size(1024**3) == "1.00 GB"
