# -*- coding: utf-8 -*-
"""尾沿防抖（ui/debounce）与 RoundedBox 绘制合流测试（需要 Tk 图形环境）。

覆盖设计要求：突发调用只在尾沿执行一次、key 相互独立、widget 销毁后回调
静默丢弃且 stderr 无 invalid command 噪音、flush/cancel 语义，以及
RoundedBox 的几何守卫（同尺寸重复 Configure 只画一次）、尺寸变化防抖后
终态几何正确、body 高度回写保持同步。
"""

from __future__ import annotations

import os
import sys
import tempfile
import time
import tkinter as tk
import unittest

from encoding_tool.ui import debounce
from encoding_tool.ui.theme import Theme, setup_dpi
from encoding_tool.ui.widgets import RoundedBox


def wait_until(cond, root, timeout: float = 1.5) -> bool:
    """循环泵事件直到条件成立（宽容时序，避免固定 sleep 的抖动）。

    ``root.update()`` 只处理**已到期**事件，所以每次检查之间要 sleep 让
    40ms 尾沿定时器到期，再 update 把它泵出来。
    """
    deadline = time.time() + timeout
    while True:
        root.update()
        if cond():
            return True
        if time.time() >= deadline:
            return bool(cond())
        time.sleep(0.01)


def capture_stderr(fn) -> str:
    """捕获 OS 级 stderr：Tcl 直接写 fd 2，重定向 sys.stderr 无效。"""
    sys.stdout.flush()
    fd, path = tempfile.mkstemp(suffix=".log")
    os.close(fd)
    fh = open(path, "w", encoding="utf-8", errors="replace")
    saved = os.dup(2)
    os.dup2(fh.fileno(), 2)
    try:
        fn()
    finally:
        sys.stdout.flush()
        os.dup2(saved, 2)
        os.close(saved)
        fh.close()
    with open(path, encoding="utf-8", errors="replace") as f:
        text = f.read()
    os.unlink(path)
    return text


@unittest.skipUnless(tk.TkVersion, "需要 tkinter")
class TestDebounce(unittest.TestCase):
    def setUp(self):
        setup_dpi()
        self.root = tk.Tk()
        self.root.withdraw()
        self.widget = tk.Frame(self.root)
        self.widget.pack()

    def tearDown(self):
        try:
            debounce.cancel(self.widget, "t")
            self.widget.destroy()
        except Exception:
            pass
        try:
            self.root.destroy()
        except Exception:
            pass

    def test_burst_coalesces_to_single_trailing_call(self):
        """50 次突发调用：窗口内 0 次执行，尾沿恰好 1 次；再来一轮 +1。"""
        count = [0]
        for i in range(50):
            debounce.debounce(self.widget, "t", 40, lambda: count.__setitem__(0, count[0] + 1))
        self.assertEqual(count[0], 0, "防抖窗口内不得执行回调")
        self.assertTrue(wait_until(lambda: count[0] >= 1, self.root))
        # 泵过尾沿后再多泵一会，确认不会多执行
        time.sleep(0.08)
        self.root.update()
        self.assertEqual(count[0], 1, "一次突发只应执行恰好一次")

        for i in range(50):
            debounce.debounce(self.widget, "t", 40, lambda: count.__setitem__(0, count[0] + 1))
        self.assertEqual(count[0], 1, "第二轮突发窗口内仍不执行")
        self.assertTrue(wait_until(lambda: count[0] >= 2, self.root))
        time.sleep(0.08)
        self.root.update()
        self.assertEqual(count[0], 2)

    def test_keys_are_isolated(self):
        """同一 widget 的两个 key 各自独立单发。"""
        a, b = [0], [0]
        for _ in range(10):
            debounce.debounce(self.widget, "ka", 40, lambda: a.__setitem__(0, a[0] + 1))
            debounce.debounce(self.widget, "kb", 40, lambda: b.__setitem__(0, b[0] + 1))
        self.assertEqual((a[0], b[0]), (0, 0))
        self.assertTrue(wait_until(lambda: a[0] >= 1 and b[0] >= 1, self.root))
        time.sleep(0.08)
        self.root.update()
        self.assertEqual((a[0], b[0]), (1, 1), "两个 key 应各自恰好执行一次")

        # 只续期其中一个 key：另一个应先独立到期
        debounce.debounce(self.widget, "ka", 60, lambda: a.__setitem__(0, a[0] + 1))
        debounce.debounce(self.widget, "ka", 60, lambda: a.__setitem__(0, a[0] + 1))
        self.assertTrue(wait_until(lambda: a[0] >= 2, self.root))
        self.assertEqual(b[0], 1, "未续期的 key 不受影响")

    def test_destroyed_widget_drops_callback_silently(self):
        """销毁后推进事件循环：回调不执行、stderr 无 invalid command 噪音。"""
        count = [0]
        holder = tk.Frame(self.root)
        holder.pack()
        debounce.debounce(holder, "t", 40, lambda: count.__setitem__(0, count[0] + 1))
        holder.destroy()

        def pump():
            deadline = time.time() + 0.3     # 远超 40ms，确保定时器已到期
            while time.time() < deadline:
                self.root.update()
                time.sleep(0.01)

        noise = capture_stderr(pump)
        self.assertEqual(count[0], 0, "已销毁控件的回调必须被丢弃")
        self.assertNotIn("invalid command", noise,
                         f"销毁后不得有 Tcl 命令噪音: {noise!r}")

    def test_flush_runs_now_and_clears_pending(self):
        """flush：立即执行且清空；之后推进循环不再重复执行。"""
        count = [0]
        debounce.debounce(self.widget, "t", 400, lambda: count.__setitem__(0, count[0] + 1))
        self.assertTrue(debounce.has_pending(self.widget, "t"))
        debounce.flush(self.widget, "t")
        self.assertEqual(count[0], 1, "flush 应立即执行")
        self.assertFalse(debounce.has_pending(self.widget, "t"))
        time.sleep(0.45)
        self.root.update()
        self.assertEqual(count[0], 1, "flush 后不得再执行挂起回调")

    def test_cancel_drops_without_running(self):
        """cancel：丢弃挂起回调，推进循环也不执行。"""
        count = [0]
        debounce.debounce(self.widget, "t", 40, lambda: count.__setitem__(0, count[0] + 1))
        debounce.cancel(self.widget, "t")
        self.assertFalse(debounce.has_pending(self.widget, "t"))
        time.sleep(0.12)
        self.root.update()
        self.assertEqual(count[0], 0, "cancel 后不得执行")

    def test_reschedule_renews_trailing_edge(self):
        """pending 期间来新事件 = 续期：执行时刻从最后一次调用起算。

        每轮之间主动泵事件：若没有续期语义，60ms 定时器早在第二轮就到期
        执行了；续期后整个连续期间计数必须保持 0，停手后恰好执行一次。
        """
        count = [0]
        t_last = time.monotonic()
        for i in range(6):
            debounce.debounce(self.widget, "t", 60,
                              lambda: count.__setitem__(0, count[0] + 1))
            t_last = time.monotonic()         # 以最后一次调用为尾沿计时原点
            time.sleep(0.03)
            self.root.update()                # 泵事件：检验续期是否生效
        self.assertEqual(count[0], 0, "连续续期期间不得执行")
        self.assertTrue(wait_until(lambda: count[0] >= 1, self.root))
        self.assertGreaterEqual(time.monotonic() - t_last, 0.05,
                                "应在最后一次调用约 60ms 后执行（尾沿）")
        time.sleep(0.08)
        self.root.update()
        self.assertEqual(count[0], 1)


@unittest.skipUnless(tk.TkVersion, "需要 tkinter")
class TestRoundedBoxPaintDebounce(unittest.TestCase):
    def setUp(self):
        setup_dpi()
        self.root = tk.Tk()
        self.root.geometry("360x240+40+40")
        self.theme = Theme(self.root)
        self.box = RoundedBox(self.root, self.theme, auto_height=False)
        self.box.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)
        self.root.update()
        # 计数实际绘制（_redraw_now 是唯一真正画的地方）
        self.count = [0]
        orig = self.box._redraw_now

        def counting():
            self.count[0] += 1
            return orig()

        self.box._redraw_now = counting

    def tearDown(self):
        try:
            self.box.destroy()
        except Exception:
            pass
        try:
            self.root.destroy()
        except Exception:
            pass

    def test_same_size_configure_draws_once(self):
        """脏状态下同尺寸连续 2 次 _on_configure → 实际绘制恰好 1 次。"""
        self.box._last_drawn = None           # 制造待绘制状态
        self.count[0] = 0
        self.box._on_configure()
        self.box._on_configure()
        self.assertEqual(self.count[0], 1,
                         "首绘同步 1 次，同尺寸的第二次被几何守卫消掉")
        time.sleep(0.1)
        self.root.update()
        self.assertEqual(self.count[0], 1, "防抖到期也不得重复绘制同尺寸")

    def test_resize_debounces_and_lands_final_geometry(self):
        """尺寸变化：防抖窗口内不画，到期恰好补画一次且键等于最终几何。"""
        self.root.update()
        self.count[0] = 0
        self.root.geometry("480x320+40+40")
        self.root.update()                    # 触发 Configure → 仅入队
        self.assertEqual(self.count[0], 0, "Configure 只入队，不得同步绘制")
        self.assertTrue(
            wait_until(lambda: self.box._last_drawn is not None
                       and self.box._last_drawn[0] == self.box.winfo_width()
                       and self.box._last_drawn[1] == self.box.winfo_height(),
                       self.root),
            f"防抖到期后应按最终尺寸绘制: last={self.box._last_drawn} "
            f"winfo={self.box.winfo_width()}x{self.box.winfo_height()}",
        )
        self.assertEqual(self.count[0], 1, "一次尺寸变化只应绘制一次")
        key = self.box._last_drawn
        self.assertEqual(key[:2], (self.box.winfo_width(), self.box.winfo_height()))
        self.assertEqual(key[2:], (self.box._fill, self.box._border))

    def test_body_height_writeback_stays_sync(self):
        """auto_height 下 body 高度回写必须同步（不被防抖推迟）。"""
        box = RoundedBox(self.root, self.theme, auto_height=True)
        box.pack(fill=tk.X, padx=8, pady=8)
        label = tk.Label(box.body, text="短", bg=box._fill)
        label.pack(padx=4, pady=4)
        self.root.update()
        label.configure(text="变长变长变长变长变长变长变长变长变长变长")
        self.root.update_idletasks()
        self.root.update()
        target = box.body.winfo_reqheight() + 2 * box._pad + box._shadow
        self.assertEqual(int(box.cget("height")), target,
                         "configure(height) 必须在事件泵后立即可见（同步回写）")
        self.assertEqual(box.winfo_height(), target)
        box.destroy()

    def test_set_bg_and_set_border_draw_sync(self):
        """状态切换（set_bg / set_border）走同步绘制，不等 40ms 防抖。"""
        self.root.update()
        self.count[0] = 0
        self.box.set_border("#123456")
        self.assertEqual(self.count[0], 1, "set_border 应立即绘制")
        self.assertEqual(self.box._last_drawn[3], "#123456")
        self.box.set_bg("#ABCDEF")
        self.assertEqual(self.count[0], 2, "set_bg 应立即绘制")
        self.assertEqual(self.box._last_drawn[2], "#ABCDEF")


if __name__ == "__main__":
    unittest.main()
