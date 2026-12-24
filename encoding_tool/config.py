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
PORTABLE_MARKER = "portable.ini"          # 与 exe 同目录时启用便携数据模式
PORTABLE_DATA_DIRNAME = "data"            # 便携模式的数据目录（位于 exe 同目录下）


def get_app_dir() -> Path | None:
    """打包运行（exe）时的程序所在目录；源码运行返回 None。"""
    if not getattr(sys, "frozen", False):
        return None
    try:
        return Path(sys.executable).resolve().parent
    except OSError:
        return None


def _dir_is_writable(path: Path) -> bool:
    """尝试创建目录并写入探针文件：U 盘写保护、只读介质时返回 False。"""
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".write_probe"
        probe.write_text("ok", encoding="utf-8")
        try:
            probe.unlink()
        except OSError:
            pass
        return True
    except OSError:
        return False


def resolve_portable_dir(app_dir: Path | None, probe=_dir_is_writable) -> Path | None:
    """便携模式判定（纯函数，便于测试）：app_dir 下存在 portable.ini 且 data 可写时返回。

    整个文件夹拷到 U 盘后，日志 / 撤销记录 / 最近文件都写进同目录的 data，
    随文件夹一起带走，不碰本机 %LOCALAPPDATA%。
    """
    if app_dir is None:
        return None
    if not (app_dir / PORTABLE_MARKER).is_file():
        return None
    data_dir = app_dir / PORTABLE_DATA_DIRNAME
    return data_dir if probe(data_dir) else None


def get_portable_dir() -> Path | None:
    return resolve_portable_dir(get_app_dir())


def get_local_user_dir() -> Path:
    """本机用户数据目录：%LOCALAPPDATA%\\EncodingTool（非 Windows 为 ~/.local/share）。"""
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / APP_NAME
    return Path.home() / ".local" / "share" / APP_NAME


def get_user_dir() -> Path:
    """用户数据目录：环境变量 > exe 同目录便携 data\\ > %LOCALAPPDATA%\\EncodingTool。"""
    override = os.environ.get("ENCODING_TOOL_DATA_DIR")
    if override:
        return Path(override).expanduser()
    portable = get_portable_dir()
    if portable is not None:
        return portable
    return get_local_user_dir()


def get_log_dir() -> Path:
    return get_user_dir() / "logs"


def get_log_file_path() -> Path:
    return get_log_dir() / "app.log"


def get_journal_path() -> Path:
    return get_user_dir() / "journal.jsonl"


def get_recent_path() -> Path:
    return get_user_dir() / "recent.json"


# ── 配色方案 v6（Apple 风格：中性冷灰表面 + 青黛墨绿主色 + 黄铜点缀）──
class Colors:
    """集中管理所有颜色，方便统一调换。

    v6 参考 macOS / Apple HIG 的视觉语言重做表面与文字：
    * 底色由暖宣纸改为 Apple 中性冷灰（#F5F5F7），侧栏再深半档，层次干净；
    * 文字改用近黑（#1D1D1F）与中性灰阶，去掉暖绿偏色，对比更清晰；
    * 主色保留青黛墨绿（品牌识别），黄铜仅用于「推荐 / 首选」小面积强调；
    * 边框全部换冷灰细线，配合圆角与轻阴影，接近 macOS 控制面质感；
    * 红绿灯窗口按钮、动画引擎所需的颜色常量一并集中在此。
    """

    # 表面（Apple 中性冷灰）
    BG_MAIN = "#F5F5F7"
    BG_CARD = "#FFFFFF"
    BG_SIDEBAR = "#ECECEE"
    BG_SUBTLE = "#F5F5F7"
    BG_HOVER = "#E8E8ED"
    BG_HEADER = "#1C3B33"          # 深墨绿：推荐面板等深色面
    FG_HEADER = "#F7F7F8"          # 深色面上的文字（中性白）
    HEADER_SUB = "#A7B5AF"
    TAB_BG = "#ECECEE"
    TAB_HOVER = "#E2E2E5"
    INFO_BG = "#EDF3EF"
    FIELD_BG = "#F5F5F7"           # 输入框 / 分段控件轨道底色
    SHADOW = "#E4E4E8"             # 卡片底部微阴影

    # 边框（冷灰细线）
    BORDER = "#E3E3E6"
    BORDER_LIGHT = "#EDEDF0"
    BORDER_STRONG = "#D1D1D6"

    # 文字（Apple 近黑 / 中性灰阶）
    TEXT_STRONG = "#1D1D1F"
    TEXT_PRIMARY = "#333336"
    TEXT_SECONDARY = "#6E6E73"
    TEXT_MUTED = "#86868B"
    TEXT_FAINT = "#AEAEB2"

    # 主色（青黛墨绿，品牌识别色）
    PRIMARY = "#236152"
    PRIMARY_HOVER = "#1A4A3F"
    PRIMARY_SOFT = "#E7F1EC"
    PRIMARY_SOFT_FG = "#1C5143"
    PRIMARY_SOFT_BORDER = "#C3DCCF"
    ACCENT = "#236152"
    ACCENT_HOVER = "#1A4A3F"

    # 黄铜点缀（推荐 / 首选小面积强调）
    GOLD = "#B0854A"
    GOLD_BRIGHT = "#E2BF7E"
    GOLD_SOFT = "#F8F1E3"
    GOLD_BORDER = "#EBDAB9"

    # 语义色（对齐 Apple 系统色的辨识度，文本场景加深保证对比度）
    SUCCESS = "#2A7256"
    SUCCESS_BG = "#E9F4EE"
    SUCCESS_BORDER = "#C2DFD0"
    WARNING = "#93661F"
    WARNING_BG = "#FBF4E4"
    WARNING_BORDER = "#EDD9AE"
    DANGER = "#A63E3A"
    DANGER_BG = "#FBEDEA"
    DANGER_BORDER = "#EDC8C4"

    # 控件状态
    DISABLED_BG = "#ECECEF"
    DISABLED_FG = "#AEAEB2"
    TREE_STRIPE = "#FAFAFB"
    # 行焦点高亮用中性冷灰：与「推荐 / 当前选中的编码方案」的墨绿彻底分开，
    # 避免把「点了这一行」误读成「这一行已被选中执行」。
    TREE_SELECT = "#E5E5EA"
    TREE_HEADING_BG = "#FFFFFF"

    # 窗口红绿灯（macOS 标准色值；ring 为描边色）
    TRAFFIC_CLOSE = "#FF5F57"
    TRAFFIC_CLOSE_RING = "#E0443E"
    TRAFFIC_MIN = "#FEBC2E"
    TRAFFIC_MIN_RING = "#DEA123"
    TRAFFIC_MAX = "#28C840"
    TRAFFIC_MAX_RING = "#1AAB29"

    # 文本异常高亮（预览区）
    ANOMALY_REPLACEMENT = "#D64545"
    ANOMALY_CONTROL = "#C25A24"
    ANOMALY_C1 = "#D18A2E"
    ANOMALY_PUA = "#7A54B8"
    ANOMALY_UNASSIGNED = "#B33A3A"
    ANOMALY_INVISIBLE = "#98A1AA"
    ANOMALY_MOJIBAKE = "#B33A3A"
    ANOMALY_MOJIBAKE_BG = "#FBE5E1"
    JUMP_LINE_BG = "#FCEFC7"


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
        "hero": (ui, 17, "bold"),       # 页面主标题：较 v4 收一格，避免头重脚轻
        "title": (ui, 11, "bold"),      # 卡片/推荐编码标题
        "subtitle": (ui, 10),           # 卡片副标题
        "h3": (ui, 10, "bold"),         # 步骤/卡片标题
        "header": (ui, 11, "bold"),     # 旧对话/标题栏
        "section": (ui, 9, "bold"),     # 分节加粗
        "eyebrow": (ui, 8, "bold"),     # 页面眉题 / 分组小标签
        "body": (ui, 10),               # 正文
        "body_bold": (ui, 10, "bold"),
        "button": (ui, 9, "bold"),      # 按钮文字
        "small": (ui, 9),               # 说明文字
        "small_bold": (ui, 9, "bold"),
        "tiny": (ui, 8, "bold"),        # 分组小标签
        "mono": (mono, 10),
        "mono_small": (mono, 9),
    }
