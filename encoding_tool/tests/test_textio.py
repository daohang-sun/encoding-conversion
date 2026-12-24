# -*- coding: utf-8 -*-
"""textio 模块单元测试（T-14）。"""

from __future__ import annotations

import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from encoding_tool.core import textio
from encoding_tool.tests import fixtures


class TestTextIO(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_save_text_and_backup(self):
        dest = self.tmp / "a.txt"
        res1 = textio.save_text("hello", dest, "utf-8")
        self.assertIsNone(res1.backup_path)
        self.assertEqual(dest.read_bytes(), b"hello")

        res2 = textio.save_text("world", dest, "utf-8", backup=True)
        self.assertIsNotNone(res2.backup_path)
        self.assertTrue(Path(res2.backup_path).exists())
        self.assertEqual(Path(res2.backup_path).read_bytes(), b"hello")
        self.assertEqual(dest.read_bytes(), b"world")

    def test_backup_timestamp_when_bak_exists(self):
        dest = self.tmp / "b.txt"
        dest.write_bytes(b"v0")
        res1 = textio.save_text("v1", dest, "utf-8", backup=True)
        self.assertEqual(Path(res1.backup_path).name, "b.txt.bak")
        res2 = textio.save_text("v2", dest, "utf-8", backup=True)
        self.assertNotEqual(res1.backup_path, res2.backup_path)
        self.assertTrue(Path(res2.backup_path).exists())
        self.assertIn(".bak.", Path(res2.backup_path).name)

    def test_atomic_write_failure_keeps_original(self):
        dest = self.tmp / "c.txt"
        dest.write_bytes(b"original")
        with mock.patch("encoding_tool.core.textio.os.replace",
                        side_effect=OSError("simulated failure")):
            with self.assertRaises(OSError):
                textio.save_text("new content", dest, "utf-8", backup=False)
        self.assertEqual(dest.read_bytes(), b"original")
        leftovers = [p.name for p in self.tmp.iterdir() if p.name.startswith(".encoding_tool_")]
        self.assertEqual(leftovers, [])

    def test_write_bom_and_newline(self):
        dest = self.tmp / "bom.txt"
        textio.save_text("a\r\nb", dest, "utf-8", write_bom=True, newline="LF")
        self.assertEqual(dest.read_bytes(), b"\xef\xbb\xbfa\nb")

        dest2 = self.tmp / "crlf.txt"
        textio.save_text("a\nb", dest2, "utf-8", newline="CRLF")
        self.assertEqual(dest2.read_bytes(), b"a\r\nb")

        dest3 = self.tmp / "keep.txt"
        textio.save_text("a\r\nb", dest3, "utf-8", newline="keep")
        self.assertEqual(dest3.read_bytes(), b"a\r\nb")

    def test_utf16_bom(self):
        data = textio.encode_text("hi", "utf-16", write_bom=True)
        self.assertTrue(data.startswith(b"\xff\xfe"))
        self.assertEqual(data.decode("utf-16"), "hi")

    def test_read_head_large_file_fast(self):
        path = self.tmp / "big.bin"
        with open(path, "wb") as fh:
            fh.write(b"HEAD")
            fh.seek(100 * 1024 * 1024 - 1)
            fh.write(b"\x00")
        self.assertEqual(path.stat().st_size, 100 * 1024 * 1024)
        t0 = time.perf_counter()
        head = textio.read_head(path, 1024 * 1024)
        elapsed = time.perf_counter() - t0
        self.assertEqual(len(head), 1024 * 1024)
        self.assertEqual(head[:4], b"HEAD")
        self.assertLess(elapsed, 0.1)

    def test_detect_newline(self):
        self.assertEqual(textio.detect_newline(fixtures.crlf()), "CRLF")
        self.assertEqual(textio.detect_newline(fixtures.lf()), "LF")
        self.assertEqual(textio.detect_newline(fixtures.cr()), "CR")
        self.assertEqual(textio.detect_newline(b"abc"), "NONE")
        self.assertEqual(textio.detect_newline("a\r\nb"), "CRLF")

    def test_binary_detection(self):
        self.assertTrue(textio.is_binary(fixtures.binary_blob()))
        self.assertFalse(textio.is_binary(fixtures.utf8_cn()))
        self.assertFalse(textio.is_binary(fixtures.utf16le()))
        self.assertFalse(textio.is_binary(fixtures.utf8_bom()))

    def test_transcode_file(self):
        src = self.tmp / "src_gbk.txt"
        src.write_bytes("中文测试".encode("gbk"))
        dest = self.tmp / "dest_utf8.txt"
        res = textio.transcode_file(src, dest, "gbk", "utf-8", backup=False)
        self.assertEqual(dest.read_text(encoding="utf-8"), "中文测试")
        self.assertEqual(res.encoding, "utf-8")

    def test_save_then_reprobe_top_is_target(self):
        from encoding_tool.core import probe
        src = self.tmp / "gbk.txt"
        src.write_bytes(fixtures.gbk_cn())
        dest = self.tmp / "utf8.txt"
        textio.transcode_file(src, dest, "gbk", "utf-8", backup=False)
        results = probe.probe_all(textio.read_head(dest), filename=str(dest))
        self.assertEqual(results[0].codec, "utf-8")

    def test_long_path_helper(self):
        lp = fixtures.long_path()
        converted = textio.to_long_path(lp)
        self.assertTrue(converted.startswith("\\\\?\\"))
        short = textio.to_long_path("C:\\a.txt")
        self.assertEqual(short, "C:\\a.txt")

    def test_atomic_write_long_path(self):
        """目标目录绝对路径超过 MAX_PATH 时，原子写（临时文件 + 替换）仍应成功。"""
        if os.name != "nt":
            self.skipTest("Windows 长路径场景")
        import shutil

        base = tempfile.mkdtemp(prefix="et_long_")
        try:
            long_dir = os.path.join(base, "a" * 60, "b" * 60, "c" * 60, "d" * 60)
            self.assertGreater(len(os.path.abspath(long_dir)), 260)
            os.makedirs(textio.to_long_path(long_dir))
            dest = os.path.join(long_dir, "长文件名.txt")
            self.assertGreater(len(os.path.abspath(dest)), 260)
            textio.atomic_write_bytes(dest, "内容".encode("utf-8"))
            with open(textio.to_long_path(dest), "rb") as fh:
                self.assertEqual(fh.read(), "内容".encode("utf-8"))
            # 覆盖写也可用
            textio.atomic_write_bytes(dest, b"second")
            self.assertEqual(textio.read_all(dest), b"second")
            shutil.rmtree(textio.to_long_path(os.path.abspath(long_dir)))
        finally:
            shutil.rmtree(base, ignore_errors=True)

    def test_human_size(self):
        self.assertEqual(textio.human_size(512), "512 B")
        self.assertEqual(textio.human_size(2048), "2.0 KB")

    def test_replace_with_retry_success_first_try(self):
        src = self.tmp / "r_src.txt"
        dest = self.tmp / "r_dest.txt"
        src.write_bytes(b"new")
        dest.write_bytes(b"old")
        textio.replace_with_retry(src, dest)
        self.assertEqual(dest.read_bytes(), b"new")
        self.assertFalse(src.exists())

    def test_replace_with_retry_recovers_after_transient_failure(self):
        """Windows 上目标被读者打开时 os.replace 报 WinError 5，短退避重试应恢复（M1）。"""
        src = self.tmp / "s.txt"
        dest = self.tmp / "d.txt"
        src.write_bytes(b"new")
        dest.write_bytes(b"old")
        real_replace = os.replace
        calls = {"n": 0}

        def flaky_replace(a, b):
            calls["n"] += 1
            if calls["n"] < 3:
                raise PermissionError(13, "目标被占用", b)
            return real_replace(a, b)

        with mock.patch("encoding_tool.core.textio.os.replace", side_effect=flaky_replace), \
                mock.patch("encoding_tool.core.textio.time.sleep") as sleep:
            textio.replace_with_retry(src, dest)
        self.assertEqual(calls["n"], 3)          # 失败 2 次 + 成功 1 次
        self.assertEqual(sleep.call_count, 2)    # 两次退避
        self.assertEqual(dest.read_bytes(), b"new")

    def test_replace_with_retry_raises_after_exhausting_retries(self):
        src = self.tmp / "s2.txt"
        dest = self.tmp / "d2.txt"
        src.write_bytes(b"new")
        dest.write_bytes(b"old")
        with mock.patch(
            "encoding_tool.core.textio.os.replace",
            side_effect=PermissionError(13, "目标被占用", str(dest)),
        ) as replace, mock.patch("encoding_tool.core.textio.time.sleep"):
            with self.assertRaises(PermissionError):
                textio.replace_with_retry(src, dest)
        # 首次 + 3 次退避重试
        self.assertEqual(replace.call_count, 4)
        self.assertEqual(dest.read_bytes(), b"old")


if __name__ == "__main__":
    unittest.main()
