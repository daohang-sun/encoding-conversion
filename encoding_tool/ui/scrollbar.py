# -*- coding: utf-8 -*-
"""Win11 风格滚动条：细圆角滑块、无箭头、悬停加深、拖动跟随、闲置淡出。

与 ``ttk.Scrollbar`` API 兼容（``set(first, last)`` + ``command=``），
可直接替换现有 grid/pack 槽位：

* 内容无需滚动时**不画滑块**（占位保留，避免布局抖动）；
* 滚动 / 悬停时滑块淡入（透明度用「与底色插值」模拟，Tk 无逐控件 alpha）；
* 停止滚动 1.2s 后自动淡出（``Components.SCROLLBAR_FADE_IDLE``）；
* 拖动滑块 = ``command("moveto", frac)``，点轨道翻页 = ``command("scroll", …)``。
"""

from __future__ import annotations

import tkinter as tk

from ..config import Colors, Components, Motion, Primitives
from . import debounce, shapes
from .animation import mix_color, tween


class ScrollBar(tk.Canvas):
    """主题化滚动条（替代 ttk.Scrollbar）。"""

    def __init__(self, parent, *, orient: str = tk.VERTICAL, command=None,
                 theme=None, bg: str | None = None):
        self.theme = theme
        self._orient = orient
        self._command = command
        px = (theme.px if theme is not None else (lambda v: int(v)))
        self._px = px
        self._hit = px(Components.SCROLLBAR_HIT)
        self._thumb_w = px(Components.SCROLLBAR_THUMB_W)
        self._thumb_min = px(Components.SCROLLBAR_THUMB_MIN)
        self._bg = bg or str(parent.cget("bg"))
        self._first = 0.0
        self._last = 1.0
        self._hover = False
        self._dragging = False
        self._visible_t = 1.0          # 滑块可见度 0..1（颜色插值模拟淡入淡出）
        self._fade_tween = None
        self._idle_after = None
        size_kw = {"width": self._hit} if orient == tk.VERTICAL else {"height": self._hit}
        super().__init__(parent, bg=self._bg, highlightthickness=0, bd=0,
                         **size_kw)
        self.bind("<Configure>", self._on_configure)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<ButtonRelease-1>", self._on_release)
        self._draw()

    # ── 供 yscrollcommand / xscrollcommand 调用 ────────────────
    def set(self, first, last) -> None:
        try:
            first_f = float(first)
            last_f = float(last)
        except (TypeError, ValueError):
            return
        changed = (abs(first_f - self._first) > 1e-6
                   or abs(last_f - self._last) > 1e-6)
        self._first, self._last = first_f, last_f
        if changed:
            self._show(scrolling=True)
        self._draw()

    # ── 可见度状态机 ───────────────────────────────────────────
    def _content_needs_scroll(self) -> bool:
        return (self._last - self._first) < 0.999

    def _show(self, *, scrolling: bool = False) -> None:
        """滑块淡入；scrolling=True 时重置闲置淡出计时。"""
        self._cancel_idle()
        if not self._content_needs_scroll():
            return
        self._fade_to(1.0, Primitives.DUR_OPACITY)
        if scrolling:
            try:
                self._idle_after = self.after(
                    int(Components.SCROLLBAR_FADE_IDLE * 1000), self._idleFade,
                )
            except Exception:
                self._idle_after = None

    def _idleFade(self) -> None:
        self._idle_after = None
        if not self._hover and not self._dragging:
            # 专用列布局：闲置淡到 35% 保留轮廓（全透明会让用户找不到滚动条）
            self._fade_to(0.35, 0.30)

    def _cancel_idle(self) -> None:
        if self._idle_after is not None:
            try:
                self.after_cancel(self._idle_after)
            except Exception:
                pass
            self._idle_after = None

    def _fade_to(self, target: float, duration: float) -> None:
        if self._fade_tween is not None:
            try:
                self._fade_tween.cancel()
            except Exception:
                pass
            self._fade_tween = None
        start = self._visible_t
        if abs(start - target) < 0.01 or not Motion.enabled():
            self._visible_t = target
            self._draw()
            return

        def apply(t: float) -> None:
            self._visible_t = start + (target - start) * t
            self._draw()

        def done() -> None:
            self._visible_t = target
            self._fade_tween = None
            self._draw()

        self._fade_tween = tween(self, duration, apply,
                                 easing=Primitives.EASE_IN_OUT, on_done=done)

    # ── 几何 ───────────────────────────────────────────────────
    @staticmethod
    def _snap(value: float, snap: int) -> int:
        """几何取桶到 snap 像素倍数（缩放期把 AA 缓存键从每 1px 压到每 snap px）。"""
        return int(round(value / snap)) * snap

    def _thumb_geometry(self) -> tuple[float, float, float, float] | None:
        """返回 (x1, y1, x2, y2)；无需滚动或不可见时返回 None。

        y / x 与滑块长度按 ``Components.SCROLLBAR_THUMB_SNAP`` 取桶：
        滑块浮在轨道上，±2px 位移与长度肉眼不可辨，却能把连续变化的
        AA 缓存键多样性各压一个量级（配合 shapes 扫描线渲染）。取桶后
        仍钳制在 [0, track-thumb] 且不低于 thumb_min。
        """
        if not self._content_needs_scroll() or self._visible_t <= 0.02:
            return None
        try:
            w = self.winfo_width()
            h = self.winfo_height()
        except Exception:
            return None
        if w <= 2 or h <= 2:
            return None
        snap = max(1, int(Components.SCROLLBAR_THUMB_SNAP))
        if self._orient == tk.VERTICAL:
            track = h
            frac = self._last - self._first
            thumb = max(self._thumb_min, self._snap(int(track * frac), snap))
            y = int((track - thumb) * self._first / max(1e-6, 1.0 - frac)) \
                if frac < 1.0 else 0
            y = max(0, min(track - thumb, self._snap(y, snap)))
            x1 = (w - self._thumb_w) / 2.0
            return x1, float(y), x1 + self._thumb_w, float(y + thumb)
        track = w
        frac = self._last - self._first
        thumb = max(self._thumb_min, self._snap(int(track * frac), snap))
        x = max(0, min(track - thumb,
                       int((track - thumb) * self._first / max(1e-6, 1.0 - frac))))
        x = self._snap(x, snap)
        y1 = (h - self._thumb_w) / 2.0
        return float(x), y1, float(x + thumb), y1 + self._thumb_w

    def _thumb_color(self) -> str:
        if self._dragging:
            base = Components.SCROLLBAR_THUMB_DRAG
        elif self._hover:
            base = Components.SCROLLBAR_THUMB_HOVER
        else:
            base = Components.SCROLLBAR_THUMB
        if self._visible_t >= 0.999:
            return base
        # 可见度量化到 16 级再混合：淡入 tween 逐帧的新颜色键从 9 帧收敛到 ≤5
        levels = max(2, int(Components.SCROLLBAR_FADE_LEVELS))
        t = round(max(0.0, self._visible_t) * levels) / levels
        return mix_color(self._bg, base, t)

    def _draw(self) -> None:
        """同步绘制（set / hover / 拖动 / 淡入帧都走这里）。

        先清掉挂起的 Configure 防抖，避免随后再画一遍同样的内容。
        """
        debounce.cancel(self, "draw")
        shapes.aa_clear(self)
        geo = self._thumb_geometry()
        if geo is None:
            return
        x1, y1, x2, y2 = geo
        shapes.draw_pill(self, x1, y1, x2 - x1, y2 - y1,
                         fill=self._thumb_color(), bg=self._bg)

    def _on_configure(self, _event=None) -> None:
        # Configure 是缩放期唯一连续变化源（滑块高 = track×frac 每 1px 变），
        # 尾沿防抖 40ms 合并成一次绘制；最后一次 Configure 后必有一次最终绘制。
        # set() / hover / 拖动等交互路径仍走同步 _draw()，不受防抖影响。
        debounce.debounce(self, "draw", Components.DEBOUNCE_PAINT_MS, self._draw)

    def destroy(self) -> None:
        # 销毁前撤掉闲置淡出定时器：after 挂在 widget 上时，命令表随销毁删除，
        # 残留定时器到期会向 stderr 刷 invalid command（历史噪音源）。
        self._cancel_idle()
        if self._fade_tween is not None:
            try:
                self._fade_tween.cancel()
            except Exception:
                pass
            self._fade_tween = None
        debounce.cancel(self, "draw")
        super().destroy()

    # ── 交互 ───────────────────────────────────────────────────
    def _on_enter(self, _event=None) -> None:
        self._hover = True
        self._cancel_idle()
        if self._content_needs_scroll():
            self._fade_to(1.0, Primitives.DUR_OPACITY)
        else:
            self._draw()

    def _on_leave(self, _event=None) -> None:
        self._hover = False
        if not self._dragging and self._content_needs_scroll() \
                and self._idle_after is None:
            self._fade_to(0.35, 0.30)
        else:
            self._draw()

    def _frac_at(self, pos: int) -> float:
        """把轨道坐标换算成内容比例（点轨道跳页用）。"""
        try:
            size = self.winfo_height() if self._orient == tk.VERTICAL \
                else self.winfo_width()
        except Exception:
            return 0.0
        if size <= 0:
            return 0.0
        return max(0.0, min(1.0, pos / size))

    def _on_press(self, event) -> None:
        if not self._content_needs_scroll():
            return
        geo = self._thumb_geometry()
        if geo is None:
            return
        x1, y1, x2, y2 = geo
        if self._orient == tk.VERTICAL:
            inside = y1 <= event.y <= y2
            pos = event.y
        else:
            inside = x1 <= event.x <= x2
            pos = event.x
        if inside:
            self._dragging = True
            self._drag_offset = pos - (y1 if self._orient == tk.VERTICAL else x1)
            self._draw()
            return
        # 点轨道：向点击方向翻一页
        if self._command is not None:
            geo_mid = (y1 + y2) / 2.0 if self._orient == tk.VERTICAL \
                else (x1 + x2) / 2.0
            direction = 1 if pos > geo_mid else -1
            try:
                self._command("scroll", direction, "pages")
            except Exception:
                pass
        self._show(scrolling=True)

    def _on_drag(self, event) -> None:
        if not self._dragging or self._command is None:
            return
        try:
            size = self.winfo_height() if self._orient == tk.VERTICAL \
                else self.winfo_width()
        except Exception:
            return
        geo = self._thumb_geometry()
        if geo is None or size <= 0:
            return
        x1, y1, x2, y2 = geo
        thumb = (y2 - y1) if self._orient == tk.VERTICAL else (x2 - x1)
        pos = event.y if self._orient == tk.VERTICAL else event.x
        track = size - thumb
        if track <= 0:
            return
        frac = (pos - self._drag_offset) / track
        frac = max(0.0, min(1.0, frac))
        try:
            self._command("moveto", frac)
        except Exception:
            pass

    def _on_release(self, _event=None) -> None:
        if self._dragging:
            self._dragging = False
            self._draw()
            self._show(scrolling=True)
