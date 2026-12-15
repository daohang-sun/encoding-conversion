# -*- coding: utf-8 -*-
"""工作区 ①：文件名转换（三步骤布局 + 显式状态机 + 往返诊断入口）。"""

from __future__ import annotations

import logging
import os
import queue
import threading
import time
import tkinter as tk
from tkinter import filedialog, ttk

from ..config import DIALOG_ENCODINGS, Colors
from ..core import renamer
from ..core.workbench import (
    FILTER_ALL,
    FILTER_CONFLICT,
    FILTER_FAILED,
    FILTER_READY,
    Row,
    WorkbenchState,
)
from . import dialogs
from .widgets import (
    Card,
    FlatButton,
    ScrollableTable,
    SearchEntry,
    SegmentedControl,
    divider,
    draw_icon,
    make_pill,
    make_step_badge,
)

_log = logging.getLogger("encoding_tool.rename_page")

_PRESET_NONE = "选择常用组合…"
_PRESETS: dict[str, tuple[str, str]] = {
    "Shift_JIS → GBK": ("shift_jis", "gbk"),
    "GBK → Shift_JIS": ("gbk", "shift_jis"),
    "GBK → UTF-8": ("gbk", "utf-8"),
    "Shift_JIS → UTF-8": ("shift_jis", "utf-8"),
    "latin-1 → UTF-8": ("latin-1", "utf-8"),
}

_HELP_TEXT = (
    "「源编码」是乱码文件名当前被错误解读时使用的编码，"
    "「目标编码」是文件名原本真实的编码。\n\n"
    "常见场景：\n"
    "  · 日文压缩包在中文系统解压后变乱码：源编码 Shift_JIS（或 CP932），目标编码 GBK。\n"
    "  · 中文文件名在日文系统解压后变乱码：源编码 GBK，目标编码 Shift_JIS。\n"
    "  · 老中文项目统一迁移到 UTF-8：源编码 GBK，目标编码 UTF-8。\n\n"
    "设置好两类编码后点击「扫描预览」，表格会列出「原文件名 → 转换后文件名」。\n"
    "每行可点「预览」跳转文本诊断查看文件内容与真实编码，再点「带回编码并返回」写回源编码。\n"
    "冲突 / 无法转换的行默认不勾选，双击可查看原因；执行后可用「撤销上次」或提示条上的「撤销」。"
)


def _shorten_path(path: str, limit: int = 36) -> str:
    if len(path) <= limit:
        return path
    keep = max(4, limit - 1)
    head = keep * 2 // 3
    return path[:head] + "…" + path[-(keep - head):]


def _fmt_count(n: int) -> str:
    return f"{n:,}"


class RenamePage:
    def __init__(self, parent: tk.Frame, main_window):
        self.parent = parent
        self.main = main_window
        self.root = main_window.root
        self.theme = main_window.theme
        self.state = WorkbenchState()

        self.frame = tk.Frame(parent, bg=Colors.BG_MAIN)

        self._busy = False
        self._busy_kind = ""
        self._closed = False
        self._job_seq = 0
        self._queue: queue.Queue = queue.Queue()
        self._cancel_event = threading.Event()
        self._poll_id = None
        self._query_after = None
        self._auto_scan_after = None
        self._rescan_after = None
        self._syncing_selection = False
        self._iid_seq = 0
        self._rows: dict[str, Row] = {}
        self._rendered_check: dict[str, bool] = {}
        self._pending_preserve: set[str] | None = None
        self._stale_banner_shown = False
        self._narrow: bool | None = None

        self.src_var = tk.StringVar(value=self.state.src)
        self.dst_var = tk.StringVar(value=self.state.dst)
        self.recursive_var = tk.BooleanVar(value=self.state.recursive)
        self.preset_var = tk.StringVar(value=_PRESET_NONE)
        self.query_var = tk.StringVar(value="")
        self.encoding_hint_var = tk.StringVar(value="")
        self.path_count_var = tk.StringVar(value="尚未添加路径")
        self.scan_meta_var = tk.StringVar(value="尚未扫描")
        self.selection_title_var = tk.StringVar(value="尚未扫描")
        self.selection_detail_var = tk.StringVar(value="")

        self._build_ui()
        self._bind_events()
        self._render_chips()
        self._sync_encoding_hint()
        self._render_rows()
        self._update_controls()

    # ── 构建界面 ────────────────────────────────────────────────
    def _build_ui(self) -> None:
        self._build_header()
        self._build_config_card()
        self._build_review_card()

    def _build_header(self) -> None:
        theme = self.theme
        header = tk.Frame(self.frame, bg=Colors.BG_MAIN)
        header.pack(fill=tk.X, padx=theme.px(24), pady=(theme.px(18), theme.px(14)))
        left = tk.Frame(header, bg=Colors.BG_MAIN)
        left.pack(side=tk.LEFT, fill=tk.X, expand=True)
        tk.Label(
            left, text="文件名转换", font=theme.fonts["hero"],
            fg=Colors.TEXT_STRONG, bg=Colors.BG_MAIN, anchor=tk.W,
        ).pack(anchor=tk.W)
        self.subtitle_label = tk.Label(
            left,
            text="按编码方案批量修正文件名；每行可点「预览」跳转文本诊断，确认后带回编码，再执行，可随时撤销。",
            font=theme.fonts["subtitle"], fg=Colors.TEXT_SECONDARY, bg=Colors.BG_MAIN,
            anchor=tk.W, justify=tk.LEFT,
        )
        self.subtitle_label.pack(anchor=tk.W, pady=(theme.px(3), 0))

        right = tk.Frame(header, bg=Colors.BG_MAIN)
        right.pack(side=tk.RIGHT, padx=(theme.px(12), 0))
        self.header_right = right
        header.bind("<Configure>", self._on_header_configure)
        self.btn_add_files = FlatButton(
            right, theme, "＋ 添加文件", self.select_files, variant="secondary", padx=12, pady=6)
        self.btn_add_files.pack(side=tk.LEFT)
        self.btn_add_folder = FlatButton(
            right, theme, "添加文件夹", self.select_folder, variant="secondary", padx=12, pady=6)
        self.btn_add_folder.pack(side=tk.LEFT, padx=(theme.px(8), 0))

    def _build_config_card(self) -> None:
        theme = self.theme
        card = Card(self.frame, theme)
        card.pack(fill=tk.X, padx=theme.px(24), pady=(0, theme.px(14)))
        body = card.body

        # 步骤 1：选择来源
        row1 = tk.Frame(body, bg=Colors.BG_CARD)
        row1.pack(fill=tk.X, padx=theme.px(18), pady=(theme.px(14), theme.px(6)))
        make_step_badge(row1, theme, 1).pack(side=tk.LEFT)
        tk.Label(
            row1, text="选择来源", font=theme.fonts["h3"],
            fg=Colors.TEXT_PRIMARY, bg=Colors.BG_CARD,
        ).pack(side=tk.LEFT, padx=(theme.px(8), 0))
        tk.Label(
            row1, textvariable=self.path_count_var, font=theme.fonts["small"],
            fg=Colors.TEXT_MUTED, bg=Colors.BG_CARD,
        ).pack(side=tk.LEFT, padx=(theme.px(10), 0))
        self.btn_clear_all = FlatButton(
            row1, theme, "清空全部", self.clear_paths, variant="ghost", padx=8, pady=4)
        self.btn_clear_all.pack(side=tk.RIGHT)

        self.chips_frame = tk.Frame(body, bg=Colors.BG_CARD)
        self.chips_frame.pack(fill=tk.X, padx=theme.px(18), pady=(0, theme.px(12)))

        divider(body)

        # 步骤 2：编码方案（窄窗口自动拆成两行）
        row2 = tk.Frame(body, bg=Colors.BG_CARD)
        row2.pack(fill=tk.X, padx=theme.px(18), pady=(theme.px(12), theme.px(4)))
        primary = tk.Frame(row2, bg=Colors.BG_CARD)
        options = tk.Frame(row2, bg=Colors.BG_CARD)
        self.encoding_row = row2
        self.encoding_primary = primary
        self.encoding_options = options

        make_step_badge(primary, theme, 2).pack(side=tk.LEFT)
        tk.Label(
            primary, text="编码方案", font=theme.fonts["h3"],
            fg=Colors.TEXT_PRIMARY, bg=Colors.BG_CARD,
        ).pack(side=tk.LEFT, padx=(theme.px(8), theme.px(14)))
        tk.Label(
            primary, text="源编码", font=theme.fonts["small"],
            fg=Colors.TEXT_SECONDARY, bg=Colors.BG_CARD,
        ).pack(side=tk.LEFT)
        self.src_combo = ttk.Combobox(
            primary, textvariable=self.src_var, values=DIALOG_ENCODINGS,
            width=14, state="readonly", font=theme.fonts["body"],
        )
        self.src_combo.pack(side=tk.LEFT, padx=(theme.px(6), theme.px(6)))
        self.btn_swap = FlatButton(
            primary, theme, "⇄ 交换", self.swap_encodings, variant="ghost", padx=8, pady=4)
        self.btn_swap.pack(side=tk.LEFT)
        tk.Label(
            primary, text="目标编码", font=theme.fonts["small"],
            fg=Colors.TEXT_SECONDARY, bg=Colors.BG_CARD,
        ).pack(side=tk.LEFT, padx=(theme.px(8), 0))
        self.dst_combo = ttk.Combobox(
            primary, textvariable=self.dst_var, values=DIALOG_ENCODINGS,
            width=14, state="readonly", font=theme.fonts["body"],
        )
        self.dst_combo.pack(side=tk.LEFT, padx=(theme.px(6), 0))

        self.recursive_cb = tk.Checkbutton(
            options, text="递归子目录", variable=self.recursive_var,
            font=theme.fonts["small"], bg=Colors.BG_CARD,
            activebackground=Colors.BG_CARD, fg=Colors.TEXT_SECONDARY,
            selectcolor=Colors.BG_CARD, highlightthickness=0, bd=0, cursor="hand2",
        )
        self.recursive_cb.pack(side=tk.LEFT)
        self.preset_combo = ttk.Combobox(
            options, textvariable=self.preset_var,
            values=[_PRESET_NONE] + list(_PRESETS),
            width=17, state="readonly", font=theme.fonts["small"],
        )
        self.preset_combo.pack(side=tk.RIGHT, padx=theme.px(6))
        self.help_link = tk.Label(
            options, text="不知道选哪个？", font=theme.fonts["small_bold"],
            fg=Colors.PRIMARY_SOFT_FG, bg=Colors.BG_CARD, cursor="hand2",
        )
        self.help_link.pack(side=tk.RIGHT, padx=(theme.px(6), 0))
        self.help_link.bind("<Button-1>", lambda _e: self._show_help())

        self._pack_encoding_rows(narrow=False)

        self.hint_label = tk.Label(
            body, textvariable=self.encoding_hint_var, font=theme.fonts["small"],
            fg=Colors.TEXT_MUTED, bg=Colors.BG_CARD, anchor=tk.W, justify=tk.LEFT,
        )
        self.hint_label.pack(fill=tk.X, padx=theme.px(18), pady=(0, theme.px(12)))

    def _build_review_card(self) -> None:
        theme = self.theme
        card = Card(self.frame, theme)
        card.pack(fill=tk.BOTH, expand=True, padx=theme.px(24), pady=(0, theme.px(16)))
        body = card.body

        # 头部：步骤 3 + 搜索
        head = tk.Frame(body, bg=Colors.BG_CARD)
        head.pack(fill=tk.X, padx=theme.px(18), pady=(theme.px(14), theme.px(10)))
        make_step_badge(head, theme, 3).pack(side=tk.LEFT)
        tk.Label(
            head, text="预览、审核与执行", font=theme.fonts["h3"],
            fg=Colors.TEXT_PRIMARY, bg=Colors.BG_CARD,
        ).pack(side=tk.LEFT, padx=(theme.px(8), 0))
        tk.Label(
            head, textvariable=self.scan_meta_var, font=theme.fonts["small"],
            fg=Colors.TEXT_MUTED, bg=Colors.BG_CARD,
        ).pack(side=tk.LEFT, padx=(theme.px(10), 0))
        self.search = SearchEntry(
            head, theme, placeholder="搜索文件名…", width=18,
            textvariable=self.query_var, on_change=self._on_query_changed,
        )
        self.search.pack(side=tk.RIGHT)

        divider(body)

        # 工具栏：过滤分段 + 全选/取消
        toolbar = tk.Frame(body, bg=Colors.BG_CARD)
        toolbar.pack(fill=tk.X, padx=theme.px(18), pady=(theme.px(8), theme.px(8)))
        self.filter_control = SegmentedControl(
            toolbar, theme,
            [
                (FILTER_ALL, "全部 0"),
                (FILTER_READY, "可转换 0"),
                (FILTER_CONFLICT, "需确认 0"),
                (FILTER_FAILED, "失败 0"),
            ],
            command=self._on_filter_changed,
        )
        filter_actions = tk.Frame(toolbar, bg=Colors.BG_CARD)
        self.filter_actions = filter_actions
        self.btn_deselect = FlatButton(
            filter_actions, theme, "取消选中", self.deselect_all, variant="ghost", padx=8, pady=4)
        self.btn_deselect.pack(side=tk.RIGHT)
        self.btn_select_all = FlatButton(
            filter_actions, theme, "全选可转换", self.select_all, variant="ghost_primary", padx=8, pady=4)
        self.btn_select_all.pack(side=tk.RIGHT, padx=(0, theme.px(6)))
        self._pack_filter_rows(narrow=False)
        self._narrow = False  # Configure 事件到达前也保持状态确定

        # 过期提示条（默认隐藏）
        self.stale_banner = tk.Frame(body, bg=Colors.WARNING_BG)
        tk.Label(
            self.stale_banner,
            text="配置已变更，当前扫描结果已过期 —— 请点击右下角「重新扫描」后再执行",
            font=theme.fonts["small"], fg=Colors.WARNING, bg=Colors.WARNING_BG,
            anchor=tk.W, padx=theme.px(10), pady=theme.px(6),
        ).pack(fill=tk.X)

        # 底部操作栏（先 pack 预留空间，表格再填充剩余高度）
        footer = tk.Frame(body, bg=Colors.BG_CARD)
        footer.pack(side=tk.BOTTOM, fill=tk.X, padx=theme.px(18), pady=(theme.px(8), theme.px(14)))
        self.footer = footer
        footer.bind("<Configure>", self._on_footer_configure)
        left = tk.Frame(footer, bg=Colors.BG_CARD)
        left.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.selection_title_label = tk.Label(
            left, textvariable=self.selection_title_var, font=theme.fonts["body_bold"],
            fg=Colors.TEXT_PRIMARY, bg=Colors.BG_CARD, anchor=tk.W,
        )
        self.selection_title_label.pack(anchor=tk.W)
        self.selection_detail_label = tk.Label(
            left, textvariable=self.selection_detail_var, font=theme.fonts["small"],
            fg=Colors.TEXT_MUTED, bg=Colors.BG_CARD, anchor=tk.W, justify=tk.LEFT,
            wraplength=theme.px(520),
        )
        self.selection_detail_label.pack(anchor=tk.W, pady=(theme.px(2), 0))

        right = tk.Frame(footer, bg=Colors.BG_CARD)
        right.pack(side=tk.RIGHT, padx=(theme.px(12), 0))
        self.footer_actions = right
        self.btn_undo = FlatButton(
            right, theme, "撤销上次", self.undo_last, variant="secondary", padx=10, pady=6)
        self.btn_undo.grid(row=0, column=0, padx=(0, theme.px(8)))
        self.btn_rescan = FlatButton(
            right, theme, "重新扫描", self._manual_rescan, variant="secondary", padx=10, pady=6)
        self.btn_rescan.grid(row=0, column=1, padx=(0, theme.px(8)))
        self.btn_execute = FlatButton(
            right, theme, "执行重命名", self._on_primary, variant="primary", padx=16, pady=7)
        self.btn_execute.grid(row=0, column=2)

        # 审核表
        self.table = ScrollableTable(
            body, theme,
            columns=("sel", "original", "new", "preview", "status"),
            headings=("", "原文件名（按源编码解析）", "转换后的文件名", "预览", "状态"),
            widths=(38, 300, 300, 62, 88),
            style="Work.Treeview",
            selectmode="extended",
            height=10,
            stretch_cols=("new",),
            column_anchors={"sel": tk.CENTER, "preview": tk.CENTER, "status": tk.CENTER},
        )
        self.table.pack(fill=tk.BOTH, expand=True, padx=theme.px(10), pady=(0, theme.px(2)))
        self.table.tree.tag_configure("ready", foreground=Colors.TEXT_PRIMARY)
        self.table.tree.tag_configure("conflict", foreground=Colors.WARNING)
        self.table.tree.tag_configure("failed", foreground=Colors.DANGER)
        self.table.tree.tag_configure("processed", foreground=Colors.TEXT_FAINT)
        self.table.tree.tag_configure("stale", foreground=Colors.TEXT_MUTED)
        self.table.set_empty_text(
            "请先添加文件或文件夹并设置编码\n然后点击右下角「扫描预览」开始"
        )

    # ── 事件绑定 ────────────────────────────────────────────────
    def _bind_events(self) -> None:
        self.frame.bind("<Configure>", self._on_layout_configure)
        self.src_combo.bind("<<ComboboxSelected>>", lambda _e: self._on_encoding_changed())
        self.dst_combo.bind("<<ComboboxSelected>>", lambda _e: self._on_encoding_changed())
        self.preset_combo.bind("<<ComboboxSelected>>", self._on_preset_selected)
        self.recursive_var.trace_add("write", lambda *_a: self._on_recursive_changed())
        self.table.tree.bind("<<TreeviewSelect>>", self._on_tree_select)
        self.table.tree.bind("<Button-1>", self._on_tree_click)
        self.table.tree.bind("<Double-1>", self._on_tree_double_click)

    # ── 窄窗口重排 ──────────────────────────────────────────────
    def _pack_encoding_rows(self, narrow: bool) -> None:
        primary, options = self.encoding_primary, self.encoding_options
        primary.pack_forget()
        options.pack_forget()
        if narrow:
            primary.pack(fill=tk.X, pady=(0, self.theme.px(6)))
            options.pack(fill=tk.X)
        else:
            primary.pack(side=tk.LEFT, fill=tk.X, expand=True)
            options.pack(side=tk.RIGHT, fill=tk.X)

    def _pack_filter_rows(self, narrow: bool) -> None:
        self.filter_control.pack_forget()
        self.filter_actions.pack_forget()
        if narrow:
            self.filter_control.pack(fill=tk.X)
            self.filter_actions.pack(fill=tk.X, pady=(self.theme.px(6), 0))
        else:
            self.filter_control.pack(side=tk.LEFT)
            self.filter_actions.pack(side=tk.RIGHT)

    def _on_layout_configure(self, event) -> None:
        if event.widget is not self.frame:
            return
        narrow = max(1, event.width) < self.theme.px(880)
        if narrow == self._narrow:
            return
        self._narrow = narrow
        self._pack_encoding_rows(narrow)
        self._pack_filter_rows(narrow)

    def _on_header_configure(self, event) -> None:
        # 只在宽度显著变化时更新 wraplength：configure 本身会再次触发布局，
        # 每个 Configure 事件都写会造成重排抖动。
        wrap = max(self.theme.px(220), event.width - self.theme.px(360))
        if abs(wrap - getattr(self, "_header_wrap", 0)) < self.theme.px(12):
            return
        self._header_wrap = wrap
        try:
            self.subtitle_label.configure(wraplength=wrap)
        except Exception:
            pass

    def _on_footer_configure(self, event) -> None:
        wrap = max(self.theme.px(200), event.width - self.theme.px(300))
        if abs(wrap - getattr(self, "_footer_wrap", 0)) < self.theme.px(12):
            return
        self._footer_wrap = wrap
        try:
            self.selection_detail_label.configure(wraplength=wrap)
        except Exception:
            pass

    # ── 顶部/路径 ───────────────────────────────────────────────
    def _render_chips(self) -> None:
        theme = self.theme
        for child in self.chips_frame.winfo_children():
            child.destroy()
        paths = self.state.paths
        if not paths:
            tk.Label(
                self.chips_frame,
                text="尚未添加路径 — 点击右上角「添加文件 / 添加文件夹」，或直接把文件 / 文件夹拖入窗口",
                font=theme.fonts["small"], fg=Colors.TEXT_MUTED, bg=Colors.BG_CARD,
                anchor=tk.W,
            ).pack(side=tk.LEFT)
            return
        for path in paths[:3]:
            self._make_chip(self.chips_frame, path).pack(side=tk.LEFT, padx=(0, theme.px(8)))
        if len(paths) > 3:
            make_pill(
                self.chips_frame, theme, f"+{len(paths) - 3} 个路径",
                bg=Colors.BG_SUBTLE, fg=Colors.TEXT_SECONDARY, font_key="small", padx=10, pady=5,
            ).pack(side=tk.LEFT)

    def _make_chip(self, parent, path: str) -> tk.Frame:
        theme = self.theme
        chip = tk.Frame(parent, bg=Colors.BG_SUBTLE, bd=0, highlightthickness=0)
        icon = tk.Canvas(chip, width=theme.px(14), height=theme.px(14),
                         bg=Colors.BG_SUBTLE, highlightthickness=0, bd=0)
        icon.pack(side=tk.LEFT, padx=(theme.px(8), theme.px(4)), pady=theme.px(5))
        is_dir = os.path.isdir(path)
        draw_icon(icon, "folder" if is_dir else "doc", Colors.TEXT_SECONDARY, theme.px(14))
        tk.Label(
            chip, text=_shorten_path(path, 36), font=theme.fonts["small"],
            fg=Colors.TEXT_SECONDARY, bg=Colors.BG_SUBTLE,
        ).pack(side=tk.LEFT, pady=theme.px(4))
        close = tk.Label(
            chip, text="×", font=theme.fonts["small_bold"], fg=Colors.TEXT_FAINT,
            bg=Colors.BG_SUBTLE, cursor="hand2", padx=theme.px(6),
        )
        close.pack(side=tk.LEFT, padx=(theme.px(2), theme.px(2)))
        close.bind("<Button-1>", lambda _e, p=path: self._remove_path(p))
        return chip

    def _update_path_meta(self) -> None:
        count = len(self.state.paths)
        self.path_count_var.set(f"{count} 个路径" if count else "尚未添加路径")

    def add_paths(self, paths) -> list[str]:
        added = self.state.add_paths(paths)
        if not added:
            self.main.set_status("路径已在列表中，未重复添加")
            return []
        self._update_path_meta()
        self._render_chips()
        self._update_controls()
        self.main.set_status(f"已添加 {len(added)} 个路径")
        if self.state.scan_result is None and self.state.can_scan():
            self._schedule_auto_scan()
        return added

    def select_files(self) -> None:
        if self._busy:
            return
        paths = filedialog.askopenfilenames(parent=self.root, title="选择文件（可多选）")
        if paths:
            self.add_paths(paths)

    def select_folder(self) -> None:
        if self._busy:
            return
        path = filedialog.askdirectory(parent=self.root, title="选择文件夹")
        if path:
            self.add_paths([path])

    def _remove_path(self, path: str) -> None:
        if self._busy:
            return
        if not self.state.remove_path(path):
            return
        self._update_path_meta()
        self._render_chips()
        self._render_rows()
        self._update_controls()
        self.main.set_status("已移除路径" if self.state.paths else "已清空路径")

    def clear_paths(self) -> None:
        if self._busy:
            return
        if not self.state.clear_paths():
            return
        self.query_var.set("")
        self.state.set_query("")
        self.filter_control.set_selected(FILTER_ALL)
        self.state.set_filter(FILTER_ALL)
        self._update_path_meta()
        self._render_chips()
        self._render_rows()
        self._update_controls()
        self.main.set_status("已清空路径列表")

    # ── 编码设置 ────────────────────────────────────────────────
    def _sync_encoding_hint(self) -> bool:
        if self.state.same_encoding():
            self.encoding_hint_var.set(
                "源编码与目标编码相同，不会产生任何重命名：请设置不同编码，或点击「⇄ 交换」。"
            )
            self.hint_label.configure(fg=Colors.DANGER)
            return True
        self.encoding_hint_var.set(
            "源编码 = 乱码名称当前被错误显示所用的编码；目标编码 = 原文件名实际编码。"
        )
        self.hint_label.configure(fg=Colors.TEXT_MUTED)
        return False

    def _on_encoding_changed(self) -> None:
        if self._busy:
            return
        self.state.set_encoding(src=self.src_var.get(), dst=self.dst_var.get())
        self._sync_encoding_hint()
        self._update_controls()

    def _on_recursive_changed(self) -> None:
        if self._busy:
            return
        self.state.set_recursive(bool(self.recursive_var.get()))
        self._update_controls()

    def swap_encodings(self) -> None:
        if self._busy:
            return
        old_src, old_dst = self.state.src, self.state.dst
        self.src_var.set(old_dst)
        self.dst_var.set(old_src)
        self.state.set_encoding(src=old_dst, dst=old_src)
        self._sync_encoding_hint()
        self._update_controls()
        self.main.set_status(f"已交换编码：{self.state.src} → {self.state.dst}")

    def _on_preset_selected(self, _event=None) -> None:
        label = self.preset_var.get()
        self.preset_var.set(_PRESET_NONE)
        if self._busy:
            return
        pair = _PRESETS.get(label)
        if not pair:
            return
        src, dst = pair
        self.src_var.set(src)
        self.dst_var.set(dst)
        self.state.set_encoding(src=src, dst=dst)
        self._sync_encoding_hint()
        self._update_controls()
        self.main.set_status(f"已应用常用编码组合：{src} → {dst}")

    def _show_help(self) -> None:
        dialogs.show_text_dialog(
            self.root, self.theme, "编码说明",
            "源编码 / 目标编码怎么填？", _HELP_TEXT,
        )

    # ── 筛选与搜索 ──────────────────────────────────────────────
    def _on_filter_changed(self, key: str) -> None:
        self.state.set_filter(key)
        self._render_rows()
        self._update_controls()
        labels = {
            FILTER_ALL: "全部",
            FILTER_READY: "可转换",
            FILTER_CONFLICT: "需确认",
            FILTER_FAILED: "失败",
        }
        self.main.set_status(f"过滤器：{labels.get(key, key)}（显示 {len(self._rows)} 项）")

    def _on_query_changed(self) -> None:
        if self._query_after is not None:
            try:
                self.root.after_cancel(self._query_after)
            except Exception:
                pass
            self._query_after = None
        self._query_after = self.root.after(180, self._apply_query)

    def _apply_query(self) -> None:
        self._query_after = None
        if self._closed:
            return
        self.state.set_query(self.query_var.get())
        self._render_rows()
        self._update_controls()

    # ── 表格渲染与勾选 ──────────────────────────────────────────
    def _empty_text(self) -> str:
        if self.state.rows and not self._rows:
            return "当前筛选 / 搜索条件下没有匹配的项目"
        if self.state.scan_result is not None:
            return "没有需要转换的项目\n文件名已符合目标编码，或源 / 目标编码设置可能相反"
        if self.state.same_encoding():
            return "源编码与目标编码相同，不会产生重命名\n请修改编码组合，或点击「⇄ 交换」"
        if self.state.paths:
            return "点击右下角「扫描预览」开始扫描"
        return "添加路径并设置编码后点击「扫描预览」"

    def _render_rows(self) -> None:
        self._syncing_selection = True
        try:
            self.table.clear()
            self._rows = {}
            self._rendered_check = {}
            for row in self.state.visible_rows():
                self._iid_seq += 1
                iid = f"r{self._iid_seq}"
                checked = row.key in self.state.selected_keys
                self._rows[iid] = row
                self._rendered_check[iid] = checked
                self.table.tree.insert(
                    "", tk.END, iid=iid,
                    values=(
                        "☑" if checked else "☐",
                        row.name,
                        row.new_name or "—",
                        "预览",
                        row.status_text,
                    ),
                    tags=(row.category,),
                )
            selected = [iid for iid, row in self._rows.items() if row.key in self.state.selected_keys]
            if selected:
                self.table.tree.selection_set(selected)
            self.table.set_empty_text(self._empty_text() if not self._rows else "")
        finally:
            self._syncing_selection = False

    def _sync_check_column(self) -> None:
        for iid, row in self._rows.items():
            wanted = row.key in self.state.selected_keys
            if self._rendered_check.get(iid) != wanted:
                try:
                    self.table.tree.set(iid, "sel", "☑" if wanted else "☐")
                except Exception:
                    pass
                self._rendered_check[iid] = wanted

    def _select_tree_from_state(self) -> None:
        self._syncing_selection = True
        try:
            wanted = [iid for iid, row in self._rows.items() if row.key in self.state.selected_keys]
            current = list(self.table.tree.selection())
            to_remove = [iid for iid in current if iid not in wanted]
            if to_remove:
                self.table.tree.selection_remove(*to_remove)
            if wanted:
                self.table.tree.selection_set(wanted)
            self._sync_check_column()
        finally:
            self._syncing_selection = False

    def _on_tree_select(self, _event=None) -> None:
        if self._syncing_selection:
            return
        visible_keys = {row.key for row in self._rows.values()}
        selected_visible = {
            self._rows[iid].key for iid in self.table.tree.selection() if iid in self._rows
        }
        self.state.set_selection((self.state.selected_keys - visible_keys) | selected_visible)
        self._sync_check_column()
        self._update_controls()

    def _on_tree_click(self, event):
        region = self.table.tree.identify_region(event.x, event.y)
        if region != "cell":
            return None
        iid = self.table.tree.identify_row(event.y)
        row = self._rows.get(iid)
        if row is None:
            return None
        column = self.table.tree.identify_column(event.x)
        if column == "#4":
            if self._busy:
                self.main.set_status("任务进行中，完成后再预览")
            else:
                self._open_row_preview(row)
            return "break"
        if column == "#1":
            if self._busy:
                return "break"
            selecting = iid in self.table.tree.selection()
            self._syncing_selection = True
            try:
                if selecting:
                    self.table.tree.selection_remove(iid)
                else:
                    self.table.tree.selection_add(iid)
                    self.table.tree.focus(iid)
            finally:
                self._syncing_selection = False
            self._on_tree_select()
            return "break"
        return None

    def _on_tree_double_click(self, event):
        iid = self.table.tree.identify_row(event.y)
        row = self._rows.get(iid)
        if row is None:
            return None
        column = self.table.tree.identify_column(event.x)
        if column == "#4":
            return "break"
        if row.category in ("conflict", "failed", "processed"):
            self._show_row_detail(row)
            return "break"
        if row.category == "ready" and not self._busy:
            self._open_row_preview(row)
            return "break"
        return None

    def _show_row_detail(self, row: Row) -> None:
        details = (
            f"原始路径：{row.path}\n"
            f"转换后文件名：{row.new_name or '—'}\n"
            f"状态：{row.status_text}\n\n"
            f"{row.detail}"
        )
        dialogs.show_text_dialog(
            self.root, self.theme, "项目详情", row.name, details,
            kind="error" if row.category == "failed" else "info",
        )

    def _open_row_preview(self, row: Row) -> None:
        self.main.open_preview_from_rename(row.path, self.state.src)

    # ── 全选 / 取消 ────────────────────────────────────────────
    def select_all(self) -> None:
        if self._busy:
            return
        count = self.state.select_all_ready()
        if not count:
            self.main.set_status("当前列表没有可转换的项目")
            return
        self._select_tree_from_state()
        self._update_controls()
        self.main.set_status(f"已选中 {count} 项可转换项目（冲突 / 失败项已排除）")

    def deselect_all(self) -> None:
        if self._busy:
            return
        self.state.deselect_all()
        self._select_tree_from_state()
        self._update_controls()
        self.main.set_status("已取消全选")

    # ── 扫描 ────────────────────────────────────────────────────
    def _schedule_auto_scan(self, delay: int = 80) -> None:
        if self._closed:
            return
        if self._auto_scan_after is not None:
            try:
                self.root.after_cancel(self._auto_scan_after)
            except Exception:
                pass
        self._auto_scan_after = self.root.after(delay, self._auto_scan_tick)

    def _auto_scan_tick(self) -> None:
        self._auto_scan_after = None
        if self._closed:
            return
        if self._busy:
            self._schedule_auto_scan(200)
            return
        if self.state.scan_result is None and self.state.can_scan():
            self.start_scan(manual=False)

    def _on_primary(self) -> None:
        mode, _label, _enabled = self.state.primary_action()
        if mode == "execute":
            self.execute_selected()
        else:
            self.start_scan(manual=True)

    def _manual_rescan(self) -> None:
        self.start_scan(manual=True)

    def refresh_preview(self) -> None:
        """F5 / 兼容入口：手动重新扫描。"""
        self.start_scan(manual=True)

    def start_scan(self, manual: bool = True) -> None:
        if self._closed:
            return
        if self._busy:
            if manual:
                self.main.set_status("后台任务进行中，请等待完成或按 Esc 取消")
            return
        self.state.set_encoding(src=self.src_var.get(), dst=self.dst_var.get())
        self.state.set_recursive(bool(self.recursive_var.get()))
        self._sync_encoding_hint()
        self._update_controls()
        if self.state.same_encoding():
            if manual:
                self.main.set_status("源编码与目标编码相同，请修改后再扫描", kind="warning")
            return
        if not self.state.paths:
            if manual:
                self.main.set_status("请先添加文件或文件夹", kind="warning")
                self.main.show_toast("请先添加文件或文件夹", kind="warning")
            return

        paths = list(self.state.paths)
        src, dst = self.state.src, self.state.dst
        recursive = self.state.recursive
        snapshot = (tuple(paths), src, dst, recursive)
        preserve = self._pending_preserve
        self._pending_preserve = None

        self._job_seq += 1
        seq = self._job_seq
        self._cancel_event = threading.Event()
        ev = self._cancel_event
        q = self._queue
        self._set_busy(True, "scan")
        self.scan_meta_var.set("正在扫描…")
        self.main.set_status("正在后台扫描…", kind="busy")

        def worker():
            started = time.monotonic()
            last_emit = [0.0]

            def on_progress(scanned: int, path: str) -> None:
                now = time.monotonic()
                if scanned and now - last_emit[0] < 0.05:
                    return
                last_emit[0] = now
                q.put(("scan_progress", seq, True, (scanned, path)))

            try:
                result = renamer.scan(
                    paths, recursive, src, dst,
                    cancel_event=ev, progress_cb=on_progress,
                )
                elapsed_ms = int((time.monotonic() - started) * 1000)
                q.put(("scan", seq, True, (result, elapsed_ms, snapshot, preserve)))
            except Exception as exc:  # pragma: no cover
                _log.exception("扫描失败")
                q.put(("scan", seq, False, str(exc)))

        threading.Thread(target=worker, daemon=True).start()
        self._poll_queue()

    def _on_scan_done(self, ok: bool, payload) -> None:
        self._set_busy(False)
        if not ok:
            self.main.set_status(f"扫描失败：{payload}", kind="error")
            self.main.show_toast(f"扫描失败：{payload}", kind="error")
            self._update_controls()
            return
        result, elapsed_ms, snapshot, preserve = payload
        plan = renamer.plan(result.items)
        self.state.on_scan_result(result, plan, elapsed_ms, preserve_selection=preserve)
        current = (
            tuple(self.state.paths), self.state.src,
            self.state.dst, self.state.recursive,
        )
        if snapshot != current:
            # 扫描期间配置又变化：结果按旧配置得到，标记过期
            self.state.stale = True
        for warning in result.warnings:
            _log.warning(warning)
        self._render_rows()
        self._update_controls()

        parts = [f"可转换 {len(plan.ready)} 项"]
        if plan.conflicts:
            parts.append(f"冲突 {len(plan.conflicts)} 项")
        if result.failed:
            parts.append(f"无法转换 {len(result.failed)} 项")
        if result.warnings:
            parts.append(f"警告 {len(result.warnings)} 条（见日志）")
        if result.cancelled:
            parts.append("已取消")
        message = "扫描完成：" + "，".join(parts)
        if self.state.stale:
            message += "（配置已变更，结果已过期）"
        self.main.set_status(message, kind="warning" if (self.state.stale or result.cancelled) else "idle")
        _log.info("扫描完成：可转换 %d，冲突 %d，失败 %d，耗时 %d ms",
                  len(plan.ready), len(plan.conflicts), len(result.failed), elapsed_ms)
        if result.cancelled:
            self.main.show_toast("扫描已取消，保留已扫描到的部分结果", kind="info")

    # ── 执行 ────────────────────────────────────────────────────
    def execute_selected(self) -> None:
        if self._busy:
            return
        ready_rows = self.state.selected_ready_rows()
        if not ready_rows:
            self.main.set_status("请先勾选要重命名的项目", kind="warning")
            self.main.show_toast("请先勾选要重命名的项目", kind="warning")
            return
        ready_items = [row.item for row in ready_rows]
        plan = renamer.plan(ready_items)

        skipped: list[tuple[str, str, str]] = []
        for planned in plan.conflicts:
            skipped.append((planned.old_path, planned.new_path, planned.conflict_reason))
        for row in self.state.rows:
            if row.key in self.state.selected_keys and row.category != "ready":
                skipped.append((row.path, row.new_name or "—", row.detail.replace("\n", " ")))

        if not plan.ready:
            self.main.set_status("选中项均无法执行（冲突 / 失败），未重命名任何文件", kind="warning")
            self.main.show_toast(
                "选中项均无法执行（冲突 / 失败），未重命名任何文件；双击行可查看原因",
                kind="warning",
            )
            return

        self._job_seq += 1
        seq = self._job_seq
        self._cancel_event = threading.Event()
        ev = self._cancel_event
        q = self._queue
        self._set_busy(True, "execute")
        self.main.set_status(f"正在后台重命名 {len(plan.ready)} 项…", kind="busy")

        def worker():
            try:
                result = renamer.execute(plan, cancel_event=ev)
                q.put(("execute", seq, True, (result, skipped)))
            except Exception as exc:  # pragma: no cover
                _log.exception("执行重命名失败")
                q.put(("execute", seq, False, str(exc)))

        threading.Thread(target=worker, daemon=True).start()
        self._poll_queue()

    def _on_execute_done(self, ok: bool, payload) -> None:
        self._set_busy(False)
        if not ok:
            self.main.set_status(f"重命名失败：{payload}", kind="error")
            self.main.show_toast(f"重命名失败：{payload}", kind="error")
            self._update_controls()
            return
        result, skipped = payload
        self.state.on_execute_done(result, len(skipped), skipped=skipped)
        self._render_rows()
        self._update_controls()
        _log.info("重命名完成：成功 %d，失败 %d，跳过 %d",
                  len(result.success), len(result.failed), len(skipped))

        message = f"成功重命名 {len(result.success)} 项"
        if skipped:
            message += f"，跳过 {len(skipped)} 项"
        if result.failed:
            message += f"，失败 {len(result.failed)} 项（见列表原因）"
        if result.cancelled:
            message += "，已按请求取消部分项目"
        self.main.set_status(
            "重命名完成：" + message,
            kind="warning" if (result.failed or result.cancelled) else "idle",
        )
        if result.success:
            toast_text = f"已重命名 {len(result.success)} 项"
            if skipped:
                toast_text += f"，跳过 {len(skipped)} 项"
            if result.failed:
                toast_text += f"，{len(result.failed)} 项失败（见列表）"
            if result.cancelled:
                toast_text += "，已取消剩余项目"
            self.main.show_toast(
                toast_text,
                kind="warning" if (result.failed or result.cancelled) else "success",
                action_label="撤销",
                action=self.undo_last,
                duration=7000,
            )
        else:
            self.main.show_toast(message, kind="warning")

    # ── 撤销 ────────────────────────────────────────────────────
    def undo_last(self) -> None:
        if self._busy:
            return
        entries = renamer.load_journal()
        if not entries:
            self.main.set_status("没有可撤销的操作", kind="warning")
            self.main.show_toast("没有可撤销的操作", kind="info")
            return
        self._job_seq += 1
        seq = self._job_seq
        self._cancel_event = threading.Event()
        q = self._queue
        self._set_busy(True, "undo")
        self.main.set_status("正在后台撤销最近一次重命名…", kind="busy")

        def worker():
            try:
                result = renamer.undo_last()
                q.put(("undo", seq, True, result))
            except Exception as exc:  # pragma: no cover
                _log.exception("撤销失败")
                q.put(("undo", seq, False, str(exc)))

        threading.Thread(target=worker, daemon=True).start()
        self._poll_queue()

    def _on_undo_done(self, ok: bool, payload) -> None:
        self._set_busy(False)
        if not ok:
            self.main.set_status(f"撤销失败：{payload}", kind="error")
            self.main.show_toast(f"撤销失败：{payload}", kind="error")
            self._update_controls()
            return
        result = payload
        if not result.had_batch:
            self.main.set_status("没有可撤销的操作", kind="warning")
            self.main.show_toast("没有可撤销的操作", kind="info")
            return
        self.state.on_undo_done(result)
        self._render_rows()
        self._update_controls()
        message = f"已撤销 {len(result.restored)} 项重命名"
        if result.failed:
            message += f"，{len(result.failed)} 项失败"
        if result.batches_remaining:
            message += f"（仍可撤销 {result.batches_remaining} 批）"
        self.main.set_status(message, kind="warning" if result.failed else "idle")
        self.main.show_toast(
            message, kind="warning" if result.failed else "success",
        )
        _log.info("撤销完成：恢复 %d，失败 %d，剩余批次 %d",
                  len(result.restored), len(result.failed), result.batches_remaining)
        if result.restored:
            if self._rescan_after is not None:
                try:
                    self.root.after_cancel(self._rescan_after)
                except Exception:
                    pass
            self._rescan_after = self.root.after(150, self._auto_rescan_after_undo)

    def _auto_rescan_after_undo(self) -> None:
        self._rescan_after = None
        if self._closed or self._busy:
            return
        if self.state.paths and self.state.can_scan():
            self.start_scan(manual=False)

    # ── 后台任务与状态 ──────────────────────────────────────────
    def _set_busy(self, busy: bool, kind: str = "") -> None:
        self._busy = busy
        self._busy_kind = kind if busy else ""
        self.main.set_busy(busy, cancel_cb=self.cancel_current_job if busy else None)
        self._update_controls()

    def cancel_current_job(self) -> None:
        if self._busy and self._busy_kind in ("scan", "execute", "undo"):
            self._cancel_event.set()
            self.main.set_status("正在取消当前任务…", kind="busy")

    def _poll_queue(self) -> None:
        self._poll_id = None
        if self._closed:
            return
        while True:
            try:
                kind, seq, ok, payload = self._queue.get_nowait()
            except queue.Empty:
                break
            if seq != self._job_seq:
                continue
            try:
                if kind == "scan_progress":
                    scanned, path = payload
                    self.main.set_status(f"正在扫描：已扫描 {scanned} 项：{path}", kind="busy")
                    continue
                if kind == "scan":
                    self._on_scan_done(ok, payload)
                elif kind == "execute":
                    self._on_execute_done(ok, payload)
                elif kind == "undo":
                    self._on_undo_done(ok, payload)
            except Exception as exc:
                _log.exception("处理 %s 任务结果时出错", kind)
                try:
                    self._set_busy(False)
                except Exception:
                    pass
                self.main.show_toast(f"处理后台任务结果时出错：{exc}", kind="error")
        if self._busy and not self._closed:
            self._poll_id = self.root.after(50, self._poll_queue)

    # ── 控件状态刷新 ────────────────────────────────────────────
    def _update_controls(self) -> None:
        if self._closed:
            return
        theme = self.theme
        busy = self._busy
        counts = self.state.counts()
        self.filter_control.set_labels({
            FILTER_ALL: f"全部 {_fmt_count(counts['all'])}",
            FILTER_READY: f"可转换 {_fmt_count(counts['ready'])}",
            FILTER_CONFLICT: f"需确认 {_fmt_count(counts['conflict'])}",
            FILTER_FAILED: f"失败 {_fmt_count(counts['failed'])}",
        })

        # 过期提示条
        show_stale = self.state.stale and not busy and self.state.scan_result is not None
        if show_stale and not self._stale_banner_shown:
            try:
                self.stale_banner.pack(fill=tk.X, padx=theme.px(18), pady=(0, theme.px(6)),
                                       before=self.table)
                self._stale_banner_shown = True
            except Exception:
                pass
        elif not show_stale and self._stale_banner_shown:
            try:
                self.stale_banner.pack_forget()
            except Exception:
                pass
            self._stale_banner_shown = False

        # 主按钮 / 次按钮
        mode, label, enabled = self.state.primary_action()
        if busy:
            label = {"scan": "正在扫描…", "execute": "正在执行…", "undo": "正在撤销…"}.get(
                self._busy_kind, "处理中…")
            enabled = False
        self.btn_execute.set_text(label)
        self.btn_execute.set_command(self._on_primary)
        self.btn_execute.set_enabled(enabled)

        if mode == "execute" and not busy:
            self.btn_rescan.grid()
            self.btn_rescan.set_enabled(True)
        else:
            self.btn_rescan.grid_remove()

        self.btn_undo.set_enabled(not busy)
        has_ready = counts["ready"] > 0
        self.btn_select_all.set_enabled(not busy and has_ready)
        self.btn_deselect.set_enabled(not busy and self.state.has_selection())
        self.btn_clear_all.set_enabled(not busy and bool(self.state.paths))
        self.btn_add_files.set_enabled(not busy)
        self.btn_add_folder.set_enabled(not busy)
        self.btn_swap.set_enabled(not busy)
        self.help_link.configure(cursor="arrow" if busy else "hand2")

        combo_state = "disabled" if busy else "readonly"
        for widget in (self.src_combo, self.dst_combo, self.preset_combo):
            try:
                widget.configure(state=combo_state)
            except Exception:
                pass
        try:
            self.recursive_cb.configure(state=tk.DISABLED if busy else tk.NORMAL)
        except Exception:
            pass

        if busy and self._busy_kind == "scan":
            self.scan_meta_var.set("正在扫描…")
        else:
            self.scan_meta_var.set(self.state.scan_meta_text())

        self.selection_title_var.set(self.state.selection_title())
        self.selection_detail_var.set(self.state.selection_detail())
        self.selection_detail_label.configure(
            fg=Colors.WARNING if self.state.stale else Colors.TEXT_MUTED
        )
        self._update_path_meta()

    # ── 与文本诊断页的往返 ──────────────────────────────────────
    def apply_returned_encoding(self, codec: str, file_path: str = "") -> str:
        """把诊断页选中的编码写回源编码，返回 unchanged | changed | seeded。"""
        outcome = self.state.apply_returned_encoding(codec, file_path)
        self.src_var.set(self.state.src)
        self.dst_var.set(self.state.dst)
        self._sync_encoding_hint()
        if outcome == "seeded":
            self.query_var.set("")
            self.state.set_query("")
            self.filter_control.set_selected(FILTER_ALL)
            self.state.set_filter(FILTER_ALL)
            self._render_chips()
            self._render_rows()
        self._update_path_meta()
        self._update_controls()
        return outcome

    def apply_encoding_from_preview(self, codec: str) -> str:
        """独立诊断页点「应用到文件名转换」：写入源编码并返回附加说明。"""
        note = ""
        if self.dst_var.get() == codec:
            old_src = self.state.src
            alt = old_src if old_src != codec else ("utf-8" if codec != "utf-8" else "gbk")
            self.dst_var.set(alt)
            note = f"（目标编码已自动换为 {alt}，避免与源编码相同）"
        self.src_var.set(codec)
        self.state.set_encoding(src=codec, dst=self.dst_var.get())
        self._sync_encoding_hint()
        if self.state.rows:
            self._render_rows()
        self._update_controls()
        return note

    def status_meta(self) -> str:
        if self.state.scan_result is None:
            return ""
        if self.state.stale:
            return "上次扫描结果已过期"
        when = time.strftime("%H:%M", time.localtime(self.state.last_scan_at or time.time()))
        text = f"上次扫描：{when} · {len(self.state.rows)} 项"
        if self.state.last_scan_ms is not None:
            text += f" · 耗时 {self.state.last_scan_ms / 1000:.1f} 秒"
        return text

    # ── DPI 重建：状态导出/恢复 ─────────────────────────────────
    def export_state(self) -> dict:
        return self.state.export_state()

    def import_state(self, data: dict) -> None:
        self.state.import_state(data)
        self.src_var.set(self.state.src)
        self.dst_var.set(self.state.dst)
        self.recursive_var.set(self.state.recursive)
        self.query_var.set(self.state.query)
        self.filter_control.set_selected(self.state.filter)
        self._render_chips()
        self._sync_encoding_hint()
        self._render_rows()
        self._update_controls()
        if data.get("had_scan") and self.state.paths and not self.state.same_encoding():
            self._pending_preserve = set(data.get("selected") or set())
            self.root.after(60, lambda: self.start_scan(manual=False))

    # ── 关闭 ────────────────────────────────────────────────────
    def on_close(self) -> None:
        self._closed = True
        try:
            self._cancel_event.set()
        except Exception:
            pass
        for attr in ("_poll_id", "_query_after", "_auto_scan_after", "_rescan_after"):
            aid = getattr(self, attr, None)
            if aid is not None:
                try:
                    self.root.after_cancel(aid)
                except Exception:
                    pass
                setattr(self, attr, None)
