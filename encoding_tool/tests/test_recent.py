# -*- coding: utf-8 -*-
"""最近文件记录测试（T-G + M1/M2/M3 修复）。"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from encoding_tool.core import recent
from encoding_tool.core.fslock import LockTimeout


class TestRecent(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.path = self.root / "recent.json"

    def tearDown(self):
        self._tmp.cleanup()

    def _mk(self, name: str) -> str:
        p = self.root / name
        p.write_text("x", encoding="utf-8")
        return str(p)

    def test_add_order_dedupe_and_cap(self):
        files = [self._mk(f"f{i}.txt") for i in range(12)]
        for path in files:
            recent.add_recent(path, self.path)
        items = recent.load_recent(self.path)
        self.assertEqual(len(items), 10)
        self.assertEqual(items[0], files[11])
        self.assertEqual(items[-1], files[2])
        # 重复加入已存在项会移到最前且不增加数量
        recent.add_recent(files[5], self.path)
        items = recent.load_recent(self.path)
        self.assertEqual(len(items), 10)
        self.assertEqual(items[0], files[5])
        self.assertEqual(sum(1 for p in items if p == files[5]), 1)

    def test_remove_and_clear(self):
        a = self._mk("a.txt")
        b = self._mk("b.txt")
        recent.add_recent(a, self.path)
        recent.add_recent(b, self.path)
        items = recent.remove_recent(b, self.path)
        self.assertEqual(items, [a])
        self.assertEqual(recent.load_recent(self.path), [a])
        recent.clear_recent(self.path)
        self.assertEqual(recent.load_recent(self.path), [])

    def test_corrupt_file_tolerated(self):
        self.path.write_text("{not json", encoding="utf-8")
        self.assertEqual(recent.load_recent(self.path), [])
        x = self._mk("x.txt")
        recent.add_recent(x, self.path)
        self.assertEqual(recent.load_recent(self.path), [x])

    def test_nonexistent_path_not_added(self):
        a = self._mk("a.txt")
        recent.add_recent(a, self.path)
        missing = str(self.root / "missing.txt")
        items = recent.add_recent(missing, self.path)
        self.assertEqual(items, [a])
        self.assertEqual(recent.load_recent(self.path), [a])

    def test_format_label(self):
        short = self._mk("a.txt")
        self.assertEqual(recent.format_recent_label(short), short)
        long_path = "D:/" + "a" * 100 + "/file.txt"
        label = recent.format_recent_label(long_path, max_chars=30)
        self.assertEqual(len(label), 30)
        self.assertTrue(label.startswith("…"))


class TestRecentFailurePaths(unittest.TestCase):
    """M1/M2/M3：写失败返回 False、锁超时拒绝执行、读上限 64 KB。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.path = self.root / "recent.json"

    def tearDown(self):
        self._tmp.cleanup()

    def _mk(self, name: str) -> str:
        p = self.root / name
        p.write_text("x", encoding="utf-8")
        return str(p)

    def test_oversized_recent_file_returns_empty(self):
        """超过 64 KB 的 recent.json 视为损坏，返回空列表（M3）。"""
        big = json.dumps(["D:/fake/" + "a" * 100 + f"{i}.txt" for i in range(700)])
        self.assertGreater(len(big.encode("utf-8")), 64 * 1024)
        self.path.write_text(big, encoding="utf-8")
        self.assertEqual(recent.load_recent(self.path), [])

    def test_add_recent_write_failure_returns_false(self):
        """os.replace 重试后仍失败 → add_recent 返回 False，文件不被破坏（M1）。"""
        existing = self._mk("old.txt")
        recent.add_recent(existing, self.path)
        before = self.path.read_bytes()

        target = self._mk("new.txt")
        with mock.patch(
            "encoding_tool.core.recent.replace_with_retry",
            side_effect=PermissionError(13, "目标被占用", str(self.path)),
        ):
            result = recent.add_recent(target, self.path)
        self.assertIs(result, False)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(recent.load_recent(self.path), [existing])

    def test_add_recent_lock_timeout_returns_false(self):
        """锁竞争重试一次后仍超时 → add_recent 返回 False（M2）。"""
        from encoding_tool.tests.test_fslock import _LockHolder

        target = self._mk("a.txt")
        with mock.patch.object(recent, "_LOCK_TIMEOUT", 0.15):
            with _LockHolder(self.path):
                result = recent.add_recent(target, self.path)
        self.assertIs(result, False)
        self.assertFalse(self.path.exists())  # 未写入
        # 释放后恢复正常
        self.assertEqual(recent.add_recent(target, self.path), [target])

    def test_load_recent_lock_timeout_returns_empty(self):
        """读路径持锁；超时按空列表处理，绝不无锁裸读（M1/M2）。"""
        from encoding_tool.tests.test_fslock import _LockHolder

        a = self._mk("a.txt")
        recent.add_recent(a, self.path)
        with mock.patch.object(recent, "_READ_LOCK_TIMEOUT", 0.15):
            with _LockHolder(self.path):
                self.assertEqual(recent.load_recent(self.path), [])
        self.assertEqual(recent.load_recent(self.path), [a])

    def test_remove_recent_lock_timeout_raises(self):
        """remove/clear 拿不到锁时拒绝执行（抛 LockTimeout，ui 层已有 try/except）。"""
        from encoding_tool.tests.test_fslock import _LockHolder

        a = self._mk("a.txt")
        recent.add_recent(a, self.path)
        with mock.patch.object(recent, "_LOCK_TIMEOUT", 0.15):
            with _LockHolder(self.path):
                with self.assertRaises(LockTimeout):
                    recent.remove_recent(a, self.path)
        # 释放后记录完好
        self.assertEqual(recent.load_recent(self.path), [a])


if __name__ == "__main__":
    unittest.main()
