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

from ..config import Colors, Components, Motion, Primitives
from . import debounce, shapes
from .animation import mix_color, tween
from .scrollbar import ScrollBar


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
        self._last_drawn: tuple | None = None   # 最近一次绘制的 (w,h,fill,border)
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
        self._redraw(w, h)          # 纯绘制：防抖；下面的布局回写保持同步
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
        """防抖调度入口（仅纯绘制）：几何守卫 + 尾沿 40ms 合并。

        与 body 各绑一份 <Configure>，一次内容变化会触发两次同尺寸事件：
        首次（或尺寸真的变了）才调度，同尺寸的二次事件被守卫直接消掉。
        布局回写（itemconfigure / configure(height)）不经过这里，保持同步。
        """
        if self._last_drawn is not None and \
                (w, h, self._fill, self._border) == self._last_drawn:
            return                          # 几何 / 颜色未变：重复重绘直接消掉
        if self._last_drawn is None:
            self._redraw_now()              # 首绘同步，避免首帧 40ms 空白
            return
        debounce.debounce(self, "redraw", Components.DEBOUNCE_PAINT_MS,
                          self._redraw_now)

    def _redraw_now(self) -> None:
        """同步绘制（首绘 / set_bg / set_border / 防抖到期），带几何守卫。"""
        debounce.cancel(self, "redraw")     # 清掉挂起项，防旧几何覆盖
        w = max(1, int(self.winfo_width()))
        h = max(1, int(self.winfo_height()))
        key = (w, h, self._fill, self._border)
        if key == self._last_drawn:
            return
        self.delete("bgshape")
        # delete 不释放 Python 侧 PhotoImage 强引用；卡片照片可达数 MB，
        # 必须在重画前丢弃旧引用，否则防抖重画会线性堆积内存。
        self._aa_imgs = []
        y2 = h - 1 - self._shadow
        if y2 <= 1 or w <= 2:
            self._corners.hide()
            self._last_drawn = key
            return
        r = min(self._radius, (w - 2) / 2.0, y2 / 2.0)
        # 背景（底色+阴影+卡面+描边）烘焙成一张矩形分层照片：窗口缩放时
        # Tk 对尺寸变化的 canvas 要全量重画条目，照片=内存直贴，矢量=逐帧
        # 重栅格化大圆角多边形——这是缩放卡顿的最大单项来源。
        # 圆角仍由四角补角画布（_corners，叠在 Body 之上）负责，无需照片参与。
        if self._shadow:
            draw_round_rect(self, 1, 1 + self._shadow, w - 1, h - 1, r,
                            fill=Colors.SHADOW, tags=("bgshape",))
        draw_round_rect(self, 1, 1, w - 1, y2, r,
                        fill=self._fill, outline=self._border, width=1,
                        tags=("bgshape",))
        self._corners.paint(1, 1, w - 1, y2, r, self._fill, self._border)
        self._last_drawn = key              # 画完才记录：失败可重画

    def set_border(self, color: str | None) -> None:
        self._border = color or Colors.BORDER
        self._redraw_now()                  # 状态切换同步生效，不等防抖

    def set_bg(self, color: str) -> None:
        self._fill = color
        self.configure(bg=self._parent_bg)
        try:
            self.body.configure(bg=color)
        except Exception:
            pass
        self._redraw_now()

    def destroy(self) -> None:
        # 撤掉挂起的防抖：回调命令登记在根窗口命令表上，根窗口随 on_close
        # 销毁会先删掉命令、而 after 定时器仍在排队——到期即向 stderr 刷
        # invalid command。控件销毁时主动 after_cancel 才是干净的收尾。
        debounce.cancel(self, "redraw")
        super().destroy()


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
        shapes.aa_clear(self)
        px = self.theme.px
        tw = self._font.measure(self._text) if self._text else 0
        w = max(1, tw + 2 * px(self._padx))
        h = max(1, self._font.metrics("linespace") + 2 * px(self._pady))
        self.configure(width=w, height=h)
        shapes.draw_pill(self, 0, 0, w, h, fill=self._bg,
                         bg=str(self.cget("bg")))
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
        shapes.aa_clear(self)
        try:
            w = int(self.cget("width"))
            h = int(self.cget("height"))
        except Exception:
            return
        px = self.theme.px
        x1, y1 = 1, (h - self._box) // 2 + 1
        box_w = self._box - 2
        center_y = y1 + box_w / 2.0
        checked = bool(self._var.get())
        disabled = str(self._state) == tk.DISABLED
        bg = str(self.cget("bg"))
        if checked:
            fill = Colors.PRIMARY if not disabled else Colors.TEXT_FAINT
            shapes.draw_rrect(self, x1, y1, box_w, box_w, px(5), fill=fill, bg=bg)
            draw_icon(self, "check", "#FFFFFF", self._box - px(8),
                      cx=x1 + box_w / 2.0, cy=center_y, stroke=2.0)
        else:
            fill = Colors.BG_CARD if not disabled else Colors.FIELD_BG
            edge = Colors.BORDER_STRONG if not disabled else Colors.BORDER
            # 描边与填充分两层叠绘，边缘都走超采样抗锯齿
            shapes.draw_rring(self, x1, y1, box_w, box_w, px(5),
                              thickness=1, fill=edge, bg=bg)
            inset = 1
            shapes.draw_rrect(self, x1 + inset, y1 + inset,
                              box_w - 2 * inset, box_w - 2 * inset,
                              max(1, px(5) - inset), fill=fill, bg=edge)
        if self._text:
            fg = Colors.TEXT_PRIMARY if not disabled else Colors.DISABLED_FG
            self.create_text(x1 + box_w + self._gap, h / 2.0, text=self._text,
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
        self._pressed = False
        self._pressed_t = 0.0          # 按下加深进度 0..1（<100ms 反馈，不位移）
        self._pressed_tween = None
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
        self.bind("<Button-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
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
            pt = min(1.0, max(0.0, self._pressed_t))
            if pt > 0.0:
                # 按下：颜色加深（稳定交互态，不改布局边界）
                fill = mix_color(fill, self.theme.darken(fill, 0.86), pt)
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

    def _on_press(self, _event=None) -> None:
        if self._enabled:
            self._pressed = True
            self._start_pressed_tween(1.0)
            self._on_click()

    def _on_release(self, _event=None) -> None:
        if self._pressed:
            self._pressed = False
            self._start_pressed_tween(0.0)

    def _start_pressed_tween(self, target: float) -> None:
        if self._pressed_tween is not None:
            try:
                self._pressed_tween.cancel()
            except Exception:
                pass
            self._pressed_tween = None
        start = self._pressed_t
        if abs(start - target) < 0.01 or not Motion.enabled():
            self._pressed_t = target
            self._pressed_tween = None
            self._draw()
            return

        def apply(t: float) -> None:
            self._pressed_t = start + (target - start) * t
            self._draw()

        def done() -> None:
            self._pressed_t = target
            self._pressed_tween = None
            self._draw()

        self._pressed_tween = tween(
            self, Primitives.DUR_PRESS, apply,
            easing=Primitives.EASE_IN_OUT, on_done=done,
        )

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
        self._track_h = theme.px(Components.SEGMENT_H)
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
        """重绘轨道 + 滑块（滑块几何由 _pill_x/_pill_w 驱动，动画逐帧更新）。"""
        shapes.aa_clear(self)
        px = self.theme.px
        h = self._track_h
        w = self._total_w
        shapes.draw_pill(self, 0, 0, w, h, fill=Colors.FIELD_BG,
                         bg=str(self.cget("bg")))
        # 分段跨度（布局期算好，绘制只读）
        x = px(4)
        self._tab_spans = []
        for key in self._order:
            tw = self._tab_widths.get(key, px(40))
            self._tab_spans.append((key, x, x + tw))
            x += tw
        # 白色滑块（超采样抗锯齿；动画期间按当前几何重绘）
        pill_x = getattr(self, "_pill_x", None)
        pill_w = getattr(self, "_pill_w", None)
        if pill_x is None or pill_w is None:
            span = self._span_of(self._selected)
            if span is not None:
                _, x1, x2 = span
                pill_x, pill_w = x1 + 1, (x2 - x1) - 2
            else:
                pill_x, pill_w = 0, 0
            self._pill_x, self._pill_w = pill_x, pill_w
        if pill_w > 0:
            pill_h = h - 2 * px(4)
            shapes.draw_pill(self, pill_x, px(4), pill_w, pill_h,
                             fill=Colors.BG_CARD, bg=Colors.FIELD_BG)
            # 细描边：叠加一层同几何描边环
            shapes.draw_rring(self, pill_x, px(4), pill_w, pill_h,
                              pill_h / 2.0, thickness=1,
                              fill=Colors.BORDER, bg=Colors.FIELD_BG)
        for key, x1, x2 in self._tab_spans:
            selected = key == self._selected
            fg = Colors.TEXT_PRIMARY if selected else Colors.TEXT_SECONDARY
            font = self._font_bold if selected else self._font
            self.create_text((x1 + x2) / 2.0, h / 2.0,
                             text=self._labels.get(key, ""),
                             font=font, fill=fg, anchor="center")

    def _span_of(self, key):
        if key is None:
            return None
        for k, x1, x2 in self._tab_spans:
            if k == key:
                return k, x1, x2
        return None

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
        if key not in self._labels or key == self._selected:
            if key in self._labels:
                self._selected = key
            return
        # 快速连点：取消进行中的滑动，直接以新目标重开（可中断，终态显式）
        if getattr(self, "_seg_tween", None) is not None:
            try:
                self._seg_tween.cancel()
            except Exception:
                pass
            self._seg_tween = None
        old_span = self._span_of(self._selected)
        self._selected = key
        new_span = self._span_of(key)
        if old_span is None or new_span is None:
            self._pill_x = self._pill_w = None
            self._draw()
            return
        x0 = old_span[1] + 1
        w0 = (old_span[2] - old_span[1]) - 2
        x1 = new_span[1] + 1
        w1 = (new_span[2] - new_span[1]) - 2
        def apply(t: float) -> None:
            self._pill_x = x0 + (x1 - x0) * t
            self._pill_w = w0 + (w1 - w0) * t
            self._draw()

        def done() -> None:
            self._pill_x, self._pill_w = float(x1), float(w1)
            self._seg_tween = None
            self._draw()

        from .animation import tween
        from ..config import Motion, Primitives
        self._pill_x, self._pill_w = float(x0), float(w0)
        if Motion.enabled():
            self._seg_tween = tween(
                self, Primitives.DUR_SEGMENT, apply,
                easing=Primitives.EASE_OUT, on_done=done,
            )
        else:
            done()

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
        self.vsb = ScrollBar(self, orient=tk.VERTICAL, command=self.canvas.yview,
                             theme=theme, bg=bg)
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

    def destroy(self) -> None:
        # 撤掉挂起的 scrollregion 合并（after_idle 命令登记在本控件上，
        # 销毁即删命令，残留的 idle 定时器到期会刷 invalid command）。
        if getattr(self, "_scroll_after", None) is not None:
            try:
                self.after_cancel(self._scroll_after)
            except Exception:
                pass
            self._scroll_after = None
        super().destroy()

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
        self._aa_imgs = []            # 释放旧背景照片引用（与 delete 同步）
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
        self.vsb = ScrollBar(self, orient=tk.VERTICAL, command=self.tree.yview,
                             theme=theme, bg=Colors.BG_CARD)
        self.hsb = ScrollBar(self, orient=tk.HORIZONTAL, command=self.tree.xview,
                             theme=theme, bg=Colors.BG_CARD)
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
    bg = parent_bg(parent)
    canvas = tk.Canvas(parent, width=size, height=size, bg=bg,
                       highlightthickness=0, bd=0)
    if active:
        shapes.draw_circle(canvas, size / 2.0, size / 2.0, size,
                           fill=Colors.PRIMARY, bg=bg)
        canvas.create_text(size / 2, size / 2, text=str(number),
                           fill="#FFFFFF", font=theme.fonts["small_bold"])
    else:
        shapes.draw_circle(canvas, size / 2.0, size / 2.0, size,
                           fill=Colors.BG_SUBTLE, bg=bg)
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
    bg = parent_bg(parent)
    canvas = tk.Canvas(parent, width=px, height=px, bg=bg,
                       highlightthickness=0, bd=0)
    shapes.draw_circle(canvas, px / 2.0, px / 2.0, px, fill=color, bg=bg)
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

    def __init__(self, master, theme, *, min_width: int = 190,
                 max_height: int | None = None, checked: str | None = None):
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
        # ── 以下为可选能力（默认关闭，普通菜单渲染路径与原先完全一致）──
        # max_height：弹层内容限高（像素），超出部分滚动查看；
        # checked：常驻选中标记的选项文案（✓ + PRIMARY_SOFT 行底）。
        self._max_height = int(max_height) if max_height else None
        self._checked_label = checked
        self._view_canvas: tk.Canvas | None = None   # 限高时的滚动视口
        self._rows_host: tk.Frame | None = None      # 行容器（位于视口内）
        self._rows_win = None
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
        """每个 Tk 解释器只挂一次全局点击监听（避免多菜单 / DPI 重建重复叠加）。

        守卫 key 必须是**解释器身份**（``master._root()``）而不是
        ``winfo_toplevel()``：``bind_all`` 挂的是应用级 ``all`` 标签，而对话框
        （Toplevel）里的 DropDown 会以自己的 toplevel 为 key 再注册一次 ——
        同一次点击里两个 handler 依次消费 ``_ignore_global_click``，
        第二个直接把刚打开的弹层关掉，整会话所有下拉/菜单都点不开。
        """
        try:
            root = master._root()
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
            if self._max_height:
                self._sync_viewport()
                self.update_idletasks()
            w, h = self._measure()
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
        # 限高模式：行放进 body 内的滚动视口；未限高直接 pack 进 body（原路径）
        container = self.body
        if self._max_height:
            self._ensure_viewport()
            container = self._rows_host
        for child in list(container.winfo_children()):
            child.destroy()
        self._rows = []
        theme = self.theme
        checked = self._checked_label
        for item in self._items:
            if item["type"] == "sep":
                line = tk.Frame(container, bg=Colors.BORDER_LIGHT, height=1,
                                bd=0, highlightthickness=0)
                line.pack(fill=tk.X, padx=theme.px(8), pady=theme.px(4))
                self._rows.append(None)
                continue
            if item["type"] == "section":
                tk.Label(
                    container, text=item["label"], font=theme.fonts["tiny"],
                    fg=Colors.TEXT_FAINT, bg=Colors.BG_CARD, anchor=tk.W,
                ).pack(fill=tk.X, padx=theme.px(14), pady=(theme.px(8), theme.px(2)))
                self._rows.append(None)
                continue
            enabled = item.get("state", tk.NORMAL) != tk.DISABLED
            # 选中态常驻标记：PRIMARY_SOFT 行底 + PRIMARY 墨绿 ✓ 前缀
            is_checked = (checked is not None and enabled
                          and item["label"] == checked)
            row_bg = Colors.PRIMARY_SOFT if is_checked else Colors.BG_CARD
            row = tk.Frame(container, bg=row_bg, bd=0, highlightthickness=0,
                           cursor="hand2" if enabled else "arrow")
            row.pack(fill=tk.X, padx=theme.px(4), pady=theme.px(1))
            if is_checked:
                row._drop_checked = True   # 悬停不覆盖选中底
                tk.Label(
                    row, text="✓", font=theme.fonts["small"],
                    fg=Colors.PRIMARY, bg=row_bg, anchor=tk.W,
                ).pack(side=tk.LEFT, padx=(theme.px(10), 0), pady=theme.px(7))
            fg = Colors.TEXT_PRIMARY if enabled else Colors.DISABLED_FG
            lbl = tk.Label(
                row, text=item["label"], font=theme.fonts["small"],
                fg=fg, bg=row_bg, anchor=tk.W, justify=tk.LEFT,
            )
            lbl.pack(fill=tk.X,
                     padx=(theme.px(4) if is_checked else theme.px(10), theme.px(10)),
                     pady=theme.px(7))
            self._rows.append(row)
            if not enabled:
                continue
            for w in (row, lbl):
                w.bind("<Button-1>", lambda _e, i=item: self._run(i))
                w.bind("<Enter>", lambda _e, r=row: self._highlight(r))
                w.bind("<Leave>", lambda _e, r=row: self._unhighlight(r))
        self._selected = -1
        if self._max_height:
            self._bind_wheel_recursive()

    # ── 限高滚动视口（opt-in，max_height=None 时完全不启用）────────
    def _ensure_viewport(self) -> None:
        """在 body 内建 Canvas + 行容器（ScrollFrame 同构的最小版）。"""
        if self._view_canvas is not None:
            return
        self._view_canvas = tk.Canvas(
            self.body, bg=Colors.BG_CARD, bd=0, highlightthickness=0,
            width=1, height=1,
        )
        self._view_canvas.pack(fill=tk.BOTH, expand=True)
        self._rows_host = tk.Frame(
            self._view_canvas, bg=Colors.BG_CARD, bd=0, highlightthickness=0,
        )
        self._rows_win = self._view_canvas.create_window(
            (0, 0), window=self._rows_host, anchor="nw")
        self._view_canvas.bind("<Configure>", self._on_view_configure)

    def _on_view_configure(self, event) -> None:
        """视口尺寸变化时同步行容器宽度与 scrollregion。"""
        if self._rows_host is None:
            return
        try:
            w = max(1, int(event.width))
            vis = max(1, int(event.height))
            req = int(self._rows_host.winfo_reqheight())
            self._view_canvas.itemconfigure(self._rows_win, width=w,
                                            height=max(1, req))
            self._view_canvas.configure(
                scrollregion=(0, 0, w, max(req, vis)))
        except Exception:
            pass

    def _sync_viewport(self) -> None:
        """按内容与限高设置视口高度（show / entryconfigure 渲染后调用）。"""
        if not self._max_height or self._view_canvas is None \
                or self._rows_host is None:
            return
        try:
            self.update_idletasks()
            cw = int(self._rows_host.winfo_reqwidth())
            ch = int(self._rows_host.winfo_reqheight())
            vis = min(ch, self._max_height)
            w = max(1, cw)
            self._view_canvas.configure(width=w, height=max(1, vis))
            self._view_canvas.itemconfigure(self._rows_win, width=w,
                                            height=max(1, ch))
            self._view_canvas.configure(scrollregion=(0, 0, w, max(1, ch)))
        except Exception:
            pass

    def _bind_wheel_recursive(self) -> None:
        """把滚轮绑到弹层子控件 + 自身（Windows 滚轮不冒泡）。

        长寿命控件（Toplevel / 画布 / 行容器）只绑**一次**：每次打开都
        ``add="+"`` 会让 handler 随打开次数线性叠加，一旦某个事件目标没有
        自己的绑定，滚轮就会 N 倍速。行控件每次渲染都重建，天然无叠加。
        ``on_wheel`` 运行时才取 ``self._view_canvas``，首个闭包可安全复用。
        """
        if self._view_canvas is None:
            return

        def on_wheel(event):
            try:
                view = getattr(self, "_view_canvas", None)
                if view is None:
                    return "break"
                steps = int(-event.delta / 120) or (
                    -1 if event.delta > 0 else 1)
                view.yview_scroll(steps, "units")
            except Exception:
                pass
            return "break"

        if not getattr(self, "_wheel_host_bound", False):
            hosts = (self, getattr(self, "_canvas", None),
                     getattr(self, "body", None), self._view_canvas,
                     getattr(self, "_rows_host", None))
            for host in hosts:
                if host is None:
                    continue
                try:
                    host.bind("<MouseWheel>", on_wheel, add="+")
                except Exception:
                    pass
            self._wheel_host_bound = True

        def walk(widget):
            for child in widget.winfo_children():
                try:
                    child.bind("<MouseWheel>", on_wheel, add="+")
                except Exception:
                    pass
                walk(child)
        rows_host = getattr(self, "_rows_host", None)
        try:
            walk(rows_host if rows_host is not None else self)
        except Exception:
            pass

    def _scroll_row_into_view(self, row) -> None:
        """把选中行滚入限高视口的可见区。"""
        if not self._max_height or self._view_canvas is None \
                or self._rows_host is None or row is None:
            return
        try:
            self.update_idletasks()
            total = int(self._rows_host.winfo_reqheight())
            if total < 1:
                return
            y = int(row.winfo_y())
            h = int(row.winfo_height())
            vis = int(self._view_canvas.winfo_height())
            frac0, frac1 = self._view_canvas.yview()
            top, bot = frac0 * total, frac1 * total
            if y < top + 1:
                self._view_canvas.yview_moveto(max(0, y) / total)
            elif y + h > bot - 1:
                self._view_canvas.yview_moveto(
                    max(0.0, (y + h - vis)) / total)
        except Exception:
            pass

    def _measure(self) -> tuple[int, int]:
        """渲染后测量弹层尺寸（限高模式从行容器取内容尺寸）。"""
        pad = self._menu_pad
        if self._max_height and self._rows_host is not None:
            cw = int(self._rows_host.winfo_reqwidth())
            ch = int(self._rows_host.winfo_reqheight())
            w = max(self._min_width, cw + 2 * pad)
            h = min(ch, self._max_height) + 2 * pad + 2
            return w, h
        w = max(self._min_width, int(self.body.winfo_reqwidth()) + 2 * pad)
        h = int(self.body.winfo_reqheight()) + 2 * pad + 2
        return w, h

    def _highlight(self, row) -> None:
        if getattr(row, "_drop_checked", False):
            return   # 选中行悬停不覆盖 PRIMARY_SOFT 底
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
        if getattr(row, "_drop_checked", False):
            return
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
        # 键盘移动后把选中行滚入限高视口
        if 0 <= self._selected < len(self._rows):
            self._scroll_row_into_view(self._rows[self._selected])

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
        if self._max_height:
            self._sync_viewport()
            self.update_idletasks()
        w, h = self._measure()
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
        # 打开时把选中项滚入视野（限高弹层；需在映射后取行坐标）
        if self._max_height and self._checked_label is not None:
            try:
                self.update_idletasks()
            except Exception:
                pass
            for i, item in enumerate(self._items):
                if item["type"] == "cmd" and item["label"] == self._checked_label:
                    if i < len(self._rows) and self._rows[i] is not None:
                        self._scroll_row_into_view(self._rows[i])
                    break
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


# ── 只读下拉选择器（替代 ttk.Combobox）──────────────────────────
class _DropDownList(StyledMenu):
    """DropDown 专用弹层。

    完整继承 StyledMenu 已验证的机制：overrideredirect + transparentcolor
    超采样圆角底板、绝不 grab_set（保护标题栏按钮与模态对话框的 grab）、
    bind_all 点外关闭、宿主 <Configure>/<Unmap> 几何变化收起、Esc / 方向键 /
    Return、同一时刻单一 ``_active``、show() 前记 ``_prev_focus`` / hide()
    焦点归还、``_run()`` 先 hide 再异步执行命令。

    在此之上只启用 StyledMenu 的 opt-in 能力（普通菜单默认关闭、渲染路径
    不变）：``max_height`` 限高 + 滚轮滚动，``checked`` 选中态常驻标记
    （✓ + PRIMARY_SOFT 行底，悬停不覆盖）。
    """

    def __init__(self, master, theme, *, min_width: int = 190,
                 max_height: int | None = None, checked: str | None = None):
        super().__init__(master, theme, min_width=min_width,
                         max_height=max_height, checked=checked)

    def set_checked(self, label: str | None) -> None:
        """更新选中标记（DropDown 每次打开弹层前调用）。"""
        self._checked_label = None if label is None else str(label)


class DropDown(tk.Canvas):
    """只读下拉选择器：圆角字段 + 当前值 + ▾ chevron（替代 ttk.Combobox）。

    * 与 FlatButton 同一套自绘风格：悬停 / 按下经 tween 平滑变色
      （DUR_COLOR / DUR_PRESS），``Motion.enabled()`` 为 False 时直接跳终态。
    * 弹层复用 StyledMenu 机制（见 :class:`_DropDownList`），限高 + 滚轮，
      选中项带 ✓ + PRIMARY_SOFT 高亮。
    * ``textvariable`` 双向同步：外部 ``var.set``（swap 按钮、preset 复位、
      测试注入）自动刷新显示且**不触发** command；用户在弹层选中时先
      ``var.set(value)`` 再 ``command(value)``，组件内部 set 带防重入标志。
    * ``width`` 为字符宽度（与 ttk.Combobox 一致：**文字区**宽度），按当前
      字体换算成固定请求宽度，保证同列多行宽度一致；chevron 在其外侧。
    """

    def __init__(self, master, theme, *, values=None, groups=None,
                 textvariable=None, initial=None, command=None, width=None,
                 font_key: str = "body", state: str = "readonly",
                 min_popup_width=None):
        self.theme = theme
        self._command = command
        self._state = str(state)
        self._font_key = font_key
        self._min_popup_width = int(min_popup_width) if min_popup_width else None
        # groups 优先于 values（分组选项：逐组 add_section + add_command）
        if groups:
            self._groups = [(str(name), [str(v) for v in items])
                            for name, items in groups]
            self._values = [v for _g, items in self._groups for v in items]
        else:
            self._groups = None
            self._values = [str(v) for v in (values or ())]
        self._var = textvariable
        self._value = ""
        init = "" if initial is None else str(initial)
        if self._var is not None:
            if not self._var.get() and init:
                self._var.set(init)
            self._value = self._var.get()
        else:
            self._value = init
        self._font = tkfont.Font(
            font=theme.fonts.get(font_key, theme.fonts["body"]))
        px = theme.px
        self._pad_l = px(Components.DROPDOWN_PAD_X)
        self._pad_r = px(8)
        self._icon_w = px(Components.DROPDOWN_ICON)
        self._gap = px(6)
        self._radius = px(Components.DROPDOWN_RADIUS)
        self._char_w = max(1, self._font.measure("0"))
        self._box_h = max(px(Components.INPUT_H),
                          self._font.metrics("linespace") + 2 * px(8))
        self._fixed_w = self._char_w * int(width) if width else 0
        self._field_w = 1
        self._ready = False
        self._hover = False
        self._hover_t = 0.0              # 悬停颜色过渡进度 0..1
        self._hover_tween = None
        self._pressed = False
        self._pressed_t = 0.0            # 按下加深进度 0..1
        self._pressed_tween = None
        self._focused = False
        self._menu: _DropDownList | None = None
        self._setting = False            # 防重入：内部 set 期间 trace 不回灌
        self._trace_name = None
        super().__init__(master, bg=parent_bg(master), bd=0,
                         highlightthickness=0, width=1, height=1,
                         cursor="arrow" if str(state) == tk.DISABLED else "hand2",
                         takefocus=1)
        if self._var is not None:
            try:
                self._trace_name = self._var.trace_add("write",
                                                       self._on_var_write)
            except Exception:
                self._trace_name = None
        self._measure_width()
        self._ready = True
        self._draw()
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Return>", self._open)
        self.bind("<space>", self._open)
        self.bind("<FocusIn>", self._on_focus_in)
        self.bind("<FocusOut>", self._on_focus_out)

    # ── 值与变量同步 ────────────────────────────────────────────
    @property
    def _enabled(self) -> bool:
        return str(self._state) != tk.DISABLED

    def get(self) -> str:
        """当前值（与 ttk.Combobox.get() 语义一致，读 textvariable）。"""
        if self._var is not None:
            try:
                return self._var.get()
            except Exception:
                return self._value
        return self._value

    def set(self, value, notify: bool = False) -> None:
        """写入当前值；notify=True 时随后触发 command（用户选中路径）。"""
        value = "" if value is None else str(value)
        self._setting = True
        try:
            if self._var is not None:
                self._var.set(value)
            self._value = value
        finally:
            self._setting = False
        if self._ready:
            self._measure_width()
            self._draw()
        if notify and self._command is not None:
            try:
                self._command(value)
            except Exception:
                pass

    def _on_var_write(self, *_args) -> None:
        """textvariable 外部写入（swap / preset 复位 / 测试）→ 只刷新显示。

        绝不触发 command：preset 选中后把 var 复位为占位符不会形成回环。
        """
        if self._setting:
            return
        try:
            if not self.winfo_exists():
                return
        except Exception:
            return
        try:
            self._value = self._var.get()
        except Exception:
            return
        if self._ready:
            self._measure_width()
            self._draw()

    def _pick(self, value: str) -> None:
        """弹层点选：先 var.set（防重入）再 command。"""
        self.set(str(value), notify=True)

    # ── 尺寸与绘制 ──────────────────────────────────────────────
    def _measure_width(self) -> None:
        px = self.theme.px
        self._char_w = max(1, self._font.measure("0"))
        if self._fixed_w > 0:
            # ttk.Combobox width 语义：width 是**文字区**的字符宽（entry 宽），
            # chevron 与内外留白在其外侧；这样与原生下拉的截断行为一致
            w = (self._fixed_w + self._pad_l + self._gap
                 + self._icon_w + self._pad_r)
        else:
            text = self.get()
            tw = self._font.measure(text) if text else 0
            w = self._pad_l + tw + self._gap + self._icon_w + self._pad_r
        self._box_h = max(px(Components.INPUT_H),
                          self._font.metrics("linespace") + 2 * px(8))
        self._field_w = max(1, int(round(w)))
        super().configure(width=self._field_w, height=self._box_h)

    def _truncate(self, text: str, avail: int) -> str:
        """按可用宽度截断文本（超出加省略号）。"""
        if not text or avail <= 0:
            return text
        if self._font.measure(text) <= avail:
            return text
        ell = "…"
        while text and self._font.measure(text + ell) > avail:
            text = text[:-1]
        return (text + ell) if text else ""

    def _draw(self) -> None:
        shapes.aa_clear(self)
        # 像素尺寸由 _measure_width 维护（cget("width") 返回字符宽度语义）
        w = max(1, int(getattr(self, "_field_w", 1)))
        h = max(1, int(getattr(self, "_box_h", 1)))
        bg = str(tk.Canvas.cget(self, "bg"))
        disabled = not self._enabled
        if disabled:
            fill = Colors.BG_SUBTLE
            edge = Colors.BORDER
            fg = Colors.TEXT_FAINT
            icon_color = Colors.TEXT_FAINT
        else:
            t = min(1.0, max(0.0, self._hover_t))
            fill = mix_color(Colors.FIELD_BG, Colors.BG_HOVER, t)
            pt = min(1.0, max(0.0, self._pressed_t))
            if pt > 0.0:
                # 按下：颜色加深（稳定交互态，不改布局边界）
                fill = mix_color(fill, self.theme.darken(fill, 0.92), pt)
            edge = mix_color(Colors.BORDER, Colors.BORDER_STRONG, t)
            fg = Colors.TEXT_PRIMARY
            icon_color = Colors.TEXT_SECONDARY
        r = min(self._radius, (h - 2) / 2.0, (w - 2) / 2.0)
        # 描边与填充分两层叠绘（与 CheckBox 同一模式，边缘超采样抗锯齿）
        if w >= 4 and h >= 4:
            shapes.draw_rring(self, 1, 1, w - 2, h - 2, r,
                              thickness=1, fill=edge, bg=bg)
            shapes.draw_rrect(self, 2, 2, w - 4, h - 4, max(1.0, r - 1),
                              fill=fill, bg=edge)
        # 当前值（固定宽度字段内超宽截断）
        avail = w - self._pad_l - self._gap - self._icon_w - self._pad_r
        text = self._truncate(self.get() or "", avail)
        if text:
            self.create_text(self._pad_l, h / 2.0, text=text, font=self._font,
                             fill=fg, anchor="w")
        # ▾ chevron（复用 widgets 既有图标路径）
        draw_icon(self, "chevron_down", icon_color, self._icon_w,
                  cx=w - self._pad_r - self._icon_w / 2.0, cy=h / 2.0,
                  stroke=1.6)
        # 聚焦环（与 FlatButton 一致的主色细环）
        if self._focused and not disabled and w >= 8 and h >= 8:
            off = Components.FOCUS_RING_OFFSET
            shapes.draw_rring(self, off, off, w - 2 * off, h - 2 * off,
                              max(1.0, r - off),
                              thickness=Components.FOCUS_RING_WIDTH,
                              fill=Colors.PRIMARY_SOFT_BORDER, bg=fill)

    # ── 悬停 / 按下动效 ─────────────────────────────────────────
    def _on_enter(self, _event=None) -> None:
        if self._enabled:
            self._hover = True
            self._start_hover_tween(1.0)

    def _on_leave(self, _event=None) -> None:
        self._hover = False
        self._start_hover_tween(0.0)
        if self._pressed:
            self._pressed = False
            self._start_pressed_tween(0.0)

    def _on_press(self, _event=None) -> None:
        if not self._enabled:
            return
        self._pressed = True
        self._start_pressed_tween(1.0)
        self._open()

    def _on_release(self, _event=None) -> None:
        if self._pressed:
            self._pressed = False
            self._start_pressed_tween(0.0)

    def _on_focus_in(self, _event=None) -> None:
        self._focused = True
        self._draw()

    def _on_focus_out(self, _event=None) -> None:
        self._focused = False
        self._draw()

    def _start_hover_tween(self, target: float) -> None:
        """把悬停进度平滑推向 target（DUR_COLOR，Motion 关闭时直跳终态）。"""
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

        def apply(t: float) -> None:
            self._hover_t = start + (target - start) * t
            self._draw()

        def done() -> None:
            self._hover_t = target
            self._hover_tween = None
            self._draw()

        try:
            self._hover_tween = tween(
                self, Primitives.DUR_COLOR, apply,
                easing=Primitives.EASE_OUT, on_done=done,
            )
        except Exception:
            self._hover_t = target
            self._hover_tween = None
            self._draw()

    def _start_pressed_tween(self, target: float) -> None:
        """按下加深进度（DUR_PRESS，不改布局边界）。"""
        if self._pressed_tween is not None:
            try:
                self._pressed_tween.cancel()
            except Exception:
                pass
            self._pressed_tween = None
        start = self._pressed_t
        if abs(start - target) < 0.01:
            self._pressed_t = target
            self._draw()
            return

        def apply(t: float) -> None:
            self._pressed_t = start + (target - start) * t
            self._draw()

        def done() -> None:
            self._pressed_t = target
            self._pressed_tween = None
            self._draw()

        try:
            self._pressed_tween = tween(
                self, Primitives.DUR_PRESS, apply,
                easing=Primitives.EASE_IN_OUT, on_done=done,
            )
        except Exception:
            self._pressed_t = target
            self._pressed_tween = None
            self._draw()

    # ── 弹层 ────────────────────────────────────────────────────
    def _popup_max_height(self) -> int:
        """限高：屏幕可用高 × 比例 与 12 行行高 取小（DPI 变化后重建时重算）。"""
        px = self.theme.px
        try:
            screen_h = int(self.winfo_toplevel().winfo_screenheight())
        except Exception:
            screen_h = 768
        small = tkfont.Font(font=self.theme.fonts["small"])
        row_h = small.metrics("linespace") + 2 * px(7) + 2 * px(1)
        cap = int(screen_h * Components.DROPDOWN_POPUP_SCREEN_RATIO)
        rows_cap = row_h * Components.DROPDOWN_POPUP_MAX_ROWS
        return max(row_h, min(cap, rows_cap))

    def _mk_cmd(self, value: str):
        return lambda v=value: self._pick(v)

    def _open(self, _event=None) -> None:
        """点击字段 → 弹层在字段正下方左对齐展开（再次点击收起）。"""
        if not self._enabled:
            return
        if self._menu is not None and self._menu._visible:
            self._menu.hide()
            return
        if self._menu is None:
            scale = max(0.01, float(getattr(self.theme, "scale", 1.0) or 1.0))
            field_logical = max(1, int(round(self._field_w / scale)))
            self._menu = _DropDownList(
                self, self.theme,
                min_width=max(field_logical, self._min_popup_width or 0),
                max_height=self._popup_max_height(),
            )
        # 字段宽度可能被 configure 改过：每次打开前刷新弹层最小宽度
        try:
            scale = max(0.01, float(getattr(self.theme, "scale", 1.0) or 1.0))
            self._menu._min_width = self.theme.px(
                max(1, int(round(self._field_w / scale)),
                    self._min_popup_width or 0))
        except Exception:
            pass
        self._menu.delete(0, tk.END)
        self._menu.set_checked(self.get())
        if self._groups:
            for name, items in self._groups:
                self._menu.add_section(name)
                for v in items:
                    self._menu.add_command(label=v, command=self._mk_cmd(v))
        else:
            for v in self._values:
                self._menu.add_command(label=v, command=self._mk_cmd(v))
        # 字段正下方左对齐；x/y 越界钳制由 show() 现有逻辑处理
        self._menu.show(self.winfo_rootx(),
                        self.winfo_rooty() + self.winfo_height())

    # ── configure / cget（兼容 ttk.Combobox 常用项）──────────────
    def configure(self, cnf=None, **kw):
        if not getattr(self, "_ready", False):
            return super().configure(cnf, **kw)
        if isinstance(cnf, dict):
            kw = {**cnf, **kw}
        elif cnf is not None:
            return super().configure(cnf)
        dirty = False
        if "state" in kw:
            self._state = str(kw.pop("state"))
            super().configure(
                cursor="hand2" if self._enabled else "arrow")
            dirty = True
        if "values" in kw:
            vals = kw.pop("values")
            self._groups = None
            self._values = [str(v) for v in (vals or ())]
        if "textvariable" in kw:
            if self._var is not None and self._trace_name:
                try:
                    self._var.trace_remove("write", self._trace_name)
                except Exception:
                    pass
            self._var = kw.pop("textvariable")
            self._trace_name = None
            if self._var is not None:
                try:
                    self._trace_name = self._var.trace_add(
                        "write", self._on_var_write)
                except Exception:
                    self._trace_name = None
                try:
                    self._value = self._var.get()
                except Exception:
                    pass
            dirty = True
        if "font" in kw:
            spec = kw.pop("font")
            self._font = tkfont.Font(font=spec)
            dirty = True
        if "width" in kw:
            wchars = kw.pop("width")
            self._fixed_w = (max(1, self._font.measure("0")) * int(wchars)
                             if wchars else 0)
            dirty = True
        if dirty:
            self._measure_width()
            self._draw()
        if kw:
            return super().configure(**kw)

    config = configure

    def cget(self, key):
        if key == "state":
            return self._state
        if key == "values":
            return list(self._values)
        if key == "textvariable":
            return self._var
        if key == "font":
            return self._font
        if key == "width":
            if self._fixed_w and self._char_w:
                return int(round(self._fixed_w / self._char_w))
            return 0
        return super().cget(key)

    def destroy(self) -> None:
        if self._menu is not None:
            try:
                self._menu.destroy()
            except Exception:
                pass
            self._menu = None
        if self._var is not None and self._trace_name:
            try:
                self._var.trace_remove("write", self._trace_name)
            except Exception:
                pass
            self._trace_name = None
        super().destroy()
