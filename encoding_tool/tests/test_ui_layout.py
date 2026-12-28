# -*- coding: utf-8 -*-
"""小窗口界面布局回归测试（需要可用的 Tk 图形环境）。"""

from __future__ import annotations

import ctypes
import sys
import tkinter as tk
import unittest
from pathlib import Path

from encoding_tool.config import Colors
from encoding_tool.ui.main_window import MainWindow
from encoding_tool.ui.theme import app_icon_path, setup_dpi


@unittest.skipUnless(tk.TkVersion, "需要 tkinter")
class TestNarrowLayout(unittest.TestCase):
    def setUp(self):
        # 与正式入口一致：必须在创建 Tk 窗口前设置 DPI 感知，否则 Windows
        # 会对整个窗口做位图缩放，测试窗口和文字都会发虚。
        setup_dpi()
        self.root = tk.Tk()
        self.main = MainWindow(self.root)

    def tearDown(self):
        try:
            self.main.on_close()
        except Exception:
            pass
        try:
            self.root.destroy()
        except Exception:
            pass

    def test_page_switch_mounts_only_active_host_after_prewarm(self):
        """切页只挂载当前页容器：隐藏页预热后卸载（不占重绘、不进 Tab 链）。"""
        self.root.update()   # 首个空闲拍：隐藏页预热完成
        ren_h, prev_h = self.main._rename_host, self.main._preview_host
        self.assertIsNone(self.main._prewarm_id)
        self.assertTrue(ren_h.winfo_manager())
        self.assertFalse(bool(prev_h.winfo_manager()))
        self.main._set_active_page("preview", silent=True)
        self.assertTrue(prev_h.winfo_manager(), "切页应同步挂载目标页")
        self.assertFalse(bool(ren_h.winfo_manager()), "隐藏页应同步卸载")
        self.root.update()
        self.assertEqual(self.main.active_page, "preview")
        self.main._set_active_page("rename", silent=True)
        self.assertTrue(ren_h.winfo_manager())
        self.assertFalse(bool(prev_h.winfo_manager()))

    def test_segmented_slide_frames_use_vector_not_photos(self):
        """分段控件动画中间帧不重建超采样贴图（每帧宽度变化必然缓存未命中）。"""
        seg = self.main.rename_page.filter_control
        seg._draw(live=True)
        self.assertEqual(getattr(seg, "_aa_imgs", []), [],
                         "动画中间帧应走矢量绘制，不生成 AA 贴图")
        seg._draw()
        self.assertTrue(getattr(seg, "_aa_imgs", []),
                        "静止帧应回到抗锯齿贴图")

    def test_window_uses_program_icon(self):
        icon = app_icon_path()
        self.assertIsNotNone(icon)
        self.assertEqual(icon.name.lower(), "app.ico")
        if sys.platform != "win32":
            self.skipTest("窗口图标仅在 Windows 下验证")
        self.root.update()
        hwnd = int(self.root.frame(), 16)
        # WM_GETICON：ICON_SMALL(0) 标题栏/任务栏小图标、ICON_BIG(1) 大图标都要设置
        user32 = ctypes.windll.user32
        user32.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint,
                                        ctypes.c_size_t, ctypes.c_ssize_t]
        user32.SendMessageW.restype = ctypes.c_ssize_t
        small = user32.SendMessageW(hwnd, 0x007F, 0, 0)
        big = user32.SendMessageW(hwnd, 0x007F, 1, 0)
        self.assertNotEqual(small, 0)
        self.assertNotEqual(big, 0)

    def _within_root(self, widget) -> bool:
        self.root.update_idletasks()
        left = self.root.winfo_rootx()
        right = left + self.root.winfo_width()
        return widget.winfo_rootx() >= left - 2 and \
            widget.winfo_rootx() + widget.winfo_width() <= right + 2

    def _widget_texts(self, widget) -> list[str]:
        texts = []
        for child in widget.winfo_children():
            try:
                text = child.cget("text")
            except Exception:
                text = ""
            if text:
                texts.append(str(text))
            texts.extend(self._widget_texts(child))
        return texts

    def test_800x600_keeps_actions_reachable(self):
        px = self.main.theme.px
        self.root.geometry(f"{px(800)}x{px(600)}")
        self.main._set_active_page("rename")
        self.root.update()
        rp = self.main.rename_page
        self.assertTrue(rp._narrow)
        self.assertLess(rp.filter_control.winfo_y(), rp.filter_actions.winfo_y())
        for widget in (
            rp.btn_execute,
            rp.help_link,
            self.main._add_btn,
        ):
            self.assertTrue(self._within_root(widget), widget.winfo_rootx())

        self.main._set_active_page("preview")
        self.root.update()
        page = self.main.preview_page
        # 窄模式只把左栏缩窄到 236 逻辑像素，仍然左右并排；上下堆叠会把预览区
        # 挤成一条缝并溢出屏幕，因此这里断言两栏始终同一水平线。
        self.assertEqual(page.left_holder.winfo_y(), page.right_column.winfo_y())
        for widget in (
            page.btn_open,
            page.btn_copy,
            page.btn_context,
            page.btn_save,
            page.btn_more,
        ):
            self.assertTrue(self._within_root(widget), widget.winfo_rootx())

    def test_preview_compact_mode_keeps_columns_side_by_side(self):
        """工作区极窄时的兜底：左栏缩窄但仍并排，操作按钮全部可达。"""
        px = self.main.theme.px
        self.root.geometry(f"{px(800)}x{px(600)}")
        self.main._set_active_page("preview")
        self.root.update()
        page = self.main.preview_page
        page._apply_narrow_layout(True)
        self.root.update()
        self.assertTrue(page._narrow)
        self.assertEqual(page.left_holder.winfo_y(), page.right_column.winfo_y())
        self.assertLessEqual(page.left_holder.winfo_width(), px(page._compact_left_width) + 2)
        for widget in (page.btn_open, page.btn_copy, page.btn_save, page.btn_more):
            self.assertTrue(self._within_root(widget), widget.winfo_rootx())
        page._apply_narrow_layout(False)
        self.root.update()
        self.assertFalse(page._narrow)

    def test_1024x768_keeps_encoding_rows_wrapped(self):
        px = self.main.theme.px
        self.root.geometry(f"{px(1024)}x{px(768)}")
        self.main._set_active_page("rename")
        self.root.update()
        rp = self.main.rename_page
        self.assertTrue(rp._narrow)
        self.assertLess(rp.filter_control.winfo_y(), rp.filter_actions.winfo_y())
        for widget in (
            rp.help_link,
            rp.recursive_cb,
            rp.search,
        ):
            self.assertTrue(self._within_root(widget), widget.winfo_rootx())

    def test_top_menubar_is_themed_and_popup_aligned(self):
        from encoding_tool.ui.widgets import StyledMenu
        # 不再使用原生 menubar；顶部三项与弹层统一走自绘主题
        self.assertEqual(str(self.root.cget("menu")), "")
        self.assertEqual(self.main._menu_bar.winfo_class(), "Frame")
        self.assertEqual(list(self.main._menu_buttons), ["文件", "工具", "帮助"])
        self.assertEqual(
            [b.cget("text") for b in self.main._menu_buttons.values()],
            ["文件(F) ▾", "工具(T) ▾", "帮助(H) ▾"],
        )
        for btn in self.main._menu_buttons.values():
            self.assertEqual(int(btn.cget("takefocus")), 1)
        for menu in self.main._top_menus.values():
            self.assertIsInstance(menu, StyledMenu)
        self.root.update()
        btn = self.main._menu_buttons["工具"]
        menu = self.main._top_menus["工具"]
        self.main._open_menu(menu, "工具")
        self.root.update_idletasks()
        px = self.main.theme.px
        try:
            self.assertEqual(abs(menu.winfo_rootx() - btn.winfo_rootx()) <= 2, True)
            self.assertEqual(
                abs(menu.winfo_rooty()
                    - (btn.winfo_rooty() + btn.winfo_height() + px(4))) <= 2,
                True,
            )
        finally:
            menu.hide()

    def test_app_icon_has_crisp_multiple_sizes(self):
        try:
            from PIL import Image
        except Exception:
            self.skipTest("未安装 Pillow，跳过 ICO 尺寸检查")
        icon = app_icon_path()
        self.assertIsNotNone(icon)
        with Image.open(icon) as im:
            sizes = set(im.ico.sizes())
        for expected in ((16, 16), (20, 20), (24, 24), (32, 32), (48, 48), (64, 64), (256, 256)):
            self.assertIn(expected, sizes)

    def test_popup_menu_does_not_grab_and_closes_outside(self):
        """弹层不得 grab 输入（否则标题栏最小化 / 关闭按钮点不动），点外部关闭。"""
        from encoding_tool.ui.widgets import StyledMenu
        px = self.main.theme.px
        self.root.geometry(f"{px(1000)}x{px(660)}+80+60")
        self.root.update()
        self.root.update_idletasks()
        file_btn = self.main._menu_buttons["文件"]
        tools_btn = self.main._menu_buttons["工具"]
        file_menu = self.main._top_menus["文件"]
        tools_menu = self.main._top_menus["工具"]
        try:
            file_btn.event_generate("<Button-1>", x=4, y=4)
            self.root.update()
            self.assertTrue(file_menu._visible)
            self.assertIsNone(self.root.grab_current())
            self.assertIsNone(file_menu.grab_current())
            # 点应用内其它位置：菜单收起，点击照常送达底层控件（不吞事件）
            self.main._main_area.event_generate("<Button-1>", x=6, y=6)
            self.root.update()
            self.assertFalse(file_menu._visible)
            self.assertIsNone(StyledMenu._active)
            # 已打开菜单时点另一个菜单按钮：切换，不被全局点击误关
            file_btn.event_generate("<Button-1>", x=4, y=4)
            self.root.update()
            tools_btn.event_generate("<Button-1>", x=4, y=4)
            self.root.update()
            self.assertFalse(file_menu._visible)
            self.assertTrue(tools_menu._visible)
            self.assertIsNone(self.root.grab_current())
            # 再次点击同一菜单按钮：收起
            tools_btn.event_generate("<Button-1>", x=4, y=4)
            self.root.update()
            self.assertFalse(tools_menu._visible)
            # 窗口尺寸变化时弹层自动收起，不残留在桌面最上层
            tools_btn.event_generate("<Button-1>", x=4, y=4)
            self.root.update()
            self.assertTrue(tools_menu._visible)
            self.root.geometry(f"{px(1010)}x{px(670)}+80+60")
            self.root.update()
            self.root.update()
            self.assertFalse(tools_menu._visible)
            self.assertIsNone(StyledMenu._active)
        finally:
            for menu in self.main._top_menus.values():
                try:
                    menu.hide()
                except Exception:
                    pass

    def test_sidebar_add_menu_renders_two_actions(self):
        self.main._set_add_menu(True, animate=False)
        self.root.update_idletasks()
        panel = self.main._add_panel
        self.assertIsNotNone(panel)
        self.assertTrue(panel.winfo_manager())
        texts = self._widget_texts(panel)
        self.assertIn("添加文件", texts)
        self.assertIn("添加文件夹", texts)
        self.main._set_add_menu(False, animate=False)
        self.root.update_idletasks()
        self.assertFalse(panel.winfo_manager())

    def test_sidebar_lists_task_paths_and_removes(self):
        import os
        import tempfile
        rp = self.main.rename_page
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "sample.txt")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("x")
            rp.state.add_paths([path])
            self.main.refresh_paths_sidebar()
            self.root.update_idletasks()
            texts = self._widget_texts(self.main.paths_list)
            self.assertIn("sample.txt", texts)
            self.assertTrue(any("清空全部" in t for t in texts))
            rp.remove_path(path)
            self.root.update_idletasks()
            texts = self._widget_texts(self.main.paths_list)
            self.assertIn("尚未添加文件或文件夹", texts)

    def test_preview_delivered_marks_last_progress_step(self):
        """右侧任务进展最后一步在另存 / 带回编码后应显示完成。"""
        self.main._set_active_page("preview")
        page = self.main.preview_page
        page.current_path = "C:/work/a.txt"
        page.selected_codec = "utf-8"
        page.results = [object()]
        page.delivered = False
        done, current = self.main._rail_progress_state()
        self.assertEqual((done, current), ({"open", "codec", "verify"}, "deliver"))
        page._mark_delivered()
        self.root.update_idletasks()
        done, current = self.main._rail_progress_state()
        self.assertIn("deliver", done)
        self.assertIsNone(current)
        self.assertTrue(page.export_state()["delivered"])


if __name__ == "__main__":
    unittest.main()


class TestMenuAndResize(unittest.TestCase):
    def setUp(self):
        setup_dpi()
        self.root = tk.Tk()
        self.root.withdraw()
        self.main = MainWindow(self.root)
        self.root.update()

    def tearDown(self):
        try:
            self.main.on_close()
        except Exception:
            pass
        try:
            self.root.destroy()
        except Exception:
            pass

    def test_popup_menus_are_styled_not_native(self):
        from encoding_tool.ui.widgets import StyledMenu
        self.assertIsInstance(self.main.preview_page.more_menu, StyledMenu)
        self.assertIsInstance(self.main._recent_menu, StyledMenu)

    def test_styled_menu_item_states_and_navigation(self):
        menu = self.main.preview_page.more_menu
        menu._render()
        self.assertEqual(len(menu._rows), 7)
        menu.entryconfigure(1, state=tk.DISABLED)
        self.assertEqual(menu._items[1]["state"], tk.DISABLED)

    def test_dnd_pause_resume(self):
        dnd = self.main._dnd
        if dnd is None or not dnd._enabled:
            self.skipTest("当前环境未启用 Windows 拖拽钩子")
        self.assertFalse(dnd._paused)
        dnd.pause()
        self.assertTrue(dnd._paused)
        dnd.resume()
        self.assertFalse(dnd._paused)

    def test_context_rail_collapses_on_narrow_window(self):
        px = self.main.theme.px
        self.root.geometry(f"{px(900)}x{px(650)}")
        self.root.update()
        self.assertTrue(self.main._rail_hidden)
        self.assertFalse(bool(self.main._context_rail.winfo_manager()))

    def test_returned_encoding_only_overrides_single_file(self):
        import os
        rp = self.main.rename_page
        rp.state.add_paths(["C:/work"])
        rp.state.set_encoding(src="shift_jis", dst="gbk")
        self.main.preview_page.current_path = "C:/work/a.txt"
        self.main.return_encoding_from_preview("utf-8")
        self.assertEqual(rp.state.src, "shift_jis")
        key = os.path.normcase(os.path.realpath("C:/work/a.txt")) if os.path.exists("C:/work") \
            else os.path.normcase(os.path.abspath("C:/work/a.txt"))
        # Windows 下 normcase(realpath/abspath) 与工作台 key 规则一致
        self.assertEqual(rp.state.overrides.get(key), "utf-8")
        self.assertEqual(self.main.active_page, "rename")

    def test_returned_encoding_applies_only_to_task_files(self):
        """任务外文件带回编码不得写入覆盖项（M5）。"""
        rp = self.main.rename_page
        rp.state.add_paths(["C:/work"])
        rp.state.set_encoding(src="shift_jis", dst="gbk")
        self.main.preview_page.current_path = "C:/elsewhere/other.txt"
        self.main.return_encoding_from_preview("utf-8")
        self.assertEqual(rp.state.overrides, {})
        self.assertEqual(rp.state.src, "shift_jis")
        self.assertIn("不在当前任务", self.main.status_var.get())

    def test_add_menu_state_reset_after_destroy_and_rebuild(self):
        """DPI 重建（销毁 → 重建）后「+」菜单状态必须归零（M1）。"""
        self.main._set_add_menu(True, animate=False)
        self.root.update_idletasks()
        self.assertTrue(self.main._add_menu_open)
        self.main._destroy_ui()
        self.assertFalse(self.main._add_menu_open)
        self.assertIsNone(self.main._add_panel)
        self.assertIsNone(self.main._add_btn)
        self.assertIsNone(self.main._add_menu_host)
        self.main._build_all()
        self.root.update()
        self.assertFalse(self.main._add_menu_open)
        self.main._set_add_menu(True, animate=False)
        self.root.update()
        self.assertTrue(self.main._add_menu_open)
        self.assertIsNotNone(self.main._add_panel)
        self.assertTrue(self.main._add_panel.winfo_manager())
        self.main._set_add_menu(False, animate=False)

    def test_tree_selection_does_not_change_checked_keys(self):
        """单击 / 右键选行只改高亮，不改勾选；#1 列点击单独切换勾选（M2）。"""
        from types import SimpleNamespace
        from encoding_tool.core import renamer

        rp = self.main.rename_page
        rp.state.add_paths(["C:/work"])
        items = [
            renamer.ScanItem(path="C:/work/Ã©a.txt", name="Ã©a.txt", new_name="éa.txt"),
            renamer.ScanItem(path="C:/work/Ã©b.txt", name="Ã©b.txt", new_name="éb.txt"),
        ]
        result = renamer.ScanResult(items=list(items))
        rp.state.on_scan_result(result, renamer.plan(list(items)))
        rp._render_rows()
        iids = list(rp._rows.keys())
        self.assertEqual(len(iids), 2)
        self.assertEqual(len(rp.state.selected_keys), 2)
        key_a = rp._rows[iids[0]].key

        # 模拟 Treeview 默认行为：单击某行把 selection 换成该行
        rp.table.tree.selection_set(iids[0])
        rp._on_tree_select()
        self.root.update()
        self.assertEqual(len(rp.state.selected_keys), 2)
        self.assertIn(key_a, rp.state.selected_keys)

        # 模拟右键某行
        rp.table.tree.selection_set(iids[1])
        rp._on_tree_select()
        self.assertEqual(len(rp.state.selected_keys), 2)

        # #1 列点击：仅切换该行勾选
        tree = rp.table.tree
        tree.identify_region = lambda x, y: "cell"
        tree.identify_row = lambda y: iids[0]
        tree.identify_column = lambda x: "#1"
        ev = SimpleNamespace(x=5, y=5)
        self.assertEqual(rp._on_tree_click(ev), "break")
        self.assertNotIn(key_a, rp.state.selected_keys)
        self.assertEqual(len(rp.state.selected_keys), 1)
        rp._on_tree_click(ev)
        self.assertIn(key_a, rp.state.selected_keys)
        self.assertEqual(len(rp.state.selected_keys), 2)

    def test_reprobe_saved_keeps_return_context(self):
        """另存为成功后的重探必须保留往返上下文（M3）。"""
        from unittest import mock

        page = self.main.preview_page
        try:
            page.return_context = {"path": "D:/a.txt", "codec": "gbk"}
            page.delivered = False
            with mock.patch.object(page, "start_probe") as mocked:
                page._reprobe_saved("D:/b.txt", "utf-8")
            kwargs = mocked.call_args.kwargs
            self.assertEqual(kwargs.get("prefer_codec"), "utf-8")
            self.assertEqual(kwargs.get("origin"), "rename")
            self.assertEqual(kwargs.get("origin_codec"), "utf-8")
            self.assertTrue(page.delivered)

            page.return_context = None
            page.delivered = False
            with mock.patch.object(page, "start_probe") as mocked:
                page._reprobe_saved("D:/b.txt", "utf-8")
            self.assertEqual(mocked.call_args.kwargs, {"prefer_codec": "utf-8"})
        finally:
            page.return_context = None
            page.delivered = False

    def test_styled_menu_destroy_clears_active_and_host_binding_once(self):
        from encoding_tool.ui.widgets import StyledMenu

        menu = StyledMenu(self.root, self.main.theme)
        menu.add_command(label="项", command=lambda: None)
        menu.show(20, 20)
        self.root.update()
        self.assertTrue(menu._visible)
        self.assertIs(StyledMenu._active, menu)
        menu.destroy()
        self.assertIsNone(StyledMenu._active)
        self.assertFalse(menu._visible)
        self.assertFalse(StyledMenu.dismiss_active())

        before_cfg = str(self.root.bind("<Configure>"))
        before_unmap = str(self.root.bind("<Unmap>"))
        extras = [StyledMenu(self.root, self.main.theme) for _ in range(3)]
        self.assertEqual(str(self.root.bind("<Configure>")), before_cfg)
        self.assertEqual(str(self.root.bind("<Unmap>")), before_unmap)
        for extra in extras:
            extra.destroy()

    def test_scheme_refresh_runs_async_and_matches_sync_result(self):
        import os
        import tempfile
        import time
        from encoding_tool.core import schemes

        rp = self.main.rename_page
        with tempfile.TemporaryDirectory() as tmp:
            for i in range(6):
                with open(os.path.join(tmp, f"Ã©{i}.txt"), "w", encoding="utf-8") as fh:
                    fh.write("x")
            rp.state.add_paths([tmp])
            rp._refresh_schemes(auto_apply=False)
            self.assertTrue(rp._schemes_loading)
            self.assertIn("正在按文件名识别", rp.scheme_caption_var.get())
            deadline = time.time() + 5
            while rp._schemes_loading and time.time() < deadline:
                self.root.update()
                time.sleep(0.01)
            self.assertFalse(rp._schemes_loading)
            expected = schemes.rank_schemes(
                schemes.collect_names([tmp], recursive=rp.state.recursive)
            )
            self.assertEqual([s.label for s in rp._schemes], [s.label for s in expected])
            self.assertNotIn("正在按文件名识别", rp.scheme_caption_var.get())

    def test_import_state_preserves_manual_flag_and_cancels_scan_timer(self):
        rp = self.main.rename_page
        rp._manual_encoding = True
        data = rp.export_state()
        self.assertTrue(data.get("manual_encoding"))

        data2 = dict(data)
        data2.update({
            "paths": ["D:/NopeDir"],
            "src": "shift_jis", "dst": "gbk",
            "had_scan": True, "selected": [], "processed": [], "overrides": {},
            "stale": False, "manual_encoding": False, "filter": "all", "query": "",
            "recursive": False,
        })
        rp.import_state(data2)
        self.assertFalse(rp._manual_encoding)
        self.assertIsNotNone(rp._import_scan_after)
        rp._cancel_import_scan()
        self.assertIsNone(rp._import_scan_after)

    def test_seeded_return_picks_usable_dst(self):
        import os
        import tempfile

        rp = self.main.rename_page
        if rp.state.paths:
            rp.state.clear_paths()
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.txt")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("x")
            outcome = rp.apply_returned_encoding("gbk", path)
            self.assertEqual(outcome, "seeded")
            self.assertEqual(rp.state.src, "gbk")
            self.assertNotEqual(rp.state.dst, "gbk")
            self.assertEqual(rp.state.primary_action()[0], "scan")

    # ── 本轮「全部修改」新增回归 ────────────────────────────────
    def _seed_rows(self, count: int = 3):
        from encoding_tool.core import renamer

        rp = self.main.rename_page
        items = [
            renamer.ScanItem(path=f"C:/work/{i}.txt", name=f"f{i}.txt",
                             new_name=f"g{i}.txt")
            for i in range(count)
        ]
        rp.state.on_scan_result(renamer.ScanResult(items=list(items)),
                                renamer.plan(list(items)))
        rp._render_rows()
        rp._update_controls()
        self.root.update()
        return rp, list(rp._rows)

    def test_select_all_and_deselect_refresh_check_column(self):
        """全选 / 取消选中只改 ☑ 列，不再同步 Treeview selection，也不报错。"""
        rp, iids = self._seed_rows()
        self.assertEqual(len(rp.state.selected_keys), len(iids))

        rp.deselect_all()
        self.root.update()
        self.assertEqual(len(rp.state.selected_keys), 0)
        self.assertEqual([rp.table.tree.set(i, "sel") for i in iids],
                         ["☐"] * len(iids))

        rp.select_all()
        self.root.update()
        self.assertEqual(len(rp.state.selected_keys), len(iids))
        self.assertEqual([rp.table.tree.set(i, "sel") for i in iids],
                         ["☑"] * len(iids))

    def test_result_bar_keeps_table_height_constant(self):
        """执行结果条常驻且高度恒定：执行前后 / 关闭后表格高度都不能变。"""
        rp, _ = self._seed_rows(20)
        self.root.update()
        before = rp.table.winfo_height()
        bar_before = rp.result_bar.winfo_height()

        rp.state.last_execution = {
            "success": 12, "skipped": 1, "failed": 0, "cancelled": False,
            "success_items": [("C:/work/a.txt", "C:/work/b.txt")],
        }
        rp._update_controls()
        self.root.update()
        self.assertEqual(rp.table.winfo_height(), before)
        self.assertEqual(rp.result_bar.winfo_height(), bar_before)
        self.assertIn("本次执行", rp.result_var.get())
        self.assertTrue(rp.btn_result_undo.winfo_manager())

        rp._dismiss_result()
        self.root.update()
        self.assertEqual(rp.table.winfo_height(), before)
        self.assertEqual(rp.result_bar.winfo_height(), bar_before)
        self.assertFalse(rp.btn_result_undo.winfo_manager())

    def test_undo_button_disabled_without_history(self):
        """没有可撤销批次时，「撤销上次」与结果条撤销按钮都必须置灰。"""
        from unittest import mock

        rp, _ = self._seed_rows()
        with mock.patch("encoding_tool.core.renamer.has_undoable_batch",
                        return_value=False):
            rp._update_controls()
            self.assertFalse(rp.btn_undo.enabled)
            rp.state.last_execution = {"success": 1, "skipped": 0, "failed": 0,
                                       "cancelled": False, "success_items": []}
            rp._update_controls()
            self.assertFalse(rp.btn_result_undo.enabled)
        with mock.patch("encoding_tool.core.renamer.has_undoable_batch",
                        return_value=True):
            rp._update_controls()
            self.assertTrue(rp.btn_undo.enabled)

    def test_ctrl_o_dispatches_by_active_page(self):
        """Ctrl+O 按当前页面分派：转换页加文件，诊断页打开文本，且不强行切页。"""
        from unittest import mock

        rp = self.main.rename_page
        pp = self.main.preview_page
        self.main._set_active_page("rename")
        with mock.patch.object(rp, "select_files") as add_files, \
                mock.patch.object(pp, "open_file") as open_text:
            self.main._shortcut_open_file()
            add_files.assert_called_once()
            open_text.assert_not_called()
            self.assertEqual(self.main.active_page, "rename")

        self.main._set_active_page("preview")
        with mock.patch.object(rp, "select_files") as add_files, \
                mock.patch.object(pp, "open_file") as open_text:
            self.main._shortcut_open_file()
            open_text.assert_called_once()
            add_files.assert_not_called()
            self.assertEqual(self.main.active_page, "preview")

    def test_menu_buttons_are_keyboard_reachable(self):
        """菜单按钮可聚焦、带助记键，Alt 键能直接打开，← → 可在菜单栏移动。"""
        # Tk 无法在未映射窗口上移动键盘焦点，本用例需要真实映射并激活的窗口。
        # 前台锁下新窗口可能不会自动激活，显式 focus_force 避免受桌面环境影响。
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()
        self.root.update()
        for label, key in (("文件", "f"), ("工具", "t"), ("帮助", "h")):
            btn = self.main._menu_buttons[label]
            self.assertEqual(int(btn.cget("takefocus")), 1)
            self.assertIn(f"({key.upper()})", btn.cget("text"))

        self.main._open_menu_by_mnemonic("工具")
        self.root.update()
        self.assertTrue(self.main._top_menus["工具"]._visible)
        self.main._top_menus["工具"].hide()
        self.root.update()
        # 菜单关闭后焦点必须回到宿主，而不是留在已 withdraw 的弹层上
        self.assertNotIsInstance(self.root.focus_get(), type(self.main._top_menus["工具"]))

        self.main._menu_buttons["文件"].focus_set()
        self.root.update()
        self.assertIs(self.root.focus_get(), self.main._menu_buttons["文件"])
        self.main._focus_menu_button("文件", 1)
        self.root.update()
        self.assertIs(self.root.focus_get(), self.main._menu_buttons["工具"])
        self.main._focus_menu_button("帮助", 1)
        self.root.update()
        self.assertIs(self.root.focus_get(), self.main._menu_buttons["文件"])

    def test_candidate_recommended_badge_is_separate_from_selection(self):
        """「推荐」徽标唯一且不随点选移动；选中态用中性底色 + 左侧强调条。"""
        from encoding_tool.core import probe

        page = self.main.preview_page
        self.main._set_active_page("preview")

        def mk(codec, name, score):
            return probe.ProbeResult(
                codec=codec, display_name=name, strict_ok=True,
                error_offset=None, error_reason=None, text="中文测试",
                decoded_ratio=1.0, anomalies=[], score=score, plausibility=0.9,
            )

        page.results = [mk("gbk", "GBK", 98.0), mk("koi8-r", "KOI8-R", 90.0)]
        page.result_by_codec = {r.codec: r for r in page.results}
        page._rebuild_candidates(preserve=False)
        self.root.update()

        badges = {c: (r["badge"].cget("text") if r["badge"] else None)
                  for c, r in page._cand_rows.items()}
        self.assertEqual(badges, {"gbk": "推荐", "koi8-r": None})

        page._select_codec_by_click("koi8-r")
        self.root.update()
        # 徽标仍留在推荐项上，不跟着选中走
        self.assertIsNotNone(page._cand_rows["gbk"]["badge"])
        self.assertIsNone(page._cand_rows["koi8-r"]["badge"])
        # 选中态与推荐绿色不同：中性暖石色底
        self.assertEqual(page._cand_rows["koi8-r"]["frame"].cget("bg"), Colors.TREE_SELECT)
        self.assertEqual(page._cand_rows["gbk"]["frame"].cget("bg"), Colors.BG_CARD)

    # ── 行级绘制尾沿防抖：突发有界 + 终态按最终宽度重绘 ──────────
    @staticmethod
    def _pump_until(cond, root, timeout: float = 1.5) -> bool:
        """泵事件直到条件成立（40ms 尾沿定时器需先到期再 update）。"""
        import time
        deadline = time.time() + timeout
        while True:
            root.update()
            if cond():
                return True
            if time.time() >= deadline:
                return bool(cond())
            time.sleep(0.01)

    def test_candidate_row_configure_paint_is_bounded(self):
        """候选行：50 次突发 Configure 每行最多画 1 次，缩放终态宽度正确。"""
        import time
        from encoding_tool.core import probe
        from encoding_tool.ui import debounce as db

        page = self.main.preview_page
        self.main._set_active_page("preview")
        px = self.main.theme.px
        self.root.deiconify()
        self.root.geometry(f"{px(1040)}x{px(700)}+40+40")
        self.root.update()

        def mk(codec, name, score):
            return probe.ProbeResult(
                codec=codec, display_name=name, strict_ok=True,
                error_offset=None, error_reason=None, text="中文测试",
                decoded_ratio=1.0, anomalies=[], score=score, plausibility=0.9,
            )

        page.results = [mk("gbk", "GBK", 98.0), mk("koi8-r", "KOI8-R", 90.0)]
        page.result_by_codec = {r.codec: r for r in page.results}
        page._rebuild_candidates(preserve=False)
        self.root.update()
        rows = list(page._cand_rows)
        self.assertTrue(rows, "应构造出候选行")

        count = [0]
        orig = page._paint_candidate_row

        def counting(codec):
            count[0] += 1
            return orig(codec)

        page._paint_candidate_row = counting

        def flushed() -> bool:
            return not page._cand_pending and \
                not db.has_pending(page, "cand_rows")

        n0 = count[0]
        for _ in range(50):
            for codec in rows:
                page._queue_candidate_paint(codec)
        self.assertEqual(count[0], n0, "防抖窗口内不得同步绘制")
        self.assertTrue(self._pump_until(flushed, self.root),
                        "尾沿到期后必须完成 flush（最终状态不能漏画）")
        delta = count[0] - n0
        self.assertGreaterEqual(delta, 1, "flush 应至少绘制一次")
        self.assertLessEqual(delta, len(rows),
                             f"每行最多重画一次：{delta} 次 / {len(rows)} 行")
        for codec in rows:
            refs = page._cand_rows[codec]
            self.assertEqual(refs["_paint_key"][0], refs["frame"].winfo_width(),
                             "flush 后行必须按当前宽度绘制")

        # 缩放：左栏 340→236（窄布局）让候选行真实变窄——窗口有 minsize
        # 下限（px(1000)），几何缩放跨不过断点，直接切布局等价且稳定。
        # 尾沿后必须按最终宽度重绘。上界放宽到 2×行数——update() 泵若跨过
        # 40ms 窗口会在泵内先补画一轮、泵后残留 Configure 再来一轮，属于
        # 时序抖动（设计要求计数断言用宽容阈值）；严格「每行 ≤1 次」已由
        # 上面的同步突发段锁死。
        n1 = count[0]
        page._apply_narrow_layout(True)
        self.root.update()
        self.assertTrue(self._pump_until(flushed, self.root))
        self.assertLessEqual(count[0] - n1, 2 * len(rows),
                             f"缩放补画必须有界：{count[0] - n1} 次 / {len(rows)} 行")
        self.assertGreaterEqual(count[0] - n1, 1, "缩放后必须补画")
        for codec in rows:
            refs = page._cand_rows[codec]
            self.assertEqual(refs["_paint_key"][0], refs["frame"].winfo_width(),
                             "缩放结束后不得残留旧尺寸画面")

        # 交互路径必须同步（点选 / 悬停零延迟）
        before = count[0]
        page._hover_candidate(rows[0], True)
        self.assertEqual(count[0], before + 1, "悬停必须同步重绘")
        page._hover_candidate(rows[0], False)
        self.assertEqual(count[0], before + 2, "移出必须同步重绘")

    def test_scheme_row_configure_paint_is_bounded(self):
        """方案行：突发 Configure 每行最多画 1 次，缩放终态宽度正确、悬停同步。"""
        import os
        import tempfile
        import time
        from encoding_tool.ui import debounce as db

        rp = self.main.rename_page
        self.main._set_active_page("rename")
        px = self.main.theme.px
        self.root.deiconify()
        self.root.geometry(f"{px(1040)}x{px(700)}+40+40")
        self.root.update()

        with tempfile.TemporaryDirectory() as tmp:
            for i in range(6):
                with open(os.path.join(tmp, f"Ã©{i}.txt"), "w",
                          encoding="utf-8") as fh:
                    fh.write("x")
            rp.state.add_paths([tmp])
            rp._refresh_schemes(sync=True)
            self.root.update()
            self.assertTrue(rp._scheme_rows, "应构造出方案行")

            count = [0]
            orig = rp._paint_scheme_row

            def counting(index):
                count[0] += 1
                return orig(index)

            rp._paint_scheme_row = counting

            def flushed() -> bool:
                return not rp._scheme_pending and \
                    not db.has_pending(rp, "scheme_rows")

            n0 = count[0]
            for _ in range(50):
                for index in range(len(rp._scheme_rows)):
                    rp._queue_scheme_paint(index)
            self.assertEqual(count[0], n0, "防抖窗口内不得同步绘制")
            self.assertTrue(self._pump_until(flushed, self.root),
                            "尾沿到期后必须完成 flush")
            delta = count[0] - n0
            self.assertGreaterEqual(delta, 1)
            self.assertLessEqual(delta, len(rp._scheme_rows),
                                 f"每行最多重画一次：{delta} 次")
            for item in rp._scheme_rows:
                self.assertEqual(item["_paint_key"][0],
                                 item["canvas"].winfo_width(),
                                 "flush 后行必须按当前宽度绘制")

            # 缩放：有界补画 + 终态按最终宽度重绘（上界 2×行数：update 泵
            # 跨过 40ms 窗口时可能补画两轮，严格每行 ≤1 次由同步突发段锁死）
            n1 = count[0]
            self.root.geometry(f"{px(1000)}x{px(660)}+40+40")
            self.root.update()
            self.assertTrue(self._pump_until(flushed, self.root))
            self.assertLessEqual(count[0] - n1, 2 * len(rp._scheme_rows),
                                 "缩放补画必须有界")
            self.assertGreaterEqual(count[0] - n1, 1, "缩放后必须补画")
            for item in rp._scheme_rows:
                self.assertEqual(item["_paint_key"][0],
                                 item["canvas"].winfo_width(),
                                 "缩放结束后不得残留旧尺寸画面")

            # 交互路径同步
            before = count[0]
            rp._hover_scheme_row(0, True)
            self.assertEqual(count[0], before + 1, "悬停必须同步重绘")
