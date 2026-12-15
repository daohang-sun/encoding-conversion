# -*- coding: utf-8 -*-
"""右下角轻提示（Toast）：成功/失败/提示，可附带一个动作（如「撤销」）。"""

from __future__ import annotations

import tkinter as tk

from ..config import Colors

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

    def show(self, text: str, *, kind: str = "info", action_label: str | None = None,
             action=None, duration: int = 4500) -> None:
        self.hide()
        theme = self.theme
        bg, border, fg = _KINDS.get(kind, _KINDS["info"])
        outer = tk.Frame(self.root, bg=border, bd=0, highlightthickness=0)
        inner = tk.Frame(outer, bg=bg, bd=0, highlightthickness=0)
        inner.pack(fill=tk.BOTH, expand=True, padx=1, pady=1)

        tk.Label(
            inner, text=text, font=theme.fonts["small"], fg=fg, bg=bg,
            justify=tk.LEFT, wraplength=theme.px(440),
        ).pack(side=tk.LEFT, padx=(theme.px(12), theme.px(8)), pady=theme.px(8))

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
                self.hide()
                try:
                    action()
                except Exception:
                    pass

            act.bind("<Button-1>", _run)

        outer.place(relx=1.0, rely=1.0, x=-theme.px(22), y=-theme.px(112), anchor="se")
        outer.lift()
        self._frame = outer
        try:
            self._after_id = self.root.after(duration, self.hide)
        except Exception:
            self._after_id = None

    def hide(self) -> None:
        if self._after_id is not None:
            try:
                self.root.after_cancel(self._after_id)
            except Exception:
                pass
            self._after_id = None
        if self._frame is not None:
            try:
                self._frame.destroy()
            except Exception:
                pass
            self._frame = None
