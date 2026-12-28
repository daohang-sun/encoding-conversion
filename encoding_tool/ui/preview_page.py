# -*- coding: utf-8 -*-
"""工作区 ②：文本诊断与预览（候选点选即预览、推荐编码、可疑提示、往返写回编码）。"""

from __future__ import annotations

import bisect
import logging
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path
from tkinter import filedialog

from .. import config
from ..config import Colors
from ..core import encodings, probe, report, textio
from . import debounce
from . import dialogs
from . import shapes
from .scrollbar import ScrollBar
from .widgets import (
    Card,
    CheckBox,
    DropDown,
    FlatButton,
    Pill,
    RoundedBox,
    ScrollFrame,
    StyledMenu,
    draw_icon,
    draw_round_rect,
    make_pill,
)

_log = logging.getLogger("encoding_tool.preview_page")

_PREVIEW_MAX_CHARS = 200000
_ANOMALY_TAG_LIMIT = 2000

# 「显示全文 / 复制 / 另存为」需要把整个文件读进内存。大文件必须先确认，
# 超大文件直接拒绝，否则会耗尽内存且界面长时间无响应。
_FULL_READ_SOFT_LIMIT = 32 * 1024 * 1024
_FULL_READ_HARD_LIMIT = 512 * 1024 * 1024

_WELCOME_TEXT = (
    "尚未打开文件\n\n"
    "把单个文本文件拖进窗口、点击左侧「最近处理」，或点下方「打开文本文件…」。\n"
    "探测完成后：\n"
    "  · 左侧按置信度从高到低列出候选编码，点选任意一项即可即时刷新右侧预览\n"
    "  · 可疑字符会在预览中高亮，并在上方给出提示条\n"
    "  · 确认无误后，可用「另存为…」转码保存，或「带回编码并返回」写回文件名转换"
)


def _elide_middle(text: str, limit: int = 34) -> str:
    if len(text) <= limit:
        return text
    keep = max(4, limit - 1)
    head = keep * 2 // 3
    return text[:head] + "…" + text[-(keep - head):]


def _fmt_pct(value: float) -> str:
    return f"{max(0.0, min(100.0, value)):.1f}%"


def _fit_canvas_text(font, text: str, max_w: float) -> str:
    """按像素宽度截断文字并补省略号（用于自绘候选行的方案名）。"""
    try:
        if font.measure(text) <= max_w:
            return text
    except Exception:
        return text
    ell = "…"
    if max_w <= font.measure(ell):
        return ""
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if font.measure(text[:mid] + ell) <= max_w:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo].rstrip() + ell


class _BadgeRef:
    """候选行「推荐」徽标的只读引用（徽标真正画在行 Canvas 上）。"""

    def __init__(self, text: str = "推荐"):
        self._text = text

    def cget(self, key: str):
        if key == "text":
            return self._text
        raise tk.TclError(f"unknown option {key!r}")


class _CandRowCanvas(tk.Canvas):
    """候选行画布：cget("bg") 对外返回当前底色（选中/常规），视觉为圆角填充。"""

    def __init__(self, parent, **kw):
        super().__init__(parent, **kw)
        self._state_bg = str(kw.get("bg", Colors.BG_CARD))

    def set_state_bg(self, color: str) -> None:
        self._state_bg = color

    def cget(self, key):
        if key in ("bg", "background"):
            return self._state_bg
        return super().cget(key)


class PreviewPage:
    def __init__(self, parent: tk.Frame, main_window):
        self.parent = parent
        self.main = main_window
        self.root = main_window.root
        self.theme = main_window.theme

        self.frame = tk.Frame(parent, bg=Colors.BG_MAIN)

        self.current_path: str | None = None
        self.file_size = 0
        self.head_data = b""
        self.bom = None
        self.newline = "NONE"
        self.binary = False
        self.truncated = False
        self.results: list[probe.ProbeResult] = []
        self.result_by_codec: dict[str, probe.ProbeResult] = {}
        self.selected_codec: str | None = None
        self.return_context: dict | None = None
        # 当前文件是否已完成「另存为」或「带回编码」交付（右侧任务进展最后一步）
        self.delivered = False
        self.probe_elapsed_ms: int | None = None
        self._prefer_codec: str | None = None

        self._full_result: probe.ProbeResult | None = None
        self._full_codec: str | None = None
        self._current_rendered = ""
        self._current_render_result: probe.ProbeResult | None = None
        self._current_anomalies: list[probe.Anomaly] = []
        self._anomaly_index = 0
        self._cand_rows: dict[str, dict] = {}
        self._cand_pending: set[str] = set()   # Configure 防抖的待画行（页级批量）
        self._susp_shown = False

        self._queue: queue.Queue = queue.Queue()
        self._cancel_event = threading.Event()
        self._busy = False
        self._probing = False
        self._job_seq = 0
        self._poll_id = None
        self._closed = False
        self._narrow: bool | None = None
        # 左栏宽度（逻辑像素）：全宽 340；窄窗口缩到 236，仍能完整显示候选行与推荐卡
        self._full_left_width = 340
        self._compact_left_width = 236
        # 重复打开诊断页时先取消旧任务，旧任务退出后再启动新探测
        self._pending_probe: tuple | None = None
        self._pending_probe_after: str | None = None

        # 变量
        self.file_name_var = tk.StringVar(value="尚未打开文件")
        self.file_meta_var = tk.StringVar(value="打开文本文件后显示大小与耗时")
        self.rec_codec_var = tk.StringVar(value="—")
        self.rec_sub_var = tk.StringVar(value="打开文件后显示推荐编码")
        self.cand_title_var = tk.StringVar(value="全部候选")
        self.codec_pill_var = tk.StringVar(value="—")
        self.toolbar_hint_var = tk.StringVar(value="")
        self.preview_meta_var = tk.StringVar(value="")
        self.preview_hint_var = tk.StringVar(value="")
        self.susp_title_var = tk.StringVar(value="")
        self.susp_desc_var = tk.StringVar(value="")
        self.result_filter_var = tk.StringVar(value="显示全部")
        self.editable_var = tk.BooleanVar(value=False)

        # 候选行在 Canvas 上自绘（圆角、进度条），先量几个字体宽度
        self._font_cand_name = tkfont.Font(font=self.theme.fonts["small_bold"])
        self._font_cand_tiny = tkfont.Font(font=self.theme.fonts["tiny"])
        self._font_cand_small = tkfont.Font(font=self.theme.fonts["small"])

        self._build_ui()
        self._build_more_menu()
        self._show_welcome()

    # ── 构建界面 ────────────────────────────────────────────────
    def _build_ui(self) -> None:
        self._build_header()
        workspace = tk.Frame(self.frame, bg=Colors.BG_MAIN)
        workspace.pack(fill=tk.BOTH, expand=True, padx=self.theme.px(28),
                       pady=(0, self.theme.px(14)))
        self.workspace = workspace
        workspace.bind("<Configure>", self._on_workspace_configure)
        self._build_left_column(workspace)
        self._build_right_column(workspace)
        self._apply_narrow_layout(False)

    def _apply_narrow_layout(self, narrow: bool) -> None:
        """窄模式下把左栏缩窄到 ``_compact_left_width``，仍然保持左右并排。

        早先的窄模式是"上下堆叠"，但堆叠后左栏固定内容（约 235 逻辑像素）加上
        右栏工具栏（约 90）就超过窗口可用高度，预览区被挤成 24px 并溢出屏幕。
        宽度不够时缩窄左栏比堆叠更省高度，候选列表本身可滚动，牺牲宽度代价最小。
        """
        left, right = self.left_holder, self.right_column
        left.pack_forget()
        right.pack_forget()
        px = self.theme.px
        if narrow:
            left.configure(width=px(self._compact_left_width))
            left.pack(side=tk.LEFT, fill=tk.Y)
            left.pack_propagate(False)
            right.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(px(12), 0))
        else:
            left.pack_propagate(False)
            left.configure(width=px(self._full_left_width))
            left.pack(side=tk.LEFT, fill=tk.Y)
            right.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(px(16), 0))
        self._narrow = narrow

    def _on_workspace_configure(self, event) -> None:
        if event.widget is not self.workspace:
            return
        # 触发阈值：左栏全宽 + 右栏最小可读宽度（约 360 逻辑像素）。
        # 原阈值 680 在 200% 缩放下等于 1360 物理像素，窗口稍一缩小就触发堆叠，
        # 而堆叠比并排更耗高度，反而把预览区挤出屏幕。
        need = self.theme.px(self._full_left_width + 360)
        narrow = max(1, event.width) < need
        if narrow != self._narrow:
            self._apply_narrow_layout(narrow)

    def _on_rec_sub_configure(self, event) -> None:
        if event.widget is not self.rec_sub:
            return
        wrap = max(self.theme.px(120), event.width - self.theme.px(4))
        if abs(wrap - getattr(self, "_rec_sub_wrap", 0)) < self.theme.px(8):
            return
        self._rec_sub_wrap = wrap
        try:
            self.rec_sub.configure(wraplength=wrap)
        except Exception:
            pass

    def _on_header_configure(self, event) -> None:
        wrap = max(self.theme.px(220), event.width - self.theme.px(60))
        if abs(wrap - getattr(self, "_header_wrap", 0)) < self.theme.px(12):
            return
        self._header_wrap = wrap
        try:
            self.subtitle_label.configure(wraplength=wrap)
        except Exception:
            pass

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
            eyebrow, text="工作区 02 · 文本诊断", font=theme.fonts["eyebrow"],
            fg=Colors.GOLD, bg=Colors.BG_MAIN, anchor=tk.W,
        ).pack(side=tk.LEFT)
        tk.Label(
            left, text="文本诊断与预览", font=theme.fonts["hero"],
            fg=Colors.TEXT_STRONG, bg=Colors.BG_MAIN, anchor=tk.W,
        ).pack(anchor=tk.W, pady=(px(4), 0))
        self.subtitle_label = tk.Label(
            left,
            text="识别文件的真实编码：点选候选即可即时预览，确认后可另存，或把编码带回文件名转换。",
            font=theme.fonts["subtitle"], fg=Colors.TEXT_SECONDARY, bg=Colors.BG_MAIN,
            anchor=tk.W, justify=tk.LEFT,
        )
        self.subtitle_label.pack(anchor=tk.W, pady=(px(4), 0))
        header.bind("<Configure>", self._on_header_configure)

    def _build_left_column(self, parent) -> None:
        theme = self.theme
        px = theme.px
        holder = tk.Frame(parent, bg=Colors.BG_MAIN,
                          width=px(self._full_left_width))
        holder.pack(side=tk.LEFT, fill=tk.Y)
        holder.pack_propagate(False)
        self.left_holder = holder
        card = Card(holder, theme, radius=16, auto_height=False)
        card.pack(fill=tk.BOTH, expand=True)
        body = card.body

        # 文件信息
        file_row = tk.Frame(body, bg=Colors.BG_CARD)
        file_row.pack(fill=tk.X, padx=px(18), pady=(px(16), px(12)))
        icon_canvas = tk.Canvas(file_row, width=px(44), height=px(44),
                                bg=Colors.BG_CARD, highlightthickness=0, bd=0)
        icon_canvas.pack(side=tk.LEFT)
        draw_round_rect(icon_canvas, 0, 0, px(44), px(44), px(13),
                        fill=Colors.PRIMARY_SOFT)
        draw_icon(icon_canvas, "doc", Colors.PRIMARY_SOFT_FG, px(21),
                  cx=px(22), cy=px(22))
        file_text = tk.Frame(file_row, bg=Colors.BG_CARD)
        file_text.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(px(12), 0))
        tk.Label(
            file_text, textvariable=self.file_name_var, font=theme.fonts["body_bold"],
            fg=Colors.TEXT_PRIMARY, bg=Colors.BG_CARD, anchor=tk.W, justify=tk.LEFT,
        ).pack(anchor=tk.W)
        tk.Label(
            file_text, textvariable=self.file_meta_var, font=theme.fonts["small"],
            fg=Colors.TEXT_MUTED, bg=Colors.BG_CARD, anchor=tk.W, justify=tk.LEFT,
        ).pack(anchor=tk.W, pady=(px(2), 0))

        # 推荐编码卡（圆角面板；底色随推荐 / 需人工判别 / 空态切换）
        rec_holder = tk.Frame(body, bg=Colors.BG_CARD)
        rec_holder.pack(fill=tk.X, padx=px(16), pady=(px(12), px(10)))
        self.rec_card = RoundedBox(
            rec_holder, theme, bg=Colors.BG_SUBTLE, border=Colors.BG_SUBTLE,
            radius=13, shadow=False, auto_height=True,
        )
        self.rec_card.pack(fill=tk.X)
        self.rec_inner = tk.Frame(self.rec_card.body, bg=Colors.BG_SUBTLE)
        self.rec_inner.pack(fill=tk.X, padx=px(14), pady=px(12))
        self.rec_label = tk.Label(
            self.rec_inner, text="推荐编码", font=theme.fonts["eyebrow"],
            fg=Colors.TEXT_MUTED, bg=Colors.BG_SUBTLE, anchor=tk.W,
        )
        self.rec_label.pack(anchor=tk.W)
        self.rec_row = tk.Frame(self.rec_inner, bg=Colors.BG_SUBTLE)
        self.rec_row.pack(fill=tk.X, pady=(px(5), px(4)))
        self.rec_value = tk.Label(
            self.rec_row, textvariable=self.rec_codec_var, font=theme.fonts["title"],
            fg=Colors.TEXT_PRIMARY, bg=Colors.BG_SUBTLE, anchor=tk.W,
        )
        self.rec_value.pack(side=tk.LEFT)
        self.rec_badge = Pill(
            self.rec_row, theme, "首选", bg=Colors.GOLD_BRIGHT, fg=Colors.BG_HEADER,
            font_key="tiny", padx=8, pady=3,
        )
        self.rec_sub = tk.Label(
            self.rec_inner, textvariable=self.rec_sub_var, font=theme.fonts["small"],
            fg=Colors.TEXT_MUTED, bg=Colors.BG_SUBTLE, anchor=tk.W, justify=tk.LEFT,
            wraplength=px(280),
        )
        self.rec_sub.pack(anchor=tk.W, pady=(px(2), 0))
        # 窄栏下换行宽度要跟着收，否则文字会溢出卡片
        self.rec_sub.bind("<Configure>", self._on_rec_sub_configure)

        # 候选标题 + 过滤器
        cand_head = tk.Frame(body, bg=Colors.BG_CARD)
        cand_head.pack(fill=tk.X, padx=px(18), pady=(px(2), px(6)))
        tk.Label(
            cand_head, textvariable=self.cand_title_var, font=theme.fonts["small_bold"],
            fg=Colors.TEXT_MUTED, bg=Colors.BG_CARD,
        ).pack(side=tk.LEFT)
        self.result_filter_combo = DropDown(
            cand_head, theme, textvariable=self.result_filter_var,
            values=["显示全部", "仅严格成功", "仅异常>0"],
            state="readonly", width=10, font_key="small",
            command=lambda _v: self._rebuild_candidates(preserve=True),
        )
        self.result_filter_combo.pack(side=tk.RIGHT)

        self.cand_scroll = ScrollFrame(body, theme)
        self.cand_scroll.pack(fill=tk.BOTH, expand=True, padx=px(8),
                              pady=(0, px(10)))

    def _build_right_column(self, parent) -> None:
        theme = self.theme
        px = theme.px
        right = tk.Frame(parent, bg=Colors.BG_MAIN)
        right.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(theme.px(16), 0))
        self.right_column = right

        # 可疑字符提示条（默认隐藏，有异常时插在工具栏上方）
        self.susp_card = Card(right, theme, bg=Colors.WARNING_BG,
                              border=Colors.WARNING_BORDER, radius=13)
        susp_body = self.susp_card.body
        susp_row = tk.Frame(susp_body, bg=Colors.WARNING_BG)
        susp_row.pack(fill=tk.X, padx=theme.px(16), pady=theme.px(10))
        susp_text = tk.Frame(susp_row, bg=Colors.WARNING_BG)
        susp_text.pack(side=tk.LEFT, fill=tk.X, expand=True)
        tk.Label(
            susp_text, textvariable=self.susp_title_var, font=theme.fonts["small_bold"],
            fg=Colors.WARNING, bg=Colors.WARNING_BG, anchor=tk.W,
        ).pack(anchor=tk.W)
        tk.Label(
            susp_text, textvariable=self.susp_desc_var, font=theme.fonts["small"],
            fg=Colors.WARNING, bg=Colors.WARNING_BG, anchor=tk.W, justify=tk.LEFT,
        ).pack(anchor=tk.W, pady=(theme.px(2), 0))
        self.btn_locate = FlatButton(
            susp_row, theme, "定位可疑字符", self._jump_next_anomaly,
            variant="secondary", padx=10, pady=4,
        )
        self.btn_locate.pack(side=tk.RIGHT, padx=(theme.px(10), 0))

        # 预览工具栏：信息行 + 操作行，窄窗口下按钮不会被挤出视野
        self.toolbar_card = Card(right, theme, radius=14)
        self.toolbar_card.pack(fill=tk.X, pady=(0, px(12)))
        tb = self.toolbar_card.body
        tb_outer = tk.Frame(tb, bg=Colors.BG_CARD)
        tb_outer.pack(fill=tk.X, padx=px(16), pady=px(10))
        info_row = tk.Frame(tb_outer, bg=Colors.BG_CARD)
        info_row.pack(fill=tk.X)
        tk.Label(
            info_row, text="当前预览", font=theme.fonts["small"],
            fg=Colors.TEXT_MUTED, bg=Colors.BG_CARD,
        ).pack(side=tk.LEFT)
        make_pill(
            info_row, theme, textvariable=self.codec_pill_var,
            bg=Colors.PRIMARY, fg=Colors.FG_ON_ACCENT, padx=10, pady=4,
        ).pack(side=tk.LEFT, padx=(px(8), px(10)))
        tk.Label(
            info_row, textvariable=self.toolbar_hint_var, font=theme.fonts["small"],
            fg=Colors.TEXT_MUTED, bg=Colors.BG_CARD, anchor=tk.W,
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, px(8)))

        actions_row = tk.Frame(tb_outer, bg=Colors.BG_CARD)
        actions_row.pack(fill=tk.X, pady=(px(10), 0))
        actions = tk.Frame(actions_row, bg=Colors.BG_CARD)
        actions.pack(side=tk.LEFT)
        self.btn_copy = FlatButton(
            actions, theme, "复制全文", self.copy_text, variant="ghost", padx=10, pady=5)
        self.btn_copy.pack(side=tk.LEFT, padx=(0, px(4)))
        self.btn_context = FlatButton(
            actions, theme, "应用到文件名转换", self.apply_to_rename,
            variant="secondary", padx=12, pady=5)
        self.btn_context.pack(side=tk.LEFT, padx=(0, px(8)))
        self.btn_save = FlatButton(
            actions, theme, "另存为…", self.save_as, variant="primary", padx=16, pady=6)
        self.btn_save.pack(side=tk.LEFT, padx=(0, px(8)))
        self.btn_more = FlatButton(
            actions, theme, "更多 ▾", self._show_more_menu, variant="ghost", padx=10, pady=5)
        self.btn_more.pack(side=tk.LEFT)

        # 内容预览卡
        preview_card = Card(right, theme, radius=16, auto_height=False)
        preview_card.pack(fill=tk.BOTH, expand=True)
        pbody = preview_card.body

        phead = tk.Frame(pbody, bg=Colors.BG_CARD)
        phead.pack(fill=tk.X, padx=px(18), pady=(px(14), px(8)))
        tk.Label(
            phead, text="内容预览", font=theme.fonts["small_bold"],
            fg=Colors.TEXT_PRIMARY, bg=Colors.BG_CARD,
        ).pack(side=tk.LEFT)
        tk.Label(
            phead, text="仅读取前 20 万字符", font=theme.fonts["small"],
            fg=Colors.TEXT_FAINT, bg=Colors.BG_CARD,
        ).pack(side=tk.LEFT, padx=(px(8), 0))
        self.editable_cb = CheckBox(
            phead, theme, text="可编辑", variable=self.editable_var,
            command=self._toggle_editable, bg=Colors.BG_CARD, font_key="small",
        )
        self.editable_cb.pack(side=tk.RIGHT)
        tk.Label(
            phead, textvariable=self.preview_meta_var, font=theme.fonts["small"],
            fg=Colors.TEXT_MUTED, bg=Colors.BG_CARD,
        ).pack(side=tk.RIGHT, padx=(0, px(10)))

        tk.Label(
            pbody, textvariable=self.preview_hint_var, font=theme.fonts["small"],
            fg=Colors.TEXT_MUTED, bg=Colors.BG_CARD, anchor=tk.W,
        ).pack(side=tk.BOTTOM, fill=tk.X, padx=px(18), pady=(0, px(10)))

        pframe_box = RoundedBox(
            pbody, theme, bg=Colors.FIELD_BG, border=Colors.BORDER_LIGHT,
            radius=12, shadow=False, auto_height=False,
        )
        pframe_box.pack(fill=tk.BOTH, expand=True, padx=px(12), pady=(0, px(8)))
        pframe = tk.Frame(pframe_box.body, bg=Colors.FIELD_BG)
        pframe.pack(fill=tk.BOTH, expand=True, padx=px(4), pady=px(4))
        self.gutter = tk.Text(
            pframe, width=5, height=1, font=theme.fonts["mono_small"], bg=Colors.FIELD_BG,
            fg=Colors.TEXT_FAINT, relief="flat", borderwidth=0,
            highlightthickness=0, padx=px(4), pady=px(5),
            state=tk.DISABLED, takefocus=0, cursor="arrow",
        )
        self.preview_text = tk.Text(
            pframe, wrap=tk.NONE, width=1, height=1, font=theme.fonts["mono"],
            bg=Colors.FIELD_BG,
            fg=Colors.TEXT_PRIMARY, relief="flat", borderwidth=0,
            highlightthickness=0, padx=px(8), pady=px(5), spacing1=px(1),
            state=tk.DISABLED,
        )
        self.preview_vsb = ScrollBar(
            pframe, orient=tk.VERTICAL, command=self._yview,
            theme=theme, bg=Colors.FIELD_BG)
        self.preview_hsb = ScrollBar(
            pframe, orient=tk.HORIZONTAL, command=self.preview_text.xview,
            theme=theme, bg=Colors.FIELD_BG)
        self.preview_text.configure(
            yscrollcommand=self._on_preview_yscroll,
            xscrollcommand=self.preview_hsb.set,
        )
        self.gutter.grid(row=0, column=0, sticky="ns")
        self.preview_text.grid(row=0, column=1, sticky="nsew")
        self.preview_vsb.grid(row=0, column=2, sticky="ns")
        self.preview_hsb.grid(row=1, column=1, sticky="ew")
        pframe.grid_rowconfigure(0, weight=1)
        pframe.grid_columnconfigure(1, weight=1)

        # 空态打开入口（页面头不再放「打开文件」按钮，欢迎态保留一个明确的按钮）
        self.welcome_panel = tk.Frame(pframe, bg=Colors.FIELD_BG)
        w_inner = tk.Frame(self.welcome_panel, bg=Colors.FIELD_BG)
        w_inner.pack(padx=theme.px(24), pady=theme.px(20))
        badge = tk.Canvas(w_inner, width=px(56), height=px(56), bg=Colors.FIELD_BG,
                          highlightthickness=0, bd=0)
        badge.pack(pady=(0, px(12)))
        shapes.aa_clear(badge)
        shapes.draw_circle(badge, px(28), px(28), px(52),
                           fill=Colors.BG_CARD, bg=Colors.FIELD_BG)
        shapes.draw_ring(badge, px(28), px(28), px(54),
                         thickness=1, fill=Colors.BORDER_LIGHT,
                         bg=Colors.FIELD_BG)
        draw_icon(badge, "doc", Colors.PRIMARY, px(26), cx=px(28), cy=px(28))
        tk.Label(
            w_inner, text="尚未打开文件", font=theme.fonts["title"],
            fg=Colors.TEXT_STRONG, bg=Colors.FIELD_BG,
        ).pack(pady=(0, theme.px(6)))
        tk.Label(
            w_inner,
            text="把单个文本文件拖进窗口、点击左侧「最近处理」，或点击下方按钮选择文件。\n"
                 "探测完成后，左侧会按置信度列出候选编码，点选即可切换右侧预览。",
            font=theme.fonts["small"], fg=Colors.TEXT_MUTED, bg=Colors.FIELD_BG,
            justify=tk.CENTER,
        ).pack(pady=(0, theme.px(16)))
        self.btn_open = FlatButton(
            w_inner, theme, "打开文本文件…", self.open_file, variant="primary",
            padx=18, pady=8,
        )
        self.btn_open.pack()

        for kind, color in (
            ("replacement", Colors.ANOMALY_REPLACEMENT),
            ("control", Colors.ANOMALY_CONTROL),
            ("c1", Colors.ANOMALY_C1),
            ("pua", Colors.ANOMALY_PUA),
            ("unassigned", Colors.ANOMALY_UNASSIGNED),
            ("invisible", Colors.ANOMALY_INVISIBLE),
            ("surrogate", Colors.ANOMALY_REPLACEMENT),
        ):
            self.preview_text.tag_configure(kind, foreground=color)
        self.preview_text.tag_configure(
            "mojibake", foreground=Colors.ANOMALY_MOJIBAKE,
            background=Colors.ANOMALY_MOJIBAKE_BG,
        )
        self.preview_text.tag_configure("jump_line", background=Colors.JUMP_LINE_BG)
        self.preview_text.tag_configure("welcome", foreground=Colors.TEXT_SECONDARY)
        self.preview_text.tag_configure("message", foreground=Colors.TEXT_SECONDARY)

    def _build_more_menu(self) -> None:
        menu = StyledMenu(self.root, self.theme, min_width=210)
        menu.add_section("预览")
        menu.add_command(label="用此编码显示全文", command=self.show_full)
        menu.add_section("系统")
        menu.add_command(label="在默认程序中打开", command=self.open_external)
        menu.add_command(label="用记事本打开", command=self.open_notepad)
        menu.add_separator()
        menu.add_command(label="导出诊断报告", command=self.export_diagnostic)
        self.more_menu = menu

    # ── 状态与开关 ──────────────────────────────────────────────
    def _set_busy(self, busy: bool, probing: bool = False) -> None:
        self._busy = busy
        self._probing = probing and busy
        self.main.set_busy(busy, cancel_cb=self.cancel_current_job if busy else None)
        self._update_action_states()

    def _update_action_states(self) -> None:
        if self._closed:
            return
        idle = not self._busy
        has_codec = self.selected_codec is not None
        has_file = bool(self.current_path)
        has_results = bool(self.results)
        self.btn_copy.set_enabled(idle and has_codec)
        self.btn_save.set_enabled(idle and has_codec)
        self.btn_context.set_enabled(idle and has_codec)
        self.btn_more.set_enabled(idle and has_file)
        try:
            self.result_filter_combo.configure(state=tk.DISABLED if self._busy else "readonly")
        except Exception:
            pass
        try:
            self.editable_cb.configure(state=tk.NORMAL if (idle and has_codec) else tk.DISABLED)
        except Exception:
            pass
        try:
            self.more_menu.entryconfigure(1, state=tk.NORMAL if (idle and has_codec) else tk.DISABLED)
            self.more_menu.entryconfigure(3, state=tk.NORMAL if (idle and has_file) else tk.DISABLED)
            self.more_menu.entryconfigure(4, state=tk.NORMAL if (idle and has_file) else tk.DISABLED)
            self.more_menu.entryconfigure(6, state=tk.NORMAL if (idle and has_file and has_results) else tk.DISABLED)
        except Exception:
            pass

    def _toggle_editable(self) -> None:
        if self._busy:
            return
        state = tk.NORMAL if self.editable_var.get() else tk.DISABLED
        try:
            self.preview_text.configure(state=state)
        except Exception:
            pass
        if self.editable_var.get():
            self.main.set_status("预览区已解锁编辑：修改仅用于临时查看，不会写回原文件；保存请用「另存为…」")
        else:
            self.main.set_status("预览区已恢复只读")

    def _yview(self, *args):
        self.preview_text.yview(*args)
        try:
            self.gutter.yview_moveto(self.preview_text.yview()[0])
        except Exception:
            pass

    def _on_preview_yscroll(self, first, last):
        self.preview_vsb.set(first, last)
        try:
            self.gutter.yview_moveto(first)
        except Exception:
            pass

    # ── 推荐编码与上下文 ────────────────────────────────────────
    def _style_rec(self, *, bg: str, accent: str, sub: str, value_fg: str,
                   border: str | None = None) -> None:
        try:
            self.rec_card.set_bg(bg)
            self.rec_card.set_border(border or bg)
        except Exception:
            pass
        for widget in (self.rec_inner, self.rec_row, self.rec_label, self.rec_value,
                       self.rec_sub):
            try:
                widget.configure(bg=bg)
            except Exception:
                pass
        self.rec_label.configure(fg=accent)
        self.rec_value.configure(fg=value_fg)
        self.rec_sub.configure(fg=sub)

    def _update_recommendation(self) -> None:
        if not self.results:
            self.rec_codec_var.set("—")
            self.rec_sub_var.set("未得到候选编码，可尝试切换编码组合或检查文件是否损坏")
            self.rec_badge.pack_forget()
            self._style_rec(bg=Colors.BG_SUBTLE, accent=Colors.TEXT_MUTED,
                            sub=Colors.TEXT_MUTED, value_fg=Colors.TEXT_MUTED)
            return
        top = self.results[0]
        ambiguous = probe.cyrillic_ambiguity(self.results) or ""
        self.rec_codec_var.set(top.display_name)
        if ambiguous:
            self.rec_badge.configure(text="需人工判别")
            self.rec_badge.pack(side=tk.LEFT, padx=(self.theme.px(8), 0))
            self.rec_badge.configure(bg=Colors.WARNING_BORDER, fg=Colors.WARNING)
            gap = top.score - (self.results[1].score if len(self.results) > 1 else 0.0)
            self.rec_sub_var.set(
                f"前两名评分接近（{gap:.1f} 分差），请对照右侧预览人工判别"
            )
            self._style_rec(bg=Colors.WARNING_BG, accent=Colors.WARNING,
                            sub=Colors.WARNING, value_fg=Colors.WARNING,
                            border=Colors.WARNING_BORDER)
            return
        self.rec_badge.configure(text="首选")
        self.rec_badge.pack(side=tk.LEFT, padx=(self.theme.px(8), 0))
        self.rec_badge.configure(bg=Colors.GOLD_BRIGHT, fg=Colors.BG_HEADER)
        if len(self.results) > 1:
            gap = top.score - self.results[1].score
            gap_text = "与第二名差距明显" if gap >= 10 else f"领先第二名 {gap:.1f} 分"
        else:
            gap_text = "唯一候选"
        self.rec_sub_var.set(f"置信度 {top.plausibility * 100:.1f}% · {gap_text}")
        self._style_rec(bg=Colors.PRIMARY_SOFT, accent=Colors.PRIMARY,
                        sub=Colors.PRIMARY_SOFT_FG, value_fg=Colors.PRIMARY_HOVER,
                        border=Colors.PRIMARY_SOFT_BORDER)

    def _sync_context_buttons(self) -> None:
        if self.return_context:
            self.btn_context.set_text("带回编码并返回")
            self.btn_context.set_variant("soft")
            self.btn_context.set_command(self._return_to_rename)
        else:
            self.btn_context.set_text("应用到文件名转换")
            self.btn_context.set_variant("secondary")
            self.btn_context.set_command(self.apply_to_rename)
        self._update_toolbar_hint()

    def _update_toolbar_hint(self) -> None:
        if not self.current_path:
            self.toolbar_hint_var.set("打开文件后，点选左侧候选编码即可切换预览")
            return
        if self.return_context:
            origin = self.return_context.get("codec") or ""
            if self.selected_codec and origin and self.selected_codec == origin:
                self.toolbar_hint_var.set(
                    f"与源编码（{encodings.display_name(origin)}）一致，可直接「带回编码并返回」")
            elif self.selected_codec and origin:
                self.toolbar_hint_var.set(
                    f"与源编码（{encodings.display_name(origin)}）不同："
                    f"点「带回编码并返回」仅将该文件的源编码设为 {encodings.display_name(self.selected_codec)}")
            else:
                self.toolbar_hint_var.set("点选左侧候选编码即可即时切换预览")
            return
        if self.selected_codec:
            self.toolbar_hint_var.set("点选左侧候选编码即可即时切换预览")
        else:
            self.toolbar_hint_var.set("未找到可用候选编码")

    # ── 预览区消息与欢迎页 ──────────────────────────────────────
    def _show_message_in_preview(self, text: str, tag: str = "message") -> None:
        self._current_rendered = ""
        self._current_render_result = None
        for widget in (self.preview_text, self.gutter):
            try:
                widget.configure(state=tk.NORMAL)
                widget.delete("1.0", tk.END)
            except Exception:
                pass
        if text:
            try:
                self.preview_text.insert("1.0", text, (tag,))
                self.preview_text.tag_remove("jump_line", "1.0", tk.END)
            except Exception:
                pass
        for widget in (self.preview_text, self.gutter):
            try:
                widget.configure(state=tk.DISABLED)
            except Exception:
                pass

    def _hide_suspicious(self) -> None:
        self._current_anomalies = []
        self._anomaly_index = 0
        if self._susp_shown:
            try:
                self.susp_card.pack_forget()
            except Exception:
                pass
            self._susp_shown = False

    def _show_candidates_placeholder(self, text: str) -> None:
        self.cand_scroll.clear()
        self._cand_rows = {}
        self._cand_pending = set()
        tk.Label(
            self.cand_scroll.inner, text=text, font=self.theme.fonts["small"],
            fg=Colors.TEXT_MUTED, bg=Colors.BG_CARD, justify=tk.CENTER,
            wraplength=self.theme.px(290),
        ).pack(pady=self.theme.px(28))
        self.cand_scroll.bind_wheel_recursive()

    def _show_welcome(self) -> None:
        self.current_path = None
        self.file_size = 0
        self.head_data = b""
        self.bom = None
        self.newline = "NONE"
        self.binary = False
        self.truncated = False
        self.results = []
        self.result_by_codec = {}
        self.selected_codec = None
        self.return_context = None
        self.probe_elapsed_ms = None
        self._full_result = None
        self._full_codec = None
        self._current_render_result = None
        self.editable_var.set(False)

        self.file_name_var.set("尚未打开文件")
        self.file_meta_var.set("打开文本文件后显示大小与耗时")
        self.rec_codec_var.set("—")
        self.rec_sub_var.set("打开文件后显示推荐编码")
        self.rec_badge.pack_forget()
        self._style_rec(bg=Colors.BG_SUBTLE, accent=Colors.TEXT_MUTED,
                        sub=Colors.TEXT_MUTED, value_fg=Colors.TEXT_MUTED)
        self.cand_title_var.set("全部候选")
        self.codec_pill_var.set("—")
        self.preview_meta_var.set("")
        self.preview_hint_var.set("")
        self._hide_suspicious()
        self._show_candidates_placeholder("打开文件后，这里会按置信度从高到低列出候选编码")
        self._show_message_in_preview("", "welcome")
        try:
            self.welcome_panel.place(relx=0.5, rely=0.52, anchor=tk.CENTER)
            self.welcome_panel.lift()
        except Exception:
            pass
        self._sync_context_buttons()
        self._update_action_states()

    # ── 打开与探测 ──────────────────────────────────────────────
    def open_file(self) -> None:
        if self._busy:
            return
        path = filedialog.askopenfilename(
            parent=self.root, title="选择文本文件",
            filetypes=[
                ("文本/源码文件",
                 "*.txt *.md *.csv *.tsv *.json *.xml *.log *.ini *.cfg *.py *.bat *.cmd *.ps1 *.c *.h *.cpp *.js *.ts *.html *.css *.yml *.yaml"),
                ("所有文件", "*.*"),
            ],
        )
        if path:
            self.start_probe(path)

    def reprobe(self) -> None:
        if self._busy or not self.current_path:
            return
        rc = self.return_context
        if rc:
            self.start_probe(self.current_path, prefer_codec=self.selected_codec,
                             origin="rename", origin_codec=rc.get("codec"))
        else:
            self.start_probe(self.current_path, prefer_codec=self.selected_codec)

    def start_probe(self, path: str, prefer_codec: str | None = None,
                    origin: str | None = None, origin_codec: str | None = None) -> None:
        """请求探测；已有探测任务时先取消它，退出后再启动本次请求。"""
        if self._closed:
            return
        if self._busy:
            if not self._probing:
                self.main.set_status("请先等待当前保存/读取任务完成，再打开其他文件", kind="warning")
                return
            self.cancel_current_job()
            self._pending_probe = (path, prefer_codec, origin, origin_codec)
            if self._pending_probe_after is None:
                self._pending_probe_after = self.root.after(50, self._flush_pending_probe)
            self.main.set_status("已请求打开新文件，正在取消上一次探测…", kind="busy")
            return
        self._pending_probe = None
        self._start_probe_now(path, prefer_codec, origin, origin_codec)

    def _flush_pending_probe(self) -> None:
        self._pending_probe_after = None
        if self._closed or not self._pending_probe:
            return
        if self._busy:
            self._pending_probe_after = self.root.after(50, self._flush_pending_probe)
            return
        request = self._pending_probe
        self._pending_probe = None
        self._start_probe_now(*request)

    def _start_probe_now(self, path: str, prefer_codec: str | None = None,
                         origin: str | None = None, origin_codec: str | None = None) -> None:
        # 打开新文件或重新探测：清掉上一轮「另存或带回编码」完成标记
        self.delivered = False
        try:
            self.main.refresh_context_rail()
        except Exception:
            pass
        # 上下文的确定：显式从文件名转换进入 → 建立往返；否则清除往返
        if origin == "rename":
            self.return_context = {"path": path, "codec": origin_codec or prefer_codec or ""}
        elif origin is None:
            self.return_context = None

        self.current_path = path
        self._full_result = None
        self._full_codec = None
        self.results = []
        self.result_by_codec = {}
        self.selected_codec = None
        self.probe_elapsed_ms = None
        self._prefer_codec = prefer_codec
        self.head_data = b""
        self.bom = None
        self.newline = "NONE"
        self.binary = False
        self.truncated = False
        self.editable_var.set(False)

        self.file_name_var.set(_elide_middle(os.path.basename(path), 34))
        self.file_meta_var.set("读取中…")
        self.rec_codec_var.set("…")
        self.rec_sub_var.set("正在探测编码…")
        self.rec_badge.pack_forget()
        self._style_rec(bg=Colors.BG_SUBTLE, accent=Colors.TEXT_MUTED,
                        sub=Colors.TEXT_MUTED, value_fg=Colors.TEXT_MUTED)
        self.cand_title_var.set("全部候选")
        self.codec_pill_var.set("—")
        self.preview_meta_var.set("")
        self.preview_hint_var.set("")
        self._hide_suspicious()
        try:
            self.welcome_panel.place_forget()
        except Exception:
            pass
        self._show_candidates_placeholder("正在后台探测编码…")
        self._show_message_in_preview("正在读取文件并探测编码，请稍候…")
        self._sync_context_buttons()
        self._set_busy(True, probing=True)
        self.main.set_status("正在后台探测文本编码…", kind="busy")
        self._start_job("probe", self._probe_worker, path)

    def _probe_worker(self, ev: threading.Event, path: str) -> dict:
        started = time.monotonic()
        size = os.path.getsize(path)
        head = textio.read_head(path, config.DEFAULT_READ_LIMIT)
        bom = encodings.detect_bom(head)
        newline = textio.detect_newline(head)
        binary = probe.binary_check(head)
        results = probe.probe_all(
            head, config.CANDIDATE_ENCODINGS, filename=path, cancel_event=ev,
        )
        elapsed_ms = int((time.monotonic() - started) * 1000)
        return {
            "path": path,
            "size": size,
            "head": head,
            "bom": bom,
            "newline": newline,
            "binary": binary,
            "results": results,
            "elapsed_ms": elapsed_ms,
            "truncated": size > len(head),
            "cancelled": ev.is_set(),
        }

    def _on_probe_done(self, ok: bool, payload) -> None:
        self._set_busy(False)
        if not ok:
            self.main.set_status(f"探测失败：{payload}", kind="error")
            _log.error("探测失败: %s", payload)
            self._show_welcome()
            self.main.show_toast(f"探测失败：{payload}", kind="error")
            return
        info = payload
        if info.get("cancelled"):
            self.main.set_status("探测已取消，已回到初始状态", kind="warning")
            self._show_welcome()
            self.main.show_toast("探测已取消", kind="info")
            return
        self.current_path = info["path"]
        self.file_size = info["size"]
        self.head_data = info["head"]
        self.bom = info["bom"]
        self.newline = info["newline"]
        self.binary = info["binary"]
        self.truncated = info["truncated"]
        self.results = info["results"]
        self.probe_elapsed_ms = info.get("elapsed_ms")
        self.result_by_codec = {r.codec: r for r in self.results}
        self._full_result = None
        self._full_codec = None

        self.file_name_var.set(_elide_middle(os.path.basename(info["path"]), 34))
        elapsed_text = f" · 检测耗时 {self.probe_elapsed_ms / 1000:.1f} 秒" if self.probe_elapsed_ms is not None else ""
        self.file_meta_var.set(f"{textio.human_size(self.file_size)}{elapsed_text}")

        try:
            self.main.record_recent(info["path"])
        except Exception:
            pass

        self._update_recommendation()
        self._rebuild_candidates(preserve=False)
        if not self.results:
            self.main.set_status("探测完成：未找到可用候选编码", kind="warning")
            return
        top = self.results[0]
        ambiguity = probe.cyrillic_ambiguity(self.results)
        extra = "；前两名需人工判别" if ambiguity else ""
        self.main.set_status(
            f"探测完成：共 {len(self.results)} 种候选，推荐 {top.display_name}"
            f"（评分 {top.score:.1f}）{extra}",
            kind="warning" if ambiguity else "idle",
        )

    def _rebuild_candidates(self, preserve: bool = True) -> None:
        current = self.selected_codec if preserve else self._prefer_codec
        if not preserve:
            self._prefer_codec = None
        self.cand_scroll.clear()
        self._cand_rows = {}
        self._cand_pending = set()

        if not self.results:
            self.cand_title_var.set("全部候选（0 项）")
            self._show_candidates_placeholder("未得到候选编码结果")
            self.selected_codec = None
            self.codec_pill_var.set("—")
            self.preview_meta_var.set("")
            self.preview_hint_var.set("")
            self._show_message_in_preview("未得到任何候选编码结果")
            self._hide_suspicious()
            self._update_recommendation()
            self._update_action_states()
            self._update_toolbar_hint()
            return

        filter_val = self.result_filter_var.get()
        filtered: list[probe.ProbeResult] = []
        for res in self.results:
            if filter_val == "仅严格成功" and not res.strict_ok:
                continue
            if filter_val == "仅异常>0" and not res.anomalies:
                continue
            filtered.append(res)

        if filter_val == "显示全部":
            self.cand_title_var.set(f"全部候选（共 {len(self.results)} 项）")
        else:
            self.cand_title_var.set(f"筛选结果（{len(filtered)} / {len(self.results)} 项）")

        self._update_recommendation()
        if not filtered:
            self._show_candidates_placeholder("当前过滤器下没有候选项，请切换过滤器")
            self.selected_codec = None
            self.codec_pill_var.set("—")
            self.preview_meta_var.set("")
            self._show_message_in_preview("当前过滤器下没有候选项，请切换过滤器")
            self._hide_suspicious()
            self._update_action_states()
            self._update_toolbar_hint()
            return

        for res in filtered:
            self._make_candidate_row(res)
        self.cand_scroll.scroll_to_top()
        self.cand_scroll.bind_wheel_recursive()

        target = current if any(r.codec == current for r in filtered) else filtered[0].codec
        self._select_codec(target)

    def _make_candidate_row(self, res: probe.ProbeResult) -> None:
        theme = self.theme
        px = theme.px
        row = _CandRowCanvas(
            self.cand_scroll.inner, bg=Colors.BG_CARD, height=px(40),
            highlightthickness=0, bd=0, cursor="hand2", takefocus=0,
        )
        row.pack(fill=tk.X, padx=px(6), pady=px(1))
        recommended = bool(self.results) and res.codec == self.results[0].codec
        badge = _BadgeRef("推荐") if recommended else None
        codec = res.codec
        self._cand_rows[codec] = {
            "frame": row, "res": res, "badge": badge,
            "selected": False, "hover": False,
        }
        row.bind("<Configure>", lambda _e=None, c=codec: self._queue_candidate_paint(c))
        row.bind("<Button-1>", lambda _e=None, c=codec: self._select_codec_by_click(c))
        row.bind("<Enter>", lambda _e=None, c=codec: self._hover_candidate(c, True))
        row.bind("<Leave>", lambda _e=None, c=codec: self._hover_candidate(c, False))

    def _queue_candidate_paint(self, codec: str) -> None:
        """行 Configure → 页级批量防抖：一次缩放突发每行最多重画一次。

        点击 / 悬停 / 选中等交互路径仍直接调 ``_paint_candidate_row``（同步）。
        """
        if codec not in self._cand_rows:
            return
        self._cand_pending.add(codec)
        debounce.debounce(self, "cand_rows", config.Components.DEBOUNCE_PAINT_MS,
                          self._flush_candidate_paints)

    def _flush_candidate_paints(self) -> None:
        """防抖到期：对 pending 逐行画一次（行已销毁则跳过，不吞整批）。"""
        pending = self._cand_pending
        if not pending:
            return
        self._cand_pending = set()
        for codec in list(pending):
            refs = self._cand_rows.get(codec)
            if refs is None:
                continue                      # 行已随重建销毁
            try:
                if not refs["frame"].winfo_exists():
                    continue
            except Exception:
                continue
            try:
                self._paint_candidate_row(codec)
            except Exception:
                _log.debug("候选行防抖重绘失败: %s", codec, exc_info=True)

    def _hover_candidate(self, codec: str, entering: bool) -> None:
        refs = self._cand_rows.get(codec)
        if not refs:
            return
        refs["hover"] = bool(entering)
        self._paint_candidate_row(codec)

    def _paint_candidate_row(self, codec: str) -> None:
        """在 Canvas 上自绘一行候选：圆角底、选中强调条、方案名、推荐徽标、评分条。"""
        refs = self._cand_rows.get(codec)
        if not refs:
            return
        row = refs["frame"]
        res = refs["res"]
        try:
            w = int(row.winfo_width())
            h = int(row.winfo_height())
        except Exception:
            return
        if w <= 4 or h <= 4:
            return
        px = self.theme.px
        selected = bool(refs.get("selected"))
        hover = bool(refs.get("hover"))
        recommended = bool(self.results) and res.codec == self.results[0].codec
        # 早退：绘制的全部输入（尺寸 / 选中 / 悬停 / 徽标 / 评分）未变则跳过，
        # 吃掉同尺寸的重复 Configure；键必须覆盖 paint 的每个输入，防漏画。
        paint_key = (w, h, selected, hover, recommended, res.score)
        if refs.get("_paint_key") == paint_key:
            return
        bg = Colors.TREE_SELECT if selected else (
            Colors.BG_SUBTLE if hover else Colors.BG_CARD)
        outline = Colors.BORDER if selected else (
            Colors.BORDER_LIGHT if hover else Colors.BG_CARD)
        try:
            row.set_state_bg(bg)
            shapes.aa_clear(row)        # delete + 释放旧背景照片引用
        except Exception:
            return
        draw_round_rect(row, 1, 1, w - 1, h - 1, px(10), fill=bg, outline=outline)
        cy = h / 2.0
        fg = Colors.TEXT_STRONG if selected else Colors.TEXT_PRIMARY
        if selected:
            draw_round_rect(row, px(5), cy - px(9), px(5) + px(3), cy + px(9),
                            px(1.5), fill=Colors.TEXT_SECONDARY)

        name_font = self._font_cand_name
        score_font = self._font_cand_small
        score_text = _fmt_pct(res.score)
        score_w = score_font.measure(score_text)
        badge_w = 0
        if recommended:
            badge_w = self._font_cand_tiny.measure("推荐") + 2 * px(6)

        x = px(16)
        reserve = px(12) + score_w + px(10) + px(40)
        if recommended:
            reserve += badge_w + px(8)
        name_max = max(px(28), int(w - x - reserve))
        name_text = _fit_canvas_text(name_font, res.display_name, name_max)
        row.create_text(x, cy, text=name_text, font=name_font, fill=fg, anchor="w")
        x += name_font.measure(name_text) if name_text else 0

        if recommended:
            bx1 = x + px(8)
            bh = px(18)
            draw_round_rect(row, bx1, cy - bh / 2.0, bx1 + badge_w, cy + bh / 2.0,
                            bh / 2.0, fill=Colors.PRIMARY)
            row.create_text(bx1 + badge_w / 2.0, cy, text="推荐",
                            font=self._font_cand_tiny, fill=Colors.FG_ON_ACCENT,
                            anchor="center")
            x = bx1 + badge_w

        row.create_text(w - px(12), cy, text=score_text, font=score_font,
                        fill=Colors.TEXT_SECONDARY if selected else Colors.TEXT_MUTED,
                        anchor="e")
        tx1 = x + px(12)
        tx2 = w - px(12) - score_w - px(10)
        if tx2 - tx1 >= px(16):
            th = px(5)
            draw_round_rect(row, tx1, cy - th / 2.0, tx2, cy + th / 2.0, th / 2.0,
                            fill=Colors.BORDER_STRONG if selected else Colors.BORDER)
            ratio = max(0.0, min(100.0, res.score)) / 100.0
            fill_w = max(th, (tx2 - tx1) * ratio)
            fill_c = Colors.TEXT_SECONDARY if selected else Colors.TEXT_FAINT
            draw_round_rect(row, tx1, cy - th / 2.0, min(tx2, tx1 + fill_w),
                            cy + th / 2.0, th / 2.0, fill=fill_c)
        refs["_paint_key"] = paint_key   # 完整画完才记录，中途失败可重画

    def _redraw_candidate_track(self, codec: str) -> None:
        self._paint_candidate_row(codec)

    def _style_candidate(self, codec: str, selected: bool) -> None:
        """刷新候选行外观。

        绿色只留给「推荐」徽标；「当前正在预览」用中性石色底 + 左侧强调条表达，
        两者不共用同一套绿色，避免把「点了这一行」误读成「这一行是推荐」。
        """
        refs = self._cand_rows.get(codec)
        if not refs:
            return
        refs["selected"] = bool(selected)
        self._paint_candidate_row(codec)

    def _select_codec_by_click(self, codec: str) -> None:
        if self._busy:
            return
        self._select_codec(codec)

    def _select_codec(self, codec: str) -> None:
        res = self.result_by_codec.get(codec)
        if res is None:
            return
        self.selected_codec = codec
        for key in self._cand_rows:
            self._style_candidate(key, key == codec)
        self._current_render_result = res
        self._render_preview(res, full=False)
        self._update_suspicious_banner(res)
        self._update_action_states()
        self._update_toolbar_hint()

    # ── 预览渲染 ────────────────────────────────────────────────
    def _render_preview(self, result: probe.ProbeResult, *, full: bool = False) -> None:
        text = result.text
        truncated_render = False
        if full:
            rendered = text
        else:
            lines = text.split("\n")
            if len(lines) > config.PREVIEW_MAX_LINES:
                rendered = "\n".join(lines[:config.PREVIEW_MAX_LINES])
                truncated_render = True
            else:
                rendered = text
        if len(rendered) > _PREVIEW_MAX_CHARS:
            rendered = rendered[:_PREVIEW_MAX_CHARS]
            truncated_render = True
        self._current_rendered = rendered
        self._current_render_result = result
        self.codec_pill_var.set(result.display_name)

        self.preview_text.configure(state=tk.NORMAL)
        self.preview_text.delete("1.0", tk.END)
        self.preview_text.insert("1.0", rendered)
        self.preview_text.tag_remove("jump_line", "1.0", tk.END)

        # 性能关键：Tk 的 "1.0 + N chars" 索引每次都从文首线性扫描，20 万个
        # 异常标签会退化成 O(N²)，实测 2000 个标签就要 1 秒以上，直接卡死界面。
        # 改为预计算行首字符偏移 + 二分定位，用 "行.列" 索引（O(1) 定位）。
        rendered_len = len(rendered)
        line_starts: list[int] = [0]
        for pos, ch in enumerate(rendered):
            if ch == "\n":
                line_starts.append(pos + 1)
        for idx, anomaly in enumerate(result.anomalies):
            if idx >= _ANOMALY_TAG_LIMIT or anomaly.start >= rendered_len:
                break
            end = min(anomaly.end, rendered_len)
            if end <= anomaly.start:
                continue
            try:
                li = bisect.bisect_right(line_starts, anomaly.start) - 1
                start_idx = f"{li + 1}.{anomaly.start - line_starts[li]}"
                lj = bisect.bisect_right(line_starts, end) - 1
                end_idx = f"{lj + 1}.{end - line_starts[lj]}"
                self.preview_text.tag_add(anomaly.kind, start_idx, end_idx)
            except Exception:
                pass

        lines_count = len(rendered.splitlines()) if rendered else 0
        gutter_text = "\n".join(str(i) for i in range(1, lines_count + 1))
        self.gutter.configure(state=tk.NORMAL)
        self.gutter.delete("1.0", tk.END)
        self.gutter.insert("1.0", gutter_text)
        self.gutter.configure(state=tk.DISABLED)

        self.preview_text.configure(state=tk.NORMAL if self.editable_var.get() else tk.DISABLED)
        self.preview_text.yview_moveto(0)
        self.gutter.yview_moveto(0)
        self.preview_meta_var.set(
            f"{result.display_name} · 共 {lines_count} 行" + (" · 全文" if full else "")
        )
        if truncated_render:
            self.preview_hint_var.set(
                f"仅显示前 {config.PREVIEW_MAX_LINES} 行 / {_PREVIEW_MAX_CHARS} 字符，"
                "可在「更多」中选择「用此编码显示全文」加载完整内容"
            )
        elif result.text_truncated:
            self.preview_hint_var.set(
                f"探测结果仅保留前 {config.PROBE_TEXT_LIMIT} 字符，"
                "可在「更多」中选择「用此编码显示全文」加载完整内容"
            )
        elif full:
            self.preview_hint_var.set(f"已显示全文（共 {lines_count} 行）")
        else:
            self.preview_hint_var.set(f"已显示全部 {lines_count} 行")

    def _update_suspicious_banner(self, result: probe.ProbeResult | None) -> None:
        anomalies = list(result.anomalies) if result is not None else []
        self._current_anomalies = anomalies
        self._anomaly_index = 0
        if not anomalies:
            self._hide_suspicious()
            return
        lines: list[int] = []
        for anomaly in anomalies:
            if anomaly.line not in lines:
                lines.append(anomaly.line)
            if len(lines) >= 4:
                break
        line_text = "、".join(str(n) for n in lines)
        self.susp_title_var.set(f"发现 {len(anomalies)} 处可疑字符")
        if len(lines) <= 3:
            self.susp_desc_var.set(
                f"集中在第 {line_text} 行，可能是混合编码或文件截断损坏。"
            )
        else:
            self.susp_desc_var.set(
                f"分布在多个位置（如第 {line_text} 行等），可能是混合编码或文件截断损坏。"
            )
        self.btn_locate.set_text(f"定位到第 {anomalies[0].line} 行")
        if not self._susp_shown:
            try:
                self.susp_card.pack(fill=tk.X, pady=(0, self.theme.px(12)),
                                    before=self.toolbar_card)
                self._susp_shown = True
            except Exception:
                pass

    def _jump_next_anomaly(self) -> None:
        if not self._current_anomalies:
            return
        anomaly = self._current_anomalies[self._anomaly_index % len(self._current_anomalies)]
        rendered = self._current_rendered
        if anomaly.start >= len(rendered):
            self.main.show_toast(
                "该片段位于未加载的预览范围之外，请先在「更多」中选择「用此编码显示全文」",
                kind="info",
            )
            return
        line = rendered.count("\n", 0, anomaly.start) + 1
        try:
            self.preview_text.tag_remove("jump_line", "1.0", tk.END)
            self.preview_text.tag_add("jump_line", f"{line}.0", f"{line}.end")
            self.preview_text.see(f"{line}.0")
            self.gutter.see(f"{line}.0")
            self.preview_text.mark_set("insert", f"{line}.0")
        except Exception:
            pass
        self._anomaly_index += 1
        if len(self._current_anomalies) > 1:
            nxt = self._current_anomalies[self._anomaly_index % len(self._current_anomalies)]
            self.btn_locate.set_text(f"定位到第 {nxt.line} 行")
        else:
            self.btn_locate.set_text(f"定位到第 {line} 行")

    # ── 后台任务 ────────────────────────────────────────────────
    def _start_job(self, kind: str, func, *args) -> None:
        self._job_seq += 1
        seq = self._job_seq
        self._cancel_event = threading.Event()
        ev = self._cancel_event
        q = self._queue
        self._set_busy(True, probing=(kind == "probe"))

        def runner():
            try:
                payload = func(ev, *args)
                q.put((kind, seq, True, payload))
            except Exception as exc:
                _log.exception("%s 任务失败", kind)
                q.put((kind, seq, False, str(exc)))

        threading.Thread(target=runner, daemon=True).start()
        self._poll_queue()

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
            handler = getattr(self, f"_on_{kind}_done", None)
            if handler is not None:
                try:
                    handler(ok, payload)
                except Exception as exc:
                    _log.exception("处理 %s 任务结果时出错", kind)
                    try:
                        self._set_busy(False)
                    except Exception:
                        pass
                    self.main.show_toast(f"处理后台任务结果时出错：{exc}", kind="error")
        if self._busy and not self._closed:
            self._poll_id = self.root.after(50, self._poll_queue)

    def cancel_current_job(self) -> None:
        if self._busy:
            self._cancel_event.set()
            self.main.set_status("正在取消当前任务…", kind="busy")

    # ── 后续动作 ────────────────────────────────────────────────
    def _require_selection(self) -> probe.ProbeResult | None:
        if self.selected_codec is None:
            self.main.set_status("请先打开文件并在左侧选择一种编码", kind="warning")
            self.main.show_toast("请先打开文件并在左侧选择一种编码", kind="warning")
            return None
        return self.result_by_codec.get(self.selected_codec)

    def _guard_full_read(self, action: str) -> bool:
        if not self.current_path:
            return False
        try:
            size = os.path.getsize(self.current_path)
        except OSError:
            return True
        if size > _FULL_READ_HARD_LIMIT:
            msg = (
                f"文件大小 {textio.human_size(size)} 超过上限 "
                f"{textio.human_size(_FULL_READ_HARD_LIMIT)}，无法{action}。"
                "请先拆分文件，或只使用预览与诊断报告功能。"
            )
            self.main.set_status(msg, kind="warning")
            self.main.show_toast(msg, kind="error", duration=7000)
            return False
        if size > _FULL_READ_SOFT_LIMIT:
            return dialogs.ask_yes_no(
                self.root, "确认",
                f"文件大小 {textio.human_size(size)}，{action}需要把整个文件读入内存，"
                "可能需要数秒到数十秒。\n\n是否继续？",
            )
        return True

    def show_full(self) -> None:
        res = self._require_selection()
        if res is None or not self.current_path:
            return
        if not self._guard_full_read("显示全文"):
            return
        self.main.set_status(f"正在读取全文（{res.codec}）…", kind="busy")
        self._start_job("full", self._full_worker, self.current_path, res.codec)

    def _full_worker(self, ev: threading.Event, path: str, codec: str) -> probe.ProbeResult:
        data = textio.read_all(path)
        if ev.is_set():
            raise RuntimeError("操作已取消")
        return probe.decode_one(data, codec, filename=path, text_limit=None)

    def _on_full_done(self, ok: bool, payload) -> None:
        self._set_busy(False)
        if not ok:
            if str(payload).startswith("操作已取消"):
                self.main.set_status("操作已取消", kind="warning")
                return
            self.main.set_status("读取全文失败", kind="error")
            self.main.show_toast(f"读取全文失败：{payload}", kind="error")
            return
        result: probe.ProbeResult = payload
        self._full_result = result
        self._full_codec = result.codec
        if self.selected_codec == result.codec:
            self._render_preview(result, full=True)
            self._update_suspicious_banner(result)
            self.main.set_status(f"已显示全文（{result.codec}，{len(result.text)} 字符）")
        else:
            self.main.set_status(f"全文已加载（{result.codec}），但当前选中的编码已变化，未切换预览")

    def _default_save_path(self, codec: str, target_codec: str = "utf-8") -> str:
        path = Path(self.current_path or "converted.txt")
        tag = target_codec.replace("-", "")
        return str(path.with_name(f"{path.stem}_{tag}{path.suffix}"))

    def save_as(self) -> None:
        res = self._require_selection()
        if res is None or not self.current_path:
            return
        if not self._guard_full_read("转码保存"):
            return
        # 头部探测的 strict_ok 不能代表整个文件：先做全量严格解码预检。
        self.main.set_status("正在对全文件做无损解码预检…", kind="busy")
        self._start_job("save_precheck", self._save_precheck_worker,
                        self.current_path, res.codec)

    def _save_precheck_worker(self, ev: threading.Event, path: str, codec: str) -> dict:
        data = textio.read_all(path)
        if ev.is_set():
            raise RuntimeError("操作已取消")
        full = probe.decode_one(data, codec, filename=path, text_limit=None)
        replacements = full.text.count("\ufffd")
        return {
            "path": path,
            "codec": full.codec,
            "text": full.text,
            "strict_ok": full.strict_ok,
            "error_offset": full.error_offset,
            "error_reason": full.error_reason,
            "replacements": replacements,
            # strict 成功时文本是原样解码，U+FFFD 是文件本身的内容；
            # strict 失败时无法区分，保守地把全部 U+FFFD 视为新增替换。
            "introduced": 0 if full.strict_ok else replacements,
        }

    def _on_save_precheck_done(self, ok: bool, payload) -> None:
        self._set_busy(False)
        if not ok:
            if str(payload).startswith("操作已取消"):
                self.main.set_status("转码预检已取消", kind="warning")
                return
            self.main.set_status(f"转码预检失败：{payload}", kind="error")
            self.main.show_toast(f"转码预检失败：{payload}", kind="error")
            return
        if not payload["strict_ok"]:
            msg = (
                f"全文件严格解码失败：字节 {payload['error_offset']}，"
                f"原因：{payload['error_reason']}。\n\n"
                f"预计写入 {payload['introduced']} 个替换字符（U+FFFD）。"
                "继续保存会用占位符替代无法解码的字节，原文件仍会保留备份。\n\n是否继续？"
            )
            if not dialogs.ask_yes_no(self.root, "有损转换确认", msg):
                self.main.set_status("已取消另存为", kind="warning")
                return
        self._continue_save(payload)

    def _continue_save(self, payload: dict) -> None:
        codec = payload["codec"]
        default_path = self._default_save_path(codec, "utf-8")
        options = dialogs.ask_save_options(self.root, self.theme, default_path, "utf-8")
        if not options:
            return
        same_path = os.path.normcase(os.path.abspath(options["path"])) == \
            os.path.normcase(os.path.abspath(payload["path"]))
        if same_path and not options.get("backup", True):
            if not dialogs.ask_yes_no(
                self.root, "覆盖确认",
                "目标路径与原文件相同，且未勾选备份。\n保存后原内容将无法恢复，是否继续？",
            ):
                return
        self.main.set_status("正在转码保存（备份 + 原子写）…", kind="busy")
        self._start_job(
            "save", self._save_worker, payload["text"], options, payload["replacements"],
        )

    def _save_worker(self, ev: threading.Event, text: str, options: dict,
                     source_replacements: int):
        if ev.is_set():
            raise RuntimeError("操作已取消")
        saved = textio.save_text(
            text,
            options["path"],
            options["encoding"],
            write_bom=bool(options.get("write_bom")),
            newline=options.get("newline", "keep"),
            backup=bool(options.get("backup", True)),
        )
        top_codec = None
        top_score = 0.0
        try:
            verify_data = textio.read_head(saved.saved_path, config.DEFAULT_READ_LIMIT)
            verify_results = probe.probe_all(verify_data, filename=saved.saved_path)
            if verify_results:
                top_codec = verify_results[0].codec
                top_score = verify_results[0].score
        except Exception:
            pass
        extra_replacement = False
        try:
            out_data = textio.read_all(saved.saved_path)
            if ev.is_set():
                raise RuntimeError("操作已取消")
            out_result = probe.decode_one(out_data, saved.encoding,
                                          filename=saved.saved_path, text_limit=None)
            extra_replacement = out_result.text.count("\ufffd") > source_replacements
        except Exception:
            pass
        return saved, top_codec, top_score, extra_replacement

    def _on_save_done(self, ok: bool, payload) -> None:
        self._set_busy(False)
        if not ok:
            if str(payload).startswith("操作已取消"):
                self.main.set_status("保存已取消", kind="warning")
                return
            self.main.set_status(f"保存失败：{payload}", kind="error")
            _log.error("保存失败: %s", payload)
            self.main.show_toast(f"保存失败：{payload}", kind="error")
            return
        saved, top_codec, top_score, extra_replacement = payload
        _log.info("另存为完成: %s (%s, %d bytes, backup=%s, verify_top=%s, extra_fffd=%s)",
                  saved.saved_path, saved.encoding, saved.bytes_written,
                  saved.backup_path, top_codec, extra_replacement)
        message = f"已保存为 {saved.encoding}（{saved.bytes_written} 字节），正在重新探测…"
        if extra_replacement:
            message += " 注意：输出中出现额外 U+FFFD，请检查目标文件"
        self.main.set_status(message, kind="warning" if extra_replacement else "idle")
        self.main.show_toast(message, kind="warning" if extra_replacement else "success")
        self.root.after(
            10, lambda p=saved.saved_path, c=saved.encoding: self._reprobe_saved(p, c)
        )

    def _reprobe_saved(self, path: str, codec: str) -> None:
        """另存成功后重新探测保存结果，并保留往返上下文与「交付完成」标记。"""
        if self._closed:
            return
        rc = self.return_context
        if rc:
            # 保留「从文件名转换进入」的往返关系；带回编码更新为刚保存的目标编码
            self.start_probe(path, prefer_codec=codec,
                             origin="rename", origin_codec=codec)
        else:
            self.start_probe(path, prefer_codec=codec)
        self.delivered = True
        try:
            self.main.refresh_context_rail()
        except Exception:
            pass

    def _launch_external(self, path: str) -> None:
        if sys.platform == "win32":
            os.startfile(path)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])

    def open_external(self) -> None:
        if not self.current_path:
            self.main.show_toast("请先打开文件", kind="warning")
            return
        try:
            self._launch_external(self.current_path)
            self.main.set_status(f"已在默认程序中打开：{self.current_path}")
        except Exception as exc:
            _log.error("外部打开失败: %s", exc)
            self.main.show_toast(f"无法打开文件：{exc}", kind="error")

    def open_notepad(self) -> None:
        if not self.current_path:
            self.main.show_toast("请先打开文件", kind="warning")
            return
        if sys.platform != "win32":
            self.main.show_toast("「用记事本打开」仅支持 Windows", kind="info")
            return
        try:
            subprocess.Popen(["notepad.exe", self.current_path])
            self.main.set_status(f"已用记事本打开：{self.current_path}")
        except Exception as exc:
            _log.error("记事本打开失败: %s", exc)
            self.main.show_toast(f"无法用记事本打开：{exc}", kind="error")

    def copy_text(self) -> None:
        res = self._require_selection()
        if res is None or not self.current_path:
            return
        if not self._guard_full_read("复制全文"):
            return
        self.main.set_status("正在读取全文用于复制…", kind="busy")
        self._start_job("copy", self._copy_worker, self.current_path, res.codec)

    def _copy_worker(self, ev: threading.Event, path: str, codec: str) -> str:
        data = textio.read_all(path)
        if ev.is_set():
            raise RuntimeError("操作已取消")
        return probe.decode_one(data, codec, filename=path, text_limit=None).text

    def _on_copy_done(self, ok: bool, payload) -> None:
        self._set_busy(False)
        if not ok:
            if str(payload).startswith("操作已取消"):
                self.main.set_status("复制已取消", kind="warning")
                return
            self.main.set_status(f"复制失败：{payload}", kind="error")
            self.main.show_toast(f"复制失败：{payload}", kind="error")
            return
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(payload)
            self.root.update_idletasks()
        except Exception as exc:
            self.main.show_toast(f"写入剪贴板失败：{exc}", kind="error")
            return
        _log.info("已复制 %d 字符到剪贴板", len(payload))
        message = f"已复制 {len(payload)} 个字符到剪贴板"
        self.main.set_status(message)
        self.main.show_toast(message, kind="success")

    def export_diagnostic(self) -> None:
        if not self.current_path or not self.results:
            self.main.show_toast("请先打开并探测一个文本文件", kind="warning")
            return
        path = Path(self.current_path)
        initial = str(path.with_name(f"{path.stem}_encoding_report.md"))
        dest = filedialog.asksaveasfilename(
            parent=self.root, title="导出诊断报告", initialfile=os.path.basename(initial),
            initialdir=os.path.dirname(self.current_path) or None,
            defaultextension=".md",
            filetypes=[("Markdown 报告", "*.md"), ("JSON 报告", "*.json")],
        )
        if not dest:
            return
        try:
            rep = report.build_report(
                self.current_path, self.head_data, self.results,
                bom=self.bom, newline=self.newline, binary=self.binary,
                size_bytes=self.file_size,
            )
            report.export_report(dest, rep)
        except Exception as exc:
            _log.error("导出诊断报告失败: %s", exc)
            self.main.show_toast(f"导出失败：{exc}", kind="error")
            return
        _log.info("诊断报告已导出: %s", dest)
        message = f"诊断报告已导出：{dest}"
        self.main.set_status(message)
        self.main.show_toast(message, kind="success")

    def apply_to_rename(self) -> None:
        res = self._require_selection()
        if res is None:
            return
        note = self.main.apply_encoding_to_rename(res.codec)
        self._mark_delivered()
        _log.info("已将编码 %s 应用到文件名转换", res.codec)
        self.main.show_toast(
            f"已将编码 {res.codec} 写入文件名转换的源编码{note}",
            kind="success",
        )

    def _return_to_rename(self) -> None:
        res = self._require_selection()
        if res is None:
            return
        self.main.return_encoding_from_preview(res.codec)
        self._mark_delivered()
        _log.info("已带回编码 %s 返回文件名转换", res.codec)

    def _mark_delivered(self) -> None:
        """标记当前文件已完成另存 / 带回编码交付，并刷新右侧任务进展。"""
        self.delivered = True
        try:
            self.main.refresh_context_rail()
        except Exception:
            pass

    def _show_more_menu(self) -> None:
        try:
            x = self.btn_more.winfo_rootx() - self.theme.px(120)
            y = self.btn_more.winfo_rooty() + self.btn_more.winfo_height() + self.theme.px(4)
            self.more_menu.show(x, y)
        except Exception:
            pass

    # ── 元信息与状态导出 ────────────────────────────────────────
    def status_meta(self) -> str:
        if not self.current_path:
            return ""
        name = _elide_middle(os.path.basename(self.current_path), 26)
        text = f"{name} · {textio.human_size(self.file_size)}"
        if self.selected_codec:
            text += f" · 已预览 {encodings.display_name(self.selected_codec)}"
        return text

    def export_state(self) -> dict:
        return {
            "path": self.current_path,
            "codec": self.selected_codec,
            "return_context": dict(self.return_context) if self.return_context else None,
            "delivered": bool(self.delivered),
        }

    def import_state(self, data: dict) -> None:
        rc = data.get("return_context") or None
        path = data.get("path")
        if path and os.path.exists(path):
            if rc:
                self.start_probe(
                    path,
                    prefer_codec=data.get("codec") or rc.get("codec"),
                    origin="rename",
                    origin_codec=rc.get("codec"),
                )
            else:
                self.start_probe(path, prefer_codec=data.get("codec"))
            if data.get("delivered"):
                self._mark_delivered()
        else:
            self._show_welcome()

    # ── 关闭 ────────────────────────────────────────────────────
    def on_close(self) -> None:
        self._closed = True
        debounce.cancel(self, "cand_rows")     # 撤掉挂起的行级防抖
        self._cand_pending = set()
        if getattr(self, "more_menu", None) is not None:
            try:
                self.more_menu.hide()
            except Exception:
                pass
            try:
                self.more_menu.destroy()
            except Exception:
                pass
            self.more_menu = None
        self._pending_probe = None
        if self._pending_probe_after is not None:
            try:
                self.root.after_cancel(self._pending_probe_after)
            except Exception:
                pass
            self._pending_probe_after = None
        try:
            self._cancel_event.set()
        except Exception:
            pass
        if self._poll_id is not None:
            try:
                self.root.after_cancel(self._poll_id)
            except Exception:
                pass
            self._poll_id = None
