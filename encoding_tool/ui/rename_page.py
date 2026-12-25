# -*- coding: utf-8 -*-
"""工作区 ①：文件名转换（多方案识别 + 审核执行 + 往返诊断）。

对齐设计稿 v4：
* 页面头只保留标题与说明，添加入口统一收进左侧「当前任务」的「+」菜单；
* 步骤 1「编码方案」：按当前来源文件名识别候选方案，左侧推荐方案卡 + 右侧候选
  方案列表（方案名 / 示例预览 / 评分条 / 评分），点选即切换，另有「自定义编码…」；
* 步骤 2「预览、审核与执行」：过期条、警告条、执行结果摘要、审核表与底部操作栏；
* 单文件带回归属覆盖、冲突自动编号避让、执行失败重试、当前可见项全选。
"""

from __future__ import annotations

import logging
import os
import queue
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
from tkinter import filedialog

from ..config import DIALOG_ENCODINGS, Colors, Components
from ..core import renamer, schemes
from ..core.encodings import display_name, normalize
from ..core.workbench import (
    FILTER_ALL,
    FILTER_CONFLICT,
    FILTER_FAILED,
    FILTER_READY,
    Row,
    WorkbenchState,
)
from . import debounce
from . import dialogs
from . import shapes
from .widgets import (
    Card,
    CheckBox,
    DropDown,
    FlatButton,
    Pill,
    RoundedBox,
    ScrollableTable,
    ScrollFrame,
    SearchEntry,
    SegmentedControl,
    StyledMenu,
    divider,
    draw_round_rect,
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
    "添加文件或文件夹后，本页会按文件名自动识别候选编码方案：\n"
    "  · 点选任一候选方案，即可在下方审核表预览转换后的文件名；\n"
    "  · 都不合适时点「自定义编码…」手动指定源编码与目标编码；\n"
    "  · 审核表每行可点「预览」跳转文本诊断，再点「带回编码并返回」"
    "仅覆盖该文件的源编码。\n"
    "冲突行可右键「自动编号避让」；执行失败的行可右键「重试」。"
)


def _shorten(text: str, limit: int = 30) -> str:
    text = text or ""
    if len(text) <= limit:
        return text
    return text[: max(1, limit - 1)] + "…"


def _elide_mid(text: str, limit: int = 30) -> str:
    text = text or ""
    if len(text) <= limit:
        return text
    keep = max(4, limit - 1)
    head = keep * 2 // 3
    return text[:head] + "…" + text[-(keep - head):]


def _fmt_count(n: int) -> str:
    return f"{n:,}"


def _pair(src: str, dst: str) -> tuple[str, str]:
    try:
        return (normalize(src), normalize(dst))
    except Exception:
        return (src, dst)


def _fit_text(font: tkfont.Font, text: str, max_w: int) -> str:
    """把文本按像素宽度截断并加省略号（用于画布绘制时的列对齐）。"""
    text = text or ""
    if max_w <= 0:
        return ""
    if font.measure(text) <= max_w:
        return text
    ell = "…"
    if font.measure(ell) > max_w:
        return ""
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if font.measure(text[:mid] + ell) <= max_w:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo] + ell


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
        self._iid_seq = 0
        self._rows: dict[str, Row] = {}
        self._rendered_check: dict[str, bool] = {}
        self._pending_preserve: set[str] | None = None
        self._narrow: bool | None = None

        self._schemes: list[schemes.Scheme] = []
        self._scheme_rows: list[dict] = []
        self._scheme_pending: set[int] = set()   # Configure 防抖的待画行下标
        self._manual_encoding = False
        # 方案识别在后台线程执行（大目录 / 慢盘不阻塞 UI）
        self._scheme_queue: queue.Queue = queue.Queue()
        self._scheme_seq = 0
        self._schemes_loading = False
        self._scheme_poll_id = None
        self._import_scan_after = None
        self._warn_expanded = False
        self._banner_shown: dict[str, bool] = {}
        self._result_dismissed = False
        self._row_menu: StyledMenu | None = None
        self._custom_dialog: tk.Toplevel | None = None
        self._rec_score = 0.0
        self._font_scheme = tkfont.Font(font=self.theme.fonts["small"])
        self._font_scheme_bold = tkfont.Font(font=self.theme.fonts["small_bold"])

        self.src_var = tk.StringVar(value=self.state.src)
        self.dst_var = tk.StringVar(value=self.state.dst)
        self.recursive_var = tk.BooleanVar(value=self.state.recursive)
        self.query_var = tk.StringVar(value="")
        self.encoding_hint_var = tk.StringVar(value="")
        self.path_count_var = tk.StringVar(value="尚未添加路径")
        self.scan_meta_var = tk.StringVar(value="尚未扫描")
        self.selection_title_var = tk.StringVar(value="尚未扫描")
        self.selection_detail_var = tk.StringVar(value="")
        self.scheme_caption_var = tk.StringVar(value="添加文件或文件夹后，按文件名自动识别候选编码方案")
        self.rec_title_var = tk.StringVar(value="—")
        self.rec_sub_var = tk.StringVar(value="尚无候选方案")
        self.cand_title_var = tk.StringVar(value="全部候选方案（共 0 项）")
        self.scheme_placeholder_var = tk.StringVar(
            value="添加文件或文件夹后，这里会按文件名识别候选编码方案"
        )
        self.warn_title_var = tk.StringVar(value="")
        self.warn_detail_var = tk.StringVar(value="")
        self.result_var = tk.StringVar(value="")

        self._build_ui()
        self._bind_events()
        self._sync_encoding_hint()
        self._refresh_schemes(auto_apply=False)
        self._render_rows()
        self._update_controls()

    # ── 构建界面 ────────────────────────────────────────────────
    def _build_ui(self) -> None:
        self._build_header()
        self._build_config_card()
        self._build_review_card()

    def _build_header(self) -> None:
        theme = self.theme
        px = theme.px
        header = tk.Frame(self.frame, bg=Colors.BG_MAIN)
        header.pack(fill=tk.X, padx=px(28), pady=(px(12), px(12)))
        left = tk.Frame(header, bg=Colors.BG_MAIN)
        left.pack(side=tk.LEFT, fill=tk.X, expand=True)
        eyebrow = tk.Frame(left, bg=Colors.BG_MAIN)
        eyebrow.pack(anchor=tk.W)
        tk.Frame(eyebrow, bg=Colors.GOLD, width=px(16), height=px(3), bd=0,
                 highlightthickness=0).pack(side=tk.LEFT, padx=(0, px(8)))
        tk.Label(
            eyebrow, text="工作区 01 · 文件名转换", font=theme.fonts["eyebrow"],
            fg=Colors.GOLD, bg=Colors.BG_MAIN, anchor=tk.W,
        ).pack(side=tk.LEFT)
        tk.Label(
            left, text="文件名转换", font=theme.fonts["hero"],
            fg=Colors.TEXT_STRONG, bg=Colors.BG_MAIN, anchor=tk.W,
        ).pack(anchor=tk.W, pady=(px(4), 0))
        self.subtitle_label = tk.Label(
            left,
            text="把乱码文件名恢复为原本的文字：挑选编码方案、核对预览，再一键执行，随时可撤销。",
            font=theme.fonts["subtitle"], fg=Colors.TEXT_SECONDARY, bg=Colors.BG_MAIN,
            anchor=tk.W, justify=tk.LEFT,
        )
        self.subtitle_label.pack(anchor=tk.W, pady=(px(4), 0))
        self.header_right = tk.Frame(header, bg=Colors.BG_MAIN)
        self.header_right.pack(side=tk.RIGHT, padx=(px(12), 0))
        header.bind("<Configure>", self._on_header_configure)

    def _build_config_card(self) -> None:
        theme = self.theme
        px = theme.px
        card = Card(self.frame, theme, radius=16, auto_height=True)
        card.pack(fill=tk.X, padx=px(28), pady=(0, px(14)))
        body = card.body

        head = tk.Frame(body, bg=Colors.BG_CARD)
        head.pack(fill=tk.X, padx=px(20), pady=(px(15), px(10)))
        make_step_badge(head, theme, 1).pack(side=tk.LEFT)
        tk.Label(
            head, text="编码方案", font=theme.fonts["h3"],
            fg=Colors.TEXT_PRIMARY, bg=Colors.BG_CARD,
        ).pack(side=tk.LEFT, padx=(px(10), px(10)))
        tk.Label(
            head, textvariable=self.scheme_caption_var, font=theme.fonts["small"],
            fg=Colors.TEXT_MUTED, bg=Colors.BG_CARD, anchor=tk.W,
        ).pack(side=tk.LEFT, fill=tk.X, expand=True)

        right = tk.Frame(head, bg=Colors.BG_CARD)
        right.pack(side=tk.RIGHT)
        self.help_link = tk.Label(
            right, text="不知道选哪个？", font=theme.fonts["small_bold"],
            fg=Colors.PRIMARY_SOFT_FG, bg=Colors.BG_CARD, cursor="hand2",
        )
        self.help_link.pack(side=tk.RIGHT)
        self.help_link.bind("<Button-1>", lambda _e: self._show_help())
        self.recursive_cb = CheckBox(
            right, theme, text="递归子目录", variable=self.recursive_var,
            bg=Colors.BG_CARD, font_key="small",
        )
        self.recursive_cb.pack(side=tk.RIGHT, padx=(px(4), px(16)))

        self.scheme_body = tk.Frame(body, bg=Colors.BG_CARD)
        self.scheme_body.pack(fill=tk.X, padx=px(20), pady=(0, px(4)))

        self.scheme_placeholder = tk.Label(
            self.scheme_body, textvariable=self.scheme_placeholder_var,
            font=theme.fonts["small"], fg=Colors.TEXT_MUTED, bg=Colors.BG_CARD,
            anchor=tk.W,
        )

        self.scheme_content = tk.Frame(self.scheme_body, bg=Colors.BG_CARD)

        # 推荐方案：深墨绿圆角面板，金色徽标 + 置信度条
        self.rec_card = RoundedBox(
            self.scheme_content, theme, bg=Colors.BG_HEADER, border=Colors.BG_HEADER,
            radius=14, shadow=True, auto_height=True, width=px(250),
        )
        self.rec_card.pack(side=tk.LEFT, anchor="n")
        self.rec_inner = tk.Frame(self.rec_card.body, bg=Colors.BG_HEADER)
        self.rec_inner.pack(fill=tk.BOTH, expand=True, padx=px(16), pady=px(14))
        tk.Label(
            self.rec_inner, text="推荐方案", font=theme.fonts["eyebrow"],
            fg=Colors.GOLD_BRIGHT, bg=Colors.BG_HEADER, anchor=tk.W,
        ).pack(anchor=tk.W)
        rec_row = tk.Frame(self.rec_inner, bg=Colors.BG_HEADER)
        rec_row.pack(fill=tk.X, pady=(px(8), 0))
        self.rec_title_label = tk.Label(
            rec_row, textvariable=self.rec_title_var, font=theme.fonts["title"],
            fg="#FFFFFF", bg=Colors.BG_HEADER, anchor=tk.W, justify=tk.LEFT,
        )
        self.rec_title_label.pack(side=tk.LEFT)
        self.first_badge = Pill(
            rec_row, theme, "首选", bg=Colors.GOLD_BRIGHT, fg=Colors.BG_HEADER,
            font_key="tiny", padx=8, pady=3,
        )
        self.first_badge.pack(side=tk.LEFT, padx=(px(8), 0))
        self.rec_sub_label = tk.Label(
            self.rec_inner, textvariable=self.rec_sub_var, font=theme.fonts["small"],
            fg="#C7D7D0", bg=Colors.BG_HEADER, anchor=tk.W, justify=tk.LEFT,
        )
        self.rec_sub_label.pack(anchor=tk.W, pady=(px(8), 0))
        self.rec_meter = tk.Canvas(
            self.rec_inner, height=px(6), bg=Colors.BG_HEADER,
            highlightthickness=0, bd=0, width=px(80),
        )
        self.rec_meter.pack(fill=tk.X, pady=(px(16), 0))
        self.rec_meter.bind("<Configure>", lambda _e: self._queue_rec_meter())
        tk.Label(
            self.rec_inner, text="按文件名结构自动打分，点选右侧方案可切换",
            font=theme.fonts["small"], fg="#93A9A1", bg=Colors.BG_HEADER,
            anchor=tk.W, justify=tk.LEFT, wraplength=px(212),
        ).pack(anchor=tk.W, pady=(px(12), 0))

        self.cand_area = tk.Frame(self.scheme_content, bg=Colors.BG_CARD)
        self.cand_area.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(px(16), 0))
        cand_head = tk.Frame(self.cand_area, bg=Colors.BG_CARD)
        cand_head.pack(fill=tk.X)
        tk.Label(
            cand_head, textvariable=self.cand_title_var, font=theme.fonts["small_bold"],
            fg=Colors.TEXT_SECONDARY, bg=Colors.BG_CARD,
        ).pack(side=tk.LEFT)
        self.custom_link = tk.Label(
            cand_head, text="自定义编码…  ›", font=theme.fonts["small_bold"],
            fg=Colors.PRIMARY_SOFT_FG, bg=Colors.BG_CARD, cursor="hand2",
        )
        self.custom_link.pack(side=tk.RIGHT)
        self.custom_link.bind("<Button-1>", lambda _e: self._open_custom_dialog())
        # 候选方案最多露出 3 行，其余滚动查看：避免方案多时把审核表挤出视野
        self.cand_scroll = ScrollFrame(self.cand_area, theme, bg=Colors.BG_CARD)
        self.cand_scroll.configure(height=px(138))
        self.cand_scroll.pack(fill=tk.X, pady=(px(4), 0))
        self.cand_scroll.pack_propagate(False)
        self.cand_list = self.cand_scroll.inner

        self.hint_label = tk.Label(
            body, textvariable=self.encoding_hint_var, font=theme.fonts["small"],
            fg=Colors.TEXT_MUTED, bg=Colors.BG_CARD, anchor=tk.W, justify=tk.LEFT,
            wraplength=px(760),
        )
        self.hint_label.pack(fill=tk.X, padx=px(20), pady=(px(10), px(14)))

    def _build_review_card(self) -> None:
        theme = self.theme
        px = theme.px
        card = Card(self.frame, theme, radius=16, auto_height=False)
        card.pack(fill=tk.BOTH, expand=True, padx=px(28), pady=(0, px(14)))
        body = card.body

        head = tk.Frame(body, bg=Colors.BG_CARD)
        head.pack(fill=tk.X, padx=px(20), pady=(px(15), px(10)))
        make_step_badge(head, theme, 2).pack(side=tk.LEFT)
        tk.Label(
            head, text="预览、审核与执行", font=theme.fonts["h3"],
            fg=Colors.TEXT_PRIMARY, bg=Colors.BG_CARD,
        ).pack(side=tk.LEFT, padx=(px(10), 0))
        tk.Label(
            head, textvariable=self.scan_meta_var, font=theme.fonts["small"],
            fg=Colors.TEXT_MUTED, bg=Colors.BG_CARD,
        ).pack(side=tk.LEFT, padx=(px(10), 0))
        self.search = SearchEntry(
            head, theme, placeholder="搜索文件名…", width=18,
            textvariable=self.query_var, on_change=self._on_query_changed,
        )
        self.search.pack(side=tk.RIGHT)

        # 工具栏：过滤分段 + 全选当前可见可转换项
        toolbar = tk.Frame(body, bg=Colors.BG_CARD)
        toolbar.pack(fill=tk.X, padx=px(20), pady=(px(0), px(10)))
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
            filter_actions, theme, "全选可转换", self.select_all,
            variant="ghost_primary", padx=8, pady=4)
        self.btn_select_all.pack(side=tk.RIGHT, padx=(0, theme.px(6)))
        self._pack_filter_rows(narrow=False)
        self._narrow = False

        # 警告条（默认隐藏）
        self.warn_bar = tk.Frame(body, bg=Colors.WARNING_BG)
        self.warn_label = tk.Label(
            self.warn_bar, textvariable=self.warn_title_var, font=theme.fonts["small"],
            fg=Colors.WARNING, bg=Colors.WARNING_BG, anchor=tk.W, cursor="hand2",
            padx=theme.px(10), pady=theme.px(6),
        )
        self.warn_label.pack(fill=tk.X)
        self.warn_label.bind("<Button-1>", lambda _e: self._toggle_warnings())
        self.warn_detail = tk.Label(
            self.warn_bar, textvariable=self.warn_detail_var, font=theme.fonts["small"],
            fg=Colors.TEXT_SECONDARY, bg=Colors.WARNING_BG, anchor=tk.W, justify=tk.LEFT,
            padx=theme.px(10), pady=theme.px(4), wraplength=theme.px(720),
        )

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
        footer.pack(side=tk.BOTTOM, fill=tk.X, padx=px(20), pady=(px(8), px(16)))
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
            right, theme, "扫描预览", self._on_primary, variant="primary", padx=16, pady=7)
        self.btn_execute.grid(row=0, column=2)

        # 执行结果摘要条：常驻在表格下方的固定高度状态条。
        # 高度恒定 → 执行前后表格高度不会跳动；不覆盖任何数据行与滚动条。
        # 执行前显示提示，执行后显示结果摘要 + 撤销 / 打开目录 / 关闭。
        self.result_bar = tk.Frame(body, bg=Colors.BG_CARD, height=theme.px(36),
                                   bd=0, highlightthickness=0)
        self.result_bar.pack_propagate(False)
        self.result_bar.pack(side=tk.BOTTOM, fill=tk.X,
                             padx=px(14), pady=(0, px(4)))
        self.btn_result_close = tk.Label(
            self.result_bar, text="✕", font=theme.fonts["small"],
            fg=Colors.TEXT_FAINT, bg=Colors.BG_CARD, cursor="hand2",
            padx=theme.px(8), pady=theme.px(4),
        )
        self.btn_result_close.bind("<Button-1>", lambda _e: self._dismiss_result())
        self.btn_result_dir = FlatButton(
            self.result_bar, theme, "打开所在目录", self._open_result_dir,
            variant="ghost", padx=8, pady=2, font_key="small",
        )
        self.btn_result_undo = FlatButton(
            self.result_bar, theme, "撤销本次", self.undo_last,
            variant="ghost", padx=8, pady=2, font_key="small",
        )
        self.result_label = tk.Label(
            self.result_bar, textvariable=self.result_var, font=theme.fonts["small"],
            fg=Colors.TEXT_FAINT, bg=Colors.BG_CARD, anchor=tk.W,
        )
        # 先 pack 右侧按钮，保证窄窗口下摘要文字被裁剪而不是把按钮挤出可视区。
        self.btn_result_close.pack(side=tk.RIGHT)
        self.btn_result_dir.pack(side=tk.RIGHT, padx=(0, theme.px(2)))
        self.btn_result_undo.pack(side=tk.RIGHT, padx=(0, theme.px(2)))
        self.result_label.pack(side=tk.LEFT, fill=tk.X, expand=True,
                               padx=(theme.px(8), theme.px(6)))

        # 审核表
        self.table = ScrollableTable(
            body, theme,
            columns=("sel", "original", "new", "preview", "status"),
            headings=("", "原文件名（按源编码解析）", "转换后的文件名", "预览", "状态"),
            widths=(38, 300, 300, 62, 96),
            style="Work.Treeview",
            selectmode="extended",
            height=10,
            stretch_cols=("new",),
            column_anchors={"sel": tk.CENTER, "preview": tk.CENTER, "status": tk.CENTER},
        )
        self.table.pack(fill=tk.BOTH, expand=True, padx=px(14), pady=(0, px(2)))
        self.table.tree.tag_configure("ready", foreground=Colors.TEXT_PRIMARY)
        self.table.tree.tag_configure("conflict", foreground=Colors.WARNING)
        self.table.tree.tag_configure("failed", foreground=Colors.DANGER)
        self.table.tree.tag_configure("exec_failed", foreground=Colors.DANGER)
        self.table.tree.tag_configure("processed", foreground=Colors.TEXT_FAINT)
        self.table.tree.tag_configure("stale", foreground=Colors.TEXT_MUTED)
        self.table.set_empty_text(self._empty_text())

    # ── 事件绑定 ────────────────────────────────────────────────
    def _bind_events(self) -> None:
        self.frame.bind("<Configure>", self._on_layout_configure)
        self.recursive_var.trace_add("write", lambda *_a: self._on_recursive_changed())
        # 刻意不绑定 <<TreeviewSelect>>：行高亮与执行勾选彻底分离（见 _on_tree_select）。
        self.table.tree.bind("<Button-1>", self._on_tree_click)
        self.table.tree.bind("<Double-1>", self._on_tree_double_click)
        self.table.tree.bind("<Button-3>", self._on_tree_right_click)

    # ── 窄窗口重排 ──────────────────────────────────────────────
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
        # 提示文字换行宽度只跟当前宽度走，不应被「窄/宽模式切换」拦掉，
        # 否则窗口从极小尺寸恢复后提示会被锁在过窄的换行宽度上。
        # 8px 变化阈值（对齐 header/footer 的 12px 写法）：缩放期长文本
        # 不再每 1px 触发一次 Tcl 重排。
        wrap = max(self.theme.px(220), event.width - self.theme.px(110))
        if abs(wrap - getattr(self, "_hint_wrap", 0)) >= self.theme.px(8):
            self._hint_wrap = wrap
            try:
                self.hint_label.configure(wraplength=wrap)
            except Exception:
                pass
        # 窄 / 宽断点重建必须同步：状态与可见布局不能滞后于宽度
        narrow = max(1, event.width) < self.theme.px(860)
        if narrow == self._narrow:
            return
        self._narrow = narrow
        self._pack_filter_rows(narrow)
        try:
            self._render_schemes()
        except Exception:
            pass

    def _on_header_configure(self, event) -> None:
        wrap = max(self.theme.px(220), event.width - self.theme.px(40))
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

    # ── 编码方案识别与渲染 ──────────────────────────────────────
    def _refresh_schemes(self, *, auto_apply: bool = False, sync: bool = False) -> None:
        """识别候选编码方案。

        默认在后台线程收集名称并评分，完成后经 ``_poll_schemes`` 回到主线程应用；
        ``sync=True`` 时不启用线程（测试 / 需要立即结果）。任何新请求都会使旧请求失效。
        """
        self._scheme_seq += 1
        seq = self._scheme_seq
        paths = list(self.state.paths)
        recursive = self.state.recursive
        if sync or not paths:
            self._schemes_loading = False
            names = schemes.collect_names(paths, recursive=recursive) if paths else []
            ranked = schemes.rank_schemes(names) if names else []
            self._apply_schemes(ranked, auto_apply=auto_apply)
            return
        self._schemes_loading = True
        if not self._schemes:
            self.scheme_caption_var.set("正在按文件名识别候选编码方案…")
        q = self._scheme_queue

        def worker():
            try:
                names = schemes.collect_names(paths, recursive=recursive)
                ranked = schemes.rank_schemes(names) if names else []
            except Exception as exc:  # pragma: no cover - 防御性
                _log.warning("识别候选编码方案失败: %s", exc)
                ranked = []
            q.put((seq, ranked, auto_apply))

        threading.Thread(target=worker, daemon=True, name="scheme-collect").start()
        if self._scheme_poll_id is None:
            try:
                self._scheme_poll_id = self.root.after(30, self._poll_schemes)
            except Exception:
                self._scheme_poll_id = None

    def _poll_schemes(self) -> None:
        self._scheme_poll_id = None
        if self._closed:
            self._schemes_loading = False
            return
        while True:
            try:
                seq, ranked, auto_apply = self._scheme_queue.get_nowait()
            except queue.Empty:
                break
            if seq != self._scheme_seq:
                continue
            self._schemes_loading = False
            self._apply_schemes(ranked, auto_apply=auto_apply)
            if self.state.scan_result is None and self.state.can_scan():
                self._schedule_auto_scan()
        if self._schemes_loading:
            try:
                self._scheme_poll_id = self.root.after(30, self._poll_schemes)
            except Exception:
                self._scheme_poll_id = None

    def _apply_schemes(self, ranked: list, *, auto_apply: bool = False) -> None:
        self._schemes = list(ranked or [])
        if auto_apply and self._schemes and not self._manual_encoding:
            top = self._schemes[0]
            if _pair(self.state.src, self.state.dst) != _pair(top.src, top.dst):
                self.state.set_encoding(src=top.src, dst=top.dst)
                self.src_var.set(self.state.src)
                self.dst_var.set(self.state.dst)
                self._sync_encoding_hint()
        if not self._schemes:
            self.scheme_caption_var.set("添加文件或文件夹后，按文件名自动识别编码方案")
        else:
            self.scheme_caption_var.set(
                f"识别出 {len(self._schemes)} 个候选方案，点选即可切换下方预览"
            )
        self._render_schemes()

    def _render_schemes(self) -> None:
        theme = self.theme
        px = theme.px
        for child in self.cand_list.winfo_children():
            child.destroy()
        self._scheme_rows = []
        self._scheme_pending = set()
        if not self._schemes:
            self.scheme_content.pack_forget()
            self.scheme_placeholder.pack(fill=tk.X, pady=px(8))
            self.rec_title_var.set("—")
            self.rec_sub_var.set("尚无候选方案")
            self.cand_title_var.set("全部候选方案（共 0 项）")
            self._rec_score = 0.0
            return
        self.scheme_placeholder.pack_forget()
        self.scheme_content.pack(fill=tk.X, pady=px(2))

        top = self._schemes[0]
        current = _pair(self.state.src, self.state.dst)
        self.rec_title_var.set(top.label)
        self.rec_sub_var.set(
            f"置信度 {top.score:.1f}%  ·  预计可转换 {top.convertible} / {top.total} 项"
        )
        self._rec_score = top.score
        self._sync_first_badge(current)
        self.cand_title_var.set(f"全部候选方案（共 {len(self._schemes)} 项）")

        for index, scheme in enumerate(self._schemes):
            selected = current == _pair(scheme.src, scheme.dst)
            row = tk.Canvas(
                self.cand_list, bg=Colors.BG_CARD, highlightthickness=0, bd=0,
                height=px(44), cursor="hand2",
            )
            row.pack(fill=tk.X, pady=px(1))
            row.bind("<Button-1>", lambda _e, i=index: self._select_scheme(i))
            row.bind("<Enter>", lambda _e, i=index: self._hover_scheme_row(i, True))
            row.bind("<Leave>", lambda _e, i=index: self._hover_scheme_row(i, False))
            row.bind("<Configure>", lambda _e, i=index: self._queue_scheme_paint(i))
            self._scheme_rows.append({
                "canvas": row, "scheme": scheme, "selected": selected, "hover": False,
            })
        try:
            self.cand_scroll.canvas.yview_moveto(0)
            self.cand_scroll.bind_wheel_recursive()
        except Exception:
            pass
        self._paint_all_scheme_rows()
        self._paint_rec_meter()

    def _sync_first_badge(self, current) -> None:
        try:
            top_ok = bool(self._schemes) and current == _pair(
                self._schemes[0].src, self._schemes[0].dst)
            if top_ok:
                if not self.first_badge.winfo_manager():
                    self.first_badge.pack(side=tk.LEFT, padx=(self.theme.px(8), 0))
            else:
                self.first_badge.pack_forget()
        except Exception:
            pass

    def _paint_all_scheme_rows(self) -> None:
        for index in range(len(self._scheme_rows)):
            self._paint_scheme_row(index)

    def _hover_scheme_row(self, index: int, hover: bool) -> None:
        if 0 <= index < len(self._scheme_rows):
            item = self._scheme_rows[index]
            if item["hover"] != hover:
                item["hover"] = hover
                self._paint_scheme_row(index)

    def _queue_scheme_paint(self, index: int) -> None:
        """行 Configure → 页级批量防抖：一次缩放突发每行最多重画一次。

        点击 / 悬停 / 选中等交互路径仍直接调 ``_paint_scheme_row``（同步）。
        """
        if not (0 <= index < len(self._scheme_rows)):
            return
        self._scheme_pending.add(index)
        debounce.debounce(self, "scheme_rows", Components.DEBOUNCE_PAINT_MS,
                          self._flush_scheme_paints)

    def _flush_scheme_paints(self) -> None:
        """防抖到期：对 pending 逐行画一次（行已重建 / 销毁则跳过）。"""
        pending = self._scheme_pending
        if not pending:
            return
        self._scheme_pending = set()
        for index in list(pending):
            if not (0 <= index < len(self._scheme_rows)):
                continue                      # 行列表已重建，下标失效
            try:
                if not self._scheme_rows[index]["canvas"].winfo_exists():
                    continue
            except Exception:
                continue
            try:
                self._paint_scheme_row(index)
            except Exception:
                _log.debug("方案行防抖重绘失败: %s", index, exc_info=True)

    def _paint_scheme_row(self, index: int) -> None:
        if not (0 <= index < len(self._scheme_rows)):
            return
        item = self._scheme_rows[index]
        canvas = item["canvas"]
        scheme = item["scheme"]
        px = self.theme.px
        try:
            w = int(canvas.winfo_width())
        except Exception:
            return
        if w <= 2:
            return
        h = px(44)
        selected = bool(item["selected"])
        hover = bool(item["hover"])
        # 早退：绘制的全部输入（宽度 / 选中 / 悬停 / 评分）未变则跳过整块重绘；
        # 行高、方案名、样例、徽标均为行内常量，键只需覆盖会变的输入。
        paint_key = (w, selected, hover, scheme.score)
        if item.get("_paint_key") == paint_key:
            return
        row_bg = (Colors.PRIMARY_SOFT if selected
                  else Colors.BG_SUBTLE if hover else Colors.BG_CARD)
        shapes.aa_clear(canvas)
        if selected:
            shapes.draw_rrect(canvas, 1, 1, w - 1, h - 2, px(11),
                              fill=Colors.PRIMARY_SOFT, bg=Colors.BG_CARD)
        elif hover:
            shapes.draw_rrect(canvas, 1, 1, w - 1, h - 2, px(11),
                              fill=Colors.BG_SUBTLE, bg=Colors.BG_CARD)

        # 单选指示圆点（超采样抗锯齿）
        cy = h / 2.0
        cx = px(16)
        rr = px(5)
        if selected:
            shapes.draw_ring(canvas, cx, cy, rr * 2,
                             thickness=max(1.0, px(2)), fill=Colors.PRIMARY,
                             bg=row_bg)
            r2 = px(2.4)
            shapes.draw_circle(canvas, cx, cy, r2 * 2,
                               fill=Colors.PRIMARY, bg=row_bg)
        else:
            shapes.draw_ring(canvas, cx, cy, rr * 2,
                             thickness=1, fill=Colors.BORDER_STRONG, bg=row_bg)

        # 右侧：评分条 + 分值
        score_w = self._font_scheme.measure("100.0") + px(2)
        x_score = w - px(12)
        canvas.create_text(
            x_score, cy, text=f"{scheme.score:.1f}", font=self._font_scheme,
            fill=Colors.PRIMARY_SOFT_FG if selected else Colors.TEXT_MUTED, anchor="e",
        )
        meter_w = px(56) if w >= px(380) else px(40)
        meter_h = px(5)
        mx2 = x_score - score_w - px(10)
        mx1 = mx2 - meter_w
        my1 = cy - meter_h / 2.0
        draw_round_rect(
            canvas, mx1, my1, mx2, my1 + meter_h, meter_h / 2.0,
            fill=Colors.PRIMARY_SOFT_BORDER if selected else Colors.BG_SUBTLE,
        )
        ratio = max(0.0, min(1.0, scheme.score / 100.0))
        if ratio > 0:
            fw = max(meter_h, meter_w * ratio)
            draw_round_rect(
                canvas, mx1, my1, mx1 + fw, my1 + meter_h, meter_h / 2.0,
                fill=Colors.PRIMARY if selected else Colors.GOLD,
            )

        # 左侧两行：方案名 + 样例预览
        x_text = px(29)
        text_w = max(px(60), int(mx1 - px(12) - x_text))
        name = _fit_text(self._font_scheme_bold, scheme.label, text_w)
        sample = _fit_text(self._font_scheme, f"{scheme.sample_old}  →  {scheme.sample_new}", text_w)
        canvas.create_text(
            x_text, cy - px(9), text=name, font=self._font_scheme_bold,
            fill=Colors.PRIMARY_SOFT_FG if selected else Colors.TEXT_PRIMARY, anchor="w",
        )
        canvas.create_text(
            x_text, cy + px(9), text=sample, font=self._font_scheme,
            fill=Colors.TEXT_SECONDARY if selected else Colors.TEXT_MUTED, anchor="w",
        )
        item["_paint_key"] = paint_key      # 完整画完才记录，中途失败可重画

    def _queue_rec_meter(self) -> None:
        """推荐置信度条的 Configure → 40ms 尾沿防抖（纯绘制）。"""
        debounce.debounce(self, "rec_meter", Components.DEBOUNCE_PAINT_MS,
                          self._paint_rec_meter)

    def _paint_rec_meter(self) -> None:
        try:
            canvas = self.rec_meter
            w = int(canvas.winfo_width())
        except Exception:
            return
        px = self.theme.px
        h = px(6)
        if w <= 2:
            return
        # 早退：宽度与置信度未变则跳过（height 固定 px(6)，非输入）
        meter_key = (w, float(self._rec_score))
        if getattr(self, "_rec_meter_key", None) == meter_key:
            return
        canvas.delete("all")
        draw_round_rect(canvas, 0, 0, w, h, h / 2.0, fill="#33544B")
        ratio = max(0.0, min(1.0, float(self._rec_score) / 100.0))
        if ratio > 0:
            fw = max(h, w * ratio)
            draw_round_rect(canvas, 0, 0, fw, h, h / 2.0, fill=Colors.GOLD_BRIGHT)
        self._rec_meter_key = meter_key

    def _paint_scheme_bars(self) -> None:
        self._paint_rec_meter()
        self._paint_all_scheme_rows()

    def _repaint_scheme_selection(self) -> None:
        """仅更新候选行高亮（不重建控件，避免闪烁）。"""
        current = _pair(self.state.src, self.state.dst)
        for index, item in enumerate(self._scheme_rows):
            item["selected"] = current == _pair(item["scheme"].src, item["scheme"].dst)
            self._paint_scheme_row(index)
        self._sync_first_badge(current)

    def _select_scheme(self, index: int) -> None:
        if self._busy or not (0 <= index < len(self._schemes)):
            return
        scheme = self._schemes[index]
        self._manual_encoding = True
        self.state.set_encoding(src=scheme.src, dst=scheme.dst)
        self.src_var.set(self.state.src)
        self.dst_var.set(self.state.dst)
        self._sync_encoding_hint()
        self._repaint_scheme_selection()
        self._render_rows()
        self._update_controls()
        mode, label, _enabled = self.state.primary_action()
        if self.state.stale:
            note = "；旧结果已过期，请点击「重新扫描」"
        elif mode == "scan":
            note = f"；点击「{label}」开始扫描"
        else:
            note = ""
        self.main.set_status(f"已选择编码方案：{scheme.label}{note}")

    def _open_custom_dialog(self) -> None:
        if self._busy:
            return
        if self._custom_dialog is not None:
            try:
                self._custom_dialog.destroy()
            except Exception:
                pass
            self._custom_dialog = None
        theme = self.theme
        px = theme.px
        dlg = tk.Toplevel(self.root)
        self._custom_dialog = dlg
        dlg.title("自定义编码")
        dlg.configure(bg=Colors.BG_CARD)
        dlg.transient(self.root)
        dlg.resizable(False, False)

        src_var = tk.StringVar(value=self.state.src)
        dst_var = tk.StringVar(value=self.state.dst)
        preset_var = tk.StringVar(value=_PRESET_NONE)

        body = tk.Frame(dlg, bg=Colors.BG_CARD)
        body.pack(padx=px(20), pady=px(16))
        tk.Label(
            body, text="自定义编码方案", font=theme.fonts["title"],
            fg=Colors.TEXT_STRONG, bg=Colors.BG_CARD,
        ).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, px(4)))
        tk.Label(
            body,
            text="源编码 = 乱码文件名被错误显示时使用的编码；目标编码 = 原文件名实际编码。",
            font=theme.fonts["small"], fg=Colors.TEXT_MUTED, bg=Colors.BG_CARD,
        ).grid(row=1, column=0, columnspan=3, sticky="w", pady=(0, px(12)))

        tk.Label(body, text="源编码", font=theme.fonts["small"], fg=Colors.TEXT_SECONDARY,
                 bg=Colors.BG_CARD).grid(row=2, column=0, sticky="e", padx=(0, px(6)))
        src_box = DropDown(body, theme, textvariable=src_var,
                           values=DIALOG_ENCODINGS, width=14,
                           state="readonly", font_key="body")
        src_box.grid(row=2, column=1, sticky="w")

        def swap() -> None:
            a, b = src_var.get(), dst_var.get()
            src_var.set(b)
            dst_var.set(a)

        FlatButton(body, theme, "⇄ 交换", swap, variant="ghost",
                   padx=8, pady=4).grid(row=2, column=2, padx=(px(8), 0))

        tk.Label(body, text="目标编码", font=theme.fonts["small"], fg=Colors.TEXT_SECONDARY,
                 bg=Colors.BG_CARD).grid(row=3, column=0, sticky="e", padx=(0, px(6)),
                                         pady=(px(8), 0))
        dst_box = DropDown(body, theme, textvariable=dst_var,
                           values=DIALOG_ENCODINGS, width=14,
                           state="readonly", font_key="body")
        dst_box.grid(row=3, column=1, sticky="w", pady=(px(8), 0))

        def on_preset(_value=None) -> None:
            pair = _PRESETS.get(preset_var.get())
            if pair:
                src_var.set(pair[0])
                dst_var.set(pair[1])
            preset_var.set(_PRESET_NONE)

        preset = DropDown(body, theme, textvariable=preset_var,
                          values=[_PRESET_NONE] + list(_PRESETS),
                          width=20, state="readonly", font_key="small",
                          command=on_preset)
        preset.grid(row=4, column=0, columnspan=3, sticky="w", pady=(px(12), 0))

        actions = tk.Frame(body, bg=Colors.BG_CARD)
        actions.grid(row=5, column=0, columnspan=3, sticky="e", pady=(px(16), 0))

        def cancel() -> None:
            try:
                dlg.grab_release()
            except Exception:
                pass
            self._custom_dialog = None
            try:
                dlg.destroy()
            except Exception:
                pass

        def apply() -> None:
            src, dst = src_var.get(), dst_var.get()
            cancel()
            self._apply_custom_encoding(src, dst)

        FlatButton(actions, theme, "取消", cancel, variant="ghost",
                   padx=10, pady=5).pack(side=tk.LEFT, padx=(0, px(8)))
        FlatButton(actions, theme, "应用", apply, variant="primary",
                   padx=14, pady=5).pack(side=tk.LEFT)

        dlg.protocol("WM_DELETE_WINDOW", cancel)
        dlg.bind("<Escape>", lambda _e: cancel())
        dlg.update_idletasks()
        try:
            x = self.root.winfo_rootx() + (self.root.winfo_width() - dlg.winfo_reqwidth()) // 2
            y = self.root.winfo_rooty() + (self.root.winfo_height() - dlg.winfo_reqheight()) // 3
            dlg.geometry(f"+{max(0, x)}+{max(0, y)}")
        except Exception:
            pass
        try:
            dlg.wait_visibility(dlg)
        except Exception:
            pass
        try:
            dlg.grab_set()
            dlg.lift()
            dlg.focus_force()
        except Exception:
            pass

    def _apply_custom_encoding(self, src: str, dst: str) -> None:
        self._manual_encoding = True
        self.state.set_encoding(src=src, dst=dst)
        self.src_var.set(self.state.src)
        self.dst_var.set(self.state.dst)
        self._sync_encoding_hint()
        self._repaint_scheme_selection()
        self._render_rows()
        self._update_controls()
        label = f"{display_name(self.state.src)} → {display_name(self.state.dst)}"
        self.main.set_status(f"已设置自定义编码方案：{label}")

    def _sync_encoding_hint(self) -> bool:
        if self.state.same_encoding():
            self.encoding_hint_var.set(
                "源编码与目标编码相同，不会产生任何重命名：请另选候选方案，或点「自定义编码…」设置不同编码。"
            )
            try:
                self.hint_label.configure(fg=Colors.DANGER)
            except Exception:
                pass
            return True
        self.encoding_hint_var.set(
            "源编码 = 乱码文件名当前被误读时所用的编码，目标编码 = 文件名原本的编码；"
            "点选上方方案即可切换，都不合适时点「自定义编码…」手动指定。"
        )
        try:
            self.hint_label.configure(fg=Colors.TEXT_MUTED)
        except Exception:
            pass
        return False

    def _show_help(self) -> None:
        dialogs.show_text_dialog(
            self.root, self.theme, "编码说明",
            "编码方案怎么选？", _HELP_TEXT,
        )

    # ── 路径来源 ────────────────────────────────────────────────
    def _update_path_meta(self) -> None:
        count = len(self.state.paths)
        self.path_count_var.set(f"{count} 个路径" if count else "尚未添加路径")

    def _notify_paths_changed(self) -> None:
        try:
            self.main.refresh_paths_sidebar()
        except Exception:
            pass

    def add_paths(self, paths) -> list[str]:
        added = self.state.add_paths(paths)
        if not added:
            self.main.set_status("路径已在列表中，未重复添加")
            return []
        self._refresh_schemes(auto_apply=not self._manual_encoding)
        self._update_path_meta()
        self._notify_paths_changed()
        self._render_rows()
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
        self._refresh_schemes(auto_apply=not self._manual_encoding)
        self._update_path_meta()
        self._notify_paths_changed()
        self._render_rows()
        self._update_controls()
        self.main.set_status("已移除路径" if self.state.paths else "已清空路径")

    remove_path = _remove_path

    def clear_paths(self) -> None:
        if self._busy:
            return
        if not self.state.clear_paths():
            return
        self.query_var.set("")
        self.state.set_query("")
        self.filter_control.set_selected(FILTER_ALL)
        self.state.set_filter(FILTER_ALL)
        self._manual_encoding = False
        self._refresh_schemes(auto_apply=False)
        self._update_path_meta()
        self._notify_paths_changed()
        self._render_rows()
        self._update_controls()
        self.main.set_status("已清空路径列表")

    # ── 设置变更 ────────────────────────────────────────────────
    def _on_recursive_changed(self) -> None:
        if self._busy:
            return
        changed = self.state.set_recursive(bool(self.recursive_var.get()))
        if changed:
            self._refresh_schemes(auto_apply=False)
            self._render_rows()
            self._update_controls()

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
            if self.state.stale:
                return "配置已变更，扫描结果已过期\n请点击右下角「重新扫描」"
            return "没有需要转换的项目\n文件名已符合目标编码，或源 / 目标编码设置可能相反"
        if self.state.same_encoding():
            return "源编码与目标编码相同，不会产生重命名\n请另选候选方案或点「自定义编码…」"
        if self.state.paths:
            return "点击右下角「扫描预览」开始扫描"
        return "点击左侧「+」添加文件或文件夹，然后选择编码方案开始扫描"

    @staticmethod
    def _preview_cell(row: Row) -> str:
        if row.category in ("ready", "failed"):
            return "预览"
        if row.category == "exec_failed":
            return "重试"
        if row.category == "conflict":
            return "详情"
        return "—"

    def _render_rows(self) -> None:
        self.table.clear()
        self._rows = {}
        self._rendered_check = {}
        stale = self.state.stale
        for row in self.state.visible_rows():
            self._iid_seq += 1
            iid = f"r{self._iid_seq}"
            checked = row.key in self.state.selected_keys
            self._rows[iid] = row
            self._rendered_check[iid] = checked
            tags = (row.category, "stale") if stale else (row.category,)
            self.table.tree.insert(
                "", tk.END, iid=iid,
                values=(
                    "☑" if checked else "☐",
                    row.name,
                    row.new_name or "—",
                    self._preview_cell(row),
                    row.status_text,
                ),
                tags=tags,
            )
        # 刻意不把勾选集合写回 Treeview selection：行高亮只表示「当前焦点行」，
        # 勾选状态只由 ☑ 列表达，两者语义不同、颜色也不同（见 Colors.TREE_SELECT）。
        self.table.set_empty_text(self._empty_text() if not self._rows else "")

    def _sync_check_column(self) -> None:
        for iid, row in self._rows.items():
            wanted = row.key in self.state.selected_keys
            if self._rendered_check.get(iid) != wanted:
                try:
                    self.table.tree.set(iid, "sel", "☑" if wanted else "☐")
                except Exception:
                    pass
                self._rendered_check[iid] = wanted

    def _on_tree_select(self, _event=None) -> None:
        """行高亮（Treeview selection）与执行勾选（☑ / selected_keys）彻底分离。

        左键单击、右键选行或键盘移动只会改变高亮行，不再改写 selected_keys；
        勾选集合只能通过「☑ 列点击 / 全选可转换 / 取消选中」等显式操作改变。
        """
        return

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
                self.main.set_status("任务进行中，完成后再操作")
            else:
                self._on_row_action(row)
            return "break"
        if column == "#1":
            if self._busy:
                return "break"
            if row.category != "ready":
                return "break"
            keys = set(self.state.selected_keys)
            if row.key in keys:
                keys.discard(row.key)
            else:
                keys.add(row.key)
            self.state.set_selection(keys)
            self._sync_check_column()
            self._update_controls()
            return "break"
        return None

    def _on_row_action(self, row: Row) -> None:
        if row.category == "exec_failed":
            self.retry_row(row)
        elif row.category == "conflict":
            self._show_row_detail(row)
        elif row.category in ("ready", "failed"):
            self._open_row_preview(row)
        else:
            self._show_row_detail(row)

    def _on_tree_double_click(self, event):
        iid = self.table.tree.identify_row(event.y)
        row = self._rows.get(iid)
        if row is None:
            return None
        column = self.table.tree.identify_column(event.x)
        if column == "#4":
            return "break"
        if self._busy:
            return "break"
        if row.category == "ready":
            self._open_row_preview(row)
        else:
            self._show_row_detail(row)
        return "break"

    def _on_tree_right_click(self, event):
        iid = self.table.tree.identify_row(event.y)
        row = self._rows.get(iid)
        if row is None:
            return None
        try:
            self.table.tree.selection_set(iid)
        except Exception:
            pass
        if self._busy:
            self.main.set_status("任务进行中，完成后再操作")
            return "break"
        if self._row_menu is None:
            self._row_menu = StyledMenu(self.root, self.theme, min_width=200)
        menu = self._row_menu
        menu.delete(0, tk.END)
        menu.add_section(_shorten(row.name, 30))
        if row.category == "ready":
            menu.add_command(label="预览诊断", command=lambda r=row: self._open_row_preview(r))
        elif row.category == "conflict":
            menu.add_command(label="自动编号避让",
                             command=lambda r=row: self.resolve_conflict_row(r))
            menu.add_command(label="查看详情", command=lambda r=row: self._show_row_detail(r))
        elif row.category == "failed":
            menu.add_command(label="预览诊断", command=lambda r=row: self._open_row_preview(r))
            menu.add_command(label="查看详情", command=lambda r=row: self._show_row_detail(r))
        elif row.category == "exec_failed":
            menu.add_command(label="重试执行", command=lambda r=row: self.retry_row(r))
            menu.add_command(label="查看详情", command=lambda r=row: self._show_row_detail(r))
        else:
            menu.add_command(label="查看详情", command=lambda r=row: self._show_row_detail(r))
        if row.override:
            menu.add_separator()
            menu.add_command(
                label=f"恢复跟随全局源编码（当前 {display_name(row.override)}）",
                command=lambda r=row: self.clear_row_override(r),
            )
        try:
            menu.show(event.x_root, event.y_root)
        except Exception:
            pass
        return "break"

    def _show_row_detail(self, row: Row) -> None:
        details = (
            f"原始路径：{row.path}\n"
            f"转换后文件名：{row.new_name or '—'}\n"
            f"状态：{row.status_text}\n"
        )
        if row.override:
            details += f"单文件源编码覆盖：{display_name(row.override)}\n"
        details += f"\n{row.detail}"
        dialogs.show_text_dialog(
            self.root, self.theme, "项目详情", row.name, details,
            kind="error" if row.category in ("failed", "exec_failed") else "info",
        )

    def _open_row_preview(self, row: Row) -> None:
        codec = row.override or self.state.src
        self.main.open_preview_from_rename(row.path, codec)

    # ── 冲突 / 重试 / 覆盖处置 ──────────────────────────────────
    def resolve_conflict_row(self, row: Row) -> None:
        if self._busy:
            return
        ok, candidate = self.state.resolve_conflict_auto_rename(row.key)
        if not ok:
            self.main.set_status("无法为该冲突项生成可用的新名称", kind="warning")
            self.main.show_toast("无法为该冲突项生成可用的新名称", kind="warning")
            return
        self._render_rows()
        self._update_controls()
        self.main.set_status(f"已为「{row.name}」生成避让名称：{candidate}")
        self.main.show_toast(f"已自动编号：{candidate}", kind="success")

    def retry_row(self, row: Row) -> None:
        if self._busy:
            return
        if not self.state.retry_exec_failed(row.key):
            return
        self._render_rows()
        self._update_controls()
        self.main.set_status(f"已重置「{row.name}」的失败状态，可重新执行重命名")
        self.main.show_toast(f"已重置：{row.name}", kind="info")

    def clear_row_override(self, row: Row) -> None:
        if self._busy:
            return
        if not self.state.clear_override(row.path):
            return
        self._render_rows()
        self._update_controls()
        self.main.set_status(
            f"「{row.name}」已恢复跟随全局源编码：{display_name(self.state.src)}"
        )

    # ── 全选 / 取消 ────────────────────────────────────────────
    def select_all(self) -> None:
        if self._busy:
            return
        count = self.state.select_ready_visible()
        if not count:
            if self.state.rows and not self._rows:
                self.main.set_status("当前筛选 / 搜索条件下没有可转换的项目")
            else:
                self.main.set_status("当前列表没有可转换的项目")
            return
        self._sync_check_column()
        self._update_controls()
        self.main.set_status(f"已选中当前列表中的 {count} 项可转换项目")

    def deselect_all(self) -> None:
        if self._busy:
            return
        self.state.deselect_all()
        self._sync_check_column()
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
        if self._schemes_loading and self.state.scan_result is None:
            # 等候选方案识别完（可能自动套用方案）后再开始首次扫描
            self._schedule_auto_scan(80)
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
        overrides = dict(self.state.overrides)
        snapshot = (tuple(paths), src, dst, recursive, tuple(sorted(overrides.items())))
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
                    cancel_event=ev, progress_cb=on_progress, overrides=overrides,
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
            tuple(self.state.paths), self.state.src, self.state.dst, self.state.recursive,
            tuple(sorted(self.state.overrides.items())),
        )
        if snapshot != current:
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
        if getattr(result, "unchanged", 0):
            parts.append(f"无需处理 {result.unchanged} 项")
        if result.warnings:
            parts.append(f"警告 {len(result.warnings)} 条")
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
        self._result_dismissed = False  # 新一次执行：重新展示结果摘要
        self._render_rows()
        self._update_controls()
        _log.info("重命名完成：成功 %d，失败 %d，跳过 %d",
                  len(result.success), len(result.failed), len(skipped))

        message = f"成功重命名 {len(result.success)} 项"
        if skipped:
            message += f"，跳过 {len(skipped)} 项"
        if result.failed:
            message += f"，失败 {len(result.failed)} 项（见列表原因，可右键重试）"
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
                toast_text += f"，{len(result.failed)} 项失败（可重试）"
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

    def _open_result_dir(self) -> None:
        ex = self.state.last_execution or {}
        items = ex.get("success_items") or []
        target = ""
        if items:
            last = items[-1]
            new_path = last[1] if isinstance(last, (list, tuple)) and len(last) > 1 else ""
            target = os.path.dirname(new_path or last[0])
        if not target:
            for row in self.state.rows:
                if row.category == "processed":
                    target = row.directory
                    break
        if target and os.path.isdir(target):
            self.main._open_directory(target)
        else:
            self.main.set_status("没有可打开的结果目录", kind="warning")

    # ── 撤销 ────────────────────────────────────────────────────
    def _can_undo(self) -> bool:
        """撤销日志里是否还有可撤销批次（按文件状态缓存，不阻塞界面）。"""
        try:
            return renamer.has_undoable_batch()
        except Exception:  # pragma: no cover - 读取日志异常时按不可撤销处理
            _log.warning("读取撤销日志状态失败", exc_info=True)
            return False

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
        self.main.show_toast(message, kind="warning" if result.failed else "success")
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

    # ── 提示条与结果摘要 ────────────────────────────────────────
    def _set_banner(self, name: str, widget, visible: bool) -> None:
        """警告条 / 过期提示条：显示时插在表格上方，隐藏时移除。"""
        shown = bool(widget.winfo_manager())
        if visible and not shown:
            try:
                widget.pack(fill=tk.X, padx=self.theme.px(18), pady=(0, self.theme.px(6)),
                            before=self.table)
                self._banner_shown[name] = True
            except Exception:
                pass
        elif not visible and shown:
            try:
                widget.pack_forget()
            except Exception:
                pass
            self._banner_shown[name] = False

    def _toggle_warnings(self) -> None:
        self._warn_expanded = not self._warn_expanded
        if self._warn_expanded:
            self.warn_detail.pack(fill=tk.X)
        else:
            self.warn_detail.pack_forget()
        self._sync_warn_title()

    def _sync_warn_title(self) -> None:
        warnings = []
        if self.state.scan_result is not None and not self.state.stale:
            warnings = list(self.state.scan_result.warnings)
        if not warnings:
            self.warn_title_var.set("")
            return
        arrow = "▴" if self._warn_expanded else "▾"
        self.warn_title_var.set(f"扫描警告 {len(warnings)} 条 {arrow}（点击展开 / 收起）")
        self.warn_detail_var.set("\n".join(f"· {w}" for w in warnings))

    # ── 结果摘要条 ──────────────────────────────────────────────
    def _paint_result_bar(self, bg: str, fg: str, *, bold: bool) -> None:
        """统一刷新摘要条底色 / 文字色（按钮为 ghost 变体，需跟着换底色）。"""
        try:
            self.result_bar.configure(bg=bg)
            self.result_label.configure(
                bg=bg, fg=fg,
                font=self.theme.fonts["small_bold" if bold else "small"],
            )
            self.btn_result_close.configure(bg=bg)
            self.btn_result_undo.set_bg(bg)
            self.btn_result_dir.set_bg(bg)
        except Exception:
            pass

    def _show_result_actions(self, visible: bool) -> None:
        for widget in (self.btn_result_close, self.btn_result_dir, self.btn_result_undo):
            try:
                if visible and not widget.winfo_manager():
                    widget.pack(side=tk.RIGHT)
                elif not visible and widget.winfo_manager():
                    widget.pack_forget()
            except Exception:
                pass
        if visible:
            # 重新 pack 后顺序会变，按「关闭 / 目录 / 撤销」重排，摘要文字保持最左。
            try:
                self.btn_result_dir.pack_configure(padx=(0, self.theme.px(2)))
                self.btn_result_undo.pack_configure(padx=(0, self.theme.px(2)))
                self.result_label.pack_configure(padx=(self.theme.px(8), self.theme.px(6)))
            except Exception:
                pass

    def _dismiss_result(self) -> None:
        """关闭结果摘要：回到提示态，表格与摘要条高度都不变。"""
        self._result_dismissed = True
        self._update_result_card()

    def _update_result_card(self) -> None:
        ex = self.state.last_execution
        if not ex or self._result_dismissed:
            self.result_var.set("执行完成后，这里会显示结果摘要，可一键撤销或打开所在目录")
            self._paint_result_bar(Colors.BG_CARD, Colors.TEXT_FAINT, bold=False)
            self._show_result_actions(False)
            return
        parts = [f"成功 {ex.get('success', 0)} 项"]
        if ex.get("skipped", 0):
            parts.append(f"跳过 {ex.get('skipped', 0)} 项")
        if ex.get("failed", 0):
            parts.append(f"失败 {ex.get('failed', 0)} 项（可右键重试）")
        if ex.get("cancelled"):
            parts.append("已取消剩余项目")
        self.result_var.set("本次执行：" + " · ".join(parts))
        has_issue = bool(ex.get("failed") or ex.get("cancelled"))
        bg = Colors.WARNING_BG if has_issue else Colors.SUCCESS_BG
        fg = Colors.WARNING if has_issue else Colors.SUCCESS
        self._paint_result_bar(bg, fg, bold=True)
        self._show_result_actions(True)
        self.btn_result_undo.set_enabled(not self._busy and self._can_undo())
        self.btn_result_dir.set_enabled(not self._busy)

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
            FILTER_FAILED: f"失败 {_fmt_count(counts.get('failed_total', counts['failed']))}",
        })

        show_stale = (self.state.stale and not busy
                      and self.state.scan_result is not None)
        self._set_banner("stale", self.stale_banner, show_stale)

        self._sync_warn_title()
        has_warn = bool(
            self.state.scan_result is not None and not self.state.stale
            and self.state.scan_result.warnings
        )
        self._set_banner("warn", self.warn_bar, has_warn)
        if not has_warn and self._warn_expanded:
            self._warn_expanded = False
            try:
                self.warn_detail.pack_forget()
            except Exception:
                pass
        self._update_result_card()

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

        can_undo = self._can_undo()
        self.btn_undo.set_enabled(not busy and can_undo)
        has_ready = counts["ready"] > 0
        self.btn_select_all.set_enabled(not busy and has_ready)
        self.btn_deselect.set_enabled(not busy and self.state.has_selection())
        self.help_link.configure(cursor="arrow" if busy else "hand2")
        self.custom_link.configure(cursor="arrow" if busy else "hand2")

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
        """带回编码：有具体文件时仅覆盖该文件源编码；尚无来源时 seed。

        返回 unchanged | override_set | override_cleared | changed | seeded | out_of_scope。
        """
        outcome = self.state.apply_returned_encoding(codec, file_path)
        if outcome == "seeded":
            self._manual_encoding = True
            self.query_var.set("")
            self.state.set_query("")
            self.filter_control.set_selected(FILTER_ALL)
            self.state.set_filter(FILTER_ALL)
            if self.state.same_encoding():
                # 目标编码与刚带回的源编码撞了：自动换一个可用目标，避免主按钮被置灰
                try:
                    src_norm = normalize(self.state.src)
                except Exception:
                    src_norm = self.state.src
                alt = "gbk" if src_norm != "gbk" else "utf-8"
                self.state.set_encoding(dst=alt)
            self._refresh_schemes(auto_apply=False)
            self._notify_paths_changed()
        self.src_var.set(self.state.src)
        self.dst_var.set(self.state.dst)
        self._sync_encoding_hint()
        self._repaint_scheme_selection()
        self._render_rows()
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
        self._manual_encoding = True
        self.src_var.set(codec)
        self.state.set_encoding(src=codec, dst=self.dst_var.get())
        self._sync_encoding_hint()
        self._repaint_scheme_selection()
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
        data = self.state.export_state()
        data["manual_encoding"] = bool(self._manual_encoding)
        return data

    def _cancel_import_scan(self) -> None:
        if self._import_scan_after is not None:
            try:
                self.root.after_cancel(self._import_scan_after)
            except Exception:
                pass
            self._import_scan_after = None

    def _import_scan_tick(self) -> None:
        self._import_scan_after = None
        if self._closed or self._busy:
            return
        if self.state.scan_result is None and self.state.paths and not self.state.same_encoding():
            self.start_scan(manual=False)

    def import_state(self, data: dict) -> None:
        self.state.import_state(data)
        self._manual_encoding = bool(data.get("manual_encoding", False))
        self._cancel_import_scan()
        self.src_var.set(self.state.src)
        self.dst_var.set(self.state.dst)
        self.recursive_var.set(self.state.recursive)
        self.query_var.set(self.state.query)
        self.filter_control.set_selected(self.state.filter)
        self._refresh_schemes(auto_apply=False)
        self._sync_encoding_hint()
        self._render_rows()
        self._update_controls()
        self._notify_paths_changed()
        if data.get("had_scan") and self.state.paths and not self.state.same_encoding():
            self._pending_preserve = set(data.get("selected") or set())
            self._import_scan_after = self.root.after(60, self._import_scan_tick)

    # ── 关闭 ────────────────────────────────────────────────────
    def on_close(self) -> None:
        self._closed = True
        debounce.cancel(self, "scheme_rows")   # 撤掉挂起的行级防抖
        debounce.cancel(self, "rec_meter")
        self._scheme_pending = set()
        try:
            self._cancel_event.set()
        except Exception:
            pass
        self._cancel_import_scan()
        for attr in ("_poll_id", "_query_after", "_auto_scan_after", "_rescan_after",
                     "_scheme_poll_id"):
            aid = getattr(self, attr, None)
            if aid is not None:
                try:
                    self.root.after_cancel(aid)
                except Exception:
                    pass
                setattr(self, attr, None)
        self._schemes_loading = False
        for attr in ("_row_menu", "_custom_dialog"):
            widget = getattr(self, attr, None)
            if widget is None:
                continue
            if attr == "_row_menu":
                try:
                    widget.hide()
                except Exception:
                    pass
            try:
                widget.destroy()
            except Exception:
                pass
            setattr(self, attr, None)
