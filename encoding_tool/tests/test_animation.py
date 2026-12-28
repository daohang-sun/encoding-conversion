# -*- coding: utf-8 -*-
"""补间动画引擎测试：几何解析、颜色插值、Tween 生命周期与统一取消。"""

from __future__ import annotations

import tkinter as tk
import unittest

from encoding_tool.ui import animation
from encoding_tool.ui.animation import (
    cancel_all,
    mix_color,
    parse_geometry,
    tween,
)


class TestParseGeometry(unittest.TestCase):
    def test_basic(self):
        self.assertEqual(parse_geometry("1360x880+100+200"), (1360, 880, 100, 200))

    def test_negative_coordinates(self):
        self.assertEqual(parse_geometry("800x600-10+50"), (800, 600, -10, 50))
        self.assertEqual(parse_geometry("800x600+10-50"), (800, 600, 10, -50))
        self.assertEqual(parse_geometry("800x600-10-50"), (800, 600, -10, -50))

    def test_invalid_returns_zeros(self):
        self.assertEqual(parse_geometry(""), (0, 0, 0, 0))
        self.assertEqual(parse_geometry("garbage"), (0, 0, 0, 0))
        self.assertEqual(parse_geometry("100"), (0, 0, 0, 0))


class TestFrameScheduling(unittest.TestCase):
    """帧时刻对齐：回调耗时 / 计时器抖动不得逐帧累加。"""

    def test_next_frame_aligns_to_tick_grid(self):
        # 60fps（16ms 拍）：帧回调在 t0+22ms 结束 → 下一拍是 t0+32ms
        self.assertEqual(animation._next_delay(0.0, 0.022, 0.016), 10)
        # 回调很快结束：仍等满下一拍（t0+16ms 处再取 1ms 余量）
        self.assertEqual(animation._next_delay(0.0, 0.002, 0.016), 14)

    def test_late_frame_skips_missed_ticks(self):
        # 卡到 50ms 才回来：直接对齐 t0+64ms，而不是从 now 再等一个完整 16ms
        self.assertEqual(animation._next_delay(0.0, 0.050, 0.016), 14)
        self.assertEqual(animation._next_delay(0.0, 0.120, 0.016), 8)

    def test_delay_is_always_positive(self):
        self.assertGreaterEqual(animation._next_delay(0.0, 0.0159999, 0.016), 1)
        self.assertGreaterEqual(animation._next_delay(0.0, 1.0, 1.0), 1)


class TestMixColor(unittest.TestCase):
    def test_endpoints(self):
        self.assertEqual(mix_color("#000000", "#ffffff", 0.0), "#000000")
        self.assertEqual(mix_color("#000000", "#ffffff", 1.0), "#ffffff")

    def test_midpoint(self):
        self.assertEqual(mix_color("#000000", "#ff0000", 0.5), "#800000")

    def test_clamps_t(self):
        self.assertEqual(mix_color("#102030", "#ffffff", -5), "#102030")
        self.assertEqual(mix_color("#102030", "#ffffff", 5), "#ffffff")

    def test_invalid_inputs_fallback(self):
        self.assertEqual(mix_color("not-a-color", "#ffffff", 0.4), "not-a-color")
        self.assertEqual(mix_color("#ffffff", "zzz", 0.9), "zzz")


class TestTween(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()

    def tearDown(self):
        cancel_all(self.root)
        try:
            self.root.destroy()
        except Exception:
            pass

    def _spin(self, seconds: float) -> None:
        import time
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.root.update()
            time.sleep(0.01)

    def test_tween_reaches_target_and_completes(self):
        seen: list[float] = []
        done = []
        tween(self.root, 0.05, seen.append, on_done=lambda: done.append(True))
        self._spin(0.4)
        self.assertTrue(done, "动画应在约 50ms 内完成")
        self.assertTrue(seen)
        self.assertGreaterEqual(seen[-1], 0.99)

    def test_cancel_stops_updates(self):
        seen: list[float] = []
        tw = tween(self.root, 0.3, seen.append)
        self._spin(0.05)
        tw.cancel()
        after_cancel_count = len(seen)
        self._spin(0.35)
        self.assertEqual(len(seen), after_cancel_count, "cancel 后不应再有帧回调")
        self.assertTrue(tw.cancelled)

    def test_cancel_all_targets_single_root(self):
        # 本测试验证 cancel_all 的按 root 过滤，前提是「有运行中的动画」：
        # 环境若开着减少动态效果，tween 创建即直跳终态并退出 _LIVE，
        # cancel_all 自然数到 0。这里临时钉住动效开启，断言原样保留。
        import os
        old = os.environ.get("ENCODING_TOOL_REDUCE_MOTION")
        os.environ["ENCODING_TOOL_REDUCE_MOTION"] = "0"
        other = tk.Tk()
        other.withdraw()
        try:
            tw1 = tween(self.root, 5.0, lambda _t: None)
            tw2 = tween(other, 5.0, lambda _t: None)
            n = cancel_all(self.root)
            self.assertGreaterEqual(n, 1)
            self.assertTrue(tw1.cancelled)
            self.assertFalse(tw2.cancelled)
            cancel_all(other)
            self.assertTrue(tw2.cancelled)
        finally:
            if old is None:
                os.environ.pop("ENCODING_TOOL_REDUCE_MOTION", None)
            else:
                os.environ["ENCODING_TOOL_REDUCE_MOTION"] = old
            try:
                other.destroy()
            except Exception:
                pass

    def test_destroyed_widget_stops_tween_cleanly(self):
        """宿主控件先销毁时，动画应自行终止而不是抛到事件循环。"""
        label = tk.Label(self.root, text="x")
        label.update_idletasks()
        seen: list[float] = []

        def apply(t: float) -> None:
            label.configure(text=str(t))  # 控件已销毁会抛错
            seen.append(t)

        tw = tween(self.root, 1.0, apply)
        self._spin(0.03)
        label.destroy()
        self._spin(0.2)
        self.assertTrue(tw.cancelled, "控件销毁后动画应自动终止")


if __name__ == "__main__":
    unittest.main()
