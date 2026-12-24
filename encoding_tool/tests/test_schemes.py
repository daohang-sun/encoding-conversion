# -*- coding: utf-8 -*-
"""编码方案识别（schemes）单元测试。"""

from __future__ import annotations

import os
import tempfile
import unittest

from encoding_tool.core import schemes


class NameQualityTest(unittest.TestCase):
    def test_normal_names_score_high(self):
        self.assertGreaterEqual(schemes.name_quality("中文文件名.txt"), 0.95)
        self.assertGreaterEqual(schemes.name_quality("report_2024.docx"), 0.95)
        self.assertGreaterEqual(schemes.name_quality("テスト.txt"), 0.95)

    def test_mojibake_markers_lower_score(self):
        low = schemes.name_quality("ﾃ・ｱ･ｹ.txt")
        normal = schemes.name_quality("テスト.txt")
        self.assertLess(low, normal)
        self.assertLess(schemes.name_quality("bad\ufffdname.txt"), 0.8)
        self.assertEqual(schemes.name_quality(""), 0.0)

    def test_rare_ideographs_below_common_ones(self):
        # 常用字「中」应高于生僻扩展字
        self.assertGreater(schemes.name_quality("中.txt"), schemes.name_quality("㐀.txt"))


class RankSchemesTest(unittest.TestCase):
    def test_prefers_utf8_fix_for_japanese_mojibake(self):
        ranked = schemes.rank_schemes(["繝ｭ繧ｰ.txt"])
        self.assertTrue(ranked)
        top = ranked[0]
        self.assertEqual(top.dst, "utf-8")
        self.assertIn(top.src, ("cp932", "shift_jis"))
        self.assertEqual(top.sample_new, "ログ.txt")
        self.assertEqual(top.convertible, 1)
        self.assertEqual(top.total, 1)
        self.assertGreaterEqual(top.score, 90.0)
        self.assertAlmostEqual(top.ratio, 1.0)

    def test_prefers_utf8_fix_for_latin_mojibake(self):
        ranked = schemes.rank_schemes(["Ã©clair.txt"])
        self.assertTrue(ranked)
        top = ranked[0]
        self.assertEqual(top.dst, "utf-8")
        self.assertIn(top.src, ("latin-1", "cp1252"))
        self.assertEqual(top.sample_new, "éclair.txt")

    def test_normal_names_offer_no_forced_scheme(self):
        self.assertEqual(schemes.rank_schemes(["中文文件名.txt"]), [])
        self.assertEqual(schemes.rank_schemes(["报告2024.docx"]), [])
        self.assertEqual(schemes.rank_schemes([]), [])

    def test_limit_and_fields(self):
        ranked = schemes.rank_schemes(["繝ｭ繧ｰ.txt"], limit=2)
        self.assertLessEqual(len(ranked), 2)
        for scheme in ranked:
            self.assertTrue(0.0 <= scheme.score <= 100.0)
            self.assertIn("→", scheme.label)
            self.assertTrue(scheme.sample_old)
            self.assertTrue(scheme.sample_new)


class CollectNamesTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = self._tmp.name
        self.sub = os.path.join(self.root, "sub")
        os.makedirs(self.sub)
        for rel in ("a.txt", "b.txt", os.path.join("sub", "c.txt")):
            with open(os.path.join(self.root, rel), "w", encoding="utf-8") as fh:
                fh.write("x")

    def tearDown(self):
        self._tmp.cleanup()

    def test_collects_files_recursively_and_dedupes(self):
        names = schemes.collect_names([self.root, self.root, os.path.join(self.root, "a.txt")])
        self.assertIn("a.txt", names)
        self.assertIn("b.txt", names)
        self.assertIn("c.txt", names)
        self.assertEqual(len(names), len(set(names)))

    def test_non_recursive_stops_at_top_level(self):
        names = schemes.collect_names([self.root], recursive=False)
        self.assertIn("a.txt", names)
        self.assertIn("b.txt", names)
        self.assertNotIn("c.txt", names)

    def test_limit_is_respected(self):
        names = schemes.collect_names([self.root], recursive=True, limit=1)
        self.assertEqual(len(names), 1)

    def test_missing_paths_are_ignored(self):
        self.assertEqual(schemes.collect_names(["Z:/不存在/zzz"]), [])


if __name__ == "__main__":
    unittest.main()
