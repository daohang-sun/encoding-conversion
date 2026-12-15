# -*- coding: utf-8 -*-
"""encodings 模块单元测试（T-02）。"""

from __future__ import annotations

import unittest

from encoding_tool.core import encodings
from encoding_tool.tests import fixtures


class TestNormalize(unittest.TestCase):
    def test_aliases(self):
        self.assertEqual(encodings.normalize("GB-2312"), "gb2312")
        self.assertEqual(encodings.normalize("gb2312"), "gb2312")
        self.assertEqual(encodings.normalize("GBK"), "gbk")
        self.assertEqual(encodings.normalize("cp936"), "gbk")
        self.assertEqual(encodings.normalize("UTF_8"), "utf-8")
        self.assertEqual(encodings.normalize("utf8"), "utf-8")
        self.assertEqual(encodings.normalize("SjIs"), "shift_jis")
        self.assertEqual(encodings.normalize("windows-31j"), "cp932")
        self.assertEqual(encodings.normalize("latin1"), "latin-1")
        self.assertEqual(encodings.normalize("ISO-8859-1"), "latin-1")
        self.assertEqual(encodings.normalize("big-5"), "big5")
        self.assertEqual(encodings.normalize("euc_kr"), "euc-kr")

    def test_display_names(self):
        self.assertEqual(encodings.display_name("utf-8"), "UTF-8")
        self.assertEqual(encodings.display_name("shift_jis"), "Shift_JIS")


class TestBOM(unittest.TestCase):
    def test_utf8_bom(self):
        bom = encodings.detect_bom(b"\xef\xbb\xbfhello")
        self.assertIsNotNone(bom)
        self.assertEqual(bom.codec, "utf-8-sig")
        self.assertEqual(bom.length, 3)
        self.assertEqual(bom.raw, b"\xef\xbb\xbf")
        self.assertEqual(bom.hex_string(), "EF BB BF")

    def test_utf16_boms(self):
        le = encodings.detect_bom(b"\xff\xfeh\x00")
        self.assertEqual(le.codec, "utf-16")
        self.assertEqual(le.endian, "le")
        be = encodings.detect_bom(b"\xfe\xff\x00h")
        self.assertEqual(be.codec, "utf-16")
        self.assertEqual(be.endian, "be")

    def test_utf32_bom_before_utf16(self):
        bom = encodings.detect_bom(b"\xff\xfe\x00\x00h\x00\x00\x00")
        self.assertEqual(bom.codec, "utf-32")
        self.assertEqual(bom.length, 4)
        bom_be = encodings.detect_bom(b"\x00\x00\xfe\xff")
        self.assertEqual(bom_be.label, "UTF-32 BE")

    def test_no_bom(self):
        self.assertIsNone(encodings.detect_bom(b"hello"))
        self.assertIsNone(encodings.detect_bom(b""))


class TestScripts(unittest.TestCase):
    def test_expected_scripts(self):
        self.assertEqual(encodings.expected_scripts("gbk"), {"han"})
        self.assertEqual(encodings.expected_scripts("shift_jis"), {"kana", "han"})
        self.assertEqual(encodings.expected_scripts("euc-kr"), {"hangul"})
        self.assertEqual(encodings.expected_scripts("cp1252"), {"latin"})
        self.assertEqual(encodings.expected_scripts("utf-8"), set())
        self.assertEqual(encodings.expected_scripts("utf-16-le"), set())


class TestUTF16Heuristic(unittest.TestCase):
    def test_guess_le(self):
        data = "hello".encode("utf-16-le")
        self.assertEqual(encodings.guess_utf16_endian(data), "utf-16-le")

    def test_guess_be(self):
        data = "hello world".encode("utf-16-be")
        self.assertEqual(encodings.guess_utf16_endian(data), "utf-16-be")

    def test_no_guess_random(self):
        self.assertIsNone(encodings.guess_utf16_endian(b"abcdef"))
        self.assertIsNone(encodings.guess_utf16_endian(b""))


class TestLatin1(unittest.TestCase):
    def test_latin1_decodes_any_bytes(self):
        data = fixtures.binary_blob()
        text = data.decode("latin-1")
        self.assertEqual(len(text), len(data))

    def test_candidate_count(self):
        from encoding_tool.config import CANDIDATE_ENCODINGS
        self.assertGreaterEqual(len(CANDIDATE_ENCODINGS), 15)


if __name__ == "__main__":
    unittest.main()
