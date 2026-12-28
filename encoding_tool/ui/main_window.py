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
import time
import tkinter as tk
from tkinter import messagebox, ttk

from .. import __version__, config
from ..config import APP_DISPLAY_NAME, Colors, Components, Motion, Primitives
from ..core import log as core_log, recent
from . import debounce, dialogs, dnd
from . import theme as ui_theme
from . import shapes
from .scrollbar import ScrollBar
from .animation import tween
from .chrome import FramelessWindow
from .theme import Theme, apply_app_icon, initial_window_size
from .toast import Toast
from .widgets import (
    FlatButton,
    HoverRow,
    RoundedBox,
    StyledMenu,
    draw_icon,
    draw_round_rect,
    make_kbd,
)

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
    "rename": "拖入文件或文件夹即可开始",
    "preview": "把单个文本文件拖入窗口即可诊断",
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
        self._meta_after = None
        self._nav_hover = None
        self._nav_layer: tk.Canvas | None = None
        self._nav_pill_y: float | None = None
        self._nav_pill_tween = None
        self._dnd = None
        self._recent_menu = None
        self._all_recent_menu = None
        self._menu_bar = None
        self._menu_row = None
        self._top_menus = {}
        self._menu_buttons = {}
        self._busy = False
        self._cancel_cb = None
        self._status_kind = "idle"
        self._add_menu_open = False
        self._add_anim_id = None
        self._add_panel = None
        self._add_btn = None
        self._add_menu_host = None
        self.paths_list = None
        self._shortcuts_bound = False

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
        self._sidebar_log_btn = None
        self._sidebar_log_hover = False
        self._sidebar_log_text = "运行日志"
        self.rename_page = None
        self.preview_page = None

        self.active_page = "rename"

        self.status_var = tk.StringVar(
            value="就绪 — 拖入文件或文件夹，或点击左侧「+」添加来源"
        )
        self.crumb_var = tk.StringVar(value="工作台 / 文件名转换")
        self.topbar_hint_var = tk.StringVar(value=_TOP_HINTS["rename"])
        self.status_meta_var = tk.StringVar(value="")
        self.log_btn_var = tk.StringVar(value="运行日志 ▾")
        self._recent_all_var = tk.StringVar(value="查看全部")

        self.theme = Theme(root)
        self.toast = Toast(root, self.theme)
        self.chrome = FramelessWindow(root, on_close=self.on_close)
        self._prewarm_id = None
        root.bind("<Button-1>", self._on_root_click_add_menu, add="+")
        self._build_all()

        root.protocol("WM_DELETE_WINDOW", self.on_close)
        initial_window_size(root, self.theme)
        self._setup_dnd()
        self._bind_dpi_watch()
        # 让隐藏页在首个空闲拍里按真实窗口尺寸预热一次排版（见 _prewarm_pages）
        self._schedule_prewarm()

    # ── 布局 ────────────────────────────────────────────────────
    def _build_all(self) -> None:
        self._log_visible = False
        self._busy = False
        self._cancel_cb = None
        self._status_kind = "idle"
        self._nav_items = {}
        self._nav_hover = None
        self._nav_layer = None
        self._nav_pill_y = None
        self._nav_pill_tween = None
        self.root.title(f"{APP_DISPLAY_NAME} v{__version__}")
        apply_app_icon(self.root)
        self.root.configure(bg=Colors.BG_MAIN)
        self._build_status_bar()
        self._build_log_panel()
        self._build_menu()
        self._build_main_area()
        self._bind_shortcuts()
        self._refresh_recent_sidebar()
        self._refresh_recent_menu()
        self.refresh_paths_sidebar()
        self._style_nav()
        self._set_active_page(self.active_page if self.active_page in _PAGE_LABELS else "rename")
        self._apply_status_style("idle")
        self._poll_meta()
        # 无边框窗口的缩放把手挂在根窗口顶层，重建后需重新安放（幂等）；
        # apply_app_icon 的 iconbitmap 会重建 HWND，exstyle / DWM 属性需重新挂载。
        try:
            self.chrome.install_handles()
            self.chrome.refresh_win32()
        except Exception:
            _log.exception("安装缩放把手 / 刷新窗口属性失败")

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

        content = tk.Frame(right, bg=Colors.BG_MAIN)
        content.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        self._content = content

        # host 负责挂载切换（place 铺满 / 卸载），inner 铺满 host 承载页面
        self._rename_host = tk.Frame(content, bg=Colors.BG_MAIN)
        self._preview_host = tk.Frame(content, bg=Colors.BG_MAIN)
        self._rename_inner = tk.Frame(self._rename_host, bg=Colors.BG_MAIN)
        self._preview_inner = tk.Frame(self._preview_host, bg=Colors.BG_MAIN)
        for inner in (self._rename_inner, self._preview_inner):
            inner.place(relx=0, rely=0, relwidth=1, relheight=1)

        from .preview_page import PreviewPage
        from .rename_page import RenamePage

        self.rename_page = RenamePage(self._rename_inner, self)
        self.rename_page.frame.pack(fill=tk.BOTH, expand=True)
        self.preview_page = PreviewPage(self._preview_inner, self)
        self.preview_page.frame.pack(fill=tk.BOTH, expand=True)

    def _build_context_rail(self, parent) -> None:
        """右侧上下文栏：随当前页切换任务进展 / 快捷操作 / 当前文件。"""
        theme = self.theme
        px = theme.px
        rail = tk.Frame(parent, bg=Colors.BG_SIDEBAR, width=px(170), bd=0,
                        highlightthickness=0)
        rail.pack(side=tk.RIGHT, fill=tk.Y)
        rail.pack_propagate(False)
        self._context_rail = rail
        self._rail_steps = []
        self._rail_page = None
        self._rail_collapse = None
        self._rail_file_var = tk.StringVar(value="尚未选择文件")
        self._rail_hidden = False
        self._rail_manual = False
        self._render_context_rail(force=True)

    def _make_rail_action(self, parent, label: str, command) -> None:
        theme = self.theme
        px = theme.px
        row = HoverRow(parent, theme, bg=Colors.BG_SIDEBAR, hover_bg=Colors.BG_SUBTLE,
                       radius=9)
        row.pack(fill=tk.X, pady=(px(3), 0))
        lbl = tk.Label(
            row.body, text=label, font=theme.fonts["small"],
            fg=Colors.TEXT_SECONDARY, bg=Colors.BG_SIDEBAR, anchor=tk.W,
            cursor="hand2",
        )
        lbl.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=px(8), pady=px(6))

        def paint(hover: bool) -> None:
            row.set_hover(hover)
            color = row.bg_color
            try:
                lbl.configure(bg=color, fg=Colors.TEXT_PRIMARY if hover
                              else Colors.TEXT_SECONDARY)
            except Exception:
                pass

        for w in (row, lbl):
            w.bind("<Button-1>", lambda _e, c=command: c())
            w.bind("<Enter>", lambda _e: paint(True))
            w.bind("<Leave>", lambda _e: paint(False))

    def _render_context_rail(self, force: bool = False) -> None:
        rail = getattr(self, "_context_rail", None)
        if rail is None:
            return
        page = self.active_page
        if not force and getattr(self, "_rail_page", None) == page and rail.winfo_children():
            return
        self._rail_page = page
        for child in rail.winfo_children():
            child.destroy()
        theme = self.theme
        px = theme.px
        head = tk.Frame(rail, bg=Colors.BG_SIDEBAR)
        head.pack(fill=tk.X, padx=px(18), pady=(px(18), px(12)))
        tk.Label(
            head, text=_PAGE_LABELS.get(page, "工作台"), font=theme.fonts["h3"],
            fg=Colors.TEXT_STRONG, bg=Colors.BG_SIDEBAR, anchor=tk.W,
        ).pack(side=tk.LEFT, fill=tk.X, expand=True)
        collapse = tk.Label(
            head, text="›" if getattr(self, "_rail_hidden", False) else "‹",
            font=theme.fonts["title"], fg=Colors.TEXT_MUTED,
            bg=Colors.BG_SIDEBAR, cursor="hand2",
        )
        collapse.pack(side=tk.RIGHT)
        collapse.bind("<Button-1>", lambda _e: self.toggle_context_rail())
        self._rail_collapse = collapse

        def section(title: str) -> tk.Frame:
            box = tk.Frame(rail, bg=Colors.BG_SIDEBAR)
            box.pack(fill=tk.X, padx=px(18), pady=(px(12), 0))
            tk.Label(
                box, text=title, font=theme.fonts["tiny"],
                fg=Colors.TEXT_FAINT, bg=Colors.BG_SIDEBAR, anchor=tk.W,
            ).pack(anchor=tk.W)
            return box

        if page == "preview":
            steps = (
                ("open", "打开或拖入文件"),
                ("codec", "选择候选编码"),
                ("verify", "核对可疑字符"),
                ("deliver", "另存或带回编码"),
            )
            actions = (
                ("打开文件", self._rail_open_file),
                ("返回文件名转换", lambda: self._set_active_page("rename")),
                ("显示 / 隐藏日志", self.toggle_log_panel),
                ("导出诊断报告", self._rail_export),
            )
        else:
            steps = (
                ("scheme", "设置编码方案"),
                ("review", "审核转换结果"),
                ("done", "执行并验证"),
            )
            actions = (
                ("添加文件", self._rail_add_files),
                ("打开文本诊断", lambda: self._set_active_page("preview")),
                ("显示 / 隐藏日志", self.toggle_log_panel),
                ("打开用户数据目录", self.open_user_dir),
            )

        progress = section("任务进展")
        self._rail_steps = []
        for key, label in steps:
            row = tk.Frame(progress, bg=Colors.BG_SIDEBAR)
            row.pack(fill=tk.X, pady=(px(7), 0))
            dot = tk.Canvas(row, width=px(15), height=px(15), bg=Colors.BG_SIDEBAR,
                            highlightthickness=0, bd=0)
            dot.pack(side=tk.LEFT)
            lbl = tk.Label(
                row, text=label, font=theme.fonts["small"],
                fg=Colors.TEXT_SECONDARY, bg=Colors.BG_SIDEBAR, anchor=tk.W,
                wraplength=px(126), justify=tk.LEFT,
            )
            lbl.pack(side=tk.LEFT, padx=(px(8), 0), fill=tk.X, expand=True)
            self._rail_steps.append((dot, lbl, key))

        quick = section("快捷操作")
        for label, cmd in actions:
            self._make_rail_action(quick, label, cmd)

        current = section("当前文件")
        tk.Label(
            current, textvariable=self._rail_file_var, font=theme.fonts["small"],
            fg=Colors.TEXT_SECONDARY, bg=Colors.BG_SIDEBAR, anchor=tk.W, justify=tk.LEFT,
            wraplength=px(130),
        ).pack(fill=tk.X, pady=(px(7), 0))
        self.refresh_context_rail()

    def _rail_add_files(self) -> None:
        self._set_active_page("rename")
        self.rename_page.select_files()

    def _rail_open_file(self) -> None:
        self._set_active_page("preview")
        self.preview_page.open_file()

    def _rail_export(self) -> None:
        self._set_active_page("preview")
        self.preview_page.export_diagnostic()

    def _rail_progress_state(self) -> tuple[set[str], str | None]:
        """返回 (已完成步骤集合, 当前步骤 key)。"""
        done: set[str] = set()
        current: str | None = None
        try:
            if self.active_page == "preview":
                page = self.preview_page
                if page.current_path:
                    done.add("open")
                if page.selected_codec:
                    done.add("codec")
                if page.selected_codec and page.results:
                    done.add("verify")
                if getattr(page, "delivered", False):
                    done.add("deliver")
                for key in ("open", "codec", "verify", "deliver"):
                    if key not in done:
                        current = key
                        break
                return done, current
            state = self.rename_page.state
            if state.paths and not state.same_encoding():
                done.add("scheme")
            if state.scan_result is not None and not state.stale and state.rows:
                done.add("review")
            if state.last_execution is not None and state.last_execution.get("success"):
                done.add("done")
            for key in ("scheme", "review", "done"):
                if key not in done:
                    current = key
                    break
        except Exception:
            pass
        return done, current

    def refresh_context_rail(self) -> None:
        if not hasattr(self, "_rail_steps"):
            return
        if getattr(self, "_rail_page", None) != self.active_page:
            self._render_context_rail()
            return
        px = self.theme.px
        done, current = self._rail_progress_state()
        for dot, lbl, key in self._rail_steps:
            is_done = key in done
            is_current = (key == current) and not is_done
            if is_done:
                fg = Colors.TEXT_SECONDARY
            elif is_current:
                fg = Colors.PRIMARY_SOFT_FG
            else:
                fg = Colors.TEXT_FAINT
            try:
                shapes.aa_clear(dot)
                s = px(15)
                dbg = str(dot.cget("bg"))
                if is_done:
                    shapes.draw_circle(dot, s / 2.0, s / 2.0, s,
                                       fill=Colors.SUCCESS_BG, bg=dbg)
                    shapes.draw_ring(dot, s / 2.0, s / 2.0, s,
                                     thickness=1.5, fill=Colors.SUCCESS, bg=dbg)
                    dot.create_line(px(4), px(7.5), px(6.5), px(10), fill=Colors.SUCCESS, width=2)
                    dot.create_line(px(6.5), px(10), px(11), px(4.5), fill=Colors.SUCCESS, width=2)
                elif is_current:
                    shapes.draw_ring(dot, s / 2.0, s / 2.0, s,
                                     thickness=2, fill=Colors.PRIMARY, bg=dbg)
                else:
                    shapes.draw_ring(dot, s / 2.0, s / 2.0, s,
                                     thickness=1, fill=Colors.BORDER_STRONG, bg=dbg)
                lbl.configure(fg=fg, font=self.theme.fonts["small_bold"] if is_current
                              else self.theme.fonts["small"])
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

    def _on_area_configure(self, event) -> None:
        if event.widget is not self._main_area or self._closing:
            return
        rail = getattr(self, "_context_rail", None)
        if rail is None or getattr(self, "_rail_manual", False):
            return
        # 物理像素阈值 + 迟滞：避免临界宽度反复 pack/unpack 抖动
        shown = bool(rail.winfo_manager())
        if not shown and event.width >= self.theme.px(1280):
            rail.pack(side=tk.RIGHT, fill=tk.Y, before=getattr(self, "_center_frame", None))
            self._rail_hidden = False
            try:
                self._rail_collapse.configure(text="‹")
            except Exception:
                pass
        elif shown and event.width < self.theme.px(1200):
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
        logo_size = px(32)
        logo = tk.Canvas(brand, width=logo_size, height=logo_size, bg=Colors.BG_SIDEBAR,
                         highlightthickness=0, bd=0)
        logo.pack(side=tk.LEFT)
        draw_round_rect(logo, 0, 0, logo_size, logo_size, px(10), fill=Colors.PRIMARY)
        draw_icon(logo, "swap", Colors.FG_ON_ACCENT, px(18), cx=logo_size / 2,
                  cy=logo_size / 2, stroke=1.6)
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

        # 当前任务（路径列表 + 「+」添加菜单）
        task_head = tk.Frame(sidebar, bg=Colors.BG_SIDEBAR)
        task_head.pack(fill=tk.X, padx=px(20), pady=(px(16), px(2)))
        tk.Label(
            task_head, text="当前任务", font=theme.fonts["small_bold"],
            fg=Colors.TEXT_FAINT, bg=Colors.BG_SIDEBAR,
        ).pack(side=tk.LEFT)
        self._add_btn = tk.Canvas(
            task_head, width=px(24), height=px(24), bg=Colors.BG_SIDEBAR,
            highlightthickness=0, bd=0, cursor="hand2",
        )
        self._add_btn.pack(side=tk.RIGHT)
        self._add_btn.bind("<Button-1>", lambda _e: self._toggle_add_menu())
        self._add_menu_host = tk.Frame(sidebar, bg=Colors.BG_SIDEBAR)
        self._add_menu_host.pack(fill=tk.X, padx=px(10))
        self.paths_list = tk.Frame(sidebar, bg=Colors.BG_SIDEBAR)
        self.paths_list.pack(fill=tk.X, padx=px(10))
        self._paint_add_btn()

        # 最近处理
        recent_head = tk.Frame(sidebar, bg=Colors.BG_SIDEBAR)
        recent_head.pack(fill=tk.X, padx=px(20), pady=(px(14), px(4)))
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

    # ── 左侧「+」展开菜单与当前任务列表 ─────────────────────────
    def _paint_add_btn(self) -> None:
        btn = getattr(self, "_add_btn", None)
        if btn is None:
            return
        try:
            px = self.theme.px
            size = px(24)
            shapes.aa_clear(btn)
            if self._add_menu_open:
                fill, fg, text = Colors.PRIMARY, Colors.FG_ON_ACCENT, "×"
            else:
                fill, fg, text = Colors.BG_SUBTLE, Colors.TEXT_SECONDARY, "+"
            shapes.draw_circle(btn, size / 2.0, size / 2.0, size,
                               fill=fill, bg=str(btn.cget("bg")))
            btn.create_text(size / 2, size / 2, text=text, fill=fg,
                            font=self.theme.fonts["body_bold"])
        except Exception:
            pass

    def _paint_menu_row(self, row, plus, txt, hover: bool) -> None:
        try:
            row.set_hover(hover)
            bg = row.bg_color
        except Exception:
            bg = Colors.BG_SUBTLE if hover else Colors.BG_CARD
        for w in (plus, txt, getattr(plus, "master", None)):
            if w is None:
                continue
            try:
                w.configure(bg=bg)
            except Exception:
                pass

    def _ensure_add_panel(self):
        panel = getattr(self, "_add_panel", None)
        if panel is not None:
            try:
                if panel.winfo_exists():
                    return panel
            except Exception:
                pass
        theme = self.theme
        px = theme.px
        host = self._add_menu_host
        if host is None:
            return None
        panel = RoundedBox(
            host, theme, bg=Colors.BG_CARD, border=Colors.PRIMARY_SOFT_BORDER,
            radius=12, shadow=True, auto_height=False,
        )
        rows = tk.Frame(panel.body, bg=Colors.BG_CARD)
        rows.pack(fill=tk.X, padx=px(6), pady=px(6))
        for label, command in (
            ("添加文件", self._sidebar_add_files),
            ("添加文件夹", self._sidebar_add_folder),
        ):
            row = HoverRow(rows, theme, bg=Colors.BG_CARD, hover_bg=Colors.BG_SUBTLE,
                           radius=8, pad=0)
            row.pack(fill=tk.X, pady=px(1))
            content = tk.Frame(row.body, bg=Colors.BG_CARD)
            content.pack(fill=tk.X)
            plus = tk.Label(
                content, text="+", font=theme.fonts["small_bold"],
                fg=Colors.PRIMARY_SOFT_FG, bg=Colors.BG_CARD, width=2,
            )
            plus.pack(side=tk.LEFT, padx=(px(4), 0), pady=px(5))
            txt = tk.Label(
                content, text=label, font=theme.fonts["small_bold"],
                fg=Colors.TEXT_PRIMARY, bg=Colors.BG_CARD, anchor=tk.W,
            )
            txt.pack(side=tk.LEFT, padx=(px(2), px(8)), pady=px(5), fill=tk.X,
                     expand=True)
            for w in (row, content, plus, txt):
                w.bind("<Button-1>", lambda _e, c=command: c())
                w.bind("<Enter>", lambda _e, r=row, p=plus, x=txt: self._paint_menu_row(r, p, x, True))
                w.bind("<Leave>", lambda _e, r=row, p=plus, x=txt: self._paint_menu_row(r, p, x, False))
        self._add_panel = panel
        return panel

    def _toggle_add_menu(self) -> None:
        self._set_add_menu(not self._add_menu_open, animate=True)

    def _set_add_menu(self, open_: bool, *, animate: bool = True) -> None:
        open_ = bool(open_)
        if self._add_anim_id is not None:
            try:
                self.root.after_cancel(self._add_anim_id)
            except Exception:
                pass
            self._add_anim_id = None
        px = self.theme.px
        target = px(68)
        if open_:
            panel = self._ensure_add_panel()
            if panel is None:
                return
            self._add_menu_open = True
            self._paint_add_btn()
            try:
                if not panel.winfo_manager():
                    panel.pack(fill=tk.X, pady=(0, px(4)))
                panel.pack_propagate(False)
                panel.configure(height=target if not animate else 0)
            except Exception:
                pass
            if animate:
                self._animate_add_panel(0.0, 1.0)
        else:
            was_open = self._add_menu_open
            self._add_menu_open = False
            self._paint_add_btn()
            panel = getattr(self, "_add_panel", None)
            if panel is None:
                return
            if not animate:
                try:
                    panel.pack_forget()
                    panel.configure(height=0)
                except Exception:
                    pass
                return
            if was_open:
                self._animate_add_panel(1.0, 0.0)

    def _animate_add_panel(self, start: float, end: float, t0: float | None = None) -> None:
        panel = getattr(self, "_add_panel", None)
        if panel is None or self._closing:
            return
        if t0 is None:
            t0 = time.monotonic()
        target = self.theme.px(68)
        duration = 0.18

        def step():
            self._add_anim_id = None
            if self._closing or panel is None:
                return
            try:
                if not panel.winfo_exists():
                    return
            except Exception:
                return
            t = min(1.0, max(0.0, (time.monotonic() - t0) / duration))
            eased = 1.0 - (1.0 - t) ** 3
            factor = start + (end - start) * eased
            try:
                if end <= 0.0 and t >= 1.0:
                    panel.pack_forget()
                    panel.configure(height=0)
                    return
                panel.configure(height=max(0, int(target * factor)))
            except Exception:
                return
            if t < 1.0:
                try:
                    self._add_anim_id = self.root.after(20, step)
                except Exception:
                    self._add_anim_id = None

        step()

    def _on_root_click_add_menu(self, event) -> None:
        if not self._add_menu_open:
            return
        node = getattr(event, "widget", None)
        while node is not None:
            if node is self._add_btn or node is self._add_panel or node is self._add_menu_host:
                return
            node = getattr(node, "master", None)
        self._set_add_menu(False, animate=False)

    def _sidebar_add_files(self) -> None:
        self._set_add_menu(False, animate=False)
        self._set_active_page("rename")
        if self.rename_page is not None:
            self.rename_page.select_files()

    def _sidebar_add_folder(self) -> None:
        self._set_add_menu(False, animate=False)
        self._set_active_page("rename")
        if self.rename_page is not None:
            self.rename_page.select_folder()

    def _sidebar_remove_path(self, path: str) -> None:
        if self.rename_page is not None:
            self.rename_page.remove_path(path)

    def _sidebar_clear_paths(self) -> None:
        if self.rename_page is not None:
            self.rename_page.clear_paths()

    def refresh_paths_sidebar(self) -> None:
        """刷新侧栏「当前任务」路径列表（可移除 / 清空）。"""
        parent = getattr(self, "paths_list", None)
        if parent is None:
            return
        try:
            for child in parent.winfo_children():
                child.destroy()
        except Exception:
            return
        paths: list[str] = []
        try:
            if self.rename_page is not None:
                paths = list(self.rename_page.state.paths)
        except Exception:
            paths = []
        theme = self.theme
        px = theme.px
        if not paths:
            tk.Label(
                parent, text="尚未添加文件或文件夹", font=theme.fonts["small"],
                fg=Colors.TEXT_FAINT, bg=Colors.BG_SIDEBAR, anchor=tk.W,
            ).pack(fill=tk.X, padx=px(12), pady=px(6))
            return
        limit = 4
        for path in paths[:limit]:
            self._make_path_row(parent, path)
        if len(paths) > limit:
            tk.Label(
                parent, text=f"… 另有 {len(paths) - limit} 个路径",
                font=theme.fonts["small"], fg=Colors.TEXT_FAINT,
                bg=Colors.BG_SIDEBAR, anchor=tk.W,
            ).pack(fill=tk.X, padx=px(12), pady=px(2))
        clear = tk.Label(
            parent, text=f"清空全部（{len(paths)}）", font=theme.fonts["small"],
            fg=Colors.PRIMARY_SOFT_FG, bg=Colors.BG_SIDEBAR, cursor="hand2", anchor=tk.W,
        )
        clear.pack(fill=tk.X, padx=px(12), pady=(px(2), px(4)))
        clear.bind("<Button-1>", lambda _e: self._sidebar_clear_paths())

    def _make_path_row(self, parent, path: str) -> None:
        theme = self.theme
        px = theme.px
        row = HoverRow(parent, theme, bg=Colors.BG_SIDEBAR, hover_bg=Colors.BG_HOVER,
                       radius=10)
        row.pack(fill=tk.X, pady=px(1))
        inner = tk.Frame(row.body, bg=Colors.BG_SIDEBAR)
        inner.pack(fill=tk.X, padx=px(6), pady=px(4))
        ic = tk.Canvas(inner, width=px(16), height=px(16), bg=Colors.BG_SIDEBAR,
                       highlightthickness=0, bd=0)
        ic.pack(side=tk.LEFT, padx=(px(4), px(6)), anchor="n", pady=px(2))
        draw_icon(ic, "folder" if os.path.isdir(path) else "doc", Colors.TEXT_MUTED,
                  px(14), cx=px(8), cy=px(8))
        texts = tk.Frame(inner, bg=Colors.BG_SIDEBAR)
        texts.pack(side=tk.LEFT, fill=tk.X, expand=True)
        name = os.path.basename(path.rstrip("\\/")) or path
        folder = os.path.dirname(path) or path
        name_lbl = tk.Label(
            texts, text=_elide(name, 18), font=theme.fonts["small_bold"],
            fg=Colors.TEXT_PRIMARY, bg=Colors.BG_SIDEBAR, anchor=tk.W,
        )
        name_lbl.pack(fill=tk.X, anchor=tk.W)
        dir_lbl = tk.Label(
            texts, text=_elide(folder, 22), font=theme.fonts["small"],
            fg=Colors.TEXT_FAINT, bg=Colors.BG_SIDEBAR, anchor=tk.W,
        )
        dir_lbl.pack(fill=tk.X, anchor=tk.W)
        close = tk.Label(
            inner, text="×", font=theme.fonts["small_bold"], fg=Colors.TEXT_FAINT,
            bg=Colors.BG_SIDEBAR, cursor="hand2", padx=px(4),
        )
        close.pack(side=tk.RIGHT, anchor="n")
        close.bind("<Button-1>", lambda _e, p=path: self._sidebar_remove_path(p))

        widgets = (inner, ic, texts, name_lbl, dir_lbl, close)

        def paint(hover: bool) -> None:
            row.set_hover(hover)
            color = row.bg_color
            for w in widgets:
                try:
                    w.configure(bg=color)
                except Exception:
                    pass
            try:
                ic.delete("all")
                draw_icon(ic, "folder" if os.path.isdir(path) else "doc",
                          Colors.TEXT_MUTED, px(14), cx=px(8), cy=px(8))
            except Exception:
                pass

        for w in (row, inner, ic, texts, name_lbl, dir_lbl):
            w.bind("<Button-1>", lambda _e: self._set_active_page("rename"))
            w.bind("<Enter>", lambda _e: paint(True))
            w.bind("<Leave>", lambda _e: paint(False))

    def _make_nav_item(self, parent, key: str, icon: str, label: str) -> None:
        """注册导航项到共享画布层（首项时创建层）。

        单层画布才能让选中胶囊在项之间**滑动**（每项独立 Canvas 的背景不透明，
        胶囊无法跨越边界）；点击 / 悬停按 y 坐标命中测试。
        """
        theme = self.theme
        px = theme.px
        item_h = px(Components.NAV_ITEM_H)
        pitch = item_h + px(4)
        index = len(self._nav_items)
        y0 = float(index * pitch)
        self._nav_items[key] = {
            "frame": None, "icon_name": icon, "label": label,
            "y0": y0, "y1": y0 + item_h,
        }
        if self._nav_layer is None:
            layer = tk.Canvas(parent, bg=Colors.BG_SIDEBAR, highlightthickness=0,
                              bd=0, cursor="hand2", height=pitch * 2)
            layer.pack(fill=tk.X)
            self._nav_layer = layer
            layer.bind("<Configure>", lambda _e: self._paint_nav())
            layer.bind("<Button-1>", self._on_nav_click)
            layer.bind("<Motion>", self._on_nav_motion)
            layer.bind("<Leave>", self._on_nav_leave)
        try:
            self._nav_layer.configure(height=int(pitch * len(self._nav_items)))
        except Exception:
            pass
        for item in self._nav_items.values():
            item["frame"] = self._nav_layer
        self._paint_nav()

    def _nav_key_at(self, y: float) -> str | None:
        for key, item in self._nav_items.items():
            if item["y0"] <= y < item["y1"]:
                return key
        return None

    def _on_nav_click(self, event) -> None:
        key = self._nav_key_at(event.y)
        if key is not None:
            self._set_active_page(key)

    def _on_nav_motion(self, event) -> None:
        key = self._nav_key_at(event.y)
        if key != self._nav_hover:
            self._nav_hover = key
            self._paint_nav()

    def _on_nav_leave(self, _event=None) -> None:
        if self._nav_hover is not None:
            self._nav_hover = None
            self._paint_nav()

    def _paint_nav(self) -> None:
        """整层重绘：选中胶囊（可处于滑动中间态）+ 悬停高亮 + 图标文字。"""
        layer = self._nav_layer
        if layer is None:
            return
        try:
            w = int(layer.winfo_width())
        except Exception:
            return
        if w <= 4:
            return
        theme = self.theme
        px = theme.px
        item_h = px(Components.NAV_ITEM_H)
        shapes.aa_clear(layer)

        # 悬停高亮（非激活项；即时反馈，选中胶囊才是动画主角）
        hover_key = self._nav_hover
        if hover_key and hover_key != self.active_page:
            item = self._nav_items.get(hover_key)
            if item is not None:
                shapes.draw_rrect(layer, px(Components.NAV_PILL_PAD),
                                  item["y0"],
                                  w - 2 * px(Components.NAV_PILL_PAD), item_h,
                                  px(Components.NAV_RADIUS),
                                  fill=Colors.BG_SUBTLE, bg=Colors.BG_SIDEBAR)

        # 选中胶囊（y 可为动画插值中间值）
        active_item = self._nav_items.get(self.active_page)
        pill_y = self._nav_pill_y
        if active_item is not None:
            if pill_y is None:
                pill_y = active_item["y0"]
                self._nav_pill_y = pill_y
            pill_x = px(Components.NAV_PILL_PAD)
            pill_w = w - 2 * px(Components.NAV_PILL_PAD)
            shapes.draw_rrect(layer, pill_x, pill_y, pill_w, item_h,
                              px(Components.NAV_RADIUS),
                              fill=Colors.PRIMARY_SOFT, bg=Colors.BG_SIDEBAR)
            # 左侧选中标记竖条（随胶囊一起滑动）
            cy = pill_y + item_h / 2.0
            shapes.draw_rrect(layer, pill_x + px(2), cy - px(9),
                              px(5), px(18), px(1.5),
                              fill=Colors.PRIMARY, bg=Colors.PRIMARY_SOFT)

        # 图标 + 文字
        for key, item in self._nav_items.items():
            active = key == self.active_page
            hover = (key == self._nav_hover) and not active
            cy = (item["y0"] + item["y1"]) / 2.0
            if active:
                fg, font = Colors.PRIMARY_SOFT_FG, theme.fonts["body_bold"]
                icon_color = Colors.PRIMARY
            elif hover:
                fg, font = Colors.TEXT_PRIMARY, theme.fonts["body"]
                icon_color = Colors.TEXT_PRIMARY
            else:
                fg, font = Colors.TEXT_SECONDARY, theme.fonts["body"]
                icon_color = Colors.TEXT_SECONDARY
            draw_icon(layer, item["icon_name"], icon_color, px(18),
                      cx=px(28), cy=cy)
            layer.create_text(px(44), cy, text=item["label"], anchor="w",
                              fill=fg, font=font)

    def _build_sidebar_footer(self, sidebar) -> None:
        theme = self.theme
        px = theme.px

        # 仅保留运行日志入口（圆角胶囊按钮，悬停变深）
        self._sidebar_log_hover = False
        self._sidebar_log_text = "运行日志"
        btn = tk.Canvas(sidebar, bg=Colors.BG_SIDEBAR, height=px(36),
                        highlightthickness=0, bd=0, cursor="hand2")
        btn.pack(side=tk.BOTTOM, fill=tk.X, padx=px(12), pady=(px(4), px(12)))
        btn.bind("<Configure>", lambda _e: self._paint_sidebar_log_btn())
        btn.bind("<Button-1>", lambda _e: self.toggle_log_panel())
        btn.bind("<Enter>", lambda _e: self._set_sidebar_log_hover(True))
        btn.bind("<Leave>", lambda _e: self._set_sidebar_log_hover(False))
        self._sidebar_log_btn = btn
        self._paint_sidebar_log_btn()

    def _set_sidebar_log_hover(self, hover: bool) -> None:
        self._sidebar_log_hover = bool(hover)
        self._paint_sidebar_log_btn()

    def _paint_sidebar_log_btn(self) -> None:
        btn = getattr(self, "_sidebar_log_btn", None)
        if btn is None:
            return
        theme = self.theme
        px = theme.px
        try:
            w = max(int(btn.winfo_width()), px(120))
            h = px(36)
            btn.delete("all")
            fill = Colors.BG_HOVER if self._sidebar_log_hover else Colors.BG_SUBTLE
            draw_round_rect(btn, 1, 1, w - 1, h - 1, px(11), fill=fill)
            draw_icon(btn, "log", Colors.TEXT_SECONDARY, px(15), cx=px(18),
                      cy=h / 2.0, stroke=1.6)
            btn.create_text(px(32), h / 2.0, text=self._sidebar_log_text, anchor="w",
                            fill=Colors.TEXT_SECONDARY,
                            font=theme.fonts["small_bold"])
        except Exception:
            pass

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
                shapes.aa_clear(dot)
                shapes.draw_circle(dot, size / 2.0, size / 2.0, size,
                                   fill=dot_color, bg=str(dot.cget("bg")))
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
        log_box = RoundedBox(
            body, theme, bg=Colors.FIELD_BG, border=Colors.BORDER_LIGHT,
            radius=12, shadow=False, auto_height=True,
        )
        log_box.pack(fill=tk.BOTH, expand=True)
        inner = tk.Frame(log_box.body, bg=Colors.FIELD_BG)
        inner.pack(fill=tk.BOTH, expand=True, padx=px(6), pady=px(6))
        self.log_text = tk.Text(
            inner, height=8, font=theme.fonts["mono_small"], bg=Colors.FIELD_BG,
            fg=Colors.TEXT_PRIMARY, relief="flat", borderwidth=0,
            highlightthickness=0, wrap=tk.NONE, state=tk.DISABLED,
            padx=px(4), pady=px(2),
        )
        vsb = ScrollBar(inner, orient=tk.VERTICAL, command=self.log_text.yview,
                        theme=theme, bg=Colors.FIELD_BG)
        hsb = ScrollBar(inner, orient=tk.HORIZONTAL, command=self.log_text.xview,
                        theme=theme, bg=Colors.FIELD_BG)
        self.log_text.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        self.log_text.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        inner.grid_rowconfigure(0, weight=1)
        inner.grid_columnconfigure(0, weight=1)

    # ── 工作区切换 ──────────────────────────────────────────────
    def _set_active_page(self, key: str, *, silent: bool = False) -> None:
        if key not in _PAGE_LABELS:
            key = "rename"
        self.active_page = key
        self._apply_page_hosts(key)
        self.crumb_var.set(f"工作台 / {_PAGE_LABELS[key]}")
        self.topbar_hint_var.set(_TOP_HINTS[key])
        self._style_nav()
        if not silent:
            self.update_status_meta()

    def _apply_page_hosts(self, key: str) -> None:
        """只保留当前页容器挂载（place 铺满）：隐藏页卸载后不占重绘、不进 Tab 链。

        不做整页滑入补间：Tk 里移动/挂载整页会触发数百个子窗口重排重绘
        （2× DPI 实测 50–290ms），逐帧位移只会把一次卡顿摊成假动画。
        """
        target = self._rename_host if key == "rename" else self._preview_host
        for host in (self._rename_host, self._preview_host):
            if host is None:
                continue
            try:
                if host is target:
                    if not host.winfo_manager():
                        host.place(x=0, y=0, relwidth=1, relheight=1)
                    tk.Misc.lift(host)
                elif host.winfo_manager():
                    host.place_forget()
            except Exception:
                pass

    def _schedule_prewarm(self) -> None:
        """把隐藏页排版预热挂到下一个空闲拍（此时窗口已按工作区尺寸 Configure）。"""
        if self._prewarm_id is not None:
            try:
                self.root.after_cancel(self._prewarm_id)
            except Exception:
                pass
            self._prewarm_id = None
        try:
            self._prewarm_id = self.root.after_idle(self._prewarm_pages)
        except Exception:
            self._prewarm_id = None

    def _prewarm_pages(self) -> None:
        """让隐藏页按真实尺寸完成一次排版后卸载，切页不再付首次整页布局成本。

        默认启动只挂载当前页；首次切到另一页时那一次整页排版（2× DPI 实测
        170–290ms）会冻结在点击瞬间。这里在首个空闲拍把隐藏页垫在活动页
        下方（不可见、不抢焦点）排版一次即卸载；之后每次切页只剩挂载重绘。
        """
        self._prewarm_id = None
        if self._closing or self._rename_host is None or self._preview_host is None:
            return
        active = self._rename_host if self.active_page == "rename" else self._preview_host
        inert = self._preview_host if active is self._rename_host else self._rename_host
        try:
            if not active.winfo_exists() or not inert.winfo_exists():
                return
            if inert.winfo_manager():      # 已挂载（正在显示或无隐藏页）无需预热
                return
            if not active.winfo_manager():
                active.place(x=0, y=0, relwidth=1, relheight=1)
            inert.place(x=0, y=0, relwidth=1, relheight=1)
            tk.Misc.lower(inert)            # 垫在当前页下方：预热期间不可见
            self.root.update_idletasks()    # 跑完隐藏页内部 pack 排版
            inert.place_forget()
            tk.Misc.lift(active)
        except Exception:
            _log.debug("隐藏页预热失败", exc_info=True)

    def _style_nav(self) -> None:
        """切换选中：胶囊滑向目标项（可中断，终态显式落位）。"""
        if self._nav_layer is None:
            return
        target = self._nav_items.get(self.active_page)
        if target is None:
            self._paint_nav()
            return
        target_y = target["y0"]
        cur = self._nav_pill_y
        if cur is None or abs(cur - target_y) < 0.5:
            self._nav_pill_y = target_y
            self._paint_nav()
            return
        if self._nav_pill_tween is not None:
            try:
                self._nav_pill_tween.cancel()
            except Exception:
                pass
            self._nav_pill_tween = None
        start = float(cur)

        def apply(t: float) -> None:
            self._nav_pill_y = start + (target_y - start) * t
            self._paint_nav()

        def done() -> None:
            self._nav_pill_y = float(target_y)
            self._nav_pill_tween = None
            self._paint_nav()

        if Motion.enabled():
            self._nav_pill_tween = tween(
                self.root, Primitives.DUR_NAV, apply,
                easing=Primitives.EASE_OUT, on_done=done,
            )
        else:
            done()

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
        row = HoverRow(parent, theme, bg=Colors.BG_SIDEBAR, hover_bg=Colors.BG_HOVER,
                       radius=10)
        row.pack(fill=tk.X, pady=px(1))
        inner = tk.Frame(row.body, bg=Colors.BG_SIDEBAR)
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

        widgets = (inner, ic, texts, name_lbl, dir_lbl)

        def paint(hover: bool) -> None:
            row.set_hover(hover)
            color = row.bg_color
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

        for w in (row, inner, ic, texts, name_lbl, dir_lbl):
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
        """诊断页「带回编码并返回」：单文件覆盖源编码（不污染全局配置），然后切回。"""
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
        elif outcome == "override_set":
            self.set_status(
                f"已仅将该文件的源编码设为 {codec}，其余文件保持原方案与结果"
            )
            self.show_toast(f"已仅将该文件的源编码设为 {codec}", kind="success")
        elif outcome == "override_cleared":
            self.set_status(
                f"该文件已恢复跟随全局源编码：{self.rename_page.state.src}"
            )
            self.show_toast("已恢复跟随全局源编码", kind="info")
        elif outcome == "changed":
            self.set_status(
                f"源编码已改为 {codec}，旧结果已过期，请点击「重新扫描」", kind="warning",
            )
            self.show_toast(f"源编码已更新为 {codec}，请重新扫描", kind="warning")
        elif outcome == "out_of_scope":
            self.set_status(
                "该文件不在当前任务列表中，未改动文件名转换的编码设置；"
                "可先在左侧「+」添加它再带回编码",
                kind="warning",
            )
            self.show_toast("该文件不在当前任务中，未应用带回的编码", kind="info")
        else:
            st = self.rename_page.state
            self.set_status(
                f"已以该文件作为唯一来源，源编码 {codec}、目标编码 {st.dst}；点击「扫描预览」开始"
            )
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
        """自绘标题栏：红绿灯窗口按钮 + 菜单 + 拖动区，替代原生系统标题栏。"""
        theme = self.theme
        px = theme.px
        wrap = tk.Frame(self.root, bg=Colors.BG_CARD, bd=0, highlightthickness=0)
        wrap.pack(side=tk.TOP, fill=tk.X)
        self._menu_bar = wrap

        bar = tk.Frame(wrap, bg=Colors.BG_CARD, bd=0, highlightthickness=0)
        bar.pack(fill=tk.X, padx=px(4), pady=(px(2), 0))
        self._menu_row = bar
        line = tk.Frame(wrap, bg=Colors.BORDER, height=1, bd=0, highlightthickness=0)
        line.pack(fill=tk.X)

        # Win11 标题栏按钮（最小化 / 最大化·还原 / 关闭）——最先 pack RIGHT，
        # 占据最右缘；其后的键帽 / 提示依次排在其左侧。
        try:
            self.chrome.caption_buttons(bar)
        except Exception:
            _log.exception("创建标题栏按钮失败")

        file_menu = StyledMenu(self.root, self.theme, min_width=250)
        self._recent_menu = file_menu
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
        help_menu = StyledMenu(self.root, self.theme, min_width=210)
        help_menu.add_command(label="关于    F1", command=lambda: self._shortcut_about())
        self._top_menus = {
            "文件": file_menu,
            "工具": tools_menu,
            "帮助": help_menu,
        }
        self._menu_buttons: dict[str, tk.Label] = {}
        self._menu_mnemonics = {"文件": "f", "工具": "t", "帮助": "h"}
        for label, menu in self._top_menus.items():
            key = self._menu_mnemonics[label]
            text = f"{label}({key.upper()}) ▾"
            btn = tk.Label(
                bar, text=text, font=theme.fonts["small"],
                fg=Colors.TEXT_SECONDARY, bg=Colors.BG_CARD,
                padx=px(10), pady=px(5), cursor="hand2",
                underline=text.index(key.upper()),
                takefocus=1,
            )
            btn.pack(side=tk.LEFT)
            btn.bind("<Button-1>", lambda _e, m=menu, l=label: self._open_menu(m, l))
            btn.bind("<Enter>", lambda _e, b=btn: b.configure(bg=Colors.BG_SUBTLE))
            btn.bind("<Leave>", lambda _e, b=btn: self._style_menu_button(b))
            btn.bind("<FocusIn>", lambda _e, b=btn: b.configure(
                bg=Colors.BG_SUBTLE, fg=Colors.TEXT_STRONG))
            btn.bind("<FocusOut>", lambda _e, b=btn: self._style_menu_button(b))
            # 键盘可达：Tab 聚焦后 Return / Space 打开，← → 在菜单栏内移动。
            btn.bind("<Return>", lambda _e, m=menu, l=label: self._open_menu(m, l))
            btn.bind("<space>", lambda _e, m=menu, l=label: self._open_menu(m, l))
            btn.bind("<Left>", lambda _e, l=label: self._focus_menu_button(l, -1))
            btn.bind("<Right>", lambda _e, l=label: self._focus_menu_button(l, 1))
            self._menu_buttons[label] = btn

        # 右侧：上下文拖拽提示 + 打开快捷键键帽（替代旧顶栏，避免与页面标题重复）
        kbd = make_kbd(bar, theme, "Ctrl O")
        kbd.pack(side=tk.RIGHT, padx=(px(6), px(14)), pady=px(4))
        hint = tk.Label(
            bar, textvariable=self.topbar_hint_var, font=theme.fonts["small"],
            fg=Colors.TEXT_FAINT, bg=Colors.BG_CARD,
        )
        hint.pack(side=tk.RIGHT, padx=px(4))

        # 标题栏空白区可拖动窗口；提示文字与键帽也一并可拖（它们不可点击）
        self.chrome.attach_titlebar(wrap, bar, line)
        self.chrome.make_draggable(hint)
        self.chrome.make_draggable(kbd)

        self._refresh_recent_menu()

    def _style_menu_button(self, btn) -> None:
        """菜单按钮失焦 / 鼠标移出时的常态外观（焦点态由 FocusIn 单独处理）。"""
        try:
            if btn.focus_get() is btn:
                return
        except Exception:
            pass
        try:
            btn.configure(bg=Colors.BG_CARD, fg=Colors.TEXT_SECONDARY)
        except Exception:
            pass

    def _focus_menu_button(self, label: str, step: int) -> str:
        labels = list(self._menu_buttons)
        try:
            idx = labels.index(label)
        except ValueError:
            return "break"
        target = labels[(idx + step) % len(labels)]
        try:
            self._menu_buttons[target].focus_set()
        except Exception:
            pass
        return "break"

    def _open_menu_by_mnemonic(self, label: str):
        menu = self._top_menus.get(label)
        if menu is None:
            return "break"
        self._open_menu(menu, label)
        return "break"

    def _open_menu(self, menu, label: str, anchor=None) -> None:
        """在菜单栏对应项正下方弹出主题化菜单；再次点击同一项则收起。"""
        if getattr(menu, "_visible", False):
            menu.hide()
            return
        if label == "文件":
            self._fill_recent_menu(menu)
            menu.add_separator()
            # Ctrl+O 按当前页面分派，菜单文案与实际行为保持一致。
            menu.add_command(label=f"{self._open_command_label()}    Ctrl+O",
                             command=lambda: self._shortcut_open_file())
            menu.add_separator()
            menu.add_command(label="退出    Ctrl+Q",
                             command=lambda: self._shortcut_close())
        btn = anchor or getattr(self, "_menu_buttons", {}).get(label)
        if btn is not None:
            try:
                btn.update_idletasks()
                x = btn.winfo_rootx()
                y = btn.winfo_rooty() + btn.winfo_height() + self.theme.px(4)
            except Exception:
                x = y = None
        else:
            x = y = None
        if x is None or y is None:
            x = self.root.winfo_rootx() + self.theme.px(12)
            y = self.root.winfo_rooty() + self.theme.px(34)
        menu.show(x, y)

    def _bind_shortcuts(self) -> None:
        # bind_all 挂在 root 的 all 标签上，DPI 重建后仍然生效；只绑定一次，
        # 避免每次重建重复覆盖或叠加回调。
        if self._shortcuts_bound:
            return
        self._shortcuts_bound = True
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
            # Alt 助记键：与菜单按钮上的 (F) / (T) / (H) 对应。
            ("<Alt-f>", lambda e: self._open_menu_by_mnemonic("文件")),
            ("<Alt-F>", lambda e: self._open_menu_by_mnemonic("文件")),
            ("<Alt-t>", lambda e: self._open_menu_by_mnemonic("工具")),
            ("<Alt-T>", lambda e: self._open_menu_by_mnemonic("工具")),
            ("<Alt-h>", lambda e: self._open_menu_by_mnemonic("帮助")),
            ("<Alt-H>", lambda e: self._open_menu_by_mnemonic("帮助")),
        )
        for sequence, handler in bindings:
            try:
                self.root.bind_all(sequence, handler)
            except Exception:
                pass

    def _open_command_label(self) -> str:
        """Ctrl+O 在不同页面做不同的事，菜单文案跟随当前页面。"""
        return "打开文本文件…" if self.active_page == "preview" else "添加文件到任务…"

    def _shortcut_open_file(self, event=None):
        """Ctrl+O 按当前页面分派：文件名转换页添加文件，文本诊断页打开文本。

        旧实现无条件切到诊断页再打开文本，导致在转换页按 Ctrl+O 时页面被强行
        切换，用户得再切回来。
        """
        if self._busy or getattr(self.rename_page, "_busy", False) \
                or getattr(self.preview_page, "_busy", False):
            self.set_status("后台任务进行中，请等待完成或按 Esc 取消", kind="warning")
            return "break"
        if self.active_page == "preview":
            self.preview_page.open_file()
        else:
            self.rename_page.select_files()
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
        if StyledMenu.dismiss_active():
            return "break"
        if self._add_menu_open:
            self._set_add_menu(False, animate=False)
            return "break"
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
        self._sidebar_log_text = "收起运行日志" if self._log_visible else "运行日志"
        self._paint_sidebar_log_btn()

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
            "  · 文件名转换：左侧「+」添加文件 / 文件夹 → 自动识别编码方案并点选预览 →\n"
            "    审核表勾选可转换项 → 执行重命名，可随时撤销\n"
            "  · 文本诊断：候选编码点选即预览、可疑字符高亮定位、另存为转码、导出诊断报告\n"
            "  · 往返流程：审核表行内「预览」或右侧栏快捷操作跳转文本诊断；\n"
            "    从审核表进入时，选中编码后「带回编码并返回」仅覆盖该文件源编码；\n"
            "    独立打开的文件则「应用到文件名转换」写入源编码\n\n"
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
        # pause 内部有 _paused 门控，重复调用零成本。
        if self._dnd is not None:
            self._dnd.pause()
        # 260ms DPI 检查改为尾沿式：每次 Configure 都续期，计时从「最后一次」
        # 起算——原实现从第一次起算，长缩放 >260ms 会中途 resume→再 pause，
        # 反复 SetWindowLongPtr。尾沿化后整个缩放期间保持暂停，停手 260ms 才恢复。
        debounce.debounce(self.root, "dpi_check", 260, self._check_dpi_change)

    def _check_dpi_change(self) -> None:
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
        if self._prewarm_id is not None:
            try:
                self.root.after_cancel(self._prewarm_id)
            except Exception:
                pass
            self._prewarm_id = None
        if self._meta_after is not None:
            try:
                self.root.after_cancel(self._meta_after)
            except Exception:
                pass
            self._meta_after = None
        for page in (self.rename_page, self.preview_page):
            if page is not None:
                try:
                    page.on_close()
                except Exception:
                    pass
        try:
            self.toast.hide(animate=False)
        except Exception:
            pass
        try:
            self.root.config(menu="")
        except Exception:
            pass
        for widget in (self._main_area, self.log_frame, self._status_bar, self._menu_bar):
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
        if self._nav_pill_tween is not None:
            try:
                self._nav_pill_tween.cancel()
            except Exception:
                pass
        self._nav_pill_tween = None
        self._nav_layer = None
        self._nav_pill_y = None
        self.recent_list = None
        self._recent_all_link = None
        self._sidebar_log_label = None
        self._sidebar_log_btn = None
        self._sidebar_log_hover = False
        self._sidebar_log_text = "运行日志"
        self._topbar_log_btn = None
        self.rename_page = None
        self.preview_page = None
        menus = []
        for attr in ("_recent_menu", "_all_recent_menu"):
            menu = getattr(self, attr, None)
            if menu is not None:
                menus.append(menu)
                setattr(self, attr, None)
        top_menus = getattr(self, "_top_menus", None) or {}
        for menu in top_menus.values():
            if menu is not None and menu not in menus:
                menus.append(menu)
        for menu in menus:
            try:
                menu.hide()
            except Exception:
                pass
            try:
                menu.destroy()
            except Exception:
                pass
        self._top_menus = {}
        self._menu_buttons = {}
        self._menu_bar = None
        self._menu_row = None
        self._log_visible = False
        # 重置「+」添加菜单状态与引用（子控件已随 main_area 销毁，避免重建后残留）
        anim_id = getattr(self, "_add_anim_id", None)
        if anim_id is not None:
            try:
                self.root.after_cancel(anim_id)
            except Exception:
                pass
        self._add_anim_id = None
        self._add_menu_open = False
        self._add_panel = None
        self._add_btn = None
        self._add_menu_host = None
        self.paths_list = None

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
        self._schedule_prewarm()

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
        debounce.cancel(self.root, "dpi_check")   # 撤掉挂起的 DPI 尾沿检查
        for attr in ("_meta_after", "_add_anim_id", "_prewarm_id"):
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
            self.chrome.shutdown()
        except Exception:
            pass
        try:
            self.toast.hide(animate=False)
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
