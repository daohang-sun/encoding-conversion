# -*- coding: utf-8 -*-
"""文件名转换工作台状态机（WorkbenchState / build_rows）单元测试。"""

from __future__ import annotations

import os
import unittest

from encoding_tool.core import renamer
from encoding_tool.core.workbench import (
    FILTER_ALL,
    FILTER_CONFLICT,
    FILTER_FAILED,
    FILTER_READY,
    WorkbenchState,
    build_rows,
)


def _key(path: str) -> str:
    try:
        return os.path.normcase(os.path.realpath(os.path.abspath(path)))
    except OSError:
        return os.path.normcase(os.path.abspath(path))


def _item(path: str, new_name: str | None, *, ok: bool = True, reason: str = "",
          is_dir: bool = False) -> renamer.ScanItem:
    return renamer.ScanItem(
        path=path,
        name=os.path.basename(path),
        new_name=new_name,
        ok=ok,
        reason=reason,
        is_dir=is_dir,
    )


def _scan_with_three_categories():
    """构造扫描结果：1 项可转换、1 项冲突、1 项扫描失败。"""
    ready = _item("C:/work/a_乱码.txt", "a_正确.txt")
    conflict = _item("C:/work/b_乱码.txt", "b_已存在.txt")
    failed = _item("C:/work/c_乱码.txt", None, ok=False, reason="源编码无法编码")
    result = renamer.ScanResult(items=[ready, conflict], failed=[failed])
    plan = renamer.Plan(
        ready=[renamer.PlannedItem(ready, ready.path, "C:/work/a_正确.txt")],
        conflicts=[renamer.PlannedItem(
            conflict, conflict.path, "C:/work/b_已存在.txt", "目标已存在",
        )],
    )
    return result, plan, ready, conflict, failed


class WorkbenchStateTest(unittest.TestCase):
    def test_add_remove_clear_paths(self):
        state = WorkbenchState()
        self.assertEqual(state.state_name(), "empty")
        self.assertEqual(state.primary_action(), ("scan", "扫描预览", False))

        added = state.add_paths(["C:/work/a", "C:/work/b", "C:/work/a", ""])
        self.assertEqual(added, ["C:/work/a", "C:/work/b"])
        self.assertEqual(state.paths, ["C:/work/a", "C:/work/b"])

        # 重复添加不改变路径
        self.assertEqual(state.add_paths(["C:/work/A", "C:/work/b"]), [])
        self.assertTrue(state.remove_path("C:/work/b"))
        self.assertEqual(state.paths, ["C:/work/a"])
        self.assertFalse(state.remove_path("C:/work/zzz"))

        self.assertTrue(state.clear_paths())
        self.assertEqual(state.paths, [])
        self.assertFalse(state.clear_paths())

    def test_same_encoding_is_blocked(self):
        state = WorkbenchState()
        state.add_paths(["C:/work/a"])
        state.set_encoding(src="gbk", dst="gbk")
        self.assertEqual(state.state_name(), "blocked")
        mode, label, enabled = state.primary_action()
        self.assertEqual(mode, "blocked")
        self.assertEqual(label, "扫描预览")
        self.assertFalse(enabled)
        self.assertFalse(state.can_scan())

        result, plan, *_ = _scan_with_three_categories()
        state.on_scan_result(result, plan)
        self.assertEqual(state.primary_action()[1], "重新扫描")
        self.assertEqual(state.primary_action()[0], "blocked")

    def test_scan_result_rows_selection_and_counts(self):
        state = WorkbenchState()
        state.add_paths(["C:/work"])
        self.assertEqual(state.state_name(), "unscanned")
        self.assertEqual(state.primary_action(), ("scan", "扫描预览", True))

        result, plan, ready, conflict, failed = _scan_with_three_categories()
        state.on_scan_result(result, plan, elapsed_ms=1200)

        self.assertEqual(
            [row.category for row in state.rows],
            ["ready", "conflict", "failed"],
        )
        self.assertEqual(state.rows[0].status_text, "可转换")
        self.assertEqual(state.rows[1].status_text, "需确认")
        self.assertEqual(state.rows[2].status_text, "失败")
        self.assertIn("目标已存在", state.rows[1].detail)
        self.assertIn("源编码无法编码", state.rows[2].detail)

        # 默认只勾选可转换项
        self.assertEqual(state.selected_keys, {_key(ready.path)})
        self.assertEqual(state.counts(), {
            "all": 3, "ready": 1, "conflict": 1, "failed": 1, "processed": 0,
        })
        self.assertEqual(state.state_name(), "ready")
        self.assertEqual(state.primary_action(), ("execute", "执行重命名", True))

        meta = state.scan_meta_text()
        self.assertIn("共 3 项", meta)
        self.assertIn("扫描于", meta)
        self.assertIn("耗时 1.2 秒", meta)

        self.assertEqual(state.selection_title(), "已选择 1 项")
        detail = state.selection_detail()
        self.assertIn("将重命名 1 项", detail)
        self.assertIn("跳过冲突 1 项", detail)
        self.assertIn("失败 1 项", detail)

        # 取消勾选后执行按钮禁用，但仍处于 execute 模式
        state.deselect_all()
        self.assertEqual(state.primary_action(), ("execute", "执行重命名", False))
        self.assertEqual(state.selection_title(), "未选中可转换项")

        # 全选可转换项不会选中冲突 / 失败
        self.assertEqual(state.select_all_ready(), 1)
        self.assertEqual(state.selected_keys, {_key(ready.path)})

    def test_filter_and_query_do_not_lose_selection_or_mark_stale(self):
        state = WorkbenchState()
        state.add_paths(["C:/work"])
        result, plan, ready, conflict, failed = _scan_with_three_categories()
        state.on_scan_result(result, plan)
        selected_before = set(state.selected_keys)

        state.set_filter(FILTER_CONFLICT)
        self.assertEqual(state.selected_keys, selected_before)
        self.assertFalse(state.stale)
        self.assertEqual([r.key for r in state.visible_rows()], [_key(conflict.path)])
        self.assertEqual(state.counts()["all"], 3)

        state.set_filter(FILTER_FAILED)
        self.assertEqual([r.key for r in state.visible_rows()], [_key(failed.path)])

        state.set_filter(FILTER_READY)
        self.assertEqual([r.key for r in state.visible_rows()], [_key(ready.path)])

        state.set_filter(FILTER_ALL)
        state.set_query("zzz-不存在")
        self.assertEqual(state.visible_rows(), [])
        state.set_query("a_正确")
        self.assertEqual([r.name for r in state.visible_rows()], ["a_乱码.txt"])
        self.assertEqual(state.selected_keys, selected_before)
        self.assertFalse(state.stale)

    def test_select_ready_visible_only_touches_visible_rows(self):
        state = WorkbenchState()
        state.add_paths(["C:/work"])
        ready_a = _item("C:/work/a.txt", "a1.txt")
        ready_b = _item("C:/work/b.txt", "b1.txt")
        result = renamer.ScanResult(items=[ready_a, ready_b])
        plan = renamer.Plan(ready=[
            renamer.PlannedItem(ready_a, ready_a.path, "C:/work/a1.txt"),
            renamer.PlannedItem(ready_b, ready_b.path, "C:/work/b1.txt"),
        ])
        state.on_scan_result(result, plan)
        state.deselect_all()
        state.set_query("a.txt")
        self.assertEqual(state.select_ready_visible(), 1)
        self.assertEqual(state.selected_keys, {_key(ready_a.path)})

    def test_config_changes_mark_stale_and_primary_becomes_rescan(self):
        result, plan, *_ = _scan_with_three_categories()

        def fresh():
            state = WorkbenchState()
            state.add_paths(["C:/work"])
            state.on_scan_result(result, plan)
            return state

        # 新增路径
        state = fresh()
        self.assertEqual(state.add_paths(["C:/work2"]), ["C:/work2"])
        self.assertTrue(state.stale)
        self.assertEqual(state.state_name(), "stale")
        self.assertEqual(state.primary_action(), ("scan", "重新扫描", True))
        self.assertIn("过期", state.scan_meta_text())
        self.assertEqual(state.selection_title(), "扫描结果已过期")

        # 修改编码
        state = fresh()
        self.assertTrue(state.set_encoding(dst="utf-8"))
        self.assertTrue(state.stale)
        self.assertEqual(state.state_name(), "stale")

        # 交换编码
        state = fresh()
        self.assertTrue(state.swap_encodings())
        self.assertTrue(state.stale)
        self.assertEqual((state.src, state.dst), ("gbk", "shift_jis"))

        # 切换递归
        state = fresh()
        self.assertTrue(state.set_recursive(False))
        self.assertTrue(state.stale)

        # 过滤 / 搜索不触发过期
        state = fresh()
        state.set_filter(FILTER_READY)
        state.set_query("a")
        self.assertFalse(state.stale)

        # 移除路径也会标记过期
        state = fresh()
        self.assertTrue(state.remove_path("C:/work"))
        self.assertEqual(state.paths, [])
        self.assertEqual(state.state_name(), "empty")

    def test_rescan_can_preserve_selection(self):
        state = WorkbenchState()
        state.add_paths(["C:/work"])
        result, plan, ready, conflict, failed = _scan_with_three_categories()
        state.on_scan_result(result, plan, preserve_selection={
            _key(ready.path), _key(conflict.path), "不存在的 key",
        })
        self.assertEqual(state.selected_keys, {_key(ready.path), _key(conflict.path)})
        self.assertFalse(state.stale)

    def test_nothing_state_when_no_ready_rows(self):
        state = WorkbenchState()
        state.add_paths(["C:/work"])
        item = _item("C:/work/done.txt", "done_new.txt")
        result = renamer.ScanResult(items=[item])
        plan = renamer.Plan(conflicts=[renamer.PlannedItem(
            item, item.path, "C:/work/done_new.txt", "冲突",
        )])
        state.on_scan_result(result, plan)
        self.assertEqual(state.selected_keys, set())
        self.assertEqual(state.state_name(), "nothing")
        self.assertEqual(state.primary_action(), ("scan", "重新扫描", True))
        self.assertEqual(state.counts()["ready"], 0)
        self.assertEqual(state.selection_title(), "未选中可转换项")

    def test_execute_done_updates_rows_and_clears_selection(self):
        state = WorkbenchState()
        state.add_paths(["C:/work"])
        ready_a = _item("C:/work/a_乱码.txt", "a_正确.txt")
        ready_b = _item("C:/work/b_乱码.txt", "b_正确.txt")
        result = renamer.ScanResult(items=[ready_a, ready_b])
        plan = renamer.Plan(ready=[
            renamer.PlannedItem(ready_a, ready_a.path, "C:/work/a_正确.txt"),
            renamer.PlannedItem(ready_b, ready_b.path, "C:/work/b_正确.txt"),
        ])
        state.on_scan_result(result, plan)
        self.assertEqual(len(state.selected_keys), 2)

        exec_result = renamer.ExecutionResult(
            success=[(ready_a.path, "C:/work/a_正确.txt")],
            failed=[(ready_b.path, "C:/work/b_正确.txt", "拒绝访问")],
        )
        state.on_execute_done(exec_result, skipped_count=1)

        self.assertEqual(state.counts()["processed"], 1)
        self.assertEqual(state.counts()["failed"], 1)
        self.assertEqual(state.counts()["ready"], 0)
        self.assertEqual(state.rows[0].category, "processed")
        self.assertEqual(state.rows[0].status_text, "已处理")
        self.assertEqual(state.rows[1].category, "failed")
        self.assertEqual(state.rows[1].status_text, "失败")
        self.assertIn("执行失败：拒绝访问", state.rows[1].detail)
        self.assertEqual(state.selected_keys, set())
        self.assertEqual(state.last_execution["success"], 1)
        self.assertEqual(state.last_execution["failed"], 1)
        self.assertEqual(state.last_execution["skipped"], 1)
        detail = state.selection_detail()
        self.assertIn("已处理 1 项", detail)
        self.assertIn("失败 1 项", detail)
        self.assertEqual(state.state_name(), "nothing")
        self.assertEqual(state.primary_action(), ("scan", "重新扫描", True))

    def test_execute_done_marks_skipped_conflict_and_clears_selection(self):
        state = WorkbenchState()
        state.add_paths(["C:/work"])
        ready = _item("C:/work/a_乱码.txt", "a_正确.txt")
        conflicted = _item("C:/work/b_乱码.txt", "b_正确.txt")
        result = renamer.ScanResult(items=[ready, conflicted])
        plan = renamer.Plan(
            ready=[renamer.PlannedItem(ready, ready.path, "C:/work/a_正确.txt")],
            conflicts=[renamer.PlannedItem(
                conflicted, conflicted.path, "C:/work/b_正确.txt", "目标文件已存在",
            )],
        )
        state.on_scan_result(result, plan)
        state.selected_keys.add(_key(conflicted.path))  # 用户勾选了原本可转换的项

        state.on_execute_done(
            renamer.ExecutionResult(
                success=[(ready.path, "C:/work/a_正确.txt")],
            ),
            skipped_count=1,
            skipped=[(conflicted.path, "C:/work/b_正确.txt", "目标文件已存在")],
        )

        rows = {row.key: row for row in state.rows}
        skipped_row = rows[_key(conflicted.path)]
        self.assertEqual(skipped_row.category, "failed")
        self.assertIn("执行跳过", skipped_row.detail)
        self.assertIn("目标文件已存在", skipped_row.detail)
        self.assertEqual(state.selected_keys, set())
        self.assertEqual(state.last_execution["skipped"], 1)

    def test_undo_restores_ready_rows_and_reselects(self):
        state = WorkbenchState()
        state.add_paths(["C:/work"])
        item = _item("C:/work/a_乱码.txt", "a_正确.txt")
        result = renamer.ScanResult(items=[item])
        plan = renamer.Plan(ready=[
            renamer.PlannedItem(item, item.path, "C:/work/a_正确.txt"),
        ])
        state.on_scan_result(result, plan)
        state.on_execute_done(renamer.ExecutionResult(
            success=[(item.path, "C:/work/a_正确.txt")],
        ))
        self.assertEqual(state.counts()["processed"], 1)

        restored = state.on_undo_done(renamer.UndoResult(
            restored=[("C:/work/a_正确.txt", item.path)],
            batches_remaining=1,
        ))
        self.assertEqual(restored, {_key(item.path)})
        self.assertEqual(state.counts()["processed"], 0)
        self.assertEqual(state.rows[0].category, "ready")
        self.assertIn(_key(item.path), state.selected_keys)
        self.assertEqual(state.primary_action(), ("execute", "执行重命名", True))
        self.assertIsNone(state.last_execution)

    def test_apply_returned_encoding_unchanged_changed_seeded(self):
        result, plan, ready, conflict, failed = _scan_with_three_categories()

        # 1) 尚未扫描、尚无路径 → seeded：以该文件为唯一来源并写入源编码，不自动扫描
        state = WorkbenchState()
        self.assertEqual(
            state.apply_returned_encoding("utf-8", "C:/work/new.txt"), "seeded",
        )
        self.assertEqual(state.paths, ["C:/work/new.txt"])
        self.assertEqual(state.src, "utf-8")
        self.assertEqual(state.dst, "gbk")
        self.assertIsNone(state.scan_result)
        self.assertEqual(state.rows, [])
        self.assertEqual(state.state_name(), "unscanned")

        # seeded 时编码恰好等于目标编码 → 同编码拦截
        state2 = WorkbenchState()
        self.assertEqual(
            state2.apply_returned_encoding("gbk", "C:/work/new.txt"), "seeded",
        )
        self.assertEqual(state2.state_name(), "blocked")

        # 2) 已有扫描结果且编码未变 → unchanged：不标过期，勾选与结果保持可用
        state = WorkbenchState()
        state.add_paths(["C:/work"])
        state.set_filter(FILTER_READY)
        state.set_query("a")
        state.on_scan_result(result, plan)
        selected = set(state.selected_keys)
        self.assertEqual(
            state.apply_returned_encoding("shift_jis", "C:/work/a_乱码.txt"), "unchanged",
        )
        self.assertFalse(state.stale)
        self.assertIsNotNone(state.scan_result)
        self.assertEqual(state.selected_keys, selected)
        self.assertEqual(state.filter, FILTER_READY)
        self.assertEqual(state.query, "a")
        self.assertEqual(state.primary_action(), ("execute", "执行重命名", True))

        # 3) 已有扫描结果且编码变化 → changed：保留偏好并标记过期
        self.assertEqual(
            state.apply_returned_encoding("utf-8", "C:/work/a_乱码.txt"), "changed",
        )
        self.assertEqual(state.src, "utf-8")
        self.assertTrue(state.stale)
        self.assertEqual(state.paths, ["C:/work"])
        self.assertEqual(state.filter, FILTER_READY)
        self.assertEqual(state.query, "a")
        self.assertIsNotNone(state.scan_result)
        self.assertEqual(len(state.rows), 3)
        self.assertEqual(state.state_name(), "stale")
        self.assertEqual(state.primary_action(), ("scan", "重新扫描", True))

    def test_export_import_state_roundtrip(self):
        state = WorkbenchState()
        state.add_paths(["C:/work"])
        state.set_filter(FILTER_FAILED)
        state.set_query("乱码")
        state.set_encoding(src="gbk", dst="utf-8")
        state.set_recursive(False)
        result, plan, ready, conflict, failed = _scan_with_three_categories()
        state.on_scan_result(result, plan, elapsed_ms=800)
        state.processed.add(_key("C:/work/done.txt"))
        data = state.export_state()

        self.assertEqual(data["paths"], ["C:/work"])
        self.assertEqual(data["src"], "gbk")
        self.assertEqual(data["dst"], "utf-8")
        self.assertFalse(data["recursive"])
        self.assertEqual(data["filter"], FILTER_FAILED)
        self.assertEqual(data["query"], "乱码")
        self.assertTrue(data["had_scan"])
        self.assertEqual(data["selected"], state.selected_keys)
        self.assertEqual(data["processed"], state.processed)
        self.assertFalse(data["stale"])

        restored = WorkbenchState()
        restored.import_state(data)
        self.assertEqual(restored.paths, ["C:/work"])
        self.assertEqual(restored.src, "gbk")
        self.assertEqual(restored.dst, "utf-8")
        self.assertFalse(restored.recursive)
        self.assertEqual(restored.filter, FILTER_FAILED)
        self.assertEqual(restored.query, "乱码")
        self.assertEqual(restored.processed, state.processed)
        # 扫描结果不随状态导出：重建后由页面重新扫描
        self.assertIsNone(restored.scan_result)
        self.assertEqual(restored.rows, [])
        self.assertEqual(restored.restored_selection(data), data["selected"])
        self.assertFalse(restored.stale)

    def test_build_rows_maps_categories(self):
        result, plan, ready, conflict, failed = _scan_with_three_categories()
        rows = build_rows(result, plan, set(), {})
        self.assertEqual([r.category for r in rows], ["ready", "conflict", "failed"])
        self.assertEqual(rows[2].status_text, "失败")
        self.assertIn("无法转换", rows[2].detail)
        # 已处理（按目标路径 key 记录）优先于冲突；执行失败优先于已处理
        processed_key = _key("C:/work/a_正确.txt")
        old_key = _key(ready.path)
        rows2 = build_rows(result, plan, {processed_key}, {old_key: "执行失败：ok"})
        self.assertEqual(rows2[0].category, "failed")
        self.assertEqual(rows2[0].detail, "执行失败：ok")
        rows3 = build_rows(result, plan, {processed_key}, {})
        self.assertEqual(rows3[0].category, "processed")


if __name__ == "__main__":
    unittest.main()
