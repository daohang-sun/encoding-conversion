# -*- coding: utf-8 -*-
"""renamer 模块单元测试（T-07 / T-08 / T-09）。"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from encoding_tool.core import renamer


class TestValidateName(unittest.TestCase):
    def test_valid(self):
        ok, why = renamer.validate_new_name("正常文件名.txt")
        self.assertTrue(ok, why)

    def test_invalid_cases(self):
        cases = [
            "", ".", "..", "a/b", "a\\b", "C:foo",
            "CON", "con.txt", "COM1", "LPT9.log", "NUL.txt",
            "trailing.", "trailing ", "bad:name", "bad*name", "bad?name",
            "bad<name", "bad|name", "bad\"name",
            "a" * 256, "ctrl\x01name",
        ]
        for name in cases:
            ok, why = renamer.validate_new_name(name)
            self.assertFalse(ok, f"should reject {name!r}")
            self.assertTrue(why)


class TestConvertName(unittest.TestCase):
    def test_roundtrip_conversion(self):
        new, reason = renamer.convert_name("Ã©.txt", "latin-1", "utf-8")
        self.assertEqual(reason, "")
        self.assertEqual(new, "é.txt")

    def test_encode_failure(self):
        new, reason = renamer.convert_name("😀.txt", "gbk", "utf-8")
        self.assertIsNone(new)
        self.assertIn("源编码", reason)

    def test_decode_failure(self):
        # 'é' 拉丁文在 gbk 字节下无法按 ascii 解码
        new, reason = renamer.convert_name("中文", "gbk", "ascii")
        self.assertIsNone(new)


class TestScan(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_duplicate_input_paths_deduped(self):
        f = self.root / "Ã©.txt"
        f.write_text("x", encoding="utf-8")
        res = renamer.scan([str(f), str(f)], False, "latin-1", "utf-8")
        self.assertEqual(len(res.items), 1)
        self.assertEqual(res.items[0].new_name, "é.txt")

    def test_parent_and_child_inputs_no_duplicates(self):
        parent = self.root / "parent"
        child = parent / "child"
        child.mkdir(parents=True)
        (child / "Ã©.txt").write_text("x", encoding="utf-8")
        res = renamer.scan([str(parent), str(child)], True, "latin-1", "utf-8")
        paths = [item.path for item in res.items]
        self.assertEqual(len(paths), len(set(paths)))
        self.assertEqual(len(paths), 1)

    def test_depth_sort_child_first(self):
        parent = self.root / "Ã©"
        parent.mkdir()
        (parent / "Ã¨.txt").write_text("x", encoding="utf-8")
        res = renamer.scan([str(self.root)], True, "latin-1", "utf-8")
        self.assertEqual(len(res.items), 2)
        self.assertTrue(res.items[0].path.endswith("Ã¨.txt"))
        self.assertTrue(res.items[1].path.endswith("Ã©"))

    def test_failed_item_kept_with_reason(self):
        bad = self.root / "😀.txt"
        bad.write_text("x", encoding="utf-8")
        res = renamer.scan([str(bad)], False, "gbk", "utf-8")
        self.assertEqual(res.items, [])
        self.assertEqual(len(res.failed), 1)
        self.assertFalse(res.failed[0].ok)
        self.assertIn("源编码", res.failed[0].reason)

    def test_walk_error_collected_as_warning(self):
        blocked = self.root / "blocked"
        blocked.mkdir()
        (blocked / "Ã©.txt").write_text("x", encoding="utf-8")
        real_scandir = os.scandir

        def fake_scandir(path="."):
            if os.path.abspath(path) == os.path.abspath(blocked):
                raise PermissionError(13, "拒绝访问", path)
            return real_scandir(path)

        with mock.patch("encoding_tool.core.renamer.os.scandir", side_effect=fake_scandir):
            res = renamer.scan([str(self.root)], True, "latin-1", "utf-8")
        self.assertTrue(res.warnings)
        self.assertGreaterEqual(res.skipped_dirs, 1)

    def test_encoding_snapshot(self):
        # 扫描过程中修改外部变量不会影响已快照的编码
        f = self.root / "Ã©.txt"
        f.write_text("x", encoding="utf-8")
        res = renamer.scan([str(f)], False, "latin-1", "utf-8")
        self.assertEqual(res.items[0].new_name, "é.txt")

    def test_nonexistent_path_warning(self):
        res = renamer.scan([str(self.root / "missing")], False, "gbk", "utf-8")
        self.assertTrue(res.warnings)
        self.assertEqual(res.items, [])

    def test_scan_progress_callback_reports_files(self):
        sub = self.root / "dir"
        sub.mkdir()
        for i in range(5):
            (sub / f"Ã©{i}.txt").write_text("x", encoding="utf-8")
        calls = []
        res = renamer.scan(
            [str(self.root)], True, "latin-1", "utf-8",
            progress_cb=lambda scanned, path: calls.append((scanned, path)),
        )
        self.assertTrue(calls)
        self.assertEqual(calls[-1][0], res.scanned)
        self.assertTrue(any(
            os.path.basename(p).startswith("Ã©") for _n, p in calls
        ))


class TestPlan(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def _item(self, name, new_name, sub=""):
        base = self.root / sub if sub else self.root
        return renamer.ScanItem(path=str(base / name), name=name, new_name=new_name)

    def test_target_exists_conflict(self):
        src = self.root / "Ã©.txt"
        dst = self.root / "é.txt"
        src.write_text("src", encoding="utf-8")
        dst.write_text("dst", encoding="utf-8")
        p = renamer.plan([self._item("Ã©.txt", "é.txt")])
        self.assertEqual(p.ready, [])
        self.assertEqual(len(p.conflicts), 1)
        self.assertIn("已存在", p.conflicts[0].conflict_reason)

    def test_batch_duplicate_targets(self):
        p = renamer.plan([
            self._item("a.txt", "same.txt"),
            self._item("b.txt", "same.txt"),
        ])
        self.assertEqual(p.ready, [])
        self.assertEqual(len(p.conflicts), 2)
        self.assertIn("同一目标", p.conflicts[0].conflict_reason)

    def test_case_only_conflict(self):
        p = renamer.plan([self._item("abc.txt", "ABC.txt")])
        self.assertEqual(p.ready, [])
        self.assertEqual(len(p.conflicts), 1)
        self.assertIn("大小写", p.conflicts[0].conflict_reason)

    def test_invalid_new_name_conflict(self):
        p = renamer.plan([self._item("a.txt", "CON")])
        self.assertEqual(p.ready, [])
        self.assertEqual(len(p.conflicts), 1)

    def test_ready_sorted_deep_first(self):
        parent = self.root / "Ã©"
        parent.mkdir()
        items = [
            renamer.ScanItem(path=str(parent), name="Ã©", new_name="é"),
            renamer.ScanItem(path=str(parent / "Ã¨.txt"), name="Ã¨.txt", new_name="è.txt"),
        ]
        p = renamer.plan(items)
        self.assertEqual(len(p.ready), 2)
        self.assertTrue(p.ready[0].old_path.endswith("Ã¨.txt"))

    def test_chain_rename_uses_virtual_free_target(self):
        (self.root / "a.txt").write_text("a", encoding="utf-8")
        (self.root / "b.txt").write_text("b", encoding="utf-8")
        items = [
            self._item("a.txt", "b.txt"),
            self._item("b.txt", "c.txt"),
        ]
        p = renamer.plan(items)
        self.assertEqual(len(p.ready), 2)
        self.assertEqual([os.path.basename(x.old_path) for x in p.ready], ["b.txt", "a.txt"])
        ex = renamer.execute(p, journal_path=self.root / "journal.jsonl")
        self.assertEqual(len(ex.success), 2)
        self.assertEqual(ex.failed, [])
        self.assertTrue((self.root / "b.txt").read_text(encoding="utf-8") == "a")
        self.assertTrue((self.root / "c.txt").read_text(encoding="utf-8") == "b")

    def test_cycle_rename_is_conflict(self):
        (self.root / "a.txt").write_text("a", encoding="utf-8")
        (self.root / "b.txt").write_text("b", encoding="utf-8")
        p = renamer.plan([self._item("a.txt", "b.txt"), self._item("b.txt", "a.txt")])
        self.assertEqual(p.ready, [])
        self.assertEqual(len(p.conflicts), 2)
        self.assertTrue(all("循环" in x.conflict_reason for x in p.conflicts))


class TestExecuteUndo(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.journal = self.root / "journal.jsonl"

    def tearDown(self):
        self._tmp.cleanup()

    def test_execute_then_undo_nested(self):
        parent = self.root / "Ã©"
        parent.mkdir()
        (parent / "Ã¨.txt").write_text("x", encoding="utf-8")
        res = renamer.scan([str(self.root)], True, "latin-1", "utf-8")
        p = renamer.plan(res.items)
        self.assertEqual(len(p.ready), 2)

        ex = renamer.execute(p, journal_path=self.journal)
        self.assertEqual(len(ex.success), 2)
        self.assertEqual(len(ex.failed), 0)
        self.assertTrue((self.root / "é" / "è.txt").exists())
        self.assertFalse((self.root / "Ã©").exists())

        # 模拟重启：直接凭 journal 文件撤销
        self.assertEqual(len(renamer.load_journal(self.journal)), 1)
        undo = renamer.undo_last(journal_path=self.journal)
        self.assertTrue(undo.had_batch)
        self.assertEqual(len(undo.restored), 2)
        self.assertEqual(len(undo.failed), 0)
        self.assertTrue((self.root / "Ã©" / "Ã¨.txt").exists())
        self.assertFalse((self.root / "é").exists())
        self.assertEqual(undo.batches_remaining, 0)

    def test_undo_without_history(self):
        res = renamer.undo_last(journal_path=self.journal)
        self.assertFalse(res.had_batch)

    def test_undo_target_externally_changed(self):
        src = self.root / "Ã©.txt"
        src.write_text("x", encoding="utf-8")
        res = renamer.scan([str(src)], False, "latin-1", "utf-8")
        p = renamer.plan(res.items)
        renamer.execute(p, journal_path=self.journal)
        new_path = self.root / "é.txt"
        self.assertTrue(new_path.exists())
        new_path.unlink()  # 外部删除/移动
        undo = renamer.undo_last(journal_path=self.journal)
        self.assertEqual(len(undo.failed), 1)
        self.assertIn("外部", undo.failed[0][2])
        self.assertFalse(src.exists())

    def test_undo_conflict_old_exists(self):
        src = self.root / "Ã©.txt"
        src.write_text("x", encoding="utf-8")
        res = renamer.scan([str(src)], False, "latin-1", "utf-8")
        renamer.execute(renamer.plan(res.items), journal_path=self.journal)
        src.write_text("new file", encoding="utf-8")  # 原名被外部占用
        undo = renamer.undo_last(journal_path=self.journal)
        self.assertEqual(len(undo.failed), 1)
        self.assertIn("已存在", undo.failed[0][2])
        self.assertTrue((self.root / "é.txt").exists())

    def test_execute_failure_reported(self):
        item = renamer.ScanItem(path=str(self.root / "missing.txt"),
                                name="missing.txt", new_name="new.txt")
        p = renamer.plan([item])
        ex = renamer.execute(p, journal_path=self.journal)
        self.assertEqual(ex.success, [])
        self.assertEqual(len(ex.failed), 1)
        self.assertFalse(self.journal.exists())

    def test_journal_cap(self):
        for i in range(55):
            renamer.append_journal([(f"a{i}", f"b{i}")], self.journal)
        entries = renamer.load_journal(self.journal)
        self.assertEqual(len(entries), 50)
        self.assertEqual(entries[-1]["batch"][0][0], "a54")

    def test_cancel_execute(self):
        import threading
        ev = threading.Event()
        ev.set()
        src = self.root / "Ã©.txt"
        src.write_text("x", encoding="utf-8")
        res = renamer.scan([str(src)], False, "latin-1", "utf-8")
        ex = renamer.execute(renamer.plan(res.items), cancel_event=ev, journal_path=self.journal)
        self.assertTrue(ex.cancelled)
        self.assertEqual(ex.success, [])
        self.assertTrue(src.exists())

    def test_undo_keeps_batch_when_journal_write_fails(self):
        """撤销后写日志失败时，本批记录必须保留，否则用户彻底失去撤销能力。"""
        src = self.root / "Ã©.txt"
        src.write_text("x", encoding="utf-8")
        res = renamer.scan([str(src)], False, "latin-1", "utf-8")
        renamer.execute(renamer.plan(res.items), journal_path=self.journal)
        self.assertEqual(len(renamer.load_journal(self.journal)), 1)

        original = renamer._write_journal

        def boom(path, entries):
            raise OSError("磁盘只读")

        renamer._write_journal = boom
        try:
            undo = renamer.undo_last(journal_path=self.journal)
        finally:
            renamer._write_journal = original

        self.assertEqual(len(undo.restored), 1)
        self.assertEqual(undo.batches_remaining, 1)
        self.assertEqual(len(renamer.load_journal(self.journal)), 1)

    def test_roundtrip_failure_message_mentions_source_codec(self):
        # Shift_JIS 中 ¥(U+00A5) 与 \(U+005C) 同字节，往返校验必须拒绝并说明原因
        name, reason = renamer.convert_name("¥100.txt", "shift_jis", "gbk")
        self.assertIsNone(name)
        self.assertIn("shift_jis", reason)
        self.assertIn("不可逆", reason)

    def test_incremental_journal_flush_and_hard_kill_recovery(self):
        """T-A：中途强杀进程后，已完成并落盘的部分仍可撤销。"""
        for i in range(120):
            (self.root / f"Ã©{i:03d}.txt").write_text("x", encoding="utf-8")
        res = renamer.scan([str(self.root)], True, "latin-1", "utf-8")
        p = renamer.plan(res.items)
        self.assertEqual(len(p.ready), 120)
        snapshots = {}

        def progress(done, total, path):
            if done == 50:
                entries = renamer.load_journal(self.journal)
                snapshots["at50"] = [len(e["batch"]) for e in entries]
            if done == 55:
                raise SystemExit("simulate hard kill")

        with self.assertRaises(SystemExit):
            renamer.execute(p, progress_cb=progress, journal_path=self.journal)
        self.assertEqual(snapshots.get("at50"), [50])
        entries = renamer.load_journal(self.journal)
        self.assertEqual(len(entries), 1)
        self.assertEqual(len(entries[0]["batch"]), 50)
        self.assertTrue(entries[0].get("partial"))

        undo = renamer.undo_last(journal_path=self.journal)
        self.assertEqual(len(undo.restored), 50)
        self.assertEqual(len(undo.failed), 0)
        self.assertEqual(undo.batches_remaining, 0)
        # 已执行 55 项、落盘 50 项并全部撤销，仅剩未落盘的 5 项保持新名
        self.assertEqual(len(list(self.root.glob("é*.txt"))), 5)
        self.assertEqual(len(list(self.root.glob("Ã©*.txt"))), 115)

    def test_incremental_flush_keeps_single_final_batch(self):
        """T-A：多次增量落盘与收尾必须更新同一条目，不能拆成多个撤销批次。"""
        for i in range(60):
            (self.root / f"Ã©{i:03d}.txt").write_text("x", encoding="utf-8")
        res = renamer.scan([str(self.root)], True, "latin-1", "utf-8")
        p = renamer.plan(res.items)
        ex = renamer.execute(p, journal_path=self.journal)
        self.assertEqual(len(ex.success), 60)
        entries = renamer.load_journal(self.journal)
        self.assertEqual(len(entries), 1)
        self.assertEqual(len(entries[0]["batch"]), 60)
        self.assertNotIn("partial", entries[0])
        self.assertNotIn("token", entries[0])


if __name__ == "__main__":
    unittest.main()
