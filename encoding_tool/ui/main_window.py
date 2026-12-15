# -*- coding: utf-8 -*-
"""主窗口 v3：浅色侧栏 + 顶栏 + 双工作区 + 状态栏 + 轻提示 + 可折叠运行日志。

界面结构对齐 Ardot 方案 v3：
* 左侧 216px 侧栏：品牌、工作区导航（文件名转换 / 文本诊断）、最近处理（前 3 条）、
  拖拽小提示、本地处理隐私提示、底部运行日志入口；
* 顶栏：面包屑「工作台 / 当前页」+ 拖拽提示 + ``Ctrl O`` 键帽 + 日志图标按钮；
* 内容区：``RenamePage`` / ``PreviewPage`` 切换显示（替代旧 Notebook 页签）；
* 状态栏：状态圆点 + 文字，右侧页面元信息 + 「运行日志 ▾」，后台任务时显示进度条；
* 智能拖拽分发、往返诊断回调、最近文件菜单、快捷键、多显示器 DPI 重建与关闭确认。
"""

from __future__ import annotations

import logging
import os
import sys
import tkinter as tk
from tkinter import messagebox, ttk

from .. import __version__, config
from ..config import APP_DISPLAY_NAME, Colors
from ..core import log as core_log, recent
from . import dialogs, dnd
from . import theme as ui_theme
from .theme import Theme, apply_app_icon, initial_window_size
from .toast import Toast
from .widgets import FlatButton, IconButton, StyledMenu, draw_icon, make_kbd

_log = logging.getLogger("encoding_tool.ui")

_STATUS_STYLES = {
    "idle": (Colors.TEXT_FAINT, Colors.TEXT_SECONDARY),
    "busy": (Colors.PRIMARY, Colors.TEXT_PRIMARY),
    "warning": (Colors.WARNING, Colors.WARNING),
    "error": (Colors.DANGER, Colors.DANGER),
    "success": (Colors.SUCCESS, Colors.SUCCESS),
}

_PAGE_LABELS = {
    "rename": "文件名转换",
    "preview": "文本诊断",
}

_TOP_HINTS = {
    "rename": "拖入文件批量添加 · 行内预览进入诊断",
    "preview": "拖入文本探测 · 带回编码写回文件名",
}


def _elide(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return "…" + text[-(limit - 1):]


class MainWindow:
    def __init__(self, root: tk.Tk):
        self.root = root
        self._closing = False
        self._log_visible = False
        self._dpi_check_id = None
        self._meta_after = None
        self._nav_hover = None
        self._nav_hover_after = None
        self._dnd = None
        self._recent_menu = None
        self._all_recent_menu = None
        self._menu_bar = None
        self._busy = False
        self._cancel_cb = None
        self._status_kind = "idle"

        # 界面引用（重建时销毁并重建）
        self._main_area = None
        self._sidebar = None
        self._topbar = None
        self._content = None
        self._center_frame = None
        self._context_rail = None
        self._rail_steps = []
        self._rail_collapse = None
        self._rename_host = None
        self._preview_host = None
        self._status_bar = None
        self._status_dot = None
        self._status_label = None
        self._status_log_label = None
        self.progress = None
        self.log_frame = None
        self._log_frame = None
        self.log_text = None
        self._nav_items: dict[str, dict] = {}
        self.recent_list = None
        self._recent_all_link = None
        self._sidebar_log_label = None
        self.rename_page = None
        self.preview_page = None

        self.active_page = "rename"

        self.status_var = tk.StringVar(
            value="就绪 — 拖入文件或文件夹，或点击「添加文件」开始"
        )
        self.crumb_var = tk.StringVar(value="工作台 / 文件名转换")
        self.topbar_hint_var = tk.StringVar(value=_TOP_HINTS["rename"])
        self.status_meta_var = tk.StringVar(value="")
        self.log_btn_var = tk.StringVar(value="运行日志 ▾")
        self._recent_all_var = tk.StringVar(value="查看全部")

        self.theme = Theme(root)
        self.toast = Toast(root, self.theme)
        self._build_all()

        root.protocol("WM_DELETE_WINDOW", self.on_close)
        initial_window_size(root, self.theme)
        self._setup_dnd()
        self._bind_dpi_watch()

    # ── 布局 ────────────────────────────────────────────────────
    def _build_all(self) -> None:
        self._log_visible = False
        self._busy = False
        self._cancel_cb = None
        self._status_kind = "idle"
        self._nav_items = {}
        self._nav_hover = None
        self.root.title(f"{APP_DISPLAY_NAME} v{__version__}")
        apply_app_icon(self.root)
        self.root.configure(bg=Colors.BG_MAIN)
        self._build_status_bar()
        self._build_log_panel()
        self._build_main_area()
        self._build_menu()
        self._bind_shortcuts()
        self._refresh_recent_sidebar()
        self._refresh_recent_menu()
        self._style_nav()
        self._set_active_page(self.active_page if self.active_page in _PAGE_LABELS else "rename")
        self._apply_status_style("idle")
        self._poll_meta()

    def _build_main_area(self) -> None:
        area = tk.Frame(self.root, bg=Colors.BG_MAIN)
        area.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        self._main_area = area
        area.bind("<Configure>", self._on_area_configure, add="+")

        self._build_sidebar(area)

        border = tk.Frame(area, bg=Colors.BORDER, width=1, bd=0, highlightthickness=0)
        border.pack(side=tk.LEFT, fill=tk.Y)

        # 右侧上下文栏先 pack（固定宽度），中心区随后 expand 占满剩余空间
        self._build_context_rail(area)

        right = tk.Frame(area, bg=Colors.BG_MAIN)
        right.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self._center_frame = right
        self._build_topbar(right)

        content = tk.Frame(right, bg=Colors.BG_MAIN)
        content.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        self._content = content

        self._rename_host = tk.Frame(content, bg=Colors.BG_MAIN)
        self._preview_host = tk.Frame(content, bg=Colors.BG_MAIN)

        from .preview_page import PreviewPage
        from .rename_page import RenamePage

        self.rename_page = RenamePage(self._rename_host, self)
        self.rename_page.frame.pack(fill=tk.BOTH, expand=True)
        self.preview_page = PreviewPage(self._preview_host, self)
        self.preview_page.frame.pack(fill=tk.BOTH, expand=True)

    def _build_context_rail(self, parent) -> None:
        """WorkBuddy 风格右侧上下文栏：工作流进度 + 快捷入口 + 当前文件。"""
        theme = self.theme
        px = theme.px
        rail = tk.Frame(parent, bg=Colors.BG_CARD, width=px(150), bd=0,
                        highlightthickness=0)
        rail.pack(side=tk.RIGHT, fill=tk.Y)
        rail.pack_propagate(False)
        self._context_rail = rail

        head = tk.Frame(rail, bg=Colors.BG_CARD)
        head.pack(fill=tk.X, padx=px(18), pady=(px(20), px(14)))
        tk.Label(
            head, textvariable=self.crumb_var, font=theme.fonts["h3"],
            fg=Colors.TEXT_PRIMARY, bg=Colors.BG_CARD, anchor=tk.W,
        ).pack(side=tk.LEFT, fill=tk.X, expand=True)
        collapse = tk.Label(
            head, text="‹", font=theme.fonts["title"], fg=Colors.TEXT_MUTED,
            bg=Colors.BG_CARD, cursor="hand2",
        )
        collapse.pack(side=tk.RIGHT)
        collapse.bind("<Button-1>", lambda _e: self.toggle_context_rail())
        self._rail_collapse = collapse

        def section(title: str) -> tk.Frame:
            box = tk.Frame(rail, bg=Colors.BG_CARD)
            box.pack(fill=tk.X, padx=px(18), pady=(px(10), 0))
            tk.Label(
                box, text=title, font=theme.fonts["tiny"],
                fg=Colors.TEXT_FAINT, bg=Colors.BG_CARD, anchor=tk.W,
            ).pack(anchor=tk.W)
            return box

        # 任务进展（WorkBuddy 右栏的 checklist 语言）
        progress = section("任务进展")
        self._rail_steps: list[tuple[tk.Canvas, tk.Label, str]] = []
        steps = (
            ("add", "添加文件 / 路径", "选择来源"),
            ("encode", "设置源编码与目标编码", "编码方案"),
            ("review", "审核转换结果", "审核预览"),
            ("done", "执行并验证", "完成执行"),
        )
        for idx, (_, label, _) in enumerate(steps):
            row = tk.Frame(progress, bg=Colors.BG_CARD)
            row.pack(fill=tk.X, pady=(px(7), 0))
            dot = tk.Canvas(row, width=px(15), height=px(15), bg=Colors.BG_CARD,
                            highlightthickness=0, bd=0)
            dot.pack(side=tk.LEFT)
            lbl = tk.Label(
                row, text=label, font=theme.fonts["small"],
                fg=Colors.TEXT_SECONDARY, bg=Colors.BG_CARD, anchor=tk.W,
                wraplength=px(190), justify=tk.LEFT,
            )
            lbl.pack(side=tk.LEFT, padx=(px(8), 0), fill=tk.X, expand=True)
            self._rail_steps.append((dot, lbl, ("add", "encode", "review", "done")[idx]))

        # 快捷入口
        quick = section("快捷操作")
        actions = (
            ("添加文件", self._rail_add_files),
            ("打开文本诊断", lambda: self._set_active_page("preview")),
            ("显示 / 隐藏日志", self.toggle_log_panel),
            ("打开用户数据目录", self.open_user_dir),
        )
        for label, cmd in actions:
            row = tk.Frame(quick, bg=Colors.BG_CARD, cursor="hand2")
            row.pack(fill=tk.X, pady=(px(4), 0))
            lbl = tk.Label(
                row, text=label, font=theme.fonts["small"],
                fg=Colors.TEXT_SECONDARY, bg=Colors.BG_CARD, anchor=tk.W,
                cursor="hand2",
            )
            lbl.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(px(2), 0), pady=px(5))
            for w in (row, lbl):
                w.bind("<Button-1>", lambda _e, c=cmd: c())
                w.bind("<Enter>", lambda _e, r=row, l=lbl: (
                    r.configure(bg=Colors.BG_SUBTLE), l.configure(bg=Colors.BG_SUBTLE)))
                w.bind("<Leave>", lambda _e, r=row, l=lbl: (
                    r.configure(bg=Colors.BG_CARD), l.configure(bg=Colors.BG_CARD)))

        # 当前文件（底部）
        current = section("当前文件")
        self._rail_file_var = tk.StringVar(value="尚未选择文件")
        tk.Label(
            current, textvariable=self._rail_file_var, font=theme.fonts["small"],
            fg=Colors.TEXT_SECONDARY, bg=Colors.BG_CARD, anchor=tk.W, justify=tk.LEFT,
            wraplength=px(200),
        ).pack(fill=tk.X, pady=(px(7), 0))
        self._rail_hidden = False
        self._rail_manual = False
        self.refresh_context_rail()

    def _rail_add_files(self) -> None:
        self._set_active_page("rename")
        self.rename_page.add_files()

    def _on_area_configure(self, event) -> None:
        if event.widget is not self._main_area or self._closing:
            return
        rail = getattr(self, "_context_rail", None)
        if rail is None or getattr(self, "_rail_manual", False):
            return
        # 物理像素阈值 + 迟滞：避免临界宽度反复 pack/unpack 抖动
        shown = bool(rail.winfo_manager())
        if not shown and event.width >= 1800:
            rail.pack(side=tk.RIGHT, fill=tk.Y, before=getattr(self, "_center_frame", None))
            self._rail_hidden = False
            try:
                self._rail_collapse.configure(text="‹")
            except Exception:
                pass
        elif shown and event.width < 1700:
            rail.pack_forget()
            self._rail_hidden = True
            try:
                self._rail_collapse.configure(text="›")
            except Exception:
                pass

    def toggle_context_rail(self) -> None:
        rail = getattr(self, "_context_rail", None)
        if rail is None:
            return
        self._rail_manual = True
        self._rail_hidden = not self._rail_hidden
        if self._rail_hidden:
            rail.pack_forget()
            self._rail_collapse.configure(text="›")
        else:
            rail.pack(side=tk.RIGHT, fill=tk.Y,
                      before=getattr(self, "_center_frame", None))
            self._rail_collapse.configure(text="‹")
        self.root.update_idletasks()

    def refresh_context_rail(self) -> None:
        if not hasattr(self, "_rail_steps"):
            return
        px = self.theme.px
        done = set()
        try:
            state = self.rename_page.state
            if state.paths:
                done.add("add")
            if state.src and state.dst:
                done.add("encode")
            if state.rows:
                done.add("review")
            if state.last_execution is not None:
                done.add("done")
        except Exception:
            pass
        for dot, lbl, key in self._rail_steps:
            active = key in done
            color = Colors.SUCCESS if active else Colors.BORDER_STRONG
            fg = Colors.TEXT_PRIMARY if active else Colors.TEXT_FAINT
            try:
                dot.delete("all")
                s = px(15)
                if active:
                    dot.create_oval(0, 0, s - 1, s - 1, fill=Colors.SUCCESS_BG,
                                    outline=Colors.SUCCESS)
                    dot.create_line(px(4), px(7), px(6), px(9), fill=Colors.SUCCESS,
                                    width=2)
                    dot.create_line(px(6), px(9), px(11), px(4), fill=Colors.SUCCESS,
                                    width=2)
                else:
                    dot.create_oval(0, 0, s - 1, s - 1, outline=color, width=1)
                lbl.configure(fg=fg)
            except Exception:
                pass
        path = ""
        try:
            if self.active_page == "preview":
                path = self.preview_page.current_path or ""
            else:
                paths = self.rename_page.state.paths
                path = paths[-1] if paths else ""
        except Exception:
            pass
        text = os.path.basename(path) if path else "尚未选择文件"
        if self._rail_file_var.get() != text:
            self._rail_file_var.set(text)

    def _build_sidebar(self, parent) -> None:
        theme = self.theme
        px = theme.px
        sidebar = tk.Frame(parent, bg=Colors.BG_SIDEBAR, width=px(216), bd=0,
                           highlightthickness=0)
        sidebar.pack(side=tk.LEFT, fill=tk.Y)
        sidebar.pack_propagate(False)
        self._sidebar = sidebar

        # 品牌区
        brand = tk.Frame(sidebar, bg=Colors.BG_SIDEBAR)
        brand.pack(fill=tk.X, padx=px(16), pady=(px(18), px(16)))
        logo_size = px(30)
        logo = tk.Canvas(brand, width=logo_size, height=logo_size, bg=Colors.PRIMARY,
                         highlightthickness=0, bd=0)
        logo.pack(side=tk.LEFT)
        draw_icon(logo, "swap", "#FFFFFF", px(18), cx=logo_size / 2, cy=logo_size / 2,
                  stroke=1.6)
        btext = tk.Frame(brand, bg=Colors.BG_SIDEBAR)
        btext.pack(side=tk.LEFT, padx=(px(10), 0))
        tk.Label(
            btext, text=APP_DISPLAY_NAME, font=theme.fonts["body_bold"],
            fg=Colors.TEXT_STRONG, bg=Colors.BG_SIDEBAR, anchor=tk.W,
        ).pack(anchor=tk.W)
        short_ver = ".".join(__version__.split(".")[:2])
        tk.Label(
            btext, text=f"桌面版 · v{short_ver}", font=theme.fonts["small"],
            fg=Colors.TEXT_FAINT, bg=Colors.BG_SIDEBAR, anchor=tk.W,
        ).pack(anchor=tk.W)

        # 工作区导航
        tk.Label(
            sidebar, text="工作区", font=theme.fonts["small_bold"],
            fg=Colors.TEXT_FAINT, bg=Colors.BG_SIDEBAR, anchor=tk.W,
        ).pack(fill=tk.X, padx=px(20), pady=(px(2), px(4)))
        self._make_nav_item(sidebar, "rename", "swap", "文件名转换")
        self._make_nav_item(sidebar, "preview", "eye", "文本诊断")

        # 最近处理
        recent_head = tk.Frame(sidebar, bg=Colors.BG_SIDEBAR)
        recent_head.pack(fill=tk.X, padx=px(20), pady=(px(18), px(4)))
        tk.Label(
            recent_head, text="最近处理", font=theme.fonts["small_bold"],
            fg=Colors.TEXT_FAINT, bg=Colors.BG_SIDEBAR,
        ).pack(side=tk.LEFT)
        link = tk.Label(
            recent_head, textvariable=self._recent_all_var, font=theme.fonts["small"],
            fg=Colors.PRIMARY_SOFT_FG, bg=Colors.BG_SIDEBAR, cursor="hand2",
        )
        link.pack(side=tk.RIGHT)
        link.bind("<Button-1>", lambda _e: self._show_all_recent_menu())
        self._recent_all_link = link

        self.recent_list = tk.Frame(sidebar, bg=Colors.BG_SIDEBAR)
        self.recent_list.pack(fill=tk.X, padx=px(10))

        # 底部固定区（先 pack 到底部，剩余空间由 spacer 占据）
        self._build_sidebar_footer(sidebar)
        spacer = tk.Frame(sidebar, bg=Colors.BG_SIDEBAR)
        spacer.pack(side=tk.TOP, fill=tk.BOTH, expand=True)

    def _make_nav_item(self, parent, key: str, icon: str, label: str) -> None:
        theme = self.theme
        px = theme.px
        frame = tk.Frame(parent, bg=Colors.BG_SIDEBAR, cursor="hand2")
        frame.pack(fill=tk.X, padx=px(10), pady=px(2))
        inner = tk.Frame(frame, bg=Colors.BG_SIDEBAR)
        inner.pack(fill=tk.X, padx=px(4), pady=px(6))
        ic = tk.Canvas(inner, width=px(20), height=px(20), bg=Colors.BG_SIDEBAR,
                       highlightthickness=0, bd=0)
        ic.pack(side=tk.LEFT, padx=(px(6), px(8)))
        lbl = tk.Label(
            inner, text=label, font=theme.fonts["body"], fg=Colors.TEXT_SECONDARY,
            bg=Colors.BG_SIDEBAR, anchor=tk.W,
        )
        lbl.pack(side=tk.LEFT, fill=tk.X, expand=True)

        self._nav_items[key] = {
            "frame": frame, "inner": inner, "icon": ic, "label": lbl, "icon_name": icon,
        }
        for w in (frame, inner, ic, lbl):
            w.bind("<Button-1>", lambda _e, k=key: self._set_active_page(k))
            w.bind("<Enter>", lambda _e, k=key: self._nav_hover_enter(k))
            w.bind("<Leave>", lambda _e, k=key: self._nav_hover_leave(k))

    def _build_sidebar_footer(self, sidebar) -> None:
        theme = self.theme
        px = theme.px

        # 运行日志入口（最底部）
        btn = tk.Frame(sidebar, bg=Colors.BG_SUBTLE, cursor="hand2")
        btn.pack(side=tk.BOTTOM, fill=tk.X, padx=px(12), pady=(px(4), px(12)))
        inner = tk.Frame(btn, bg=Colors.BG_SUBTLE)
        inner.pack(fill=tk.X, padx=px(10), pady=px(7))
        ic = tk.Canvas(inner, width=px(16), height=px(16), bg=Colors.BG_SUBTLE,
                       highlightthickness=0, bd=0)
        ic.pack(side=tk.LEFT, padx=(0, px(8)))
        draw_icon(ic, "log", Colors.TEXT_SECONDARY, px(15), cx=px(8), cy=px(8))
        lbl = tk.Label(
            inner, text="运行日志", font=theme.fonts["small_bold"],
            fg=Colors.TEXT_SECONDARY, bg=Colors.BG_SUBTLE,
        )
        lbl.pack(side=tk.LEFT)
        self._sidebar_log_label = lbl

        def _paint(hover: bool) -> None:
            color = Colors.BG_HOVER if hover else Colors.BG_SUBTLE
            for w in (btn, inner, ic, lbl):
                try:
                    w.configure(bg=color)
                except Exception:
                    pass
            try:
                ic.delete("all")
                draw_icon(ic, "log", Colors.TEXT_SECONDARY, px(15), cx=px(8), cy=px(8))
            except Exception:
                pass

        for w in (btn, inner, ic, lbl):
            w.bind("<Button-1>", lambda _e: self.toggle_log_panel())
            w.bind("<Enter>", lambda _e: _paint(True))
            w.bind("<Leave>", lambda _e: _paint(False))

        # 本地处理隐私提示
        priv = tk.Frame(sidebar, bg=Colors.SUCCESS_BG)
        priv.pack(side=tk.BOTTOM, fill=tk.X, padx=px(12), pady=(0, px(8)))
        prow = tk.Frame(priv, bg=Colors.SUCCESS_BG)
        prow.pack(fill=tk.X, padx=px(10), pady=(px(8), px(1)))
        pic = tk.Canvas(prow, width=px(16), height=px(16), bg=Colors.SUCCESS_BG,
                        highlightthickness=0, bd=0)
        pic.pack(side=tk.LEFT, padx=(0, px(6)))
        draw_icon(pic, "shield", Colors.SUCCESS, px(14), cx=px(8), cy=px(8))
        tk.Label(
            prow, text="本地处理 · 文件不上传", font=theme.fonts["small_bold"],
            fg=Colors.SUCCESS, bg=Colors.SUCCESS_BG,
        ).pack(side=tk.LEFT)
        tk.Label(
            priv, text="转换与诊断全部在本机完成", font=theme.fonts["small"],
            fg=Colors.TEXT_SECONDARY, bg=Colors.SUCCESS_BG, anchor=tk.W,
        ).pack(fill=tk.X, padx=(px(10), px(10)), pady=(0, px(8)))

        # 拖拽小提示（单行精简，避免挤压侧栏底部固定区）
        tip = tk.Frame(sidebar, bg=Colors.BG_SUBTLE)
        tip.pack(side=tk.BOTTOM, fill=tk.X, padx=px(12), pady=(0, px(8)))
        tk.Label(
            tip, text="拖入文件即可开始 · 单文件诊断 / 多文件批量",
            font=theme.fonts["small"], fg=Colors.TEXT_SECONDARY, bg=Colors.BG_SUBTLE,
            anchor=tk.W, wraplength=px(176), justify=tk.LEFT,
        ).pack(fill=tk.X, padx=px(10), pady=px(7))

    def _build_topbar(self, parent) -> None:
        theme = self.theme
        px = theme.px
        bar = tk.Frame(parent, bg=Colors.BG_CARD)
        bar.pack(side=tk.TOP, fill=tk.X)
        self._topbar = bar

        # 右侧仅保留快捷键提示；日志入口统一放在侧栏与状态栏，避免重复。
        make_kbd(bar, theme, "Ctrl O").pack(side=tk.RIGHT, padx=(px(8), px(18)), pady=px(12))

        # 面包屑 LEFT 先 pack，保证定位信息始终可见。
        tk.Label(
            bar, textvariable=self.crumb_var, font=theme.fonts["small_bold"],
            fg=Colors.TEXT_SECONDARY, bg=Colors.BG_CARD, anchor=tk.W,
        ).pack(side=tk.LEFT, padx=px(24), pady=px(14))

        tk.Label(
            bar, textvariable=self.topbar_hint_var, font=theme.fonts["small"],
            fg=Colors.TEXT_MUTED, bg=Colors.BG_CARD,
        ).pack(side=tk.RIGHT, padx=px(4), pady=px(14))

        line = tk.Frame(parent, bg=Colors.BORDER, height=1, bd=0, highlightthickness=0)
        line.pack(side=tk.TOP, fill=tk.X)

    @staticmethod
    def _bind_all_click(widget, callback) -> None:
        try:
            widget.bind("<Button-1>", lambda _e: callback())
        except Exception:
            pass
        for child in widget.winfo_children():
            MainWindow._bind_all_click(child, callback)

    def _build_status_bar(self) -> None:
        theme = self.theme
        px = theme.px
        bar = tk.Frame(self.root, bg=Colors.BG_CARD)
        bar.pack(side=tk.BOTTOM, fill=tk.X)
        self._status_bar = bar

        line = tk.Frame(bar, bg=Colors.BORDER, height=1, bd=0, highlightthickness=0)
        line.pack(fill=tk.X)

        body = tk.Frame(bar, bg=Colors.BG_CARD, height=px(34))
        body.pack(fill=tk.X)
        body.pack_propagate(False)

        # 右侧：日志入口 → 页面元信息（进度条在忙碌时插入到更左侧）
        log_lbl = tk.Label(
            body, textvariable=self.log_btn_var, font=theme.fonts["small"],
            fg=Colors.TEXT_SECONDARY, bg=Colors.BG_CARD, cursor="hand2",
        )
        log_lbl.pack(side=tk.RIGHT, padx=(px(10), px(14)))
        log_lbl.bind("<Button-1>", lambda _e: self.toggle_log_panel())
        log_lbl.bind("<Enter>", lambda _e: log_lbl.configure(fg=Colors.PRIMARY_SOFT_FG))
        log_lbl.bind("<Leave>", lambda _e: log_lbl.configure(fg=Colors.TEXT_SECONDARY))
        self._status_log_label = log_lbl

        tk.Label(
            body, textvariable=self.status_meta_var, font=theme.fonts["small"],
            fg=Colors.TEXT_MUTED, bg=Colors.BG_CARD,
        ).pack(side=tk.RIGHT, padx=px(6))

        self.progress = ttk.Progressbar(
            body, mode="indeterminate", length=px(110),
            style="Work.Horizontal.TProgressbar",
        )

        # 左侧：状态圆点 + 状态文字
        dot_size = px(8)
        dot = tk.Canvas(body, width=dot_size, height=dot_size, bg=Colors.BG_CARD,
                        highlightthickness=0, bd=0)
        dot.pack(side=tk.LEFT, padx=(px(14), 0))
        self._status_dot = dot

        lbl = tk.Label(
            body, textvariable=self.status_var, font=theme.fonts["small"],
            fg=Colors.TEXT_SECONDARY, bg=Colors.BG_CARD, anchor=tk.W,
        )
        lbl.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(px(8), px(8)))
        self._status_label = lbl

    def _apply_status_style(self, kind: str) -> None:
        dot_color, fg = _STATUS_STYLES.get(kind, _STATUS_STYLES["idle"])
        self._status_kind = kind if kind in _STATUS_STYLES else "idle"
        if self._status_label is not None:
            try:
                self._status_label.configure(fg=fg)
            except Exception:
                pass
        dot = self._status_dot
        if dot is not None:
            try:
                size = self.theme.px(8)
                dot.delete("all")
                dot.create_oval(0, 0, size - 1, size - 1, fill=dot_color, outline=dot_color)
            except Exception:
                pass

    def _build_log_panel(self) -> None:
        theme = self.theme
        px = theme.px
        frame = tk.Frame(self.root, bg=Colors.BG_CARD,
                         highlightbackground=Colors.BORDER, highlightthickness=1)
        self.log_frame = frame
        self._log_frame = frame

        header = tk.Frame(frame, bg=Colors.BG_CARD)
        header.pack(fill=tk.X, padx=px(12), pady=(px(6), 0))
        tk.Label(
            header, text="运行日志", font=theme.fonts["small_bold"],
            fg=Colors.TEXT_PRIMARY, bg=Colors.BG_CARD,
        ).pack(side=tk.LEFT)
        for text, command in (
            ("关闭", self.toggle_log_panel),
            ("打开日志目录", self.open_log_dir),
            ("清空", self.clear_logs),
            ("刷新", self.refresh_log_panel),
        ):
            FlatButton(
                header, theme, text, command, "ghost",
                padx=8, pady=2, font_key="small",
            ).pack(side=tk.RIGHT, padx=px(2), pady=px(2))

        body = tk.Frame(frame, bg=Colors.BG_CARD)
        body.pack(fill=tk.BOTH, expand=True, padx=px(12), pady=(px(4), px(8)))
        self.log_text = tk.Text(
            body, height=8, font=theme.fonts["mono_small"], bg=Colors.BG_MAIN,
            fg=Colors.TEXT_PRIMARY, relief="flat", borderwidth=0,
            highlightthickness=1, highlightbackground=Colors.BORDER,
            wrap=tk.NONE, state=tk.DISABLED,
        )
        vsb = ttk.Scrollbar(body, orient=tk.VERTICAL, command=self.log_text.yview,
                            style="Work.Vertical.TScrollbar")
        hsb = ttk.Scrollbar(body, orient=tk.HORIZONTAL, command=self.log_text.xview,
                            style="Work.Horizontal.TScrollbar")
        self.log_text.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        self.log_text.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        body.grid_rowconfigure(0, weight=1)
        body.grid_columnconfigure(0, weight=1)

    # ── 工作区切换 ──────────────────────────────────────────────
    def _set_active_page(self, key: str, *, silent: bool = False) -> None:
        if key not in _PAGE_LABELS:
            key = "rename"
        self.active_page = key
        for host in (self._rename_host, self._preview_host):
            if host is not None:
                host.pack_forget()
        host = self._rename_host if key == "rename" else self._preview_host
        if host is not None:
            host.pack(fill=tk.BOTH, expand=True)
        self.crumb_var.set(f"工作台 / {_PAGE_LABELS[key]}")
        self.topbar_hint_var.set(_TOP_HINTS[key])
        self._style_nav()
        if not silent:
            self.update_status_meta()

    def _style_nav(self) -> None:
        theme = self.theme
        px = theme.px
        for key, item in self._nav_items.items():
            active = key == self.active_page
            hover = (key == self._nav_hover) and not active
            bg = Colors.PRIMARY_SOFT if active else (
                Colors.BG_SUBTLE if hover else Colors.BG_SIDEBAR
            )
            fg = Colors.PRIMARY_SOFT_FG if active else (
                Colors.TEXT_PRIMARY if hover else Colors.TEXT_SECONDARY
            )
            icon_color = Colors.PRIMARY if active else Colors.TEXT_SECONDARY
            for w in (item["frame"], item["inner"], item["icon"], item["label"]):
                try:
                    w.configure(bg=bg)
                except Exception:
                    pass
            try:
                item["label"].configure(
                    fg=fg,
                    font=theme.fonts["body_bold"] if active else theme.fonts["body"],
                )
            except Exception:
                pass
            canvas = item["icon"]
            try:
                canvas.delete("all")
                draw_icon(canvas, item["icon_name"], icon_color, px(18),
                          cx=px(10), cy=px(10))
            except Exception:
                pass

    def _nav_hover_enter(self, key: str) -> None:
        if self._nav_hover_after is not None:
            try:
                self.root.after_cancel(self._nav_hover_after)
            except Exception:
                pass
            self._nav_hover_after = None
        if self._nav_hover != key:
            self._nav_hover = key
            self._style_nav()

    def _nav_hover_leave(self, key: str) -> None:
        if self._nav_hover_after is not None:
            try:
                self.root.after_cancel(self._nav_hover_after)
            except Exception:
                pass
        self._nav_hover_after = self.root.after(40, self._check_nav_hover)

    def _check_nav_hover(self) -> None:
        self._nav_hover_after = None
        widget = None
        try:
            x, y = self.root.winfo_pointerxy()
            widget = self.root.winfo_containing(x, y)
        except Exception:
            widget = None
        found = None
        if widget is not None:
            wpath = str(widget)
            for key, item in self._nav_items.items():
                fpath = str(item["frame"])
                if wpath == fpath or wpath.startswith(fpath + "."):
                    found = key
                    break
        if found != self._nav_hover:
            self._nav_hover = found
            self._style_nav()

    # ── 最近处理（侧栏 + 菜单）──────────────────────────────────
    def _refresh_recent_sidebar(self) -> None:
        if self.recent_list is None:
            return
        theme = self.theme
        px = theme.px
        for child in self.recent_list.winfo_children():
            child.destroy()
        try:
            items = recent.load_recent()
        except Exception as exc:
            _log.warning("读取最近记录失败: %s", exc)
            items = []
        try:
            self._recent_all_var.set(f"查看全部 ({len(items)})" if items else "查看全部")
        except Exception:
            pass
        if not items:
            tk.Label(
                self.recent_list, text="还没有打开记录", font=theme.fonts["small"],
                fg=Colors.TEXT_FAINT, bg=Colors.BG_SIDEBAR, anchor=tk.W,
            ).pack(fill=tk.X, padx=px(12), pady=px(6))
            return
        for path in items[: config.RECENT_SIDEBAR_MAX]:
            self._make_recent_row(self.recent_list, path)

    def _make_recent_row(self, parent, path: str) -> None:
        theme = self.theme
        px = theme.px
        row = tk.Frame(parent, bg=Colors.BG_SIDEBAR, cursor="hand2")
        row.pack(fill=tk.X, pady=px(1))
        inner = tk.Frame(row, bg=Colors.BG_SIDEBAR)
        inner.pack(fill=tk.X, padx=px(6), pady=px(4))
        ic = tk.Canvas(inner, width=px(16), height=px(16), bg=Colors.BG_SIDEBAR,
                       highlightthickness=0, bd=0)
        ic.pack(side=tk.LEFT, padx=(px(4), px(8)), anchor="n", pady=px(2))
        draw_icon(ic, "doc", Colors.TEXT_MUTED, px(14), cx=px(8), cy=px(8))
        texts = tk.Frame(inner, bg=Colors.BG_SIDEBAR)
        texts.pack(side=tk.LEFT, fill=tk.X, expand=True)
        name = os.path.basename(path.rstrip("\\/")) or path
        folder = os.path.dirname(path) or path
        name_lbl = tk.Label(
            texts, text=_elide(name, 24), font=theme.fonts["small_bold"],
            fg=Colors.TEXT_PRIMARY, bg=Colors.BG_SIDEBAR, anchor=tk.W,
        )
        name_lbl.pack(fill=tk.X, anchor=tk.W)
        dir_lbl = tk.Label(
            texts, text=_elide(folder, 28), font=theme.fonts["small"],
            fg=Colors.TEXT_FAINT, bg=Colors.BG_SIDEBAR, anchor=tk.W,
        )
        dir_lbl.pack(fill=tk.X, anchor=tk.W)

        widgets = (row, inner, ic, texts, name_lbl, dir_lbl)

        def paint(hover: bool) -> None:
            color = Colors.BG_HOVER if hover else Colors.BG_SIDEBAR
            for w in widgets:
                try:
                    w.configure(bg=color)
                except Exception:
                    pass
            try:
                ic.delete("all")
                draw_icon(ic, "doc", Colors.TEXT_MUTED, px(14), cx=px(8), cy=px(8))
            except Exception:
                pass

        for w in widgets:
            w.bind("<Button-1>", lambda _e, p=path: self.open_recent(p))
            w.bind("<Enter>", lambda _e: paint(True))
            w.bind("<Leave>", lambda _e: paint(False))

    def _fill_recent_menu(self, menu) -> None:
        try:
            menu.delete(0, tk.END)
            items = recent.load_recent()
            menu.add_section("最近打开")
            if not items:
                menu.add_command(label="（暂无）", state=tk.DISABLED)
                return
            for path in items:
                menu.add_command(
                    label=recent.format_recent_label(path, 48),
                    command=lambda p=path: self.open_recent(p),
                )
            menu.add_separator()
            menu.add_command(label="清除最近记录", command=self.clear_recent_files)
        except Exception as exc:
            _log.warning("更新最近菜单失败: %s", exc)

    def _refresh_recent_menu(self) -> None:
        if self._recent_menu is not None:
            self._fill_recent_menu(self._recent_menu)

    def _show_all_recent_menu(self) -> None:
        if self._all_recent_menu is None:
            self._all_recent_menu = StyledMenu(self.root, self.theme, min_width=280)
        menu = self._all_recent_menu
        self._fill_recent_menu(menu)
        link = self._recent_all_link
        try:
            x = link.winfo_rootx() - self.theme.px(60)
            y = link.winfo_rooty() + link.winfo_height() + self.theme.px(4)
            menu.show(x, y)
        except Exception:
            pass

    def record_recent(self, path: str) -> None:
        if not path:
            return
        try:
            recent.add_recent(path)
            self._refresh_recent_sidebar()
            self._refresh_recent_menu()
        except Exception as exc:
            _log.warning("记录最近文件失败: %s", exc)

    def open_recent(self, path: str) -> None:
        if not path:
            return
        if not os.path.exists(path):
            dialogs.show_warning(self.root, "提示", f"文件不存在：\n{path}")
            try:
                recent.remove_recent(path)
                self._refresh_recent_sidebar()
                self._refresh_recent_menu()
            except Exception:
                pass
            return
        self._set_active_page("preview")
        self.preview_page.start_probe(path)
        _log.info("打开最近文件: %s", path)

    def clear_recent_files(self) -> None:
        try:
            recent.clear_recent()
        except Exception as exc:
            _log.warning("清除最近记录失败: %s", exc)
        self._refresh_recent_sidebar()
        self._refresh_recent_menu()
        self.set_status("已清除最近文件记录")

    # ── 公共接口（供页面调用）───────────────────────────────────
    def set_status(self, text: str, kind: str = "idle") -> None:
        self.status_var.set(text)
        self._apply_status_style(kind)

    def set_busy(self, active: bool, cancel_cb=None) -> None:
        active = bool(active)
        self._busy = active
        self._cancel_cb = cancel_cb if active else None
        progress = self.progress
        if progress is None:
            return
        try:
            if active:
                if not progress.winfo_manager():
                    progress.pack(side=tk.RIGHT, padx=(self.theme.px(8), 0),
                                  pady=self.theme.px(13))
                progress.start(12)
            else:
                progress.stop()
                progress.configure(value=0)
                progress.pack_forget()
        except Exception:
            pass

    def cancel_current_job(self) -> None:
        cb = self._cancel_cb
        if self._busy and cb is not None:
            try:
                cb()
            except Exception:
                _log.exception("取消当前任务失败")

    def show_toast(self, text: str, *, kind: str = "info", action_label: str | None = None,
                   action=None, duration: int = 4500) -> None:
        self.toast.show(
            text, kind=kind, action_label=action_label, action=action, duration=duration,
        )

    def update_status_meta(self) -> None:
        page = self.preview_page if self.active_page == "preview" else self.rename_page
        meta = ""
        if page is not None:
            try:
                meta = page.status_meta() or ""
            except Exception:
                meta = ""
        try:
            if self.status_meta_var.get() != meta:
                self.status_meta_var.set(meta)
        except Exception:
            pass
        self.refresh_context_rail()

    def _poll_meta(self) -> None:
        self._meta_after = None
        if self._closing:
            return
        self.update_status_meta()
        try:
            self._meta_after = self.root.after(400, self._poll_meta)
        except Exception:
            self._meta_after = None

    # ── 往返：文件名转换 ↔ 文本诊断 ────────────────────────────
    def open_preview_from_rename(self, path: str, codec: str) -> None:
        """审核表行内「预览」：跳到文本诊断页并建立往返上下文。"""
        if self._closing:
            return
        self._set_active_page("preview")
        self.preview_page.start_probe(
            path, prefer_codec=codec, origin="rename", origin_codec=codec,
        )

    def return_encoding_from_preview(self, codec: str) -> None:
        """诊断页「带回编码并返回」：只写回文件名转换的源编码，然后切回。"""
        if self._closing:
            return
        file_path = ""
        try:
            file_path = self.preview_page.current_path or ""
        except Exception:
            file_path = ""
        outcome = self.rename_page.apply_returned_encoding(codec, file_path)
        self._set_active_page("rename")
        if outcome == "unchanged":
            self.set_status(f"编码未变（{codec}），已有扫描结果保持可用")
            self.show_toast(f"已带回编码 {codec}，结果保持可用", kind="success")
        elif outcome == "changed":
            self.set_status(
                f"源编码已改为 {codec}，旧结果已过期，请点击「重新扫描」", kind="warning",
            )
            self.show_toast(f"源编码已更新为 {codec}，请重新扫描", kind="warning")
        else:
            self.set_status(f"已以该文件作为唯一来源，源编码 {codec}；点击「扫描预览」开始")
            self.show_toast(f"已带回编码 {codec}，点击「扫描预览」开始", kind="info")

    def apply_encoding_to_rename(self, codec: str) -> str:
        """独立诊断页「应用到文件名转换」：写入源编码，返回附加说明。"""
        if self._closing:
            return ""
        note = self.rename_page.apply_encoding_from_preview(codec)
        self._set_active_page("rename")
        self.set_status(f"已将编码 {codec} 写入文件名转换的源编码{note}")
        return note

    # ── 文件拖拽 + 智能分发 ────────────────────────────────────
    def _setup_dnd(self) -> None:
        if self._dnd is not None:
            try:
                self._dnd.disable()
            except Exception:
                pass
            self._dnd = None
        try:
            handler = dnd.DropHandler(self.root, self.open_dropped_paths)
            if handler.enable():
                self._dnd = handler
                _log.info("已启用文件拖拽打开")
            else:
                _log.info("当前环境不支持文件拖拽打开")
        except Exception as exc:
            _log.warning("初始化文件拖拽失败: %s", exc)

    def open_dropped_paths(self, paths) -> None:
        """拖拽分发：单个文本文件 → 文本诊断；多个文件 / 文件夹 → 文件名转换。"""
        if self._closing:
            return
        paths = [p for p in (paths or []) if p]
        if not paths:
            return
        if len(paths) == 1 and os.path.isfile(paths[0]):
            self._set_active_page("preview")
            self.preview_page.start_probe(paths[0], origin=None)
            self.show_toast("已打开拖入的文件，进入文本诊断", kind="info", duration=3000)
            _log.info("拖入单个文件 → 文本诊断: %s", paths[0])
            return
        self._set_active_page("rename")
        added = self.rename_page.add_paths(paths)
        if added:
            self.show_toast(
                f"已添加拖入的 {len(added)} 个路径到文件名转换", kind="success",
            )
            _log.info("拖入 %d 个路径 → 文件名转换", len(added))

    # ── 菜单与快捷键 ────────────────────────────────────────────
    def _build_menu(self) -> None:
        """自绘菜单：保留原生菜单栏作为入口，子菜单全部换成主题化弹层。"""
        menubar = tk.Menu(self.root)
        self._menu_bar = menubar

        file_menu = StyledMenu(self.root, self.theme, min_width=250)
        self._recent_menu = file_menu
        menubar.add_cascade(label="文件", command=lambda: self._open_menu(file_menu, "文件"))

        tools_menu = StyledMenu(self.root, self.theme, min_width=240)
        tools_menu.add_section("日志")
        tools_menu.add_command(label="显示 / 隐藏运行日志    Ctrl+L",
                               command=self.toggle_log_panel)
        tools_menu.add_command(label="刷新日志", command=self.refresh_log_panel)
        tools_menu.add_command(label="清空日志", command=self.clear_logs)
        tools_menu.add_separator()
        tools_menu.add_section("目录")
        tools_menu.add_command(label="打开日志目录", command=self.open_log_dir)
        tools_menu.add_command(label="打开用户数据目录", command=self.open_user_dir)
        menubar.add_cascade(label="工具", command=lambda: self._open_menu(tools_menu, "工具"))

        help_menu = StyledMenu(self.root, self.theme, min_width=210)
        help_menu.add_command(label="关于    F1", command=lambda: self._shortcut_about())
        menubar.add_cascade(label="帮助", command=lambda: self._open_menu(help_menu, "帮助"))

        # 无 cascade 子菜单时 tk 不会自动画下拉箭头，用「▾」显式标识
        for label in ("文件", "工具", "帮助"):
            try:
                menubar.entryconfigure(label, label=f"{label} ▾")
            except Exception:
                pass

        self.root.config(menu=menubar)
        self._refresh_recent_menu()

    def _open_menu(self, menu, label: str) -> None:
        """定位菜单栏项并在其下方弹出自绘菜单。"""
        if label == "文件":
            self._fill_recent_menu(menu)
            menu.add_separator()
            menu.add_command(label="打开文本文件…    Ctrl+O",
                             command=lambda: self._shortcut_open_file())
            menu.add_separator()
            menu.add_command(label="退出    Ctrl+Q",
                             command=lambda: self._shortcut_close())
        y = self.root.winfo_rooty() + self.theme.px(30)
        idx = {"文件": 0, "工具": 1, "帮助": 2}.get(label, 0)
        x = self.root.winfo_rootx() + self.theme.px(12) + idx * self.theme.px(46)
        menu.show(x, y)

    def _bind_shortcuts(self) -> None:
        bindings = (
            ("<Control-o>", self._shortcut_open_file),
            ("<Control-O>", self._shortcut_open_file),
            ("<Control-Key-1>", lambda e: self._shortcut_page("rename")),
            ("<Control-Key-2>", lambda e: self._shortcut_page("preview")),
            ("<Control-l>", self._shortcut_toggle_log),
            ("<Control-L>", self._shortcut_toggle_log),
            ("<Control-q>", lambda e: self._shortcut_close()),
            ("<Control-Q>", lambda e: self._shortcut_close()),
            ("<F1>", self._shortcut_about),
            ("<F5>", self._shortcut_refresh),
            ("<Escape>", self._shortcut_cancel),
        )
        for sequence, handler in bindings:
            try:
                self.root.bind_all(sequence, handler)
            except Exception:
                pass

    def _shortcut_open_file(self, event=None):
        self._set_active_page("preview")
        if self._busy or getattr(self.preview_page, "_busy", False):
            self.set_status("后台任务进行中，请等待完成或按 Esc 取消", kind="warning")
        else:
            self.preview_page.open_file()
        return "break"

    def _shortcut_page(self, key: str):
        self._set_active_page(key)
        return "break"

    def _shortcut_toggle_log(self, event=None):
        self.toggle_log_panel()
        return "break"

    def _shortcut_close(self):
        self.on_close()
        return "break"

    def _shortcut_about(self, event=None):
        self.show_about()
        return "break"

    def _shortcut_refresh(self, event=None):
        if self.active_page == "preview":
            self.preview_page.reprobe()
        else:
            self.rename_page.refresh_preview()
        return "break"

    def _shortcut_cancel(self, event=None):
        if self.active_page == "preview":
            self.preview_page.cancel_current_job()
        else:
            self.rename_page.cancel_current_job()
        return "break"

    # ── 运行日志面板 ────────────────────────────────────────────
    def toggle_log_panel(self) -> None:
        theme = self.theme
        if self._log_visible:
            try:
                self.log_frame.pack_forget()
            except Exception:
                pass
            self._log_visible = False
            self.log_btn_var.set("运行日志 ▾")
        else:
            self.refresh_log_panel()
            try:
                # 插在主区域之前的打包顺序：状态栏贴底 → 日志面板贴底 → 主区域填满剩余
                self.log_frame.pack(side=tk.BOTTOM, fill=tk.X, before=self._main_area)
            except Exception:
                pass
            self._log_visible = True
            self.log_btn_var.set("运行日志 ▴")
        if self._sidebar_log_label is not None:
            try:
                self._sidebar_log_label.configure(
                    text="收起运行日志" if self._log_visible else "运行日志",
                )
            except Exception:
                pass

    def refresh_log_panel(self) -> None:
        if self.log_text is None:
            return
        try:
            content = core_log.read_log_tail(300)
        except Exception as exc:
            content = f"（读取日志失败：{exc}）"
        self.log_text.configure(state=tk.NORMAL)
        self.log_text.delete("1.0", tk.END)
        self.log_text.insert("1.0", content or "（暂无日志）")
        self.log_text.see(tk.END)
        self.log_text.configure(state=tk.DISABLED)

    def clear_logs(self) -> None:
        if not messagebox.askyesno("确认", "确定要清空当前日志文件吗？", parent=self.root):
            return
        core_log.clear_log()
        _log.info("日志已清空")
        if self._log_visible:
            self.refresh_log_panel()
        self.set_status("日志已清空")

    def open_log_dir(self) -> None:
        path = config.get_log_dir()
        try:
            path.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        self._open_directory(path)

    def open_user_dir(self) -> None:
        path = config.get_user_dir()
        try:
            path.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        self._open_directory(path)

    def _open_directory(self, path) -> None:
        try:
            if sys.platform == "win32":
                os.startfile(str(path))
            elif sys.platform == "darwin":
                import subprocess
                subprocess.Popen(["open", str(path)])
            else:
                import subprocess
                subprocess.Popen(["xdg-open", str(path)])
        except Exception as exc:
            _log.error("打开目录失败 %s: %s", path, exc)
            dialogs.show_error(self.root, "打开失败", f"无法打开目录：\n{path}\n\n{exc}")

    def show_about(self) -> None:
        dialogs.show_text_dialog(
            self.root, self.theme, "关于",
            f"{APP_DISPLAY_NAME} v{__version__}",
            "零第三方依赖的批量文件名编码转换与文本乱码诊断工具。\n"
            "仅使用 Python 标准库（tkinter）。\n\n"
            "工作区：\n"
            "  · 文件名转换：选择来源 → 设置编码 → 审核预览 → 执行重命名，可随时撤销\n"
            "  · 文本诊断：候选编码点评选即预览、可疑字符高亮定位、另存为转码、导出诊断报告\n"
            "  · 往返流程：审核表每行「预览」跳转文本诊断，选中编码后「带回编码并返回」\n\n"
            "拖拽分发：单个文件 → 文本诊断；多个文件 / 文件夹 → 文件名转换\n\n"
            "快捷键：\n"
            "  Ctrl+O 打开文本文件   Ctrl+1 / Ctrl+2 切换工作区   Ctrl+L 运行日志\n"
            "  F5 重新扫描 / 重新探测   Esc 取消当前任务   F1 关于   Ctrl+Q 退出",
        )

    # ── 多显示器 DPI 变化（T-E）─────────────────────────────────
    def _bind_dpi_watch(self) -> None:
        try:
            self.root.bind("<Configure>", self._on_root_configure, add="+")
        except Exception as exc:
            _log.warning("绑定 DPI 监听失败: %s", exc)

    def _on_root_configure(self, event=None) -> None:
        if self._closing:
            return
        if event is not None and getattr(event, "widget", None) is not self.root:
            return
        # 缩放期间暂停拖拽消息的 ctypes 回调，避免每条 Windows 消息都跨语言边界。
        if self._dnd is not None:
            self._dnd.pause()
        # 只需一个待处理定时器：反复 after_cancel + after 会增加事件循环开销。
        if self._dpi_check_id is not None:
            return
        try:
            self._dpi_check_id = self.root.after(260, self._check_dpi_change)
        except Exception:
            self._dpi_check_id = None

    def _check_dpi_change(self) -> None:
        self._dpi_check_id = None
        if self._closing:
            return
        if self._dnd is not None:
            self._dnd.resume()
        try:
            scale = ui_theme.get_dpi_scale(self.root)
        except Exception:
            return
        if abs(scale - self.theme.scale) >= 0.05:
            _log.info("检测到显示器 DPI 变化：%.2f -> %.2f，重建界面适配",
                      self.theme.scale, scale)
            self._rebuild_for_dpi()

    def _capture_ui_state(self) -> dict:
        state: dict = {
            "log_visible": self._log_visible,
            "status": self.status_var.get(),
            "active_page": self.active_page,
            "rename": None,
            "preview": None,
        }
        try:
            if self.rename_page is not None:
                state["rename"] = self.rename_page.export_state()
        except Exception:
            _log.exception("导出文件名转换页状态失败")
        try:
            if self.preview_page is not None:
                state["preview"] = self.preview_page.export_state()
        except Exception:
            _log.exception("导出文本诊断页状态失败")
        return state

    def _restore_ui_state(self, state: dict) -> None:
        try:
            rstate = state.get("rename")
            if rstate and self.rename_page is not None:
                self.rename_page.import_state(rstate)
        except Exception:
            _log.exception("恢复文件名转换页状态失败")
        try:
            pstate = state.get("preview")
            if pstate and self.preview_page is not None:
                self.preview_page.import_state(pstate)
        except Exception:
            _log.exception("恢复文本诊断页状态失败")
        if state.get("log_visible") and not self._log_visible:
            self.toggle_log_panel()
        page = state.get("active_page") or "rename"
        self._set_active_page(page if page in _PAGE_LABELS else "rename")
        status = state.get("status")
        if status:
            self.status_var.set(status)

    def _destroy_ui(self) -> None:
        if self._meta_after is not None:
            try:
                self.root.after_cancel(self._meta_after)
            except Exception:
                pass
            self._meta_after = None
        if self._nav_hover_after is not None:
            try:
                self.root.after_cancel(self._nav_hover_after)
            except Exception:
                pass
            self._nav_hover_after = None
        for page in (self.rename_page, self.preview_page):
            if page is not None:
                try:
                    page.on_close()
                except Exception:
                    pass
        try:
            self.toast.hide()
        except Exception:
            pass
        try:
            self.root.config(menu="")
        except Exception:
            pass
        for widget in (self._main_area, self.log_frame, self._status_bar):
            if widget is not None:
                try:
                    widget.destroy()
                except Exception:
                    pass
        self._main_area = None
        self._sidebar = None
        self._topbar = None
        self._content = None
        self._center_frame = None
        self._context_rail = None
        self._rail_steps = []
        self._rail_collapse = None
        self._rename_host = None
        self._preview_host = None
        self._status_bar = None
        self._status_dot = None
        self._status_label = None
        self._status_log_label = None
        self.progress = None
        self.log_frame = None
        self._log_frame = None
        self.log_text = None
        self._nav_items = {}
        self.recent_list = None
        self._recent_all_link = None
        self._sidebar_log_label = None
        self._topbar_log_btn = None
        self.rename_page = None
        self.preview_page = None
        for attr in ("_recent_menu", "_all_recent_menu"):
            menu = getattr(self, attr, None)
            if menu is not None:
                try:
                    menu.destroy()
                except Exception:
                    pass
                setattr(self, attr, None)
        self._menu_bar = None
        self._log_visible = False

    def _rebuild_for_dpi(self) -> None:
        if self._closing:
            return
        state = self._capture_ui_state()
        self._destroy_ui()
        try:
            self.theme = Theme(self.root)
            self.toast = Toast(self.root, self.theme)
        except Exception:
            _log.exception("重建主题失败")
            return
        self._build_all()
        initial_window_size(self.root, self.theme)
        self._restore_ui_state(state)
        self._setup_dnd()

    # ── 关闭 ────────────────────────────────────────────────────
    def on_close(self) -> None:
        if self._closing:
            return
        try:
            rename_busy = bool(getattr(self.rename_page, "_busy", False))
            preview_busy = bool(getattr(self.preview_page, "_busy", False))
        except Exception:
            rename_busy = preview_busy = False
        if rename_busy or preview_busy:
            if not messagebox.askyesno(
                "确认退出", "后台任务仍在进行中，现在退出会中断当前任务。\n\n确定要退出吗？",
                parent=self.root,
            ):
                return
        self._closing = True
        for attr in ("_dpi_check_id", "_meta_after", "_nav_hover_after"):
            aid = getattr(self, attr, None)
            if aid is not None:
                try:
                    self.root.after_cancel(aid)
                except Exception:
                    pass
                setattr(self, attr, None)
        if self._dnd is not None:
            try:
                self._dnd.disable()
            except Exception:
                pass
            self._dnd = None
        try:
            self.toast.hide()
        except Exception:
            pass
        for page in (self.rename_page, self.preview_page):
            if page is not None:
                try:
                    page.on_close()
                except Exception:
                    pass
        _log.info("应用关闭")
        try:
            self.root.destroy()
        except Exception:
            pass
