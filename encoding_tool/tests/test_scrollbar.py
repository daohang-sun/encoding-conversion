# -*- coding: utf-8 -*-
"""Win11 风格滚动条测试：set 分数、滑块几何、内容适配时不绘制、命令分发，
以及 Configure 尾沿防抖（突发有界、淡入 tween 中途 Configure 的终态几何）。"""

from __future__ import annotations

import os
import time
import tkinter as tk
import unittest

from encoding_tool.config import Components
from encoding_tool.ui import shapes
from encoding_tool.ui.scrollbar import ScrollBar
from encoding_tool.ui.theme import setup_dpi


def _wait_until(cond, root, timeout: float = 1.5) -> bool:
    """泵事件直到条件成立（40ms 尾沿定时器需要先到期再 update）。"""
    deadline = time.time() + timeout
    while True:
        root.update()
        if cond():
            return True
        if time.time() >= deadline:
            return bool(cond())
        time.sleep(0.01)


@unittest.skipUnless(tk.TkVersion, "需要 tkinter")
class TestScrollBar(unittest.TestCase):
    def setUp(self):
        setup_dpi()
        self.root = tk.Tk()
        # 可见窗口：withdraw 下 pack 不产生实际尺寸，滑块几何无法计算
        self.frame = tk.Frame(self.root, bg="#FFFFFF", width=40, height=400)
        self.frame.pack()
        self.frame.pack_propagate(False)
        self.commands: list[tuple] = []

    def tearDown(self):
        try:
            self.root.destroy()
        except Exception:
            pass

    def _make(self, orient=tk.VERTICAL) -> ScrollBar:
        bar = ScrollBar(self.frame, orient=orient,
                        command=lambda *a: self.commands.append(a),
                        bg="#FFFFFF")
        bar.pack(side=tk.RIGHT, fill=tk.Y if orient == tk.VERTICAL else tk.X)
        self.root.update()
        return bar

    def test_full_range_draws_no_thumb(self):
        bar = self._make()
        bar.set("0.0", "1.0")
        self.assertEqual(bar.find_all(), (), "内容适配时不应绘制滑块")

    def test_partial_range_draws_thumb(self):
        bar = self._make()
        bar.set("0.0", "0.5")
        self.assertTrue(bar.find_all(), "需要滚动时应绘制滑块")

    def test_thumb_geometry_proportional(self):
        bar = self._make()
        bar.set("0.0", "0.5")
        geo = bar._thumb_geometry()
        self.assertIsNotNone(geo)
        x1, y1, x2, y2 = geo
        # 半程内容 → 滑块约半轨长（允许最小高度容差）
        track = 400
        self.assertGreater(y2 - y1, track * 0.4)
        self.assertLessEqual(y2 - y1, track * 0.55)

    def test_track_click_pages(self):
        bar = self._make()
        bar.set("0.0", "0.5")
        # 直接调用按下处理（withdraw 窗口不接收合成指针事件）
        ev = type("_E", (), {"x": 5, "y": 380})()
        bar._on_press(ev)
        self.assertTrue(self.commands, "点轨道应触发翻页命令")
        self.assertEqual(self.commands[0][0], "scroll")

    def test_invalid_set_ignored(self):
        bar = self._make()
        bar.set("abc", "xyz")   # 不应抛异常
        self.assertEqual(bar.find_all(), ())

    def test_horizontal_orient(self):
        bar = ScrollBar(self.frame, orient=tk.HORIZONTAL,
                        command=lambda *a: self.commands.append(a),
                        bg="#FFFFFF")
        bar.pack(side=tk.BOTTOM, fill=tk.X)
        self.root.update()
        bar.set("0.0", "0.3")
        self.assertTrue(bar.find_all())
        geo = bar._thumb_geometry()
        self.assertIsNotNone(geo)

    # ── Configure 尾沿防抖（设计：突发有界 + 终态几何正确）──────────
    def test_set_draws_synchronously_not_debounced(self):
        """set() 是交互路径：必须同步出图，find_all 立即非空。"""
        bar = self._make()
        bar.set("0.0", "0.5")
        self.assertTrue(bar.find_all(),
                        "set() 不得被防抖污染，应立即绘制滑块")

    def test_configure_burst_coalesces_to_one_final_draw(self):
        """30 次突发 Configure：窗口内 0 次绘制，到期恰好 1 次且几何正确。"""
        bar = self._make()
        bar.set("0.0", "0.5")
        self.root.update()
        # 先让 set() 触发的淡入 tween 跑完：tween 逐帧也走同步 _draw，
        # 若不排掉会把绘制计数搅浑（本测试只测 Configure 的尾沿合流）。
        _wait_until(lambda: bar._fade_tween is None, self.root, timeout=2.0)
        self.root.update()

        count = [0]
        orig = shapes.draw_pill

        def counting(*a, **k):
            count[0] += 1
            return orig(*a, **k)

        shapes.draw_pill = counting
        try:
            n0 = count[0]
            for _ in range(30):
                bar._on_configure()
            self.assertEqual(count[0], n0, "突发 Configure 期间不得同步绘制")
            self.assertTrue(
                _wait_until(lambda: count[0] > n0, self.root),
                "尾沿到期后必须补绘（最终状态不能漏画）",
            )
            time.sleep(0.08)
            self.root.update()
            self.assertEqual(count[0], n0 + 1, "一次突发只应补绘恰好一次")
        finally:
            shapes.draw_pill = orig

        geo = bar._thumb_geometry()
        self.assertIsNotNone(geo)
        x1, y1, x2, y2 = geo
        track = bar.winfo_height()
        frac = bar._last - bar._first
        expected_thumb = max(int(track * frac), bar._thumb_min)
        self.assertLessEqual(abs((y2 - y1) - expected_thumb),
                             Components.SCROLLBAR_THUMB_SNAP,
                             "滑块长度应与最终轨道匹配（量化容差 4px）")
        self.assertGreaterEqual(y1, 0)
        self.assertLessEqual(y2, track)

    def test_configure_during_fade_tween_keeps_final_geometry(self):
        """淡入 tween 运行中来 Configure：终态几何仍与最终轨道一致。"""
        bar = self._make()
        bar.set("0.0", "0.5")              # 触发淡入 tween
        bar._on_configure()                 # tween 运行中追加 Configure
        # 等 tween 结束（Motion 关闭时直接终态，_fade_tween 为 None）
        _wait_until(lambda: bar._fade_tween is None, self.root, timeout=2.0)
        # 再等 Configure 尾沿到期
        _wait_until(lambda: not debounce_pending(bar), self.root, timeout=1.5)
        geo = bar._thumb_geometry()
        self.assertIsNotNone(geo, "淡入结束后仍应绘制滑块")
        x1, y1, x2, y2 = geo
        track = bar.winfo_height()
        frac = bar._last - bar._first
        expected_thumb = max(int(track * frac), bar._thumb_min)
        self.assertLessEqual(abs((y2 - y1) - expected_thumb),
                             Components.SCROLLBAR_THUMB_SNAP)
        self.assertTrue(bar.find_all(), "终态必须有可见滑块")

    def test_thumb_geometry_snap_within_tolerance(self):
        """几何取桶：滑块位置 / 长度与未取桶值偏差不超过 SNAP。"""
        bar = self._make()
        bar.set("0.1", "0.473")             # raw 长度 149 非 4 的倍数 → 取桶到 148
        geo = bar._thumb_geometry()
        self.assertIsNotNone(geo)
        x1, y1, x2, y2 = geo
        track = bar.winfo_height()
        frac = bar._last - bar._first
        raw_thumb = max(int(track * frac), bar._thumb_min)
        self.assertLessEqual(abs((y2 - y1) - raw_thumb),
                             Components.SCROLLBAR_THUMB_SNAP)
        raw_y = int((track - raw_thumb) * bar._first / max(1e-6, 1.0 - frac)) \
            if frac < 1.0 else 0
        raw_y = max(0, min(track - raw_thumb, raw_y))
        self.assertLessEqual(abs(y1 - raw_y), Components.SCROLLBAR_THUMB_SNAP)

    def test_destroy_cancels_pending_debounce_silently(self):
        """销毁后推进事件循环：无挂起绘制、stderr 无 invalid command 噪音。"""
        import sys
        import tempfile

        bar = self._make()
        bar.set("0.0", "0.5")
        bar._on_configure()                 # 制造挂起的尾沿绘制
        bar.destroy()

        sys.stdout.flush()
        fd, path = tempfile.mkstemp(suffix=".log")
        os.close(fd)
        fh = open(path, "w", encoding="utf-8", errors="replace")
        saved = os.dup(2)
        os.dup2(fh.fileno(), 2)
        try:
            deadline = time.time() + 0.3
            while time.time() < deadline:
                self.root.update()
                time.sleep(0.01)
        finally:
            sys.stdout.flush()
            os.dup2(saved, 2)
            os.close(saved)
            fh.close()
        with open(path, encoding="utf-8", errors="replace") as f:
            noise = f.read()
        os.unlink(path)
        self.assertNotIn("invalid command", noise,
                         f"滚动条销毁后不得有 Tcl 命令噪音: {noise!r}")


def debounce_pending(bar) -> bool:
    from encoding_tool.ui import debounce
    return bool(debounce.has_pending(bar, "draw"))


if __name__ == "__main__":
    unittest.main()
