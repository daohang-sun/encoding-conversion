# -*- coding: utf-8 -*-
"""小窗口界面布局回归测试（需要可用的 Tk 图形环境）。"""

from __future__ import annotations

import ctypes
import sys
import tkinter as tk
import unittest
from pathlib import Path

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

    def test_window_uses_program_icon(self):
        icon = app_icon_path()
        self.assertIsNotNone(icon)
        self.assertEqual(icon.name.lower(), "app.ico")
        if sys.platform != "win32":
            self.skipTest("窗口图标仅在 Windows 下验证")
        self.root.update()
        hwnd = int(self.root.frame(), 16)
        # WM_GETICON / ICON_SMALL：任务栏与标题栏使用的小图标
        hicon = ctypes.windll.user32.SendMessageW(hwnd, 0x007F, 0, 0)
        self.assertNotEqual(hicon, 0)

    def _within_root(self, widget) -> bool:
        self.root.update_idletasks()
        left = self.root.winfo_rootx()
        right = left + self.root.winfo_width()
        return widget.winfo_rootx() >= left - 2 and \
            widget.winfo_rootx() + widget.winfo_width() <= right + 2

    def test_800x600_keeps_actions_reachable(self):
        px = self.main.theme.px
        self.root.geometry(f"{px(800)}x{px(600)}")
        self.main._set_active_page("rename")
        self.root.update()
        self.assertTrue(self.main.rename_page._narrow)
        self.assertLess(
            self.main.rename_page.encoding_primary.winfo_y(),
            self.main.rename_page.encoding_options.winfo_y(),
        )
        for widget in (
            self.main.rename_page.btn_add_files,
            self.main.rename_page.btn_add_folder,
            self.main.rename_page.btn_execute,
        ):
            self.assertTrue(self._within_root(widget), widget.winfo_rootx())

        self.main._set_active_page("preview")
        self.root.update()
        self.assertTrue(self.main.preview_page._narrow)
        self.assertLess(
            self.main.preview_page.left_holder.winfo_y(),
            self.main.preview_page.right_column.winfo_y(),
        )
        for widget in (
            self.main.preview_page.btn_open,
            self.main.preview_page.btn_copy,
            self.main.preview_page.btn_context,
            self.main.preview_page.btn_save,
            self.main.preview_page.btn_more,
        ):
            self.assertTrue(self._within_root(widget), widget.winfo_rootx())

    def test_1024x768_keeps_encoding_rows_wrapped(self):
        px = self.main.theme.px
        self.root.geometry(f"{px(1024)}x{px(768)}")
        self.main._set_active_page("rename")
        self.root.update()
        self.assertTrue(self.main.rename_page._narrow)
        for widget in (
            self.main.rename_page.preset_combo,
            self.main.rename_page.help_link,
        ):
            self.assertTrue(self._within_root(widget), widget.winfo_rootx())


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
