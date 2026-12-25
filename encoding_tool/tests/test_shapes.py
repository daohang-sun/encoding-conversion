# -*- coding: utf-8 -*-
"""抗锯齿形状与设计令牌测试。"""

from __future__ import annotations

import tkinter as tkinter
import unittest

from encoding_tool.config import Components, Motion, Primitives
from encoding_tool.ui import shapes


@unittest.skipUnless(tkinter.TkVersion, "需要 tkinter")
class TestShapes(unittest.TestCase):
    def setUp(self):
        from encoding_tool.ui.theme import setup_dpi
        setup_dpi()
        self.root = tkinter.Tk()
        self.root.withdraw()
        self.canvas = tkinter.Canvas(self.root, width=60, height=60,
                                     bg="#FFFFFF")
        self.canvas.pack()

    def tearDown(self):
        try:
            self.root.destroy()
        except Exception:
            pass

    def test_circle_renders_and_sizes(self):
        shapes.aa_clear(self.canvas)
        shapes.draw_circle(self.canvas, 30, 30, 40, fill="#236152", bg="#FFFFFF")
        items = self.canvas.find_all()
        self.assertTrue(items, "应绘制出图片项")
        img = self.canvas.itemcget(items[0], "image")
        self.assertTrue(str(img))

    def test_cache_returns_same_image(self):
        a = shapes.aa_photo(20, 20, shapes.circle_spec(20), "#000000",
                            "#FFFFFF", master=self.canvas)
        b = shapes.aa_photo(20, 20, shapes.circle_spec(20), "#000000",
                            "#FFFFFF", master=self.canvas)
        self.assertIs(a, b, "同参数应命中缓存")

    def test_cache_keyed_by_master(self):
        other = tkinter.Tk()
        other.withdraw()
        try:
            a = shapes.aa_photo(16, 16, shapes.circle_spec(16), "#111111",
                                "#EEEEEE", master=self.canvas)
            b = shapes.aa_photo(16, 16, shapes.circle_spec(16), "#111111",
                                "#EEEEEE", master=other)
            self.assertIsNot(a, b, "不同 Tk 根不得复用图片")
        finally:
            try:
                other.destroy()
            except Exception:
                pass

    def test_aa_clear_drops_refs(self):
        shapes.draw_circle(self.canvas, 10, 10, 8, fill="#000000", bg="#FFFFFF")
        self.assertTrue(getattr(self.canvas, "_aa_imgs", None))
        shapes.aa_clear(self.canvas)
        self.assertEqual(self.canvas._aa_imgs, [])
        self.assertEqual(self.canvas.find_all(), ())

    def test_pill_and_rrect_degenerate_sizes_are_safe(self):
        shapes.draw_pill(self.canvas, 0, 0, 0, 10, fill="#000000", bg="#FFF")
        shapes.draw_rrect(self.canvas, 0, 0, -5, 10, 3, fill="#000000", bg="#FFF")
        # 不抛异常即可（尺寸非法时直接跳过）

    # ── 扫描线游程渲染：像素探针 / 与逐像素参考实现等价 / LRU ──────
    @staticmethod
    def _reference_aa(w, h, spec, fill, bg, master):
        """旧逐像素实现（参考版）：每个像素单独 put，用于锁死游程拼接无接缝。"""
        import tkinter as tklocal
        from encoding_tool.ui.animation import mix_color

        ss = shapes._SS
        W, H = w * ss, h * ss
        img = tklocal.PhotoImage(master=master, width=w, height=h)
        total = ss * ss
        for y in range(h):
            y0, y1 = y * ss, y * ss + ss
            for x in range(w):
                x0, x1 = x * ss, x * ss + ss
                corners = ((x0, y0), (x1, y0), (x0, y1), (x1, y1))
                inside = [shapes._contains(spec, cx, cy, W, H)
                          for cx, cy in corners]
                if all(inside):
                    img.put(fill, (x, y))
                    continue
                if not any(inside):
                    img.put(bg, (x, y))
                    continue
                n = 0
                for sy in range(ss):
                    cy = y0 + sy + 0.5
                    for sx in range(ss):
                        if shapes._contains(spec, x0 + sx + 0.5, cy, W, H):
                            n += 1
                img.put(fill if n == total else mix_color(bg, fill, n / total),
                        (x, y))
        return img

    @staticmethod
    def _rgb(color: str) -> tuple:
        c = color.lstrip("#")
        return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))

    def test_rrect_pixel_probes(self):
        """rrect 像素探针：中心 / 平直边 / 弧区混合 / 大圆角弧外底色。"""
        fill, bg = "#236152", "#F5F5F7"
        img = shapes.aa_photo(60, 42, shapes.rrect_spec(60, 42, 8),
                              fill, bg, master=self.canvas)
        f, b = self._rgb(fill), self._rgb(bg)
        self.assertEqual(img.get(30, 21), f, "中心必须是纯填充色")
        self.assertEqual(img.get(0, 21), f, "左侧平直边内侧必须是填充色")
        self.assertEqual(img.get(30, 0), f, "顶部平直边内侧必须是填充色")
        # 半径单位是逻辑像素（r=8 → 直边从 x=8 起）；弧外的角与顶栏必须是底色
        self.assertEqual(img.get(9, 0), f, "顶部 rx≥r 的列必须是填充色")
        self.assertEqual(img.get(2, 0), b, "顶部 rx<r 的角区应在弧外（底色）")
        self.assertEqual(img.get(0, 0), b, "左上角弧外必须是底色")
        # 弧线穿过的过渡像素：既非纯填充也非纯底色（超采样混合，非硬边）
        for x, y in ((2, 2), (57, 2), (2, 39), (57, 39)):
            mixed = img.get(x, y)
            self.assertNotEqual(mixed, f, f"({x},{y}) 弧区不应是硬边纯色")
            self.assertNotEqual(mixed, b, f"({x},{y}) 弧区不应直接跳成底色")

        # 大圆角：四角弧外必须是干净底色（游程分段无越界）
        big = shapes.aa_photo(60, 42, shapes.rrect_spec(60, 42, 32),
                              fill, bg, master=self.canvas)
        self.assertEqual(big.get(0, 0), b, "大圆角左上弧外必须是底色")
        self.assertEqual(big.get(59, 0), b, "大圆角右上弧外必须是底色")
        self.assertEqual(big.get(0, 41), b, "大圆角左下弧外必须是底色")
        self.assertEqual(big.get(59, 41), b, "大圆角右下弧外必须是底色")
        self.assertEqual(big.get(30, 21), f, "大圆角中心仍是纯填充")

    def test_pill_pixel_probes(self):
        """胶囊像素探针：半开区间游程拼接在两端弧区不得留底色缝。"""
        fill, bg = "#C9C9CE", "#FFFFFF"
        img = shapes.aa_photo(40, 12, shapes.pill_spec(40, 12),
                              fill, bg, master=self.canvas)
        f, b = self._rgb(fill), self._rgb(bg)
        self.assertEqual(img.get(20, 6), f, "中心")
        self.assertEqual(img.get(20, 0), f, "上平边（rx≥r 恒在内）")
        self.assertEqual(img.get(20, 11), f, "下平边")
        self.assertEqual(img.get(0, 6), f, "左端水平中线必须填满（游程收尾无缝）")
        self.assertEqual(img.get(39, 6), f, "右端水平中线必须填满")
        self.assertEqual(img.get(0, 0), b, "左端弧外")
        self.assertEqual(img.get(39, 11), b, "右端弧外")

    def test_run_length_matches_reference_pixel_for_pixel(self):
        """新扫描线游程实现与旧逐像素参考实现全图逐像素相等。"""
        cases = [
            (60, 42, shapes.rrect_spec(60, 42, 8), "#FFFFFF", "#E3E3E6"),
            (64, 16, shapes.pill_spec(64, 16), "#C9C9CE", "#FFFFFF"),
            (40, 40, shapes.circle_spec(40), "#236152", "#FFFFFF"),
            (24, 24, shapes.rring_spec(24, 24, 6, 3), "#1D1D1F", "#ECECEE"),
            (13, 13, shapes.ring_spec(13, 2), "#C42B1C", "#FAFAFB"),
            (33, 17, shapes.rrect_spec(33, 17, 6), "#AEAEB2", "#F5F5F7"),
        ]
        for w, h, spec, fill, bg in cases:
            new = shapes.aa_photo(w, h, spec, fill, bg, master=self.canvas)
            ref = self._reference_aa(w, h, spec, fill, bg, self.canvas)
            diffs = [(x, y)
                     for y in range(h) for x in range(w)
                     if new.get(x, y) != ref.get(x, y)]
            self.assertEqual(diffs, [],
                             f"{spec} {w}x{h} 与参考实现不一致: {diffs[:5]}")
            ref.tk.call("image", "delete", str(ref))  # 释放参考图，避免堆积

    def test_cache_lru_evicts_single_oldest_not_whole_table(self):
        """LRU：满额只逐出最旧一条，绝不整表 clear（其它形状缓存不得连带打冷）。"""
        shapes._AA_CACHE.clear()
        master = self.canvas
        sentinel = shapes.aa_photo(4, 4, shapes.circle_spec(1),
                                   "#010101", "#020202", master=master)
        # 插到满额（含 sentinel 共 MAX 条），第 10 条留作存活探针
        probe = None
        for i in range(shapes._AA_CACHE_MAX - 1):
            img = shapes.aa_photo(4, 4, shapes.circle_spec(100 + i),
                                  "#030303", "#040404", master=master)
            if i == 10:
                probe = img
        self.assertEqual(len(shapes._AA_CACHE), shapes._AA_CACHE_MAX)
        # 再插一条 → 只逐出最旧的 sentinel
        shapes.aa_photo(4, 4, shapes.circle_spec(999),
                        "#050505", "#060606", master=master)
        self.assertEqual(len(shapes._AA_CACHE), shapes._AA_CACHE_MAX,
                         "逐出后容量应保持上限")
        again_sentinel = shapes.aa_photo(4, 4, shapes.circle_spec(1),
                                         "#010101", "#020202", master=master)
        self.assertIsNot(again_sentinel, sentinel, "最旧条目应被淘汰")
        again_probe = shapes.aa_photo(4, 4, shapes.circle_spec(110),
                                      "#030303", "#040404", master=master)
        self.assertIs(again_probe, probe,
                      "非最旧条目必须仍在缓存（证明没有整表 clear）")
        shapes._AA_CACHE.clear()


class TestTokens(unittest.TestCase):
    def test_primitive_alias_consistency(self):
        from encoding_tool.config import Colors
        self.assertEqual(Colors.BG_MAIN, Primitives.GRAY_100)
        self.assertEqual(Colors.PRIMARY, Primitives.GREEN_600)
        self.assertEqual(Colors.TEXT_STRONG, Primitives.GRAY_900)
        self.assertEqual(Colors.BORDER, Primitives.GRAY_300)

    def test_component_tokens_reference_primitives(self):
        self.assertEqual(Components.CAPTION_CLOSE_HOVER, "#C42B1C")
        self.assertEqual(Components.CAPTION_W, 46)
        self.assertEqual(Components.FOCUS_RING, Primitives.GREEN_600)
        self.assertLess(Primitives.DUR_EXIT, Primitives.DUR_ENTER,
                        "退场必须快于入场（≈65% 规则）")
        self.assertLessEqual(Primitives.DUR_PRESS, 0.15,
                             "按下反馈应在 150ms 内")

    def test_motion_env_override(self):
        import os
        old = os.environ.get("ENCODING_TOOL_REDUCE_MOTION")
        try:
            os.environ["ENCODING_TOOL_REDUCE_MOTION"] = "1"
            self.assertFalse(Motion.enabled())
            os.environ["ENCODING_TOOL_REDUCE_MOTION"] = "0"
            self.assertTrue(Motion.enabled())
        finally:
            if old is None:
                os.environ.pop("ENCODING_TOOL_REDUCE_MOTION", None)
            else:
                os.environ["ENCODING_TOOL_REDUCE_MOTION"] = old

    def test_tween_skips_frames_when_motion_disabled(self):
        import os
        from encoding_tool.ui.animation import cancel_all, tween
        old = os.environ.get("ENCODING_TOOL_REDUCE_MOTION")
        root = tkinter.Tk()
        root.withdraw()
        try:
            os.environ["ENCODING_TOOL_REDUCE_MOTION"] = "1"
            seen = []
            done = []
            tw = tween(root, 5.0, seen.append, on_done=lambda: done.append(True))
            self.assertTrue(tw.cancelled, "减少动态效果时不应调度帧")
            self.assertEqual(seen, [1.0], "应直接跳到终态")
            self.assertEqual(done, [True])
        finally:
            if old is None:
                os.environ.pop("ENCODING_TOOL_REDUCE_MOTION", None)
            else:
                os.environ["ENCODING_TOOL_REDUCE_MOTION"] = old
            cancel_all(root)
            try:
                root.destroy()
            except Exception:
                pass


if __name__ == "__main__":
    unittest.main()
