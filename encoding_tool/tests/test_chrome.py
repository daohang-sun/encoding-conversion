# -*- coding: utf-8 -*-
"""无边框窗口（Win11 风格）测试：标题栏按钮、缩放把手、开关与清理。

只验证结构与状态机，不真正移动 / 缩放屏幕上的窗口（避免干扰测试机桌面）。
"""

from __future__ import annotations

import tkinter as tk
import unittest

from encoding_tool.ui.chrome import FramelessWindow
from encoding_tool.ui.theme import setup_dpi


@unittest.skipUnless(tk.TkVersion, "需要 tkinter")
class TestFramelessWindow(unittest.TestCase):
    def setUp(self):
        setup_dpi()
        self.root = tk.Tk()
        self.root.withdraw()

    def tearDown(self):
        try:
            self.chrome.shutdown()
        except Exception:
            pass
        try:
            self.root.destroy()
        except Exception:
            pass

    def _enabled_chrome(self) -> FramelessWindow:
        self.chrome = FramelessWindow(self.root)
        if not self.chrome.enabled:
            self.skipTest("当前平台未启用无边框窗口")
        return self.chrome

    def test_caption_buttons_created(self):
        chrome = self._enabled_chrome()
        bar = tk.Frame(self.root)
        frame = chrome.caption_buttons(bar)
        self.assertIsNotNone(frame)
        self.assertEqual(sorted(chrome._caption_btns), ["close", "max", "min"])
        # pack 方向：容器贴右缘
        self.assertEqual(str(frame.pack_info().get("side")), "right")
        # 字形非空（系统图标字体或 ASCII 兜底）
        for kind, item in chrome._caption_btns.items():
            text = item["lbl"].cget("text")
            self.assertTrue(str(text).strip(), f"{kind} 按钮字形为空")

    def test_maximize_toggles_restore_glyph(self):
        chrome = self._enabled_chrome()
        bar = tk.Frame(self.root)
        chrome.caption_buttons(bar)
        self.assertFalse(chrome.maximized)
        normal = chrome._caption_btns["max"]["lbl"].cget("text")
        chrome.maximized = True
        chrome._sync_caption_glyph()
        restored = chrome._caption_btns["max"]["lbl"].cget("text")
        self.assertNotEqual(normal, restored, "最大化后字形应切换为还原图标")
        chrome.maximized = False
        chrome._sync_caption_glyph()
        self.assertEqual(chrome._caption_btns["max"]["lbl"].cget("text"), normal)

    def test_caption_click_dispatch(self):
        calls = []
        chrome = FramelessWindow(self.root, on_close=lambda: calls.append("close"))
        self.chrome = chrome
        bar = tk.Frame(self.root)
        chrome.caption_buttons(bar)
        chrome._caption_click("close")
        self.assertEqual(calls, ["close"])

    def test_caption_hover_changes_color(self):
        chrome = self._enabled_chrome()
        bar = tk.Frame(self.root)
        chrome.caption_buttons(bar)
        item = chrome._caption_btns["close"]
        base = item["lbl"].cget("bg")
        chrome._caption_enter("close")
        # 悬停目标色应与默认不同（关闭钮 → Win11 红）
        from encoding_tool.config import Components
        self.assertEqual(Components.CAPTION_CLOSE_HOVER, "#C42B1C")
        # 直接调用状态取色验证状态机（补间是异步的，这里验证目标）
        bg, fg = chrome._caption_colors("close", {"hover": True, "pressed": False})
        self.assertEqual(bg, Components.CAPTION_CLOSE_HOVER)
        self.assertEqual(fg, Components.CAPTION_GLYPH_ON_RED)
        chrome._caption_leave("close")
        bg2, _ = chrome._caption_colors("close", {"hover": False, "pressed": False})
        self.assertEqual(bg2, base)

    def test_install_handles_is_idempotent(self):
        chrome = self._enabled_chrome()
        chrome.install_handles()
        first = len(chrome._handles)
        chrome.install_handles()
        self.assertEqual(len(chrome._handles), first, "重复安装不应叠加把手")

    def test_handle_zones(self):
        chrome = self._enabled_chrome()
        chrome.install_handles()
        zones = sorted(h._resize_zone for h in chrome._handles)
        # 4 边中的 3 边（上边仅左右角）+ 4 角 = 7 个把手
        self.assertEqual(zones, ["e", "ne", "nw", "s", "se", "sw", "w"])

    def test_shutdown_removes_handles(self):
        chrome = self._enabled_chrome()
        chrome.install_handles()
        bar = tk.Frame(self.root)
        chrome.caption_buttons(bar)
        chrome.shutdown()
        self.assertEqual(chrome._handles, [])

    def test_maximize_and_restore_place_geometry_immediately(self):
        """最大化 / 还原即时落位（不做逐帧 geometry 补间，避免 Tk 整窗重绘卡顿）。"""
        from unittest import mock
        from encoding_tool.ui.theme import get_work_area

        chrome = self._enabled_chrome()
        self.root.geometry("800x600+100+100")
        self.root.update_idletasks()
        left, top, right, bottom = get_work_area(self.root)
        target = f"{right - left}x{bottom - top}+{left}+{top}"
        with mock.patch.object(self.root, "geometry", wraps=self.root.geometry) as spy:
            chrome.maximize()
            spy.assert_called_with(target)
            self.assertTrue(chrome.maximized)
            self.assertFalse(hasattr(self.root, "_geom_tween"),
                             "不应再创建窗口几何补间")
            chrome.restore()
            spy.assert_called_with("800x600+100+100")
            self.assertFalse(chrome.maximized)

    def test_restore_without_maximize_is_noop(self):
        chrome = self._enabled_chrome()
        self.assertFalse(chrome.maximized)
        chrome.restore()
        self.assertFalse(chrome.maximized)

    def test_native_window_env_escape(self):
        """ENCODING_TOOL_NATIVE_WINDOW=1 必须整体回退原生窗口（Windows 上的真实逃生口）。"""
        import os
        old = os.environ.get("ENCODING_TOOL_NATIVE_WINDOW")
        os.environ["ENCODING_TOOL_NATIVE_WINDOW"] = "1"
        try:
            chrome = FramelessWindow(self.root)
            self.chrome = chrome
            self.assertFalse(chrome.enabled, "逃生口开启时不得启用无边框")
            chrome.install_handles()
            self.assertEqual(chrome._handles, [])
        finally:
            if old is None:
                os.environ.pop("ENCODING_TOOL_NATIVE_WINDOW", None)
            else:
                os.environ["ENCODING_TOOL_NATIVE_WINDOW"] = old

    def test_disabled_without_windows(self):
        import sys
        chrome = FramelessWindow(self.root)
        self.chrome = chrome
        if sys.platform != "win32":
            self.assertFalse(chrome.enabled)
            self.assertEqual(chrome._handles, [])

    def test_win32_prototypes_use_pointer_width_types(self):
        """Win32 调用必须显式声明签名，句柄 / LONG_PTR 按指针宽度返回。"""
        import ctypes
        import sys
        if sys.platform != "win32":
            self.skipTest("仅 Windows 验证 Win32 签名")
        from ctypes import wintypes
        from encoding_tool.ui import chrome as chrome_mod

        user32, dwmapi = chrome_mod._setup_win32_types()
        self.assertEqual(user32.GetParent.restype, wintypes.HWND)
        get_long = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
        self.assertEqual(get_long.restype, ctypes.c_ssize_t)
        self.assertEqual(len(get_long.argtypes), 2)
        self.assertEqual(get_long.argtypes[1], ctypes.c_int)
        self.assertEqual(dwmapi.DwmSetWindowAttribute.restype, ctypes.c_long)
        self.assertEqual(dwmapi.DwmExtendFrameIntoClientArea.restype, ctypes.c_long)


if __name__ == "__main__":
    unittest.main()
