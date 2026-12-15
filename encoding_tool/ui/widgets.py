# -*- coding: utf-8 -*-
"""通用界面组件 v3：扁平按钮、卡片、分段控件、搜索框、滚动容器、表格、图标。

设计语言对齐 Ardot 方案 v3：白底卡片 + 细边框、靛蓝主色、胶囊标签、轻量提示。
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from ..config import Colors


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


# ── 图标：Canvas 上以 16px 网格绘制简化线性图标 ─────────────────
def draw_icon(canvas: tk.Canvas, name: str, color: str, size: int, *,
              cx: int | None = None, cy: int | None = None, stroke: float = 1.4) -> None:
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
                           capstyle=tk.ROUND, joinstyle=tk.ROUND)

    def oval(x1, y1, x2, y2):
        canvas.create_oval(ox + x1 * s, oy + y1 * s, ox + x2 * s, oy + y2 * s,
                           outline=color, width=w)

    def arc(x1, y1, x2, y2, start, extent):
        canvas.create_arc(ox + x1 * s, oy + y1 * s, ox + x2 * s, oy + y2 * s,
                          start=start, extent=extent, style=tk.ARC,
                          outline=color, width=w)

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
                               fill=color, outline=color)
    elif name == "play":
        canvas.create_polygon(ox + 5 * s, oy + 3.5 * s, ox + 12.5 * s, oy + 8 * s,
                              ox + 5 * s, oy + 12.5 * s, fill=color, outline=color)
    elif name == "warning":
        line([(8, 2.4), (14, 13), (2, 13), (8, 2.4)])
        line([(8, 6.2), (8, 9.6)])
        oval(7.2, 10.8, 8.8, 12.4)
    elif name == "dot":
        canvas.create_oval(ox + 5 * s, oy + 5 * s, ox + 11 * s, oy + 11 * s,
                           fill=color, outline=color)


# ── 卡片 ────────────────────────────────────────────────────────
class Card(tk.Frame):
    """1px 边框卡片；内容放在 ``card.body``。"""

    def __init__(self, parent, theme, *, bg=None, border=None, border_width=1):
        self._border = border or Colors.BORDER
        super().__init__(parent, bg=self._border, bd=0, highlightthickness=0)
        self.theme = theme
        self.body = tk.Frame(self, bg=bg or Colors.BG_CARD, bd=0, highlightthickness=0)
        pad = max(0, int(border_width))
        self.body.pack(fill=tk.BOTH, expand=True, padx=pad, pady=pad)

    def set_border(self, color: str | None) -> None:
        self.configure(bg=color or self._border)

    def set_bg(self, color: str) -> None:
        self.body.configure(bg=color)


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


class FlatButton(tk.Frame):
    """带边框/悬停/禁用态的扁平按钮；实际按钮在 ``.button``。"""

    def __init__(self, parent, theme, text: str = "", command=None, variant: str = "secondary",
                 *, padx: int = 12, pady: int = 6, font_key: str = "small_bold",
                 bg: str | None = None):
        self.theme = theme
        self._variant = variant
        self._bg_override = bg
        self._parent_bg = bg or parent_bg(parent)
        self._style = _button_style(variant, theme)
        border = self._style["border"]
        super().__init__(parent, bg=border or self._parent_bg, bd=0, highlightthickness=0)
        self._pad = 1 if border else 0
        self.button = tk.Button(
            self,
            text=text,
            command=command,
            font=theme.fonts.get(font_key, theme.fonts["body"]),
            fg=self._style["fg"],
            bg=self._resolve_bg(self._style),
            activeforeground=self._style["fg"],
            activebackground=self._style["hover"],
            disabledforeground=Colors.DISABLED_FG,
            borderwidth=0,
            highlightthickness=0,
            relief="flat",
            padx=theme.px(padx),
            pady=theme.px(pady),
            cursor="hand2",
            takefocus=1,
        )
        self.button.pack(fill=tk.BOTH, expand=True, padx=self._pad, pady=self._pad)
        self._enabled = True
        self.button.bind("<Enter>", self._on_enter)
        self.button.bind("<Leave>", self._on_leave)

    def _resolve_bg(self, style) -> str:
        return style["bg"] or self._bg_override or self._parent_bg

    @property
    def enabled(self) -> bool:
        return self._enabled

    def _on_enter(self, _event=None) -> None:
        if self._enabled:
            self.button.configure(bg=self._style["hover"])

    def _on_leave(self, _event=None) -> None:
        if self._enabled:
            self.button.configure(bg=self._resolve_bg(self._style))

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        if self._enabled:
            self._style = _button_style(self._variant, self.theme)
            self.configure(bg=self._style["border"] or self._parent_bg)
            self.button.configure(
                state=tk.NORMAL,
                fg=self._style["fg"],
                bg=self._resolve_bg(self._style),
                activeforeground=self._style["fg"],
                activebackground=self._style["hover"],
                cursor="hand2",
            )
        else:
            self.button.configure(
                state=tk.DISABLED,
                fg=Colors.DISABLED_FG,
                bg=Colors.DISABLED_BG,
                cursor="arrow",
            )
            self.configure(bg=self._parent_bg)

    def set_text(self, text: str) -> None:
        self.button.configure(text=text)

    def set_command(self, command) -> None:
        self.button.configure(command=command)

    def set_variant(self, variant: str, bg: str | None = None) -> None:
        self._variant = variant
        if bg is not None:
            self._bg_override = bg
            self._parent_bg = bg
        self._style = _button_style(variant, self.theme)
        self._pad = 1 if self._style["border"] else 0
        self.button.pack_configure(padx=self._pad, pady=self._pad)
        self.set_enabled(self._enabled)

    def set_bg(self, bg: str) -> None:
        """用于透明（ghost）按钮放置在不同底色的容器上。"""
        self._parent_bg = bg
        self._bg_override = bg
        if not self._enabled:
            self.configure(bg=bg)
        else:
            self.configure(bg=self._style["border"] or bg)
            self.button.configure(bg=self._resolve_bg(self._style))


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
class SegmentedControl(tk.Frame):
    def __init__(self, parent, theme, items, command=None, *, bg: str = Colors.BG_SUBTLE):
        super().__init__(parent, bg=bg, bd=0, highlightthickness=0)
        self.theme = theme
        self._command = command
        self._bg = bg
        self._tabs: dict[str, tk.Label] = {}
        self._selected: str | None = items[0][0] if items else None
        for key, label in items:
            lbl = tk.Label(self, text=label, font=theme.fonts["small"],
                           fg=Colors.TEXT_SECONDARY, bg=bg,
                           padx=theme.px(10), pady=theme.px(4), cursor="hand2")
            lbl.pack(side=tk.LEFT, padx=theme.px(2), pady=theme.px(3))
            lbl.bind("<Button-1>", lambda _e, k=key: self._on_click(k))
            self._tabs[key] = lbl
        self._apply()

    def _apply(self) -> None:
        for key, lbl in self._tabs.items():
            if key == self._selected:
                lbl.configure(bg=Colors.BG_CARD, fg=Colors.TEXT_PRIMARY,
                              font=self.theme.fonts["small_bold"])
            else:
                lbl.configure(bg=self._bg, fg=Colors.TEXT_SECONDARY,
                              font=self.theme.fonts["small"])

    def _on_click(self, key: str) -> None:
        if key == self._selected:
            return
        self.set_selected(key)
        if self._command:
            self._command(key)

    @property
    def selected(self) -> str | None:
        return self._selected

    def set_selected(self, key: str) -> None:
        if key in self._tabs:
            self._selected = key
            self._apply()

    def set_labels(self, mapping: dict[str, str]) -> None:
        for key, text in mapping.items():
            lbl = self._tabs.get(key)
            if lbl is not None:
                lbl.configure(text=text)


# ── 滚动容器 ────────────────────────────────────────────────────
class ScrollFrame(tk.Frame):
    """纵向滚动容器：把子控件放进 ``.inner``。"""

    def __init__(self, parent, theme, *, bg: str = Colors.BG_CARD):
        super().__init__(parent, bg=bg, bd=0, highlightthickness=0)
        self.theme = theme
        self._bg = bg
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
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
class SearchEntry(tk.Frame):
    def __init__(self, parent, theme, placeholder: str = "搜索…", width: int = 18,
                 textvariable=None, on_change=None):
        super().__init__(parent, bg=Colors.BORDER_STRONG, bd=0, highlightthickness=0)
        self.theme = theme
        self.text_var = textvariable or tk.StringVar()
        inner = tk.Frame(self, bg=Colors.BG_CARD, bd=0, highlightthickness=0)
        inner.pack(fill=tk.BOTH, expand=True, padx=1, pady=1)
        icon = tk.Canvas(inner, width=theme.px(14), height=theme.px(14),
                         bg=Colors.BG_CARD, highlightthickness=0, bd=0)
        icon.pack(side=tk.LEFT, padx=(theme.px(8), theme.px(4)))
        draw_icon(icon, "search", Colors.TEXT_FAINT, theme.px(14))
        self.entry = tk.Entry(
            inner, textvariable=self.text_var, font=theme.fonts["small"],
            bg=Colors.BG_CARD, fg=Colors.TEXT_PRIMARY, relief="flat", bd=0,
            highlightthickness=0, width=width, insertbackground=Colors.TEXT_PRIMARY,
        )
        self.entry.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, pady=theme.px(5))
        self._placeholder = tk.Label(
            inner, text=placeholder, font=theme.fonts["small"],
            fg=Colors.TEXT_FAINT, bg=Colors.BG_CARD,
        )
        self._placeholder.bind("<Button-1>", lambda _e: self.entry.focus_set())
        self.text_var.trace_add("write", lambda *_a: self._sync())
        self._sync()
        if on_change:
            self.text_var.trace_add("write", lambda *_a: on_change())

    def _sync(self) -> None:
        if self.text_var.get():
            try:
                self._placeholder.place_forget()
            except Exception:
                pass
        else:
            try:
                self._placeholder.place(in_=self.entry, x=0, rely=0.5, anchor="w")
                self._placeholder.lift()
            except Exception:
                pass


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
    size = theme.px(22)
    canvas = tk.Canvas(parent, width=size, height=size, bg=parent_bg(parent),
                       highlightthickness=0, bd=0)
    if active:
        canvas.create_oval(0, 0, size - 1, size - 1, fill=Colors.PRIMARY_SOFT,
                           outline=Colors.PRIMARY_SOFT)
        canvas.create_text(size / 2, size / 2, text=str(number),
                           fill=Colors.PRIMARY_SOFT_FG, font=theme.fonts["small_bold"])
    else:
        canvas.create_oval(0, 0, size - 1, size - 1, fill=Colors.BG_SUBTLE,
                           outline=Colors.BG_SUBTLE)
        canvas.create_text(size / 2, size / 2, text=str(number),
                           fill=Colors.TEXT_MUTED, font=theme.fonts["small_bold"])
    return canvas


def make_pill(parent, theme, text: str = "", *, bg: str = Colors.PRIMARY_SOFT,
              fg: str = Colors.PRIMARY_SOFT_FG, textvariable=None,
              font_key: str = "small_bold", padx: int = 8, pady: int = 3) -> tk.Label:
    return tk.Label(
        parent, text=text, textvariable=textvariable,
        font=theme.fonts.get(font_key, theme.fonts["small"]),
        fg=fg, bg=bg, padx=theme.px(padx), pady=theme.px(pady),
    )


def make_kbd(parent, theme, text: str) -> tk.Label:
    return tk.Label(
        parent, text=text, font=theme.fonts["small_bold"],
        fg=Colors.TEXT_SECONDARY, bg=Colors.BG_SUBTLE,
        padx=theme.px(8), pady=theme.px(3), cursor="hand2",
    )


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
    """

    def __init__(self, master, theme, *, min_width: int = 190):
        super().__init__(master)
        self.theme = theme
        self._items: list[dict] = []
        self._rows: list[tk.Frame | None] = []
        self._selected = -1
        self._min_width = theme.px(min_width)
        self._visible = False
        self.withdraw()
        self.overrideredirect(True)
        self.configure(bg=Colors.BORDER)
        self.body = tk.Frame(self, bg=Colors.BG_CARD, bd=0, highlightthickness=0)
        self.body.pack(fill=tk.BOTH, expand=True, padx=1, pady=1)

        self.bind("<Escape>", lambda _e: self.hide())
        self.bind("<Up>", lambda _e: self._move(-1))
        self.bind("<Down>", lambda _e: self._move(1))
        self.bind("<Return>", lambda _e: self._activate())
        self.bind("<ButtonPress>", self._on_press)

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

    # ── 渲染 ────────────────────────────────────────────────────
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
        # 点击菜单外区域即关闭（grab 会把外部点击投递到本窗口）
        try:
            x, y = self.winfo_rootx(), self.winfo_rooty()
            if x <= event.x_root < x + self.winfo_width() and \
                    y <= event.y_root < y + self.winfo_height():
                return
        except Exception:
            pass
        self.hide()

    def show(self, x: int, y: int) -> None:
        if self._visible:
            self.hide()
        self._render()
        self.update_idletasks()
        w = max(self._min_width, self.winfo_reqwidth())
        h = self.winfo_reqheight()
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        x = max(0, min(int(x), sw - w - 4))
        y = max(0, min(int(y), sh - h - 4))
        self.geometry(f"{w}x{h}+{x}+{y}")
        self.deiconify()
        self.lift()
        self.attributes("-topmost", True)
        self._visible = True
        try:
            self.grab_set()
            self.focus_force()
        except Exception:
            pass

    def tk_popup(self, x: int, y: int) -> None:
        self.show(x, y)

    def hide(self) -> None:
        if not self._visible:
            return
        self._visible = False
        try:
            self.grab_release()
        except Exception:
            pass
        self.withdraw()

    def grab_release(self) -> None:
        try:
            super().grab_release()
        except Exception:
            pass
