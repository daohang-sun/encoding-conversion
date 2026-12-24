# -*- coding: utf-8 -*-
"""无边框窗口（macOS 风格）测试：红绿灯、缩放把手、开关与清理。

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

    def test_lights_and_handles_created_when_enabled(self):
        self.chrome = FramelessWindow(self.root)
        if not self.chrome.enabled:
            self.skipTest("当前平台未启用无边框窗口")
        bar = tk.Frame(self.root)
        lights = self.chrome.traffic_lights(bar)
        self.assertIsNotNone(lights)
        self.assertEqual(len(self.chrome._lights), 3)
        kinds = [c._tl_kind for c in self.chrome._lights]
        self.assertEqual(kinds, ["close", "min", "max"])
        self.chrome.install_handles()
        zones = sorted(h._resize_zone for h in self.chrome._handles)
        # 4 边中的 3 边（上边仅左右角）+ 4 角 = 7 个把手
        self.assertEqual(zones, ["e", "ne", "nw", "s", "se", "sw", "w"])

    def test_install_handles_is_idempotent(self):
        self.chrome = FramelessWindow(self.root)
        if not self.chrome.enabled:
            self.skipTest("当前平台未启用无边框窗口")
        self.chrome.install_handles()
        first = len(self.chrome._handles)
        self.chrome.install_handles()
        self.assertEqual(len(self.chrome._handles), first, "重复安装不应叠加把手")

    def test_shutdown_removes_handles_and_cancels_afters(self):
        self.chrome = FramelessWindow(self.root)
        if not self.chrome.enabled:
            self.skipTest("当前平台未启用无边框窗口")
        self.chrome.install_handles()
        bar = tk.Frame(self.root)
        self.chrome.traffic_lights(bar)
        self.chrome.shutdown()
        self.assertEqual(self.chrome._handles, [])
        self.assertIsNone(self.chrome._focus_after)
        self.assertIsNone(self.chrome._lights_hover_after)

    def test_maximize_restore_state_machine(self):
        """maximize/restore 只改状态与记录，几何交给补间（withdraw 窗口不动真实位置）。"""
        self.chrome = FramelessWindow(self.root)
        if not self.chrome.enabled:
            self.skipTest("当前平台未启用无边框窗口")
        self.assertFalse(self.chrome.maximized)
        # 撤销态下 restore 不应报错
        self.chrome.restore()
        self.assertFalse(self.chrome.maximized)

    def test_close_callback_wired(self):
        calls = []
        chrome = FramelessWindow(self.root, on_close=lambda: calls.append(1))
        self.chrome = chrome
        bar = tk.Frame(self.root)
        chrome.traffic_lights(bar)
        # 直接调用关闭分发（不真的点 canvas，避免依赖坐标）
        chrome._traffic_click("close")
        self.assertEqual(calls, [1])

    def test_disabled_without_windows_or_env_escape(self):
        """非 Windows 平台（或环境变量开启时）不应启用无边框。"""
        import sys
        chrome = FramelessWindow(self.root)
        self.chrome = chrome
        if sys.platform != "win32":
            self.assertFalse(chrome.enabled)
            self.assertEqual(chrome._handles, [])


if __name__ == "__main__":
    unittest.main()
