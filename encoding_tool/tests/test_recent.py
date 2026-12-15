# -*- coding: utf-8 -*-
"""最近文件记录测试（T-G）。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from encoding_tool.core import recent


class TestRecent(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.path = self.root / "recent.json"

    def tearDown(self):
        self._tmp.cleanup()

    def test_add_order_dedupe_and_cap(self):
        for i in range(12):
            recent.add_recent(f"D:/tmp/f{i}.txt", self.path)
        items = recent.load_recent(self.path)
        self.assertEqual(len(items), 10)
        self.assertEqual(items[0], "D:/tmp/f11.txt")
        self.assertEqual(items[-1], "D:/tmp/f2.txt")
        # 重复加入已存在项会移到最前且不增加数量
        recent.add_recent("D:/tmp/f5.txt", self.path)
        items = recent.load_recent(self.path)
        self.assertEqual(len(items), 10)
        self.assertEqual(items[0], "D:/tmp/f5.txt")
        self.assertEqual(sum(1 for p in items if p == "D:/tmp/f5.txt"), 1)

    def test_remove_and_clear(self):
        recent.add_recent("D:/a.txt", self.path)
        recent.add_recent("D:/b.txt", self.path)
        items = recent.remove_recent("D:/b.txt", self.path)
        self.assertEqual(items, ["D:/a.txt"])
        self.assertEqual(recent.load_recent(self.path), ["D:/a.txt"])
        recent.clear_recent(self.path)
        self.assertEqual(recent.load_recent(self.path), [])

    def test_corrupt_file_tolerated(self):
        self.path.write_text("{not json", encoding="utf-8")
        self.assertEqual(recent.load_recent(self.path), [])
        recent.add_recent("D:/x.txt", self.path)
        self.assertEqual(recent.load_recent(self.path), ["D:/x.txt"])

    def test_format_label(self):
        short = "D:/a.txt"
        self.assertEqual(recent.format_recent_label(short), short)
        long_path = "D:/" + "a" * 100 + "/file.txt"
        label = recent.format_recent_label(long_path, max_chars=30)
        self.assertEqual(len(label), 30)
        self.assertTrue(label.startswith("…"))


if __name__ == "__main__":
    unittest.main()
