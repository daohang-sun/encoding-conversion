# -*- coding: utf-8 -*-
"""滚动容器与表格封装：ScrollFrame、SearchEntry、ScrollableTable。"""

from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk

from ...config import Colors
from ..scrollbar import ScrollBar
from ._base import draw_icon, draw_round_rect, parent_bg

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
