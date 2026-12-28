# -*- coding: utf-8 -*-
"""圆角表面容器：卡片（RoundedBox / Card）与可悬停行（HoverRow）。"""

from __future__ import annotations

import tkinter as tk

from ...config import Colors, Components, Primitives
from .. import debounce
from ._base import _RoundCornerSet, draw_round_rect, parent_bg

class RoundedBox(tk.Canvas):
    """圆角面板：白色主体 + 细描边 + 底部微阴影；内容放在 ``box.body``。

    ``auto_height=True`` 时高度随内容自适应（用于横向卡片，如步骤卡、工具栏）；
    ``auto_height=False`` 时填满父容器分配的高度（用于可扩展的审核卡 / 预览卡）。
    """

    def __init__(self, parent, theme, *, bg=None, border=None,
                 radius=Components.CARD_RADIUS, shadow=True, auto_height=True,
                 pad=1, width=None):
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

    def __init__(self, parent, theme, *, bg=None, border=None,
                 radius=Components.CARD_RADIUS, shadow=True, auto_height=True,
                 border_width=1):
        super().__init__(parent, theme, bg=bg, border=border, radius=radius,
                         shadow=shadow, auto_height=auto_height,
                         pad=max(0, int(border_width)))


class HoverRow(tk.Canvas):
    """圆角悬停行容器：常态透明（显示父容器底色），悬停时出现圆角底块。

    内容放在 ``row.body``。子控件底色需由调用方设为 ``row.bg_color``；
    因为子控件都留了内边距、落在圆角矩形的内部，不会盖住圆角。
    """

    def __init__(self, parent, theme, *, bg: str = Colors.BG_SIDEBAR,
                 hover_bg: str = Colors.BG_HOVER, radius: int = Primitives.RADIUS_MD,
                 pad: int = 2):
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
