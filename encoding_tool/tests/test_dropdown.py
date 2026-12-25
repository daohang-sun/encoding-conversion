# -*- coding: utf-8 -*-
"""DropDown 只读下拉选择器测试（需要可用的 Tk 图形环境）。

覆盖：值切换回调、textvariable 双向同步（含外部 set / preset 复位防回环）、
弹层打开含全部选项与选中标记、长列表限高 + 滚动 + 选中滚入视野、点外 / Esc
关闭、disabled 禁用、Motion 关闭直跳终态、分组 section、字符宽度语义，
以及模态对话框 grab 下的弹层交互（rename 自定义编码对话框）。
"""

from __future__ import annotations

import os
import time
import tkinter as tk
import unittest

from encoding_tool.config import CANDIDATE_ENCODINGS, Colors
from encoding_tool.ui.animation import cancel_all
from encoding_tool.ui.theme import Theme, setup_dpi
from encoding_tool.ui.widgets import DropDown, StyledMenu


def _flush(root, rounds: int = 3) -> None:
    """排空事件队列：``update()`` 不等待未到期的定时器（after(1) 需先到期）。

    StyledMenu._run 先 hide 再 ``after(1, command)`` 异步执行；主循环 mainloop
    下 1ms 后自然触发，但测试里的 ``update()`` 只处理已就绪事件，因此先睡
    一会再 update，才能可靠排空。
    """
    for _ in range(rounds):
        root.update()
        time.sleep(0.01)
        root.update()


@unittest.skipUnless(tk.TkVersion, "需要 tkinter")
class TestDropDown(unittest.TestCase):
    def setUp(self):
        # 与正式入口一致：先设 DPI 感知再建窗，避免 Windows 位图缩放发虚
        setup_dpi()
        self.root = tk.Tk()
        self.root.geometry("760x520+60+60")
        self.root.update()
        self.theme = Theme(self.root)
        self.frame = tk.Frame(self.root, bg=Colors.BG_CARD)
        self.frame.pack(fill=tk.X, padx=12, pady=12)
        self.root.update()

    def tearDown(self):
        try:
            if StyledMenu._active is not None:
                StyledMenu._active.hide()
        except Exception:
            pass
        try:
            cancel_all(self.root)
        except Exception:
            pass
        try:
            self.root.destroy()
        except Exception:
            pass

    def _make(self, values=None, *, textvariable=None, **kw):
        """造一个 DropDown（默认给 textvariable，初值 = 首个选项）。"""
        values = list(values if values is not None else ["显示全部", "仅严格成功"])
        if textvariable is None:
            initial = kw.pop("initial", None)
            textvariable = tk.StringVar(
                value=initial if initial is not None else values[0])
        dd = DropDown(self.frame, self.theme, values=values,
                      textvariable=textvariable, **kw)
        dd.pack(side=tk.LEFT, padx=6)
        self.root.update()
        return dd, textvariable

    # ── 值与回调 ────────────────────────────────────────────────
    def test_get_set_and_notify_callback(self):
        calls: list[str] = []
        dd, var = self._make(["a", "b", "c"],
                             command=lambda v: calls.append(v))
        self.assertEqual(dd.get(), "a")
        dd.set("b")
        self.assertEqual(dd.get(), "b")
        self.assertEqual(var.get(), "b")
        self.assertEqual(calls, [], "set 默认不触发 command")
        dd.set("c", notify=True)
        self.assertEqual(calls, ["c"], "notify=True 才调 command")
        # 弹层点选管线：先 var.set 再 command
        dd._pick("a")
        self.assertEqual(dd.get(), "a")
        self.assertEqual(calls, ["c", "a"])

    def test_textvariable_external_set_syncs_without_command(self):
        """外部 var.set（swap 按钮一类路径）只刷新显示，不触发 command。"""
        calls: list[str] = []
        dd, var = self._make(["a", "b"],
                             command=lambda v: calls.append(v))
        var.set("b")
        self.assertEqual(dd.get(), "b")
        self.assertEqual(dd._value, "b", "显示值须随外部 set 同步")
        self.assertEqual(calls, [], "外部 set 绝不能触发 command")

    def test_preset_reset_style_no_reentry(self):
        """模拟 rename 预设：选中后复位占位符，command 只触发一次、不回环。"""
        calls: list[str] = []
        var = tk.StringVar(value="选择常用组合…")

        def on_preset(value):
            calls.append(value)
            var.set("选择常用组合…")   # 复位占位符（外部写 var）

        dd = DropDown(self.frame, self.theme,
                      values=["选择常用组合…", "GBK → UTF-8"],
                      textvariable=var, command=on_preset)
        dd.pack(side=tk.LEFT, padx=6)
        self.root.update()
        dd._pick("GBK → UTF-8")
        self.assertEqual(calls, ["GBK → UTF-8"], "复位不得再次触发 command")
        self.assertEqual(var.get(), "选择常用组合…")
        self.assertEqual(dd.get(), "选择常用组合…", "trace 需刷新显示")

    # ── 弹层 ────────────────────────────────────────────────────
    def test_popup_opens_with_all_options_and_checked_marker(self):
        var = tk.StringVar(value="b")
        dd, _ = self._make(["a", "b", "c"], textvariable=var)
        dd._open()
        self.root.update()
        menu = dd._menu
        try:
            self.assertTrue(menu._visible)
            self.assertIsNone(self.root.grab_current(), "弹层不得 grab")
            self.assertIsNone(menu.grab_current())
            labels = [i["label"] for i in menu._items]
            self.assertEqual(labels, ["a", "b", "c"])
            # 选中态常驻标记：✓ 行 PRIMARY_SOFT 高亮
            row = menu._rows[labels.index("b")]
            self.assertTrue(getattr(row, "_drop_checked", False))
            self.assertEqual(str(row.cget("bg")), Colors.PRIMARY_SOFT)
            # 位置：字段正下方左对齐
            self.root.update_idletasks()
            self.assertGreaterEqual(
                menu.winfo_rooty(),
                dd.winfo_rooty() + dd.winfo_height() - 1)
            self.assertLessEqual(
                abs(menu.winfo_rootx() - dd.winfo_rootx()), 1)
            # 弹层宽度 ≥ 字段宽（min_width 换算允许 ±2px 取整误差）
            self.assertGreaterEqual(menu.winfo_width(), dd._field_w - 2)
            # 再点字段收起（toggle）
            dd._open()
            self.root.update()
            self.assertFalse(menu._visible)
        finally:
            menu.hide()
            self.root.update()
        self.assertIsNone(StyledMenu._active)

    def test_popup_selection_updates_value_and_command(self):
        calls: list[str] = []
        dd, var = self._make(["a", "b", "c"],
                             command=lambda v: calls.append(v))
        dd._open()
        self.root.update()
        menu = dd._menu
        menu._run(menu._items[2])
        _flush(self.root)
        self.assertEqual(var.get(), "c")
        self.assertEqual(calls, ["c"])
        self.assertFalse(menu._visible, "点选后弹层收起")
        self.assertIsNone(StyledMenu._active)

    def test_outside_click_closes_popup(self):
        dd, _ = self._make(["a", "b", "c"])
        dd._open()
        _flush(self.root)   # 排空 _ignore_global_click 的 after_idle
        self.assertTrue(dd._menu._visible)
        outside = tk.Frame(self.root, bg="#FFFFFF", width=80, height=40)
        outside.pack(side=tk.BOTTOM, fill=tk.X)
        self.root.update()
        outside.event_generate("<Button-1>", x=4, y=4)
        self.root.update()
        self.assertFalse(dd._menu._visible, "点弹层外应收起")
        self.assertIsNone(StyledMenu._active)

    def test_escape_closes_popup(self):
        dd, _ = self._make(["a", "b", "c"])
        dd._open()
        _flush(self.root)
        self.assertTrue(dd._menu._visible)
        dd._menu.event_generate("<Escape>")
        self.root.update()
        self.assertFalse(dd._menu._visible)
        self.assertIsNone(StyledMenu._active)

    def test_long_list_popup_height_limited_and_scrollable(self):
        """23 个候选编码：弹层限高（≤ 0.55 屏高 / 12 行）、可滚动、选中滚入视野。"""
        var = tk.StringVar(value="koi8-r")   # 列表末尾：打开时应向下滚
        dd = DropDown(self.frame, self.theme, values=CANDIDATE_ENCODINGS,
                      textvariable=var, width=24, font_key="body")
        dd.pack(side=tk.LEFT, padx=6)
        self.root.update()
        dd._open()
        self.root.update()
        menu = dd._menu
        try:
            self.assertTrue(menu._visible)
            self.assertEqual(len(menu._items), len(CANDIDATE_ENCODINGS))
            self.assertIsNotNone(menu._max_height, "长列表必须限高")
            pad = int(menu._menu_pad)
            self.assertLessEqual(
                menu.winfo_height(), menu._max_height + 2 * pad + 4,
                f"弹层高度 {menu.winfo_height()} 超过限高 {menu._max_height}")
            self.assertTrue(menu._view_canvas.winfo_ismapped(),
                            "限高模式应启用滚动视口")
            frac0, frac1 = menu._view_canvas.yview()
            self.assertLess(frac1 - frac0, 1.0, "内容超出限高应可滚动")
            # checked（koi8-r）在末尾：打开时已滚入视野 → 顶部已有偏移
            self.assertGreater(frac0, 0.0, "选中项应滚入视野")
            # 滚轮可滚
            menu._view_canvas.yview_scroll(-2, "units")
            self.root.update()
            self.assertGreater(menu._view_canvas.yview()[0], 0.0)
            # 方向键移动高亮不越界
            menu.event_generate("<Down>")
            self.root.update()
            self.assertGreaterEqual(menu._selected, 0)
        finally:
            menu.hide()
            self.root.update()

    def test_disabled_state_blocks_popup(self):
        dd, _ = self._make(["a", "b"])
        dd.configure(state=tk.DISABLED)
        self.assertEqual(dd.cget("state"), "disabled")
        self.assertEqual(str(dd.cget("cursor")), "arrow")
        dd._open()
        self.root.update()
        self.assertTrue(dd._menu is None or not dd._menu._visible,
                        "disabled 不得弹层")
        dd.event_generate("<Button-1>", x=5, y=5)
        self.root.update()
        self.assertTrue(dd._menu is None or not dd._menu._visible)
        # 恢复 readonly 后可用
        dd.configure(state="readonly")
        self.assertEqual(dd.cget("state"), "readonly")
        self.assertEqual(str(dd.cget("cursor")), "hand2")
        dd._open()
        self.root.update()
        self.assertTrue(dd._menu._visible)

    def test_motion_disabled_jumps_to_terminal(self):
        """减少动态效果：悬停 / 按下补间直接跳终态，不留运行中动画。"""
        dd, _ = self._make(["a", "b"])
        os.environ["ENCODING_TOOL_REDUCE_MOTION"] = "1"
        try:
            dd._on_enter()
            self.assertAlmostEqual(dd._hover_t, 1.0)
            tw = dd._hover_tween
            self.assertTrue(tw is None or tw.cancelled,
                            "Motion 关闭时不得留下运行中的补间")
            dd._start_pressed_tween(1.0)
            self.assertAlmostEqual(dd._pressed_t, 1.0)
            tw = dd._pressed_tween
            self.assertTrue(tw is None or tw.cancelled)
        finally:
            del os.environ["ENCODING_TOOL_REDUCE_MOTION"]
            dd._on_leave()
            dd._start_pressed_tween(0.0)

    def test_groups_render_sections(self):
        var = tk.StringVar(value="utf-8")
        groups = [("Unicode", ["utf-8", "utf-16"]),
                  ("简体中文", ["gbk", "gb2312"])]
        dd = DropDown(self.frame, self.theme, groups=groups,
                      textvariable=var)
        dd.pack(side=tk.LEFT, padx=6)
        self.root.update()
        dd._open()
        self.root.update()
        menu = dd._menu
        try:
            types = [i["type"] for i in menu._items]
            self.assertEqual(types, ["section", "cmd", "cmd",
                                     "section", "cmd", "cmd"])
            self.assertEqual(menu._items[0]["label"], "Unicode")
            self.assertEqual(menu._items[3]["label"], "简体中文")
            labels = [i["label"] for i in menu._items if i["type"] == "cmd"]
            self.assertEqual(labels, ["utf-8", "utf-16", "gbk", "gb2312"])
        finally:
            menu.hide()
            self.root.update()

    def test_width_character_semantics_consistent(self):
        """同字体同字符宽度 → 同像素宽（dialogs 两行同列必须等宽）。"""
        a, _ = self._make(["x"], width=24, font_key="body")
        b, _ = self._make(["x"], width=24, font_key="body")
        c, _ = self._make(["x"], width=10, font_key="small")
        wa = int(tk.Canvas.cget(a, "width"))
        wb = int(tk.Canvas.cget(b, "width"))
        wc = int(tk.Canvas.cget(c, "width"))
        self.assertEqual(wa, wb, "同宽同字体的两个字段必须等宽")
        self.assertGreater(wa, wc, "字符宽度越大像素越宽")
        self.assertEqual(a.cget("width"), 24, "cget('width') 回读字符语义")

    def test_configure_values_and_textvariable_rebind(self):
        dd, var = self._make(["a", "b"])
        self.assertEqual(dd.cget("values"), ["a", "b"])
        dd.configure(values=["x", "y", "z"])
        self.assertEqual(dd.cget("values"), ["x", "y", "z"])
        var2 = tk.StringVar(value="y")
        dd.configure(textvariable=var2)
        self.assertIs(dd.cget("textvariable"), var2)
        self.assertEqual(dd.get(), "y")
        # 旧 var 不再驱动显示
        var.set("a")
        self.assertEqual(dd.get(), "y")
        var2.set("z")
        self.assertEqual(dd.get(), "z")


@unittest.skipUnless(tk.TkVersion, "需要 tkinter")
class TestDropDownIntegration(unittest.TestCase):
    """真实页面集成：预览筛选下拉 + 模态对话框 grab 下的弹层交互。"""

    def setUp(self):
        setup_dpi()
        self.root = tk.Tk()
        self.root.update()
        from encoding_tool.ui.main_window import MainWindow
        self.main = MainWindow(self.root)

    def tearDown(self):
        try:
            dlg = getattr(self.main.rename_page, "_custom_dialog", None)
            if dlg is not None:
                try:
                    dlg.grab_release()
                except Exception:
                    pass
                dlg.destroy()
                self.main.rename_page._custom_dialog = None
        except Exception:
            pass
        try:
            if StyledMenu._active is not None:
                StyledMenu._active.hide()
        except Exception:
            pass
        try:
            self.main.on_close()
        except Exception:
            pass
        try:
            cancel_all(self.root)
        except Exception:
            pass
        try:
            self.root.destroy()
        except Exception:
            pass

    @staticmethod
    def _find_dropdown(widget):
        for child in widget.winfo_children():
            if isinstance(child, DropDown):
                return child
            found = TestDropDownIntegration._find_dropdown(child)
            if found is not None:
                return found
        return None

    def test_preview_filter_dropdown_rebuilds_candidates(self):
        """用户投诉点：工作区2「全部候选」过滤下拉，选中后重建候选列表。"""
        from encoding_tool.core import probe
        page = self.main.preview_page
        self.main._set_active_page("preview")
        self.root.update()
        combo = page.result_filter_combo
        self.assertIsInstance(combo, DropDown)
        self.assertEqual(page.result_filter_var.get(), "显示全部")

        def mk(codec, name, strict_ok):
            return probe.ProbeResult(
                codec=codec, display_name=name, strict_ok=strict_ok,
                error_offset=None, error_reason=None, text="中文测试",
                decoded_ratio=1.0, anomalies=[], score=90.0,
                plausibility=0.9,
            )

        page.results = [mk("gbk", "GBK", True), mk("koi8-r", "KOI8-R", False)]
        page.result_by_codec = {r.codec: r for r in page.results}
        page._rebuild_candidates(preserve=False)
        self.assertIn("全部候选", page.cand_title_var.get())
        # 选「仅严格成功」→ 只剩 1 项，标题变为筛选结果
        combo._pick("仅严格成功")
        self.assertEqual(page.result_filter_var.get(), "仅严格成功")
        self.assertIn("1 / 2", page.cand_title_var.get())
        # 外部复位 var（如代码直接 set）→ 显示同步且不重复重建
        page.result_filter_var.set("显示全部")
        self.assertEqual(combo.get(), "显示全部")

    def test_rename_custom_dialog_dropdown_works_under_grab(self):
        """rename 自定义编码对话框 grab_set 下：弹层可点选、点外关闭、不抢 grab。"""
        px = self.main.theme.px
        self.root.geometry(f"{px(1000)}x{px(700)}+60+40")
        self.main._set_active_page("rename")
        self.root.update()
        rp = self.main.rename_page
        rp._open_custom_dialog()
        self.root.update()
        dlg = rp._custom_dialog
        self.assertIsNotNone(dlg)
        try:
            self.assertIs(dlg.grab_current(), dlg, "对话框应保持模态 grab")
            dd = self._find_dropdown(dlg)
            self.assertIsNotNone(dd, "对话框内应有 DropDown")
            dd._open()
            self.root.update()
            menu = dd._menu
            self.assertTrue(menu._visible)
            # 弹层在 dlg 子树内：不得抢走对话框的 grab（grab 是显示级单例，
            # grab_current() 全局返回当前 grab 窗口——仍应是 dlg 而非 menu）
            self.assertIs(dlg.grab_current(), dlg)
            self.assertIs(menu.grab_current(), dlg)
            # 点选项（grab 下弹层仍应收到点击）
            target = "utf-8"
            labels = [i["label"] for i in menu._items]
            self.assertIn(target, labels)
            row = menu._rows[labels.index(target)]
            lbl = [c for c in row.winfo_children() if isinstance(c, tk.Label)][-1]
            lbl.event_generate("<Button-1>", x=3, y=3)
            _flush(self.root)
            self.assertEqual(dd.get(), target, "点选应写回 textvariable")
            self.assertFalse(menu._visible)
            self.assertIs(dlg.grab_current(), dlg, "点选后 grab 仍属于对话框")
            # 点对话框内、弹层外 → 弹层收起
            dd._open()
            _flush(self.root)
            self.assertTrue(dd._menu._visible)
            body = dd.master      # dlg 的 body Frame
            body.event_generate("<Button-1>", x=4, y=4)
            self.root.update()
            self.assertFalse(dd._menu._visible, "点弹层外应收起")
            self.assertIs(dlg.grab_current(), dlg)
        finally:
            try:
                dlg.grab_release()
            except Exception:
                pass
            dlg.destroy()
            rp._custom_dialog = None


@unittest.skipUnless(tk.TkVersion, "需要 tkinter")
class TestGlobalClickGuard(unittest.TestCase):
    """回归：全局点击监听必须按**解释器**只注册一次（critical 修复的锁）。

    守卫若按 winfo_toplevel() 判重，对话框里的 DropDown 会给 all 标签再挂
    一个 handler —— 同一次点击里第一个 handler 消费 _ignore_global_click、
    第二个直接 hide，整会话所有下拉/菜单都点不开。
    """

    def setUp(self):
        setup_dpi()
        self.root = tk.Tk()
        self.root.withdraw()

    def tearDown(self):
        try:
            self.root.destroy()
        except Exception:
            pass

    def test_toplevel_master_does_not_rebind_all(self):
        StyledMenu._ensure_global_click(self.root)
        before = self.root.bind_all("<Button-1>")
        self.assertTrue(before, "根注册后应存在全局绑定")

        top = tk.Toplevel(self.root)
        StyledMenu._ensure_global_click(top)      # 模拟对话框内 DropDown 打开
        StyledMenu._ensure_global_click(top)
        top2 = tk.Toplevel(self.root)
        StyledMenu._ensure_global_click(top2)

        after = self.root.bind_all("<Button-1>")
        self.assertEqual(
            before, after,
            "bind_all 是解释器级的：Toplevel master 不得叠加第二个 handler",
        )
        top.destroy()
        top2.destroy()

    def test_dispatch_opens_menu_once_per_click(self):
        """开启动点击只被消费一次：模拟两个 handler 的旧故障不可复现。"""
        StyledMenu._ensure_global_click(self.root)
        calls = []

        class _FakeMenu:
            _visible = True

            def _on_global_click(self, event):
                calls.append(1)
                # 消费开启动标志（与真实 _on_global_click 同语义）
                StyledMenu._ignore_global_click = False

        old_menu = StyledMenu._active
        old_flag = getattr(StyledMenu, "_ignore_global_click", False)
        StyledMenu._active = _FakeMenu()
        StyledMenu._ignore_global_click = True
        try:
            # 解释器只注册过一次 → all 标签恰好一个 dispatch handler
            # （bind_all 读回的是 Tcl 脚本，按命令名出现次数判定）
            binding = str(self.root.bind_all("<Button-1>"))
            self.assertEqual(
                binding.count("_dispatch_global_click"), 1,
                f"all 标签应恰好一个 dispatch handler，实际: {binding}",
            )
            StyledMenu._dispatch_global_click(None)
            self.assertEqual(len(calls), 1)
        finally:
            StyledMenu._active = old_menu
            StyledMenu._ignore_global_click = old_flag


if __name__ == "__main__":
    unittest.main()
