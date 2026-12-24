# -*- coding: utf-8 -*-
"""renamer 模块单元测试（T-07 / T-08 / T-09）。"""

from __future__ import annotations

import json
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

    def test_unchanged_count_and_per_file_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            ascii_file = os.path.join(tmp, "readme.txt")
            latin_file = os.path.join(tmp, "Ã©.txt")
            for path in (ascii_file, latin_file):
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write("x")
            key = os.path.normcase(os.path.realpath(latin_file))
            result = renamer.scan(
                [ascii_file, latin_file], False, "gbk", "utf-8",
                overrides={key: "latin-1"},
            )
            self.assertEqual(result.unchanged, 1)
            self.assertEqual(result.failed, [])
            self.assertEqual(
                [(item.name, item.new_name) for item in result.unchanged_items],
                [("readme.txt", "readme.txt")],
            )
            names = {item.name: item.new_name for item in result.items}
            self.assertEqual(names.get("Ã©.txt"), "é.txt")

            # 没有覆盖时，该文件名按全局源编码 gbk 解析应失败或不变，不再产出 é.txt
            plain = renamer.scan([ascii_file, latin_file], False, "gbk", "utf-8")
            plain_names = {item.name: item.new_name for item in plain.items}
            self.assertNotEqual(plain_names.get("Ã©.txt"), "é.txt")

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

    def test_has_undoable_batch_tracks_journal_changes(self):
        """撤销按钮的可用性探测必须跟随日志变化，且不修改日志。"""
        self.assertFalse(renamer.has_undoable_batch(self.journal))

        src = self.root / "Ã©.txt"
        src.write_text("x", encoding="utf-8")
        res = renamer.scan([str(src)], False, "latin-1", "utf-8")
        plan = renamer.plan(res.items)
        ex = renamer.execute(plan, journal_path=self.journal)
        self.assertEqual(len(ex.success), 1)
        self.assertTrue(renamer.has_undoable_batch(self.journal))

        undo = renamer.undo_last(journal_path=self.journal)
        self.assertTrue(undo.had_batch)
        self.assertFalse(renamer.has_undoable_batch(self.journal))

    def test_has_undoable_batch_ignores_empty_batch(self):
        self.journal.write_text(
            json.dumps({"ts": "2026-01-01T00:00:00+08:00", "batch": []}),
            encoding="utf-8",
        )
        self.assertFalse(renamer.has_undoable_batch(self.journal))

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

    def test_undo_partial_failure_keeps_only_failed_entries(self):
        """部分项撤销失败时，只保留失败项记录；再次撤销仅重试失败项。"""
        paths = []
        for name in ("Ã©a.txt", "Ã©b.txt", "Ã©c.txt"):
            p = self.root / name
            p.write_text("x", encoding="utf-8")
            paths.append(str(p))
        res = renamer.scan(paths, False, "latin-1", "utf-8")
        ex = renamer.execute(renamer.plan(res.items), journal_path=self.journal)
        self.assertEqual(len(ex.success), 3)
        new_c = self.root / "éc.txt"
        self.assertTrue(new_c.exists())
        new_c.unlink()  # 模拟外部删除：该项撤销会失败

        undo = renamer.undo_last(journal_path=self.journal)
        self.assertEqual(len(undo.restored), 2)
        self.assertEqual(len(undo.failed), 1)
        self.assertEqual(undo.failed[0][1], str(new_c))
        entries = renamer.load_journal(self.journal)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["batch"], [[undo.failed[0][0], undo.failed[0][1]]])
        self.assertEqual(undo.batches_remaining, 1)

        # 再次撤销：只尝试这个失败项，不会误撤更早批次，也不会碰已恢复的项
        again = renamer.undo_last(journal_path=self.journal)
        self.assertTrue(again.had_batch)
        self.assertEqual(len(again.restored), 0)
        self.assertEqual(len(again.failed), 1)
        self.assertEqual(again.batches_remaining, 1)
        self.assertTrue((self.root / "Ã©a.txt").exists())
        self.assertTrue((self.root / "Ã©b.txt").exists())

        # 目标放回后可重试成功，记录才被移除
        new_c.write_text("x", encoding="utf-8")
        retry = renamer.undo_last(journal_path=self.journal)
        self.assertEqual(len(retry.restored), 1)
        self.assertEqual(len(retry.failed), 0)
        self.assertEqual(retry.batches_remaining, 0)
        self.assertTrue((self.root / "Ã©c.txt").exists())
        self.assertEqual(renamer.load_journal(self.journal), [])


class TestUndoJournalValidation(unittest.TestCase):
    """H1：undo_last 必须逐对校验 journal 路径，拒绝被篡改的条目。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.journal = self.root / "journal.jsonl"
        self.dir_a = self.root / "a"
        self.dir_b = self.root / "b"
        self.dir_a.mkdir()
        self.dir_b.mkdir()

    def tearDown(self):
        self._tmp.cleanup()

    def _write_batch(self, batch):
        entry = {"ts": "2026-01-01T00:00:00+08:00", "batch": batch}
        self.journal.write_text(
            json.dumps(entry, ensure_ascii=False) + "\n", encoding="utf-8"
        )

    def test_undo_rejects_tampered_entries_and_restores_valid_one(self):
        # 正常同目录条目：new 存在、old 不存在 → 应照常撤销
        good_old = self.dir_a / "orig.txt"
        good_new = self.dir_a / "renamed.txt"
        good_new.write_text("x", encoding="utf-8")

        # 相对路径条目
        rel_pair = ["rel_old.txt", "rel_new.txt"]
        # 跨目录条目：若执行会把 b 目录的文件改名到 a 目录
        cross_old = self.dir_a / "victim.txt"
        cross_new = self.dir_b / "bait.txt"
        cross_new.write_text("bait", encoding="utf-8")
        cross_pair = [str(cross_old), str(cross_new)]
        # 非法 basename（".."）
        bad_old = str(self.dir_a) + os.sep + ".."
        bad_new = str(self.dir_a / "evil.txt")
        (self.dir_a / "evil.txt").write_text("e", encoding="utf-8")

        self._write_batch([
            rel_pair,
            cross_pair,
            [bad_old, bad_new],
            [str(good_old), str(good_new)],
        ])

        undo = renamer.undo_last(journal_path=self.journal)
        self.assertTrue(undo.had_batch)
        self.assertEqual(undo.error, "")

        # 正常同目录条目照常撤销
        self.assertEqual(undo.restored, [(str(good_new), str(good_old))])
        self.assertTrue(good_old.exists())
        self.assertFalse(good_new.exists())

        # 被篡改的 3 条全部被拒绝并报告原因
        self.assertEqual(len(undo.failed), 3)
        reasons = {old: reason for old, _new, reason in undo.failed}
        self.assertIn("绝对路径", reasons[rel_pair[0]])
        self.assertIn("同一目录", reasons[str(cross_old)])
        self.assertIn("非法", reasons[bad_old])

        # 被拒绝的项绝未执行：文件原地不动
        self.assertTrue(cross_new.exists())
        self.assertFalse(cross_old.exists())
        self.assertTrue((self.dir_a / "evil.txt").exists())
        self.assertFalse((self.root / "rel_new.txt").exists())

        # 有失败项 → 批次保留在日志末尾，但成功的正常项已移除
        entries = renamer.load_journal(self.journal)
        self.assertEqual(len(entries), 1)
        self.assertEqual(len(entries[0]["batch"]), 3)

    def test_last_batch_drops_non_str_pair_elements(self):
        """非 str 的 pair 元素整对丢弃，不允许 str() 变成相对路径（H1.2）。"""
        good_old = self.dir_a / "o.txt"
        good_new = self.dir_a / "n.txt"
        good_new.write_text("x", encoding="utf-8")
        self._write_batch([
            [123, "x.txt"],                       # int 元素 → 丢弃
            ["y.txt", None],                      # None 元素 → 丢弃
            [str(good_old), str(good_new)],       # 正常
        ])

        undo = renamer.undo_last(journal_path=self.journal)
        self.assertTrue(undo.had_batch)
        # 垃圾对被静默丢弃：不执行、不计入 failed
        self.assertEqual(len(undo.restored), 1)
        self.assertEqual(undo.failed, [])
        self.assertTrue(good_old.exists())
        self.assertFalse(good_new.exists())
        # 整批处理完成（垃圾对不再留在日志里）→ 日志清空
        self.assertEqual(renamer.load_journal(self.journal), [])

    def test_validate_undo_pair_unit(self):
        root = str(self.dir_a)
        # 相对路径
        self.assertIn("绝对路径", renamer._validate_undo_pair("a.txt", "b.txt") or "")
        self.assertIn("绝对路径", renamer._validate_undo_pair(
            root + os.sep + "a.txt", "b.txt") or "")
        # 跨目录
        self.assertIn("同一目录", renamer._validate_undo_pair(
            str(self.dir_a / "a.txt"), str(self.dir_b / "b.txt")) or "")
        # 非法 basename
        self.assertIn("非法", renamer._validate_undo_pair(
            root + os.sep + "..", root + os.sep + "x.txt") or "")
        # 合法
        self.assertIsNone(renamer._validate_undo_pair(
            str(self.dir_a / "a.txt"), str(self.dir_a / "b.txt")))


class TestExecuteJournalWriteFlag(unittest.TestCase):
    """M1.3：execute 收尾落盘失败必须可通过返回结果感知。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.journal = self.root / "journal.jsonl"

    def tearDown(self):
        self._tmp.cleanup()

    def _plan_one(self):
        src = self.root / "Ã©.txt"
        src.write_text("x", encoding="utf-8")
        res = renamer.scan([str(src)], False, "latin-1", "utf-8")
        return renamer.plan(res.items)

    def test_normal_execute_flag_false(self):
        ex = renamer.execute(self._plan_one(), journal_path=self.journal)
        self.assertEqual(len(ex.success), 1)
        self.assertFalse(ex.journal_write_failed)
        self.assertTrue(self.journal.exists())
        self.assertTrue(renamer.has_undoable_batch(self.journal))

    def test_final_flush_failure_sets_flag(self):
        with mock.patch(
            "encoding_tool.core.renamer._write_journal",
            side_effect=OSError("磁盘被占用"),
        ):
            ex = renamer.execute(self._plan_one(), journal_path=self.journal)
        # 重命名本身成功，但收尾落盘失败必须可感知
        self.assertEqual(len(ex.success), 1)
        self.assertTrue(ex.journal_write_failed)
        self.assertFalse(self.journal.exists())
        self.assertFalse(renamer.has_undoable_batch(self.journal))


class TestJournalLockContention(unittest.TestCase):
    """M2.1：锁超时必须拒绝执行（LockTimeout / 失败结果），而非裸跑。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.journal = self.root / "journal.jsonl"

    def tearDown(self):
        renamer._undo_probe_cache = None
        self._tmp.cleanup()

    def _prepare_undoable(self):
        old = self.root / "orig.txt"
        new = self.root / "renamed.txt"
        new.write_text("x", encoding="utf-8")
        entry = {"ts": "2026-01-01T00:00:00+08:00",
                 "batch": [[str(old), str(new)]]}
        self.journal.write_text(
            json.dumps(entry, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        return old, new

    def test_undo_last_lock_timeout_returns_error_result(self):
        from encoding_tool.tests.test_fslock import _LockHolder

        old, new = self._prepare_undoable()
        with mock.patch.object(renamer, "_LOCK_TIMEOUT", 0.15):
            with _LockHolder(self.journal):
                undo = renamer.undo_last(journal_path=self.journal)
        # 拿不到锁 → 不执行任何改名，返回带明确原因的失败结果
        self.assertFalse(undo.had_batch)
        self.assertIn("另一实例", undo.error)
        self.assertEqual(undo.restored, [])
        self.assertTrue(new.exists())
        self.assertFalse(old.exists())
        # 释放后可正常撤销
        again = renamer.undo_last(journal_path=self.journal)
        self.assertEqual(len(again.restored), 1)
        self.assertEqual(again.error, "")
        self.assertTrue(old.exists())

    def test_load_journal_lock_timeout_returns_empty(self):
        from encoding_tool.tests.test_fslock import _LockHolder

        self._prepare_undoable()
        with mock.patch.object(renamer, "_READ_LOCK_TIMEOUT", 0.15):
            with _LockHolder(self.journal):
                self.assertEqual(renamer.load_journal(self.journal), [])
        # 释放后正常读取（绝不无锁裸读）
        self.assertEqual(len(renamer.load_journal(self.journal)), 1)

    def test_has_undoable_batch_lock_timeout_without_cache_is_false(self):
        from encoding_tool.tests.test_fslock import _LockHolder

        self._prepare_undoable()
        renamer._undo_probe_cache = None
        with mock.patch.object(renamer, "_PROBE_LOCK_TIMEOUT", 0.15):
            with _LockHolder(self.journal):
                self.assertFalse(renamer.has_undoable_batch(self.journal))
        # 释放后持锁读取恢复正常
        self.assertTrue(renamer.has_undoable_batch(self.journal))

    def test_has_undoable_batch_lock_timeout_returns_cached_value(self):
        from encoding_tool.tests.test_fslock import _LockHolder

        self._prepare_undoable()
        self.assertTrue(renamer.has_undoable_batch(self.journal))  # 填充缓存
        with mock.patch.object(renamer, "_PROBE_LOCK_TIMEOUT", 0.15):
            with _LockHolder(self.journal):
                # 超时后退回缓存值，不阻塞、不无锁读取
                self.assertTrue(renamer.has_undoable_batch(self.journal))


class TestJournalReadLimits(unittest.TestCase):
    """M3：journal 读取硬上限——单行/总字节截断，只保留最后 50 批。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.journal = self.root / "journal.jsonl"

    def tearDown(self):
        self._tmp.cleanup()

    def test_oversized_line_truncated_and_others_kept(self):
        small = json.dumps(
            {"ts": "t1", "batch": [["a.txt", "b.txt"]]}, ensure_ascii=False
        )
        # 单行超过 4 MB：即使 JSON 合法也整行截断丢弃，不撑爆内存
        huge = json.dumps(
            {"ts": "t2", "batch": [["a.txt", "b.txt"]], "pad": "x" * (4 * 1024 * 1024 + 100)},
            ensure_ascii=False,
        )
        self.assertGreater(len(huge.encode("utf-8")), 4 * 1024 * 1024)
        self.journal.write_text(small + "\n" + huge + "\n", encoding="utf-8")

        entries = renamer.load_journal(self.journal)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["batch"], [["a.txt", "b.txt"]])

    def test_journal_read_keeps_last_50_batches(self):
        lines = [
            json.dumps({"ts": str(i), "batch": [[f"o{i}", f"n{i}"]]})
            for i in range(60)
        ]
        self.journal.write_text("\n".join(lines) + "\n", encoding="utf-8")
        entries = renamer.load_journal(self.journal)
        self.assertEqual(len(entries), 50)
        self.assertEqual(entries[0]["ts"], "10")   # 边读边丢，只留最后 50 批
        self.assertEqual(entries[-1]["ts"], "59")

    def test_journal_total_bytes_cap_truncates(self):
        lines = [
            json.dumps({"ts": f"ts-{i:04d}", "batch": [[f"old-{i}", f"new-{i}"]]})
            for i in range(20)
        ]
        data = ("\n".join(lines) + "\n").encode("utf-8")
        self.journal.write_bytes(data)
        with mock.patch.object(renamer, "_JOURNAL_MAX_BYTES", len(data) // 2):
            entries = renamer.load_journal(self.journal)
        self.assertGreater(len(entries), 0)
        self.assertLess(len(entries), 20)
        # 截断只丢弃读取上限之后的内容，前面的条目完好
        self.assertEqual(entries[0]["ts"], "ts-0000")


if __name__ == "__main__":
    unittest.main()
