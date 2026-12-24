# -*- coding: utf-8 -*-
"""右下角轻提示（Toast）：成功/失败/提示，可附带一个动作（如「撤销」）。

入场自下方滑入并轻微回弹（ease_out_back），退场向下滑出；
所有动画句柄随控件销毁自动作废，重复 show 会先收起上一条。
"""

from __future__ import annotations

import tkinter as tk

from ..config import Colors
from .animation import tween
from .widgets import RoundedBox

_KINDS = {
    "success": (Colors.SUCCESS_BG, Colors.SUCCESS_BORDER, Colors.SUCCESS),
    "error": (Colors.DANGER_BG, Colors.DANGER_BORDER, Colors.DANGER),
    "warning": (Colors.WARNING_BG, Colors.WARNING_BORDER, Colors.WARNING),
    "info": (Colors.BG_CARD, Colors.BORDER, Colors.TEXT_PRIMARY),
}


class Toast:
    def __init__(self, root: tk.Tk, theme):
        self.root = root
        self.theme = theme
        self._frame: tk.Frame | None = None
        self._after_id = None
        self._tween = None

    def show(self, text: str, *, kind: str = "info", action_label: str | None = None,
             action=None, duration: int = 4500) -> None:
        self.hide(animate=False)
        theme = self.theme
        bg, border, fg = _KINDS.get(kind, _KINDS["info"])
        outer = RoundedBox(
            self.root, theme, bg=bg, border=border, radius=12, shadow=True,
            auto_height=True, pad=1,
        )
        inner = outer.body
        inner.configure(bg=bg)

        tk.Label(
            inner, text=text, font=theme.fonts["small"], fg=fg, bg=bg,
            justify=tk.LEFT, wraplength=theme.px(440),
        ).pack(side=tk.LEFT, padx=(theme.px(14), theme.px(8)), pady=theme.px(10))

        close = tk.Label(inner, text="×", font=theme.fonts["small_bold"], fg=fg, bg=bg,
                         cursor="hand2", padx=theme.px(8))
        close.pack(side=tk.RIGHT)
        close.bind("<Button-1>", lambda _e: self.hide())

        if action_label and action is not None:
            act = tk.Label(
                inner, text=action_label, font=theme.fonts["small_bold"],
                fg=Colors.PRIMARY_SOFT_FG, bg=bg, cursor="hand2",
                padx=theme.px(8), pady=theme.px(2),
            )
            act.pack(side=tk.RIGHT, padx=(0, theme.px(2)))

            def _run(_event=None):
                self.hide(animate=False)
                try:
                    action()
                except Exception:
                    pass

            act.bind("<Button-1>", _run)

        try:
            outer.update_idletasks()
            w = inner.winfo_reqwidth() + 2 * outer._pad + theme.px(10)
            outer.configure(width=max(theme.px(180), int(w)))
        except Exception:
            pass
        rest_y = -theme.px(112)
        start_y = rest_y + theme.px(20)
        outer.place(relx=1.0, rely=1.0, x=-theme.px(22), y=start_y, anchor="se")
        try:
            tk.Misc.lift(outer)
        except Exception:
            pass
        self._frame = outer
        self._animate_in(outer, start_y, rest_y)
        try:
            self._after_id = self.root.after(duration, self.hide)
        except Exception:
            self._after_id = None

    def _animate_in(self, outer, start_y: int, rest_y: int) -> None:
        """自下方滑入，末端轻微过冲后落位（约 240ms）。"""
        def apply(t: float) -> None:
            y = int(round(start_y + (rest_y - start_y) * t))
            outer.place_configure(y=y)

        def done() -> None:
            self._tween = None

        try:
            self._tween = tween(
                self.root, 0.24, apply, easing="ease_out_back", on_done=done,
            )
        except Exception:
            self._tween = None

    def hide(self, *, animate: bool = True) -> None:
        if self._after_id is not None:
            try:
                self.root.after_cancel(self._after_id)
            except Exception:
                pass
            self._after_id = None
        if self._tween is not None:
            try:
                self._tween.cancel()
            except Exception:
                pass
            self._tween = None
        frame = self._frame
        self._frame = None
        if frame is None:
            return
        if not animate:
            try:
                frame.destroy()
            except Exception:
                pass
            return
        # 退场：向下滑出后销毁；控件已消失时直接跳过
        try:
            info = frame.place_info()
            y0 = int(info.get("y", "0"))
        except Exception:
            y0 = 0
        y1 = y0 + self.theme.px(16)

        def apply(t: float) -> None:
            frame.place_configure(y=int(round(y0 + (y1 - y0) * t)))

        def done() -> None:
            try:
                frame.destroy()
            except Exception:
                pass

        try:
            tween(self.root, 0.11, apply, easing="ease_in_out", on_done=done)
        except Exception:
            try:
                frame.destroy()
            except Exception:
                pass
