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

    def test_human_size(self):
        self.assertEqual(textio.human_size(512), "512 B")
        self.assertEqual(textio.human_size(2048), "2.0 KB")


if __name__ == "__main__":
    unittest.main()
