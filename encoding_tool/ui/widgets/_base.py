# -*- coding: utf-8 -*-
"""组件底层：父级底色探测、点击递归绑定、圆角矩形、线性图标与圆角补角层。"""

from __future__ import annotations

import math
import tkinter as tk

from ...config import Colors

def parent_bg(widget) -> str:
    try:
        return str(widget.cget("bg"))
    except Exception:
        try:
            return str(widget.cget("background"))
        except Exception:
            return Colors.BG_MAIN


def bind_click_recursive(widget, callback) -> None:
    """给容器及其全部子控件绑定左键点击（忽略子控件自身已绑定的特殊点击）。"""
    try:
        widget.bind("<Button-1>", lambda e: callback(e))
    except Exception:
        pass
    for child in widget.winfo_children():
        bind_click_recursive(child, callback)


def rounded_points(x1: float, y1: float, x2: float, y2: float, r: float,
                   steps: int = 6) -> list[float]:
    """生成圆角矩形的多边形顶点（顺时针，从右上角开始）。"""
    r = max(0.0, min(float(r), (x2 - x1) / 2.0, (y2 - y1) / 2.0))
    if r <= 0.01:
        return [x1, y1, x2, y1, x2, y2, x1, y2]
    pts: list[float] = []
    for cx, cy, a0, a1 in (
        (x2 - r, y1 + r, -90.0, 0.0),
        (x2 - r, y2 - r, 0.0, 90.0),
        (x1 + r, y2 - r, 90.0, 180.0),
        (x1 + r, y1 + r, 180.0, 270.0),
    ):
        for i in range(steps + 1):
            a = math.radians(a0 + (a1 - a0) * i / steps)
            pts.extend((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def draw_round_rect(canvas: tk.Canvas, x1: float, y1: float, x2: float, y2: float,
                    r: float, *, fill: str = "", outline: str = "", width: int = 1,
                    tags=()) -> None:
    """在 Canvas 上绘制圆角矩形（填充与描边分开，避免接缝）。"""
    if x2 <= x1 or y2 <= y1:
        return
    pts = rounded_points(x1, y1, x2, y2, r)
    if fill:
        canvas.create_polygon(pts, fill=fill, outline="", width=0, tags=tags)
    if outline and width:
        canvas.create_polygon(pts, fill="", outline=outline, width=width, tags=tags)


def draw_icon(canvas: tk.Canvas, name: str, color: str, size: int, *,
              cx: int | None = None, cy: int | None = None, stroke: float = 1.4,
              tags=()) -> None:
    s = size / 16.0
    ox = (cx - size / 2.0) if cx is not None else 0.0
    oy = (cy - size / 2.0) if cy is not None else 0.0
    w = max(1, int(round(stroke * s)))

    def pt(x, y):
        return (ox + x * s, oy + y * s)

    def line(points, width=None):
        flat = []
        for x, y in points:
            flat.extend(pt(x, y))
        canvas.create_line(*flat, fill=color, width=width or w,
                           capstyle=tk.ROUND, joinstyle=tk.ROUND, tags=tags)

    def oval(x1, y1, x2, y2):
        canvas.create_oval(ox + x1 * s, oy + y1 * s, ox + x2 * s, oy + y2 * s,
                           outline=color, width=w, tags=tags)

    def arc(x1, y1, x2, y2, start, extent):
        canvas.create_arc(ox + x1 * s, oy + y1 * s, ox + x2 * s, oy + y2 * s,
                          start=start, extent=extent, style=tk.ARC,
                          outline=color, width=w, tags=tags)

    if name == "folder":
        line([(2, 4.5), (2, 12), (14, 12), (14, 6.5), (7.8, 6.5), (6.2, 4.5), (2, 4.5)])
    elif name == "doc":
        line([(4, 2.5), (9, 2.5), (12, 5.5), (12, 13.5), (4, 13.5), (4, 2.5)])
        line([(9, 2.5), (9, 5.5), (12, 5.5)])
        line([(6, 8.2), (10, 8.2)])
        line([(6, 10.6), (10, 10.6)])
    elif name == "log":
        line([(3, 4.5), (13, 4.5)])
        line([(3, 8), (13, 8)])
        line([(3, 11.5), (9, 11.5)])
    elif name == "shield":
        line([(8, 2.2), (13, 4), (13, 8), (8, 13.8), (3, 8), (3, 4), (8, 2.2)])
        line([(5.6, 8), (7.3, 9.7), (10.4, 6.3)])
    elif name == "search":
        oval(2.8, 2.8, 9.6, 9.6)
        line([(8.7, 8.7), (13, 13)])
    elif name == "swap":
        line([(2.5, 5.5), (13, 5.5)])
        line([(10.4, 3), (13, 5.5), (10.4, 8)])
        line([(13.5, 10.5), (3, 10.5)])
        line([(5.6, 8), (3, 10.5), (5.6, 13)])
    elif name == "plus":
        line([(8, 3), (8, 13)])
        line([(3, 8), (13, 8)])
    elif name == "chevron_down":
        line([(4.5, 6), (8, 9.5), (11.5, 6)])
    elif name == "chevron_right":
        line([(6, 4.5), (9.5, 8), (6, 11.5)])
    elif name == "arrow_right":
        line([(3, 8), (12.5, 8)])
        line([(9.5, 5), (12.8, 8), (9.5, 11)])
    elif name == "arrow_left":
        line([(13, 8), (3.5, 8)])
        line([(6.5, 5), (3.2, 8), (6.5, 11)])
    elif name == "eye":
        line([(1.5, 8), (4.5, 4.6), (8, 3.8), (11.5, 4.6), (14.5, 8),
              (11.5, 11.4), (8, 12.2), (4.5, 11.4), (1.5, 8)])
        oval(6.2, 6.2, 9.8, 9.8)
    elif name == "close":
        line([(4.5, 4.5), (11.5, 11.5)])
        line([(11.5, 4.5), (4.5, 11.5)])
    elif name == "check":
        line([(3.5, 8.4), (6.6, 11.5), (12.5, 4.6)])
    elif name == "refresh":
        arc(3, 3, 13, 13, start=40, extent=280)
        line([(11.2, 2.6), (12.6, 5.6), (9.4, 6.6)])
    elif name == "undo":
        arc(3, 3.4, 13, 13.4, start=150, extent=230)
        line([(2.6, 4.2), (3.4, 7.2), (6.4, 6.4)])
    elif name == "more":
        for x in (3.5, 8, 12.5):
            canvas.create_oval(ox + (x - 1.1) * s, oy + 6.9 * s,
                               ox + (x + 1.1) * s, oy + 9.1 * s,
                               fill=color, outline=color, tags=tags)
    elif name == "play":
        canvas.create_polygon(ox + 5 * s, oy + 3.5 * s, ox + 12.5 * s, oy + 8 * s,
                              ox + 5 * s, oy + 12.5 * s, fill=color, outline=color, tags=tags)
    elif name == "warning":
        line([(8, 2.4), (14, 13), (2, 13), (8, 2.4)])
        line([(8, 6.2), (8, 9.6)])
        oval(7.2, 10.8, 8.8, 12.4)
    elif name == "dot":
        canvas.create_oval(ox + 5 * s, oy + 5 * s, ox + 11 * s, oy + 11 * s,
                           fill=color, outline=color, tags=tags)


class _RoundCornerSet:
    """圆角卡片四角的「补角」覆盖层。

    Tk 的容器只能是矩形（Frame 放在 Canvas 里会盖住圆角），因此卡片主体仍是
    矩形 Frame，另用 4 个很小的 Canvas 叠在四角：分别画出父容器底色、卡片填充
    与 1px 圆角描边，从而得到真正的圆角外观。
    """

    def __init__(self, owner, parent_bg: str):
        self.owner = owner
        self.parent_bg = parent_bg
        self.canvases = [
            tk.Canvas(owner, bg=parent_bg, bd=0, highlightthickness=0,
                      width=1, height=1)
            for _ in range(4)
        ]
        self._placed = False

    def hide(self) -> None:
        if not self._placed:
            return
        for c in self.canvases:
            try:
                c.place_forget()
            except Exception:
                pass
        self._placed = False

    def paint(self, x1: float, y1: float, x2: float, y2: float, r: float,
              fill: str, border: str) -> None:
        if r < 2 or (x2 - x1) < 2 * r + 2 or (y2 - y1) < 2 * r + 2:
            self.hide()
            return
        s = int(math.ceil(r)) + 3
        # (place_x, place_y, cx, cy, outer, a0, a1)
        specs = (
            (x1, y1, r, r, (0, 0), 270, 180),
            (x2 - s, y1, s - r, r, (s, 0), 270, 360),
            (x1, y2 - s, r, s - r, (0, s), 180, 90),
            (x2 - s, y2 - s, s - r, s - r, (s, s), 0, 90),
        )
        for canvas, (px_, py_, cx, cy, outer, a0, a1) in zip(self.canvases, specs):
            try:
                ox, oy = int(round(px_)), int(round(py_))
                canvas.place(x=ox, y=oy, width=s, height=s)
                canvas.delete("all")
                canvas.create_rectangle(0, 0, s, s, fill=self.parent_bg, outline="")
                canvas.create_oval(cx - r, cy - r, cx + r, cy + r, fill=fill,
                                   outline="")
                steps = 8
                pts = []
                for i in range(steps + 1):
                    ang = math.radians(a0 + (a1 - a0) * i / steps)
                    pts.append((cx + r * math.cos(ang), cy + r * math.sin(ang)))
                poly = [outer] + pts + [outer]
                canvas.create_polygon([v for pt in poly for v in pt],
                                      fill=self.parent_bg, outline="")
                if border:
                    canvas.create_line([v for pt in pts for v in pt],
                                       fill=border, width=1)
                try:
                    self.owner.tk.call("raise", canvas._w)
                except Exception:
                    pass
            except Exception:
                pass
        self._placed = True
