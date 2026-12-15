# -*- coding: utf-8 -*-
"""全局配置：应用名、用户目录、编码候选表、颜色与字体常量。

本模块只定义常量与纯函数，import 时不创建任何目录、不产生副作用。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "EncodingTool"
APP_DISPLAY_NAME = "编码转换工具"
APP_TITLE = "编码转换工具"

# 读取/探测限制
DEFAULT_READ_LIMIT = 1024 * 1024          # 探测时最多读取 1 MiB
PREVIEW_MAX_LINES = 2000                  # 预览区默认最多渲染 2000 行
MAX_NAME_LENGTH = 255                     # Windows 文件名长度上限
MAX_JOURNAL_BATCHES = 50                  # 撤销日志最多保留批次数
JOURNAL_FLUSH_INTERVAL = 50               # 撤销日志每成功 N 项增量落盘一次
PROBE_TEXT_LIMIT = 200_000                # 探测结果每个候选保留的最大字符数（控制内存）
RECENT_MAX = 10                           # 最近打开文件最多保留条数
RECENT_SIDEBAR_MAX = 3                    # 侧栏直接展示的最近处理条数（其余收进「查看全部」）
LOG_MAX_BYTES = 1024 * 1024               # 单个日志文件 1 MiB 轮转
LOG_BACKUP_COUNT = 3

# ── 编码候选表（按分组顺序）──────────────────────────────────────
ENCODING_GROUPS: list[tuple[str, list[str]]] = [
    ("Unicode", ["utf-8", "utf-8-sig", "utf-16", "utf-16-le", "utf-16-be", "utf-32"]),
    ("简体中文", ["gb18030", "gbk", "gb2312"]),
    ("繁体中文", ["big5", "big5hkscs"]),
    ("日文", ["shift_jis", "cp932", "euc-jp", "iso2022_jp"]),
    ("韩文", ["euc-kr", "cp949"]),
    ("西文", ["cp1252", "latin-1", "cp437", "cp1251", "koi8-r"]),
    ("其他", ["ascii"]),
]

CANDIDATE_ENCODINGS: list[str] = [
    codec for _group, codecs in ENCODING_GROUPS for codec in codecs
]

# 文件名转换页下拉可选编码
DIALOG_ENCODINGS: list[str] = [
    "gbk", "shift_jis", "utf-8", "gb2312", "cp932", "euc-jp",
    "gb18030", "big5", "euc-kr", "latin-1", "cp1252",
]


# ── 用户目录 ────────────────────────────────────────────────────
def get_user_dir() -> Path:
    """用户数据目录：%LOCALAPPDATA%\\EncodingTool（可由环境变量覆盖）。"""
    override = os.environ.get("ENCODING_TOOL_DATA_DIR")
    if override:
        return Path(override).expanduser()
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA")
        if not base:
            base = str(Path.home() / "AppData" / "Local")
        return Path(base) / APP_NAME
    return Path.home() / ".local" / "share" / APP_NAME


def get_log_dir() -> Path:
    return get_user_dir() / "logs"


def get_log_file_path() -> Path:
    return get_log_dir() / "app.log"


def get_journal_path() -> Path:
    return get_user_dir() / "journal.jsonl"


def get_recent_path() -> Path:
    return get_user_dir() / "recent.json"


# ── 配色方案 v4（宣纸暖白 + 青黛墨绿，低饱和 / 克制留白）──────────
class Colors:
    """集中管理所有颜色，方便统一调换。

    v4 设计取向：以暖白纸色为底、青黛墨绿为主，低饱和、强层次、弱装饰。
    相比 v3 的亮紫 SaaS 观感更沉静雅致；所有调用点仍引用语义化键名。
    """

    # 表面（暖白 / 宣纸）
    BG_MAIN = "#F6F5F1"
    BG_CARD = "#FDFCFA"
    BG_SIDEBAR = "#F1EFE9"
    BG_SUBTLE = "#ECEAE3"
    BG_HOVER = "#EDEBE4"
    BG_HEADER = "#23332F"          # 深色标题栏（保留给需要强对比的场景）
    FG_HEADER = "#F6F5F1"
    HEADER_SUB = "#9AA8A2"
    TAB_BG = "#ECEAE3"
    TAB_HOVER = "#E6E3DB"
    INFO_BG = "#EEF2EE"

    # 边框（暖灰细线）
    BORDER = "#E4E0D6"
    BORDER_LIGHT = "#EEEBE4"
    BORDER_STRONG = "#CFCABE"

    # 文字（暖墨色阶）
    TEXT_STRONG = "#1B2723"
    TEXT_PRIMARY = "#2B3631"
    TEXT_SECONDARY = "#5A655E"
    TEXT_MUTED = "#7E8881"
    TEXT_FAINT = "#A7AEA7"

    # 主色（青黛墨绿）
    PRIMARY = "#2F6A5B"
    PRIMARY_HOVER = "#245448"
    PRIMARY_SOFT = "#E6F0EB"
    PRIMARY_SOFT_FG = "#245448"
    PRIMARY_SOFT_BORDER = "#BED8CC"
    ACCENT = "#2F6A5B"
    ACCENT_HOVER = "#245448"

    # 语义色（去荧光、保留辨识度）
    SUCCESS = "#2B7A5B"
    SUCCESS_BG = "#E9F3ED"
    SUCCESS_BORDER = "#B9DCC9"
    WARNING = "#9A6B1E"
    WARNING_BG = "#FAF4E6"
    WARNING_BORDER = "#EBD9AE"
    DANGER = "#A83A38"
    DANGER_BG = "#FAEBEA"
    DANGER_BORDER = "#EAC3C1"

    # 控件状态
    DISABLED_BG = "#EDEBE4"
    DISABLED_FG = "#A7AEA7"
    TREE_STRIPE = "#F9F8F4"
    TREE_SELECT = "#E6F0EB"
    TREE_HEADING_BG = "#F0EEE8"

    # 文本异常高亮（预览区）
    ANOMALY_REPLACEMENT = "#DC2626"
    ANOMALY_CONTROL = "#C2410C"
    ANOMALY_C1 = "#D97706"
    ANOMALY_PUA = "#7C3AED"
    ANOMALY_UNASSIGNED = "#B91C1C"
    ANOMALY_INVISIBLE = "#94A3B8"
    ANOMALY_MOJIBAKE = "#B91C1C"
    ANOMALY_MOJIBAKE_BG = "#FEE2E2"
    JUMP_LINE_BG = "#FEF3C7"


# ── 字体（Windows 使用微软雅黑 / Consolas，其他平台回退）────────
def get_font_specs() -> dict[str, tuple]:
    if os.name == "nt":
        ui = "Microsoft YaHei UI"
        mono = "Consolas"
    elif sys.platform == "darwin":
        ui = "PingFang SC"
        mono = "Menlo"
    else:
        ui = "Noto Sans CJK SC"
        mono = "DejaVu Sans Mono"
    return {
        "logo": (ui, 12, "bold"),
        "hero": (ui, 18, "bold"),       # 页面主标题：更沉稳的体量
        "title": (ui, 12, "bold"),      # 卡片/推荐编码标题
        "subtitle": (ui, 10),           # 卡片副标题
        "h3": (ui, 10, "bold"),         # 步骤/卡片标题
        "header": (ui, 11, "bold"),     # 旧对话/标题栏
        "section": (ui, 9, "bold"),     # 分节加粗
        "body": (ui, 10),               # 正文：9 → 10，提升可读性
        "body_bold": (ui, 10, "bold"),
        "small": (ui, 9),               # 说明文字：8 → 9
        "small_bold": (ui, 9, "bold"),
        "tiny": (ui, 8, "bold"),        # 分组小标签
        "mono": (mono, 10),
        "mono_small": (mono, 9),
    }
