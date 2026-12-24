# -*- coding: utf-8 -*-
"""通用界面组件 v6：圆角卡片、胶囊按钮、分段控件、搜索框、自绘复选框与图标。

设计语言（Apple 风格）：中性冷灰表面 + 青黛墨绿主色 + 黄铜点缀；白卡片、
圆角、轻阴影，按钮悬停用补间动画平滑变色，弱化直角与硬边框。
"""

from __future__ import annotations

import math
import sys
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk

from ..config import Colors
from .animation import mix_color, tween


# ── 基础工具 ────────────────────────────────────────────────────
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


def divider(parent, *, bg=None) -> tk.Frame:
    line = tk.Frame(parent, bg=bg or Colors.BORDER_LIGHT, height=1, bd=0, highlightthickness=0)
    line.pack(fill=tk.X)
    return line


# ── 圆角绘制 ────────────────────────────────────────────────────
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


# ── 图标：Canvas 上以 16px 网格绘制简化线性图标 ─────────────────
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


# ── 圆角容器：卡片 / 面板 ────────────────────────────────────────
class RoundedBox(tk.Canvas):
    """圆角面板：白色主体 + 细描边 + 底部微阴影；内容放在 ``box.body``。

    ``auto_height=True`` 时高度随内容自适应（用于横向卡片，如步骤卡、工具栏）；
    ``auto_height=False`` 时填满父容器分配的高度（用于可扩展的审核卡 / 预览卡）。
    """

    def __init__(self, parent, theme, *, bg=None, border=None, radius=14,
                 shadow=True, auto_height=True, pad=1, width=None):
        self._parent_bg = parent_bg(parent)
        super().__init__(parent, bg=self._parent_bg, bd=0, highlightthickness=0,
                         width=width or 1, height=1)
        self.theme = theme
        self._fill = bg or Colors.BG_CARD
        self._border = border if border is not None else Colors.BORDER
        self._radius = theme.px(radius)
        self._shadow = theme.px(2) if shadow else 0
        self._auto_height = bool(auto_height)
        self._pad = max(0, int(pad))
        self._syncing = False
        self._last_req_h = 0
        self.body = tk.Frame(self, bg=self._fill, bd=0, highlightthickness=0)
        self._win = self.create_window(self._pad, self._pad, window=self.body,
                                       anchor="nw")
        self._corners = _RoundCornerSet(self, self._parent_bg)
        self.bind("<Configure>", self._on_configure, add="+")
        self.body.bind("<Configure>", self._on_body_configure, add="+")

    def _on_configure(self, event=None) -> None:
        if event is not None and event.widget is not self:
            return
        w = max(1, int(self.winfo_width()))
        h = max(1, int(self.winfo_height()))
        self._redraw(w, h)
        if self._syncing:
            return
        try:
            if self._auto_height:
                # 高度交给 body 的 requested height 自然撑开。
                # 注意：Canvas 初始只有 1px 高时，窗口项落在可视区外不会被映射，
                # 永远等不到 body 的 <Configure>，所以这里主动按 reqheight 设高。
                try:
                    req = int(self.body.winfo_reqheight())
                except Exception:
                    req = 0
                target = req + 2 * self._pad + self._shadow
                if req > 1 and int(self.cget("height")) != target:
                    self._last_req_h = req
                    self._syncing = True
                    try:
                        self.configure(height=target)
                    finally:
                        self._syncing = False
                self.itemconfigure(self._win, width=max(1, w - 2 * self._pad))
            else:
                self.itemconfigure(
                    self._win,
                    width=max(1, w - 2 * self._pad),
                    height=max(1, h - 2 * self._pad - self._shadow),
                )
        except Exception:
            pass

    def _on_body_configure(self, event=None) -> None:
        if event is not None and event.widget is not self.body:
            return
        if not self._auto_height or self._syncing:
            return
        try:
            req = int(self.body.winfo_reqheight())
        except Exception:
            return
        if abs(req - self._last_req_h) < 1:
            return
        self._last_req_h = req
        target = req + 2 * self._pad + self._shadow
        try:
            if int(self.cget("height")) == target:
                return
        except Exception:
            pass
        self._syncing = True
        try:
            self.configure(height=target)
        except Exception:
            pass
        finally:
            self._syncing = False

    def _redraw(self, w: int, h: int) -> None:
        self.delete("bgshape")
        y2 = h - 1 - self._shadow
        if y2 <= 1 or w <= 2:
            self._corners.hide()
            return
        r = min(self._radius, (w - 2) / 2.0, y2 / 2.0)
        if self._shadow:
            draw_round_rect(self, 1, 1 + self._shadow, w - 1, h - 1, r,
                            fill=Colors.SHADOW, tags=("bgshape",))
        draw_round_rect(self, 1, 1, w - 1, y2, r,
                        fill=self._fill, outline=self._border, width=1,
                        tags=("bgshape",))
        self._corners.paint(1, 1, w - 1, y2, r, self._fill, self._border)

    def set_border(self, color: str | None) -> None:
        self._border = color or Colors.BORDER
        self._redraw(max(1, self.winfo_width()), max(1, self.winfo_height()))

    def set_bg(self, color: str) -> None:
        self._fill = color
        self.configure(bg=self._parent_bg)
        try:
            self.body.configure(bg=color)
        except Exception:
            pass
        self._redraw(max(1, self.winfo_width()), max(1, self.winfo_height()))


class Card(RoundedBox):
    """圆角白卡片；内容放在 ``card.body``。"""

    def __init__(self, parent, theme, *, bg=None, border=None, radius=14,
                 shadow=True, auto_height=True, border_width=1):
        super().__init__(parent, theme, bg=bg, border=border, radius=radius,
                         shadow=shadow, auto_height=auto_height,
                         pad=max(0, int(border_width)))


class HoverRow(tk.Canvas):
    """圆角悬停行容器：常态透明（显示父容器底色），悬停时出现圆角底块。

    内容放在 ``row.body``。子控件底色需由调用方设为 ``row.bg_color``；
    因为子控件都留了内边距、落在圆角矩形的内部，不会盖住圆角。
    """

    def __init__(self, parent, theme, *, bg: str = Colors.BG_SIDEBAR,
                 hover_bg: str = Colors.BG_HOVER, radius: int = 10, pad: int = 2):
        self.theme = theme
        self._base = bg
        self._hover_bg = hover_bg
        self._hovered = False
        self._radius = theme.px(radius)
        self._pad = theme.px(pad)
        self._syncing = False
        self._last_req = 0
        super().__init__(parent, bg=bg, bd=0, highlightthickness=0, height=1)
        self.body = tk.Frame(self, bg=bg)
        self._win = self.create_window(self._pad, self._pad, window=self.body,
                                       anchor="nw")
        self._corners = _RoundCornerSet(self, bg)
        self.bind("<Configure>", self._on_conf)
        self.body.bind("<Configure>", self._on_body)

    @property
    def bg_color(self) -> str:
        return self._hover_bg if self._hovered else self._base

    def set_hover(self, hovered: bool) -> None:
        hovered = bool(hovered)
        if hovered == self._hovered:
            return
        self._hovered = hovered
        try:
            self.body.configure(bg=self.bg_color)
        except Exception:
            pass
        self._redraw()

    def _on_conf(self, event=None) -> None:
        if event is not None and event.widget is not self:
            return
        w = max(1, int(self.winfo_width()))
        h = max(1, int(self.winfo_height()))
        self._redraw(w, h)
        if self._syncing:
            return
        try:
            req = int(self.body.winfo_reqheight())
        except Exception:
            req = 0
        target = req + 2 * self._pad
        if req > 1 and int(self.cget("height")) != target:
            self._last_req = req
            self._syncing = True
            try:
                self.configure(height=target)
            finally:
                self._syncing = False
        try:
            self.itemconfigure(self._win, width=max(1, w - 2 * self._pad))
        except Exception:
            pass

    def _on_body(self, event=None) -> None:
        if event is not None and event.widget is not self.body:
            return
        if self._syncing:
            return
        try:
            req = int(self.body.winfo_reqheight())
        except Exception:
            return
        if abs(req - self._last_req) < 1:
            return
        self._last_req = req
        try:
            self.configure(height=req + 2 * self._pad)
        except Exception:
            pass

    def _redraw(self, w: int | None = None, h: int | None = None) -> None:
        if w is None:
            w = max(1, int(self.winfo_width()))
        if h is None:
            h = max(1, int(self.winfo_height()))
        try:
            self.delete("shape")
        except Exception:
            return
        if w <= 2 or h <= 2 or not self._hovered:
            self._corners.hide()
            return
        r = min(self._radius, (w - 2) / 2.0, (h - 2) / 2.0)
        draw_round_rect(self, 1, 1, w - 1, h - 1, r, fill=self._hover_bg,
                        tags=("shape",))
        self._corners.paint(1, 1, w - 1, h - 1, r, self._hover_bg, "")


# ── 胶囊标签 ────────────────────────────────────────────────────
class Pill(tk.Canvas):
    """圆角胶囊标签 / 徽标，支持 textvariable 与动态改色。"""

    def __init__(self, parent, theme, text: str = "", *, textvariable=None,
                 bg: str = Colors.PRIMARY_SOFT, fg: str = Colors.PRIMARY_SOFT_FG,
                 font_key: str = "small_bold", padx: int = 8, pady: int = 3):
        self.theme = theme
        self._text = text
        self._var = textvariable
        self._bg = bg
        self._fg = fg
        self._padx = padx
        self._pady = pady
        self._font = tkfont.Font(font=theme.fonts.get(font_key, theme.fonts["small"]))
        self._pill_ready = False
        super().__init__(parent, bg=parent_bg(parent), bd=0, highlightthickness=0,
                         width=1, height=1)
        if textvariable is not None:
            textvariable.trace_add("write", lambda *_a: self._refresh_text())
        self._pill_ready = True
        self._refresh_text()

    def _refresh_text(self) -> None:
        if self._var is not None:
            self._text = self._var.get()
        self._redraw()

    def _redraw(self) -> None:
        self.delete("all")
        px = self.theme.px
        tw = self._font.measure(self._text) if self._text else 0
        w = max(1, tw + 2 * px(self._padx))
        h = max(1, self._font.metrics("linespace") + 2 * px(self._pady))
        self.configure(width=w, height=h)
        draw_round_rect(self, 0, 0, w, h, h / 2.0, fill=self._bg)
        if self._text:
            self.create_text(w / 2.0, h / 2.0, text=self._text, font=self._font,
                             fill=self._fg, anchor="center")

    def configure(self, cnf=None, **kw):
        if not getattr(self, "_pill_ready", False):
            return super().configure(cnf, **kw)
        if isinstance(cnf, dict):
            kw = {**cnf, **kw}
        elif cnf is not None:
            return super().configure(cnf)
        dirty = False
        if "text" in kw:
            self._text = str(kw.pop("text"))
            self._var = None
            dirty = True
        for key in ("bg", "background"):
            if key in kw:
                self._bg = kw.pop(key)
                dirty = True
        if "fg" in kw:
            self._fg = kw.pop("fg")
            dirty = True
        if "cursor" in kw:
            super().configure(cursor=kw.pop("cursor"))
        if dirty:
            self._refresh_text()
        if kw:
            return super().configure(**kw)

    config = configure

    def cget(self, key):
        if key == "text":
            return self._text
        if key in ("bg", "background"):
            return self._bg
        if key == "fg":
            return self._fg
        return super().cget(key)


# ── 自绘圆角复选框 ───────────────────────────────────────────────
class CheckBox(tk.Canvas):
    """圆角复选框；兼容 tk.Checkbutton 的 variable / command / configure(state)。"""

    def __init__(self, parent, theme, text: str = "", variable=None, command=None, *,
                 bg: str | None = None, font_key: str = "small"):
        self.theme = theme
        self._text = text
        self._var = variable if variable is not None else tk.BooleanVar(value=False)
        self._command = command
        self._state = tk.NORMAL
        self._font = tkfont.Font(font=theme.fonts.get(font_key, theme.fonts["small"]))
        self._box = theme.px(18)
        self._gap = theme.px(7)
        self._ready = False
        super().__init__(parent, bg=bg or parent_bg(parent), bd=0, highlightthickness=0,
                         width=1, height=1, cursor="hand2", takefocus=0)
        try:
            self._var.trace_add("write", lambda *_a: self._draw())
        except Exception:
            pass
        self.bind("<Button-1>", self._toggle)
        self._ready = True
        self._resize()
        self._draw()

    def _resize(self) -> None:
        tw = self._font.measure(self._text) if self._text else 0
        w = self._box + (self._gap + tw if self._text else 0) + 2
        h = max(self._box, self._font.metrics("linespace")) + 2
        self.configure(width=max(1, w), height=max(1, h))

    def _draw(self) -> None:
        self.delete("all")
        try:
            w = int(self.cget("width"))
            h = int(self.cget("height"))
        except Exception:
            return
        px = self.theme.px
        x1, y1 = 1, (h - self._box) // 2 + 1
        x2, y2 = x1 + self._box - 2, y1 + self._box - 2
        center_y = (y1 + y2) / 2.0
        checked = bool(self._var.get())
        disabled = str(self._state) == tk.DISABLED
        if checked:
            fill = Colors.PRIMARY if not disabled else Colors.TEXT_FAINT
            draw_round_rect(self, x1, y1, x2, y2, px(5), fill=fill)
            draw_icon(self, "check", "#FFFFFF", self._box - px(8),
                      cx=(x1 + x2) / 2.0, cy=center_y, stroke=2.0)
        else:
            draw_round_rect(
                self, x1, y1, x2, y2, px(5),
                fill=Colors.BG_CARD if not disabled else Colors.FIELD_BG,
                outline=Colors.BORDER_STRONG if not disabled else Colors.BORDER,
                width=1,
            )
        if self._text:
            fg = Colors.TEXT_PRIMARY if not disabled else Colors.DISABLED_FG
            self.create_text(x2 + self._gap, h / 2.0, text=self._text,
                             font=self._font, fill=fg, anchor="w")

    def _toggle(self, _event=None) -> None:
        if str(self._state) == tk.DISABLED:
            return
        try:
            self._var.set(not bool(self._var.get()))
        except Exception:
            return
        if self._command is not None:
            try:
                self._command()
            except Exception:
                pass

    def configure(self, cnf=None, **kw):
        if not getattr(self, "_ready", False):
            return super().configure(cnf, **kw)
        if isinstance(cnf, dict):
            kw = {**cnf, **kw}
        elif cnf is not None:
            return super().configure(cnf)
        dirty = False
        if "state" in kw:
            self._state = kw.pop("state")
            super().configure(cursor="hand2" if str(self._state) != tk.DISABLED else "arrow")
            dirty = True
        if "text" in kw:
            self._text = str(kw.pop("text"))
            self._resize()
            dirty = True
        for key in ("bg", "background"):
            if key in kw:
                super().configure(bg=kw.pop(key))
                dirty = True
        if "cursor" in kw:
            super().configure(cursor=kw.pop("cursor"))
        if dirty:
            self._draw()
        if kw:
            return super().configure(**kw)

    config = configure

    def cget(self, key):
        if key == "state":
            return self._state
        return super().cget(key)


# ── 扁平按钮 ────────────────────────────────────────────────────
def _button_style(variant: str, theme) -> dict:
    styles = {
        "primary": {"bg": Colors.PRIMARY, "fg": Colors.FG_HEADER, "hover": Colors.PRIMARY_HOVER,
                    "border": Colors.PRIMARY},
        "secondary": {"bg": Colors.BG_CARD, "fg": Colors.TEXT_PRIMARY, "hover": Colors.BG_SUBTLE,
                      "border": Colors.BORDER_STRONG},
        "ghost": {"bg": None, "fg": Colors.TEXT_SECONDARY, "hover": Colors.BG_SUBTLE,
                  "border": None},
        "ghost_primary": {"bg": None, "fg": Colors.PRIMARY_SOFT_FG, "hover": Colors.PRIMARY_SOFT,
                          "border": None},
        "soft": {"bg": Colors.PRIMARY_SOFT, "fg": Colors.PRIMARY_SOFT_FG,
                 "hover": Colors.PRIMARY_SOFT_BORDER, "border": Colors.PRIMARY_SOFT_BORDER},
        "success": {"bg": Colors.SUCCESS, "fg": Colors.FG_HEADER, "hover": theme.darken(Colors.SUCCESS),
                    "border": Colors.SUCCESS},
        "danger": {"bg": Colors.DANGER, "fg": Colors.FG_HEADER, "hover": theme.darken(Colors.DANGER),
                   "border": Colors.DANGER},
    }
    return dict(styles.get(variant, styles["secondary"]))


class FlatButton(tk.Canvas):
    """圆角胶囊按钮；支持悬停 / 聚焦 / 禁用态与动态换文案、换样式。"""

    def __init__(self, parent, theme, text: str = "", command=None, variant: str = "secondary",
                 *, padx: int = 12, pady: int = 6, font_key: str = "small_bold",
                 bg: str | None = None):
        self.theme = theme
        self._variant = variant
        self._bg_override = bg
        self._parent_bg = bg or parent_bg(parent)
        self._style = _button_style(variant, theme)
        self._enabled = True
        self._hover = False
        self._hover_t = 0.0            # 悬停颜色过渡进度 0..1（平滑变色）
        self._hover_tween = None
        self._focused = False
        self._command = command
        self._text = text or ""
        self._font_key = font_key
        self._padx = padx
        self._pady = pady
        self._font = tkfont.Font(font=theme.fonts.get(font_key, theme.fonts["body"]))
        super().__init__(parent, bg=self._parent_bg, bd=0, highlightthickness=0,
                         width=1, height=1, cursor="hand2", takefocus=1)
        self._measure()
        self._draw()
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_click)
        self.bind("<Return>", self._on_click)
        self.bind("<space>", self._on_click)
        self.bind("<FocusIn>", self._on_focus_in)
        self.bind("<FocusOut>", self._on_focus_out)

    # ── 尺寸与绘制 ──────────────────────────────────────────────
    def _measure(self) -> None:
        px = self.theme.px
        self._text_w = self._font.measure(self._text) if self._text else 0
        has_border = bool(self._style.get("border")) and self._variant not in ("ghost", "ghost_primary")
        self._has_border = has_border
        w = self._text_w + 2 * px(self._padx) + (2 if has_border else 0)
        h = max(px(30), self._font.metrics("linespace") + 2 * px(self._pady) + (2 if has_border else 0))
        self._btn_w = max(1, w)
        self._btn_h = max(1, h)
        self.configure(width=self._btn_w, height=self._btn_h)

    def _resolve_bg(self, style) -> str:
        return style.get("bg") or self._bg_override or self._parent_bg

    def _draw(self) -> None:
        self.delete("all")
        w, h = self._btn_w, self._btn_h
        px = self.theme.px
        style = self._style
        r = min(h / 2.0, px(15))
        disabled = not self._enabled
        if disabled:
            fill = Colors.DISABLED_BG
            fg = Colors.DISABLED_FG
            outline = ""
        else:
            # 悬停底色按 _hover_t 平滑过渡（约 100ms），避免瞬间跳变
            base = self._resolve_bg(style)
            t = min(1.0, max(0.0, self._hover_t))
            fill = mix_color(base, style["hover"], t)
            fg = style["fg"]
            outline = style.get("border") or ""
            # ghost 静止时不画底（画布底色与父级一致，过渡期用插值色）
            if self._variant in ("ghost", "ghost_primary"):
                outline = ""
                if t <= 0.01:
                    fill = ""
        if fill or outline:
            draw_round_rect(self, 0.5, 0.5, w - 0.5, h - 0.5, r,
                            fill=fill, outline=outline or "",
                            width=1 if outline else 0)
        if self._focused and not disabled:
            ring = Colors.GOLD_BRIGHT if self._variant in ("primary", "success", "danger") \
                else Colors.PRIMARY_SOFT_BORDER
            draw_round_rect(self, 1.0, 1.0, w - 1.0, h - 1.0, max(1.0, r - 1),
                            fill="", outline=ring, width=2)
        if self._text:
            self.create_text(w / 2.0, h / 2.0, text=self._text, font=self._font,
                             fill=fg, anchor="center")

    # ── 事件 ────────────────────────────────────────────────────
    @property
    def enabled(self) -> bool:
        return self._enabled

    def _on_enter(self, _event=None) -> None:
        if self._enabled:
            self._hover = True
            self._start_hover_tween(1.0)

    def _on_leave(self, _event=None) -> None:
        self._hover = False
        self._start_hover_tween(0.0)

    def _start_hover_tween(self, target: float) -> None:
        """把悬停进度平滑推向 target（约 100ms），避免底色瞬间跳变。"""
        if self._hover_tween is not None:
            try:
                self._hover_tween.cancel()
            except Exception:
                pass
            self._hover_tween = None
        start = self._hover_t
        if abs(start - target) < 0.01:
            self._hover_t = target
            self._draw()
            return
        try:
            def apply(t: float) -> None:
                self._hover_t = start + (target - start) * t
                self._draw()

            def done() -> None:
                self._hover_t = target
                self._hover_tween = None
                self._draw()

            self._hover_tween = tween(
                self, 0.10, apply, easing="ease_out", on_done=done,
            )
        except Exception:
            self._hover_t = target
            self._hover_tween = None
            self._draw()

    def _on_click(self, _event=None):
        if self._enabled and self._command is not None:
            self._command()

    def _on_focus_in(self, _event=None) -> None:
        self._focused = True
        self._draw()

    def _on_focus_out(self, _event=None) -> None:
        self._focused = False
        self._draw()

    def set_enabled(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == self._enabled:
            return
        self._enabled = enabled
        if not enabled:
            self._hover = False
            self._focused = False
        self.configure(cursor="hand2" if enabled else "arrow")
        self._draw()

    def set_text(self, text: str) -> None:
        text = text or ""
        if text == self._text:
            return
        self._text = text
        self._measure()
        self._draw()

    def set_command(self, command) -> None:
        self._command = command

    def set_variant(self, variant: str, bg: str | None = None) -> None:
        self._variant = variant
        if bg is not None:
            self._bg_override = bg
            self._parent_bg = bg
        self._style = _button_style(variant, self.theme)
        self._measure()
        self._draw()

    def set_bg(self, bg: str) -> None:
        """用于透明（ghost）按钮放置在不同底色的容器上。"""
        self._parent_bg = bg
        self._bg_override = bg
        try:
            super().configure(bg=bg)
        except Exception:
            pass
        self._draw()

    def configure(self, cnf=None, **kw):
        # 兼容极少数把 FlatButton 当 Frame 改背景的旧调用
        if isinstance(cnf, dict) and ("bg" in cnf or "background" in cnf) and not kw:
            kw = dict(cnf)
            cnf = None
        if "bg" in kw or "background" in kw:
            bg = kw.pop("bg", None) or kw.pop("background", None)
            if bg:
                self.set_bg(bg)
        if cnf is not None or kw:
            return super().configure(cnf, **kw)

    config = configure


# ── Canvas 图标按钮 ─────────────────────────────────────────────
class IconButton(tk.Canvas):
    """方形图标按钮（顶栏日志开关、清除等），带悬停底色。"""

    def __init__(self, parent, theme, icon: str, command, *, size: int = 32,
                 bg: str = Colors.BG_SUBTLE, hover: str | None = None,
                 icon_color: str = Colors.TEXT_SECONDARY, icon_size: int | None = None,
                 border: str | None = None):
        self.theme = theme
        self._size = theme.px(size)
        self._bg = bg
        self._hover = hover or Colors.BORDER
        self._icon = icon
        self._icon_color = icon_color
        self._icon_size = theme.px(icon_size or 16)
        self._border = border
        super().__init__(parent, width=self._size, height=self._size, bg=bg,
                         highlightthickness=0, bd=0, cursor="hand2")
        self._command = command
        self._enabled = True
        self._draw(bg)
        self.bind("<Enter>", lambda e: self._paint(self._hover))
        self.bind("<Leave>", lambda e: self._paint(self._bg))
        self.bind("<Button-1>", self._click)

    def _paint(self, bg: str) -> None:
        if self._enabled:
            self.configure(bg=bg)

    def _draw(self, bg: str) -> None:
        self.delete("all")
        if self._border:
            self.create_rectangle(0, 0, self._size - 1, self._size - 1,
                                  outline=self._border, fill=bg)
        draw_icon(self, self._icon, self._icon_color, self._icon_size,
                  cx=self._size // 2, cy=self._size // 2)

    def _click(self, _event=None) -> None:
        if self._enabled and self._command:
            self._command()

    def set_icon(self, icon: str | None = None, icon_color: str | None = None) -> None:
        if icon is not None:
            self._icon = icon
        if icon_color is not None:
            self._icon_color = icon_color
        self._draw(self._bg)

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        self.configure(cursor="hand2" if self._enabled else "arrow")


# ── 分段控件（筛选标签）─────────────────────────────────────────
class SegmentedControl(tk.Canvas):
    """胶囊分段控件：浅色轨道 + 白色滑块，点击 / 键盘可选。"""

    def __init__(self, parent, theme, items, command=None, *, bg: str | None = None):
        self.theme = theme
        self._command = command
        self._order = [k for k, _ in items]
        self._labels = {k: str(v) for k, v in items}
        self._selected = items[0][0] if items else None
        self._font = tkfont.Font(font=theme.fonts["small"])
        self._font_bold = tkfont.Font(font=theme.fonts["small_bold"])
        self._pad_x = theme.px(13)
        self._track_h = theme.px(34)
        self._tab_spans: list[tuple[str, int, int]] = []
        self._total_w = 1
        super().__init__(parent, bg=bg or parent_bg(parent), bd=0, highlightthickness=0,
                         width=1, height=self._track_h, cursor="hand2")
        self.bind("<Button-1>", self._on_click)
        self._layout()

    def _layout(self) -> None:
        px = self.theme.px
        self._tab_widths: dict[str, int] = {}
        total = 2 * px(4)
        for key in self._order:
            text = self._labels.get(key, "")
            w = max(self._font.measure(text), self._font_bold.measure(text)) + 2 * self._pad_x
            self._tab_widths[key] = max(px(36), w)
            total += self._tab_widths[key]
        self._total_w = max(1, total)
        self.configure(width=self._total_w, height=self._track_h)
        self._draw()

    def _draw(self) -> None:
        self.delete("all")
        px = self.theme.px
        h = self._track_h
        w = self._total_w
        draw_round_rect(self, 0, 0, w, h, h / 2.0, fill=Colors.FIELD_BG)
        x = px(4)
        self._tab_spans = []
        for key in self._order:
            tw = self._tab_widths.get(key, px(40))
            selected = key == self._selected
            if selected:
                draw_round_rect(self, x + 1, px(4), x + tw - 1, h - px(4),
                                (h - 2 * px(4)) / 2.0,
                                fill=Colors.BG_CARD, outline=Colors.BORDER, width=1)
            fg = Colors.TEXT_PRIMARY if selected else Colors.TEXT_SECONDARY
            font = self._font_bold if selected else self._font
            self.create_text(x + tw / 2.0, h / 2.0, text=self._labels.get(key, ""),
                             font=font, fill=fg, anchor="center")
            self._tab_spans.append((key, x, x + tw))
            x += tw

    def _on_click(self, event) -> None:
        x = int(getattr(event, "x", 0))
        for key, x1, x2 in self._tab_spans:
            if x1 <= x < x2:
                self._on_click_key(key)
                return

    def _on_click_key(self, key: str) -> None:
        if key == self._selected:
            return
        self.set_selected(key)
        if self._command:
            self._command(key)

    @property
    def selected(self) -> str | None:
        return self._selected

    def set_selected(self, key: str) -> None:
        if key in self._labels:
            self._selected = key
            self._draw()

    def set_labels(self, mapping: dict[str, str]) -> None:
        changed = False
        for key, text in mapping.items():
            if key in self._labels and self._labels[key] != str(text):
                self._labels[key] = str(text)
                changed = True
        if changed:
            self._layout()


# ── 滚动容器 ────────────────────────────────────────────────────
class ScrollFrame(tk.Frame):
    """纵向滚动容器：把子控件放进 ``.inner``。"""

    def __init__(self, parent, theme, *, bg: str = Colors.BG_CARD):
        super().__init__(parent, bg=bg, bd=0, highlightthickness=0)
        self.theme = theme
        self._bg = bg
        # width/height 取最小值：Canvas 默认请求约 378×267，在窄窗口下会把父容器撑高。
        # 实际尺寸由 pack(fill=BOTH, expand=True) 决定，这里只压低请求尺寸。
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0,
                                width=1, height=1)
        self.vsb = ttk.Scrollbar(self, orient=tk.VERTICAL, command=self.canvas.yview,
                                 style="Work.Vertical.TScrollbar")
        self.inner = tk.Frame(self.canvas, bg=bg, bd=0, highlightthickness=0)
        self._win = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self._scroll_after = None
        self._canvas_width = 0
        self.canvas.configure(yscrollcommand=self.vsb.set)
        self.canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.vsb.pack(side=tk.RIGHT, fill=tk.Y)
        self.inner.bind("<Configure>", self._on_inner_configure)
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self.canvas.bind("<MouseWheel>", self._on_wheel)
        self.inner.bind("<MouseWheel>", self._on_wheel)

    def _on_inner_configure(self, _event=None) -> None:
        # 合并同一批布局事件，避免每帧重复计算 bbox。
        if getattr(self, "_scroll_after", None) is not None:
            return
        try:
            self._scroll_after = self.after_idle(self._flush_scrollregion)
        except Exception:
            self._flush_scrollregion()

    def _flush_scrollregion(self) -> None:
        self._scroll_after = None
        try:
            self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        except Exception:
            pass

    def _on_canvas_configure(self, event) -> None:
        width = max(1, event.width)
        if abs(width - getattr(self, "_canvas_width", 0)) < 2:
            return
        self._canvas_width = width
        try:
            self.canvas.itemconfigure(self._win, width=width)
        except Exception:
            pass

    def _on_wheel(self, event):
        try:
            self.canvas.yview_scroll(int(-event.delta / 120) or (-1 if event.delta > 0 else 1), "units")
        except Exception:
            pass
        return "break"

    def bind_wheel_recursive(self) -> None:
        """把滚轮事件绑定到所有子控件（tkinter 事件不会从子控件冒泡到父容器）。"""
        def walk(widget):
            for child in widget.winfo_children():
                try:
                    child.bind("<MouseWheel>", self._on_wheel, add="+")
                except Exception:
                    pass
                walk(child)
        walk(self.inner)
        self._on_inner_configure()

    def clear(self) -> None:
        for child in self.inner.winfo_children():
            child.destroy()

    def scroll_to_top(self) -> None:
        try:
            self.canvas.yview_moveto(0)
        except Exception:
            pass

    def scroll_to(self, y: float) -> None:
        try:
            self.canvas.yview_moveto(max(0.0, min(1.0, y)))
        except Exception:
            pass


# ── 淡色占位搜索框 ──────────────────────────────────────────────
class SearchEntry(tk.Canvas):
    """圆角搜索框：暖色胶囊底 + 线性放大镜图标 + 占位文字。"""

    def __init__(self, parent, theme, placeholder: str = "搜索…", width: int = 18,
                 textvariable=None, on_change=None):
        self.theme = theme
        self.text_var = textvariable or tk.StringVar()
        self._font = tkfont.Font(font=theme.fonts["small"])
        px = theme.px
        self._box_h = max(px(32), self._font.metrics("linespace") + 2 * px(8))
        self._pad_l = px(12)
        self._pad_r = px(12)
        self._icon = px(14)
        self._gap = px(7)
        self._entry_x = self._pad_l + self._icon + self._gap
        self._box_w = max(px(128), self._entry_x + self._font.measure("0") * max(4, width) + self._pad_r)
        self._entry_h = min(self._box_h - px(6), self._font.metrics("linespace") + px(8))
        self._placeholder = placeholder
        self._empty = True
        self._focused = False
        super().__init__(parent, bg=parent_bg(parent), bd=0, highlightthickness=0,
                         width=self._box_w, height=self._box_h)
        self.entry = tk.Entry(
            self, textvariable=self.text_var, font=theme.fonts["small"],
            bg=Colors.FIELD_BG, fg=Colors.TEXT_PRIMARY, relief="flat", bd=0,
            highlightthickness=0, insertbackground=Colors.TEXT_PRIMARY, width=1,
        )
        self._entry_win = self.create_window(
            self._entry_x, self._box_h / 2.0, window=self.entry, anchor="w",
            width=max(10, self._box_w - self._entry_x - self._pad_r), height=self._entry_h,
        )
        self.bind("<Button-1>", lambda _e: self.entry.focus_set())
        self.bind("<Configure>", self._on_configure)
        self.entry.bind("<FocusIn>", self._on_focus_in)
        self.entry.bind("<FocusOut>", self._on_focus_out)
        self.text_var.trace_add("write", lambda *_a: self._sync())
        if on_change:
            self.text_var.trace_add("write", lambda *_a: on_change())
        self._draw()

    def _on_configure(self, event=None) -> None:
        w = max(1, int(self.winfo_width()))
        try:
            self.itemconfigure(self._entry_win,
                               width=max(10, w - self._entry_x - self._pad_r))
        except Exception:
            pass
        self._draw()

    def _redraw_bg_only(self) -> None:
        w = max(self._box_w if not self.winfo_ismapped() else int(self.winfo_width()), self._box_w)
        self.delete("deco")
        border = Colors.PRIMARY_SOFT_BORDER if self._focused else Colors.BORDER
        width = 2 if self._focused else 1
        draw_round_rect(self, 1, 1, w - 1, self._box_h - 1, (self._box_h - 2) / 2.0,
                        fill=Colors.FIELD_BG, outline=border, width=width,
                        tags=("deco",))
        draw_icon(self, "search", Colors.TEXT_MUTED, self._icon,
                  cx=self._pad_l + self._icon / 2.0, cy=self._box_h / 2.0,
                  stroke=1.5, tags=("deco",))
        try:
            self.tag_raise(self._entry_win)
        except Exception:
            pass
        if self._empty and self._placeholder:
            self.create_text(self._entry_x, self._box_h / 2.0, text=self._placeholder,
                             font=self._font, fill=Colors.TEXT_FAINT, anchor="w",
                             tags=("deco",))

    def _draw(self) -> None:
        self._redraw_bg_only()

    def _sync(self) -> None:
        empty = not self.text_var.get()
        if empty != self._empty:
            self._empty = empty
            self._redraw_bg_only()

    def _on_focus_in(self, _event=None) -> None:
        self._focused = True
        self._redraw_bg_only()

    def _on_focus_out(self, _event=None) -> None:
        self._focused = False
        self._redraw_bg_only()


# ── Treeview 表格封装 ───────────────────────────────────────────
class ScrollableTable(tk.Frame):
    """带横向 + 纵向滚动条的 Treeview 封装。"""

    def __init__(self, parent, theme, columns, headings, widths, *,
                 style: str = "Work.Treeview", selectmode: str = "extended",
                 height: int = 10, anchor=tk.W, stretch_cols=(), column_anchors=None,
                 show: str = "headings"):
        super().__init__(parent, bg=Colors.BG_CARD, bd=0, highlightthickness=0)
        self.theme = theme
        self.columns = tuple(columns)
        self.tree = ttk.Treeview(
            self, columns=self.columns, show=show, selectmode=selectmode,
            style=style, height=height,
        )
        anchors = column_anchors or {}
        for col, heading, width in zip(self.columns, headings, widths):
            self.tree.heading(col, text=heading, anchor=anchors.get(col, anchor))
            self.tree.column(
                col,
                width=theme.px(width),
                minwidth=theme.px(min(40, width)),
                anchor=anchors.get(col, anchor),
                stretch=col in stretch_cols,
            )
        self.vsb = ttk.Scrollbar(self, orient=tk.VERTICAL, command=self.tree.yview,
                                 style="Work.Vertical.TScrollbar")
        self.hsb = ttk.Scrollbar(self, orient=tk.HORIZONTAL, command=self.tree.xview,
                                 style="Work.Horizontal.TScrollbar")
        self.tree.configure(yscrollcommand=self.vsb.set, xscrollcommand=self.hsb.set)

        self.tree.grid(row=0, column=0, sticky="nsew")
        self.vsb.grid(row=0, column=1, sticky="ns")
        self.hsb.grid(row=1, column=0, sticky="ew")
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)

        self.empty_label = tk.Label(
            self, text="", font=theme.fonts["small"], fg=Colors.TEXT_MUTED,
            bg=Colors.BG_CARD, justify=tk.CENTER,
        )

    def set_empty_text(self, text: str) -> None:
        if text:
            self.empty_label.configure(text=text)
            self.empty_label.place(relx=0.5, rely=0.45, anchor=tk.CENTER)
            self.empty_label.lift()
        else:
            self.empty_label.place_forget()

    def clear(self) -> None:
        for iid in self.tree.get_children():
            self.tree.delete(iid)


# ── 小组件 ──────────────────────────────────────────────────────
def make_step_badge(parent, theme, number: int, *, active: bool = True) -> tk.Canvas:
    size = theme.px(26)
    canvas = tk.Canvas(parent, width=size, height=size, bg=parent_bg(parent),
                       highlightthickness=0, bd=0)
    if active:
        canvas.create_oval(0, 0, size - 1, size - 1, fill=Colors.PRIMARY,
                           outline=Colors.PRIMARY)
        canvas.create_text(size / 2, size / 2, text=str(number),
                           fill="#FFFFFF", font=theme.fonts["small_bold"])
    else:
        canvas.create_oval(0, 0, size - 1, size - 1, fill=Colors.BG_SUBTLE,
                           outline=Colors.BG_SUBTLE)
        canvas.create_text(size / 2, size / 2, text=str(number),
                           fill=Colors.TEXT_MUTED, font=theme.fonts["small_bold"])
    return canvas


def make_pill(parent, theme, text: str = "", *, bg: str = Colors.PRIMARY_SOFT,
              fg: str = Colors.PRIMARY_SOFT_FG, textvariable=None,
              font_key: str = "small_bold", padx: int = 8, pady: int = 3):
    return Pill(parent, theme, text, textvariable=textvariable, bg=bg, fg=fg,
                font_key=font_key, padx=padx, pady=pady)


def make_kbd(parent, theme, text: str):
    return Pill(parent, theme, text, bg=Colors.BG_SUBTLE, fg=Colors.TEXT_SECONDARY,
                font_key="small_bold", padx=9, pady=4)


def make_dot(parent, theme, color: str, size: int = 6) -> tk.Canvas:
    px = theme.px(size)
    canvas = tk.Canvas(parent, width=px, height=px, bg=parent_bg(parent),
                       highlightthickness=0, bd=0)
    canvas.create_oval(0, 0, px - 1, px - 1, fill=color, outline=color)
    return canvas


# ── 自绘弹出菜单 ────────────────────────────────────────────────
class StyledMenu(tk.Toplevel):
    """主题化弹出菜单：替代系统原生 tk.Menu 的老式外观。

    仅实现本项目需要的子集：``add_command`` / ``add_separator`` /
    ``add_section`` / ``delete`` / ``entryconfigure`` / ``show``。
    使用矩形取色与 hover 反馈，风格与 v4 卡片一致；支持方向键与 Esc。

    注意：弹层**不调用 grab_set**。Tk grab 会在系统层面捕获鼠标，导致弹层
    打开期间点击窗口标题栏（最小化 / 最大化 / 关闭）被吞掉。改为应用级
    ``bind_all("<Button-1>")`` 判断点击是否在菜单外，「点外部关闭」不再
    劫持窗口按钮；宿主窗口移动 / 缩放 / 最小化时自动收起弹层。
    """

    # 当前正在显示的弹层（同一时刻最多一个）
    _active: "StyledMenu | None" = None

    def __init__(self, master, theme, *, min_width: int = 190):
        super().__init__(master)
        self.theme = theme
        self._items: list[dict] = []
        self._rows: list[tk.Frame | None] = []
        self._selected = -1
        self._min_width = theme.px(min_width)
        self._visible = False
        self._ignore_global_click = False
        self._prev_focus = None
        self._host_top = None
        self._host_geom: tuple[int, int, int, int] | None = None
        self.withdraw()
        self.overrideredirect(True)
        # 圆角弹层：Windows 下用透明色抠出圆角；其它平台退回细边框方块
        self._menu_pad = theme.px(6)
        self._key_color = "#FE00FE"
        self._transparent = False
        self.configure(bg=Colors.BORDER)
        if sys.platform == "win32":
            try:
                self.configure(bg=self._key_color)
                self.attributes("-transparentcolor", self._key_color)
                self._transparent = True
            except Exception:
                self.configure(bg=Colors.BORDER)
                self._transparent = False
        canvas_bg = self._key_color if self._transparent else Colors.BORDER
        self._canvas = tk.Canvas(self, bg=canvas_bg, bd=0, highlightthickness=0,
                                 width=1, height=1)
        self._canvas.pack(fill=tk.BOTH, expand=True)
        self.body = tk.Frame(self._canvas, bg=Colors.BG_CARD, bd=0,
                             highlightthickness=0)
        self._body_win = self._canvas.create_window(
            0, 0, window=self.body, anchor="nw")
        self._menu_shape: tuple[int, int] | None = None

        self.bind("<Escape>", lambda _e: self.hide())
        self.bind("<Up>", lambda _e: self._move(-1))
        self.bind("<Down>", lambda _e: self._move(1))
        self.bind("<Return>", lambda _e: self._activate())
        self.bind("<ButtonPress>", self._on_press)

        # 外点关闭：全局监听 Tk 内任意点击（不抓取鼠标，不影响系统标题栏）
        self._ensure_global_click(master)
        # 宿主窗口移动 / 缩放 / 最小化时收起弹层，避免残留在屏幕最上层。
        # 监听只挂在宿主上一次性分发到当前活动菜单，避免每个菜单实例各绑一份
        # 导致销毁后回调与对象无法释放。
        try:
            # 宿主是 master 所在的顶层窗口（Toplevel.winfo_toplevel 会返回自身）
            top = master.winfo_toplevel()
            self._host_top = top
            StyledMenu._ensure_host_watch(top)
        except Exception:
            self._host_top = None

    @staticmethod
    def _ensure_host_watch(top) -> None:
        try:
            if getattr(top, "_styled_menu_host_bound", False):
                return
            top.bind("<Configure>", StyledMenu._dispatch_host_changed, add="+")
            top.bind("<Unmap>", StyledMenu._dispatch_host_changed, add="+")
            top._styled_menu_host_bound = True
        except Exception:
            pass

    @staticmethod
    def _dispatch_host_changed(event) -> None:
        menu = StyledMenu._active
        if menu is None or not getattr(menu, "_visible", False):
            return
        try:
            menu._on_host_changed(event)
        except Exception:
            pass

    @classmethod
    def dismiss_active(cls) -> bool:
        """收起当前打开的弹层；返回是否确实有关闭动作（供 Esc 优先关闭菜单）。"""
        menu = cls._active
        if menu is not None and getattr(menu, "_visible", False):
            try:
                menu.hide()
            except Exception:
                cls._active = None
            return True
        return False

    @staticmethod
    def _ensure_global_click(master) -> None:
        """每个 Tk 解释器只挂一次全局点击监听（避免多菜单 / DPI 重建重复叠加）。"""
        try:
            root = master.winfo_toplevel()
        except Exception:
            root = master
        try:
            if getattr(root, "_styled_menu_global_bound", False):
                return
            root.bind_all("<Button-1>", StyledMenu._dispatch_global_click, add="+")
            root._styled_menu_global_bound = True
        except Exception:
            pass

    @staticmethod
    def _dispatch_global_click(event) -> None:
        menu = StyledMenu._active
        if menu is None or not getattr(menu, "_visible", False):
            return
        try:
            menu._on_global_click(event)
        except Exception:
            pass

    # ── 兼容 tk.Menu 的填充接口 ─────────────────────────────────
    def add_command(self, *, label: str, command=None, state=tk.NORMAL) -> None:
        self._items.append({"type": "cmd", "label": label,
                            "command": command, "state": state})

    def add_separator(self) -> None:
        self._items.append({"type": "sep"})

    def add_section(self, text: str) -> None:
        self._items.append({"type": "section", "label": text})

    def delete(self, first, last=None) -> None:
        if first == 0 and (last is None or last == tk.END):
            self._items.clear()
        else:
            end = len(self._items) if last in (None, tk.END) else int(last) + 1
            self._items[int(first):end] = []

    def entryconfigure(self, index, *, state=None) -> None:
        try:
            item = self._items[int(index)]
        except (IndexError, ValueError, TypeError):
            return
        if state is not None:
            item["state"] = state
        if self._visible:
            self._render()
            self.update_idletasks()
            pad = self._menu_pad
            w = max(self._min_width, int(self.body.winfo_reqwidth()) + 2 * pad)
            h = int(self.body.winfo_reqheight()) + 2 * pad + 2
            self._shape_menu(w, h)

    # ── 渲染 ────────────────────────────────────────────────────
    def _shape_menu(self, w: int, h: int) -> None:
        """调整弹层尺寸并绘制圆角底板（body 内缩于圆角内部）。"""
        pad = self._menu_pad
        self._menu_shape = (w, h)
        try:
            self._canvas.configure(width=w, height=h)
            self._canvas.delete("card")
            # 底部微阴影 + 圆角白底
            draw_round_rect(self._canvas, 2, 3, w - 2, h - 1, self.theme.px(11),
                            fill=Colors.SHADOW, tags=("card",))
            draw_round_rect(self._canvas, 1, 1, w - 1, h - 3, self.theme.px(11),
                            fill=Colors.BG_CARD, outline=Colors.BORDER, width=1,
                            tags=("card",))
            self._canvas.coords(self._body_win, pad, pad)
            self._canvas.itemconfigure(self._body_win, width=max(1, w - 2 * pad),
                                       height=max(1, h - 2 * pad))
            self._canvas.tag_raise(self._body_win)
        except Exception:
            pass

    def _render(self) -> None:
        for child in list(self.body.winfo_children()):
            child.destroy()
        self._rows = []
        theme = self.theme
        for item in self._items:
            if item["type"] == "sep":
                line = tk.Frame(self.body, bg=Colors.BORDER_LIGHT, height=1,
                                bd=0, highlightthickness=0)
                line.pack(fill=tk.X, padx=theme.px(8), pady=theme.px(4))
                self._rows.append(None)
                continue
            if item["type"] == "section":
                tk.Label(
                    self.body, text=item["label"], font=theme.fonts["tiny"],
                    fg=Colors.TEXT_FAINT, bg=Colors.BG_CARD, anchor=tk.W,
                ).pack(fill=tk.X, padx=theme.px(14), pady=(theme.px(8), theme.px(2)))
                self._rows.append(None)
                continue
            enabled = item.get("state", tk.NORMAL) != tk.DISABLED
            row = tk.Frame(self.body, bg=Colors.BG_CARD, bd=0, highlightthickness=0,
                           cursor="hand2" if enabled else "arrow")
            row.pack(fill=tk.X, padx=theme.px(4), pady=theme.px(1))
            fg = Colors.TEXT_PRIMARY if enabled else Colors.DISABLED_FG
            lbl = tk.Label(
                row, text=item["label"], font=theme.fonts["small"],
                fg=fg, bg=Colors.BG_CARD, anchor=tk.W, justify=tk.LEFT,
            )
            lbl.pack(fill=tk.X, padx=theme.px(10), pady=theme.px(7))
            self._rows.append(row)
            if not enabled:
                continue
            for w in (row, lbl):
                w.bind("<Button-1>", lambda _e, i=item: self._run(i))
                w.bind("<Enter>", lambda _e, r=row: self._highlight(r))
                w.bind("<Leave>", lambda _e, r=row: self._unhighlight(r))
        self._selected = -1

    def _highlight(self, row) -> None:
        for child in row.winfo_children():
            try:
                child.configure(bg=Colors.BG_SUBTLE)
            except Exception:
                pass
        try:
            row.configure(bg=Colors.BG_SUBTLE)
        except Exception:
            pass

    def _unhighlight(self, row) -> None:
        for child in row.winfo_children():
            try:
                child.configure(bg=Colors.BG_CARD)
            except Exception:
                pass
        try:
            row.configure(bg=Colors.BG_CARD)
        except Exception:
            pass

    def _run(self, item) -> None:
        self.hide()
        cmd = item.get("command")
        if cmd:
            self.after(1, cmd)

    def _move(self, step: int) -> None:
        cmd_indices = [i for i, it in enumerate(self._items)
                       if it["type"] == "cmd" and it.get("state", tk.NORMAL) != tk.DISABLED]
        if not cmd_indices:
            return
        if self._selected not in cmd_indices:
            self._selected = cmd_indices[0]
        else:
            pos = cmd_indices.index(self._selected)
            self._selected = cmd_indices[(pos + step) % len(cmd_indices)]
        for i, row in enumerate(self._rows):
            if row is None:
                continue
            (self._highlight if i == self._selected else self._unhighlight)(row)

    def _activate(self) -> None:
        if 0 <= self._selected < len(self._items):
            self._run(self._items[self._selected])

    def _on_press(self, event) -> None:
        # 弹层内按下不关闭；点击菜单外由 _on_global_click 处理
        if self._is_inside(getattr(event, "widget", None)):
            return
        self.hide()

    def _is_inside(self, widget) -> bool:
        """事件目标控件是否位于本弹层窗口内。"""
        w = widget
        seen = 0
        while w is not None and seen < 64:
            if w is self:
                return True
            try:
                w = w.master
            except Exception:
                break
            seen += 1
        return False

    def _on_global_click(self, event) -> None:
        """应用内任意鼠标左键按下：点在弹层外则收起。"""
        if not self._visible:
            return
        if self._ignore_global_click:
            # 打开本菜单的那一次点击本身（菜单按钮的 <Button-1> 先于全局绑定触发）
            self._ignore_global_click = False
            return
        if self._is_inside(getattr(event, "widget", None)):
            return
        self.hide()

    def _clear_ignore_click(self) -> None:
        self._ignore_global_click = False

    def _on_host_changed(self, event) -> None:
        """宿主窗口移动 / 缩放 / 最小化时收起弹层。

        Windows 上窗口激活 / 置顶等也可能派发无几何变化的 <Configure>，
        因此只有几何真的变化或窗口不再可见时才收起，避免弹层被误关。
        """
        if not self._visible:
            return
        if getattr(event, "widget", None) is not self._host_top:
            return
        top = self._host_top
        try:
            mapped = bool(top.winfo_ismapped())
            now = (top.winfo_rootx(), top.winfo_rooty(),
                   top.winfo_width(), top.winfo_height())
        except Exception:
            self.hide()
            return
        if mapped and self._host_geom is not None and now == self._host_geom:
            return
        self.hide()

    def show(self, x: int, y: int) -> None:
        if self._visible:
            self.hide()
        if StyledMenu._active is not None and StyledMenu._active is not self:
            StyledMenu._active.hide()
        self._render()
        self.update_idletasks()
        pad = self._menu_pad
        w = max(self._min_width, int(self.body.winfo_reqwidth()) + 2 * pad)
        h = int(self.body.winfo_reqheight()) + 2 * pad + 2
        self._shape_menu(w, h)
        self.update_idletasks()
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        x = max(0, min(int(x), sw - w - 4))
        y = max(0, min(int(y), sh - h - 4))
        try:
            top = self._host_top
            if top is not None:
                self._host_geom = (top.winfo_rootx(), top.winfo_rooty(),
                                   top.winfo_width(), top.winfo_height())
        except Exception:
            self._host_geom = None
        self.geometry(f"{w}x{h}+{x}+{y}")
        self.deiconify()
        self.lift()
        try:
            self.attributes("-topmost", True)
        except Exception:
            pass
        self._visible = True
        StyledMenu._active = self
        # 记住打开前的键盘焦点，关闭时还回去（否则键盘用户关掉菜单就丢焦点）
        try:
            self._prev_focus = self._host_top.focus_get() if self._host_top else None
        except Exception:
            self._prev_focus = None
        # 让方向键 / Enter 直接作用到菜单（overrideredirect 弹层不会自动取得键盘焦点）
        try:
            self.focus_force()
        except Exception:
            pass
        # 打开菜单的这次点击会继续派发到全局 <Button-1> 监听，先忽略一次
        self._ignore_global_click = True
        try:
            self.after_idle(self._clear_ignore_click)
        except Exception:
            pass

    def tk_popup(self, x: int, y: int) -> None:
        self.show(x, y)

    def hide(self) -> None:
        if not self._visible:
            return
        self._visible = False
        self._ignore_global_click = False
        if StyledMenu._active is self:
            StyledMenu._active = None
        try:
            self.grab_release()
        except Exception:
            pass
        try:
            self.withdraw()
        except Exception:
            pass
        # 焦点还给打开菜单前的控件；没有记录或控件已销毁时退回宿主窗口本身，
        # 否则焦点会留在已 withdraw 的弹层上，键盘用户再也按不到任何东西。
        prev = getattr(self, "_prev_focus", None)
        self._prev_focus = None
        target = None
        if prev is not None:
            try:
                if prev.winfo_exists():
                    target = prev
            except Exception:
                target = None
        if target is None:
            try:
                if self._host_top is not None and self._host_top.winfo_exists():
                    target = self._host_top
            except Exception:
                target = None
        if target is not None:
            try:
                target.focus_set()
            except Exception:
                pass
            # 宿主窗口未映射 / 未激活时 focus_set 可能不生效；此时若焦点仍卡在
            # 已 withdraw 的弹层上，键盘就彻底失联，必须强制归还。
            try:
                if self.focus_get() is self:
                    target.focus_force()
            except Exception:
                pass

    def destroy(self) -> None:
        """销毁前先收起并清理活动引用，避免残留悬空的 _active。"""
        try:
            self.hide()
        except Exception:
            pass
        if StyledMenu._active is self:
            StyledMenu._active = None
        try:
            super().destroy()
        except Exception:
            pass

    def grab_release(self) -> None:
        try:
            super().grab_release()
        except Exception:
            pass
