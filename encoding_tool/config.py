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


_portable_cache: tuple[Path, Path | None] | None = None


def reset_portable_cache() -> None:
    """清空便携判定缓存（切换程序目录 / 测试用）。"""
    global _portable_cache
    _portable_cache = None


def get_portable_dir() -> Path | None:
    """便携数据目录（进程内缓存判定结果）。

    判定会创建 data\\ 并写删探针文件，而 get_user_dir() 在读写撤销日志 /
    最近记录时会被频繁调用；不缓存的话 U 盘上每次取路径都要写一次探针。
    同一次运行内「程序目录 / 是否可写」不会中途变化，故按 app_dir 缓存。
    """
    global _portable_cache
    app_dir = get_app_dir()
    if app_dir is None:
        return None
    if _portable_cache is not None and _portable_cache[0] == app_dir:
        return _portable_cache[1]
    result = resolve_portable_dir(app_dir)
    _portable_cache = (app_dir, result)
    return result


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


# ══════════════════════════════════════════════════════════════
# 设计令牌（三层架构：Primitive → Semantic(Colors) → Component）
# 参考 ui-ux-pro-max skill 的 token 体系：所有原始值集中在 Primitive，
# Colors 只做语义别名，组件尺寸 / 动效时长走 Motion / Components。
# ══════════════════════════════════════════════════════════════


class Primitives:
    """Layer 1：原始设计值，不带语义（很少改动，是地基）。"""

    # ── 中性色阶（冷灰，Win11 浅色习惯）──
    WHITE = "#FFFFFF"
    GRAY_50 = "#FAFAFB"
    GRAY_100 = "#F5F5F7"
    GRAY_200 = "#ECECEE"
    GRAY_300 = "#E3E3E6"
    GRAY_350 = "#EDEDF0"
    GRAY_400 = "#D1D1D6"
    GRAY_450 = "#E5E5E5"           # Win11 标题栏按钮悬停
    GRAY_475 = "#D9D9D9"           # 标题栏按钮按下
    GRAY_500 = "#AEAEB2"
    GRAY_550 = "#C9C9CE"           # 滚动条滑块默认
    GRAY_575 = "#A6A6AC"           # 滚动条滑块悬停
    GRAY_600 = "#86868B"
    GRAY_650 = "#8A8A90"           # 滚动条滑块拖动
    GRAY_700 = "#6E6E73"
    GRAY_800 = "#333336"
    GRAY_900 = "#1D1D1F"
    GRAY_950 = "#000000"

    # ── 品牌绿阶（青黛墨绿）──
    GREEN_50 = "#E7F1EC"
    GREEN_100 = "#E9F4EE"
    GREEN_200 = "#C3DCCF"
    GREEN_300 = "#C2DFD0"
    GREEN_600 = "#236152"
    GREEN_650 = "#2A7256"
    GREEN_700 = "#1A4A3F"
    GREEN_750 = "#1C5143"
    GREEN_800 = "#1C3B33"
    GREEN_850 = "#245448"

    # ── 语义强调色 ──
    RED_500 = "#C42B1C"            # Win11 关闭按钮悬停
    RED_600 = "#B22A1A"            # 关闭按下
    RED_700 = "#A63E3A"
    RED_50 = "#FBEDEA"
    RED_100 = "#EDC8C4"
    AMBER_50 = "#FBF4E4"
    AMBER_100 = "#EDD9AE"
    AMBER_700 = "#93661F"
    GOLD_500 = "#B0854A"
    GOLD_300 = "#E2BF7E"
    GOLD_50 = "#F8F1E3"
    GOLD_100 = "#EBDAB9"
    GREEN_OK_50 = "#E9F4EE"
    GREEN_OK_600 = "#2A7256"

    # ── 间距（4px 基准节奏）──
    SPACE_1 = 4
    SPACE_2 = 8
    SPACE_3 = 12
    SPACE_4 = 16
    SPACE_5 = 20
    SPACE_6 = 24
    SPACE_8 = 32
    SPACE_10 = 40
    SPACE_12 = 48

    # ── 圆角 ──
    RADIUS_SM = 6
    RADIUS_MD = 10
    RADIUS_LG = 14
    RADIUS_XL = 18
    RADIUS_FULL = 999

    # ── 字号（pt，与 get_font_specs 对齐）──
    FONT_XS = 8
    FONT_SM = 9
    FONT_BASE = 10
    FONT_LG = 11
    FONT_XL = 13
    FONT_2XL = 17

    # ── 图标尺寸（逻辑 px）与描边 ──
    ICON_SM = 14
    ICON_MD = 18
    ICON_LG = 24
    STROKE_THIN = 1.4
    STROKE_DEFAULT = 1.6
    STROKE_THICK = 2.0

    # ── 动效时长（秒）：按距离 / 复杂度分档，不搞一刀切 ──
    DUR_PRESS = 0.10               # 按下反馈（<100ms，Apple HIG）
    DUR_COLOR = 0.15               # 颜色 / 背景过渡
    DUR_OPACITY = 0.15             # 透明度过渡
    DUR_TRANSFORM = 0.20           # 位移 / 形变
    DUR_ENTER = 0.22               # 入场
    DUR_EXIT = 0.14                # 退场（≈ 入场 65%，退比进快）
    DUR_PAGE = 0.17                # 页面切换
    DUR_GEOM = 0.14                # 窗口几何
    DUR_SEGMENT = 0.20             # 分段滑块
    DUR_NAV = 0.18                 # 导航胶囊滑动

    # ── 缓动（animation.EASINGS 的键）──
    EASE_OUT = "ease_out"
    EASE_IN_OUT = "ease_in_out"
    EASE_BACK = "ease_out_back"
    EASE_LINEAR = "linear"


class Motion:
    """动效开关：尊重系统「动画效果」设置与环境变量覆盖。"""

    _spi_cache: bool | None = None

    @classmethod
    def enabled(cls) -> bool:
        """False 时所有补间直接跳到终态（减少动态效果）。"""
        env = os.environ.get("ENCODING_TOOL_REDUCE_MOTION", "")
        if env in ("1", "true", "yes"):
            return False
        if env in ("0", "false", "no"):
            return True
        if cls._spi_cache is None:
            cls._spi_cache = cls._query_system()
        return cls._spi_cache

    @staticmethod
    def _query_system() -> bool:
        """SPI_GETCLIENTAREAANIMATION：系统关闭动画时返回 False。"""
        if sys.platform != "win32":
            return True
        try:
            import ctypes
            from ctypes import wintypes

            state = wintypes.BOOL()
            ok = ctypes.windll.user32.SystemParametersInfoW(
                0x1042, 0, ctypes.byref(state), 0,  # SPI_GETCLIENTAREAANIMATION
            )
            if not ok:
                return True
            return bool(state.value)
        except Exception:
            return True

    @classmethod
    def reset_cache(cls) -> None:
        cls._spi_cache = None


class Components:
    """Layer 3：组件级令牌（引用 Primitive / Semantic）。"""

    # 按钮
    BUTTON_H_SM = 28
    BUTTON_H_MD = 34
    BUTTON_H_LG = 40
    BUTTON_RADIUS = Primitives.RADIUS_FULL
    BUTTON_PAD_X = 14
    BUTTON_PAD_Y = 6

    # Win11 风格标题栏按钮
    CAPTION_W = 46
    CAPTION_GLYPH_PT = 10
    CAPTION_HOVER = Primitives.GRAY_450
    CAPTION_PRESS = Primitives.GRAY_475
    CAPTION_CLOSE_HOVER = Primitives.RED_500
    CAPTION_CLOSE_PRESS = Primitives.RED_600
    CAPTION_GLYPH = Primitives.GRAY_900
    CAPTION_GLYPH_HOVER = Primitives.GRAY_950
    CAPTION_GLYPH_ON_RED = Primitives.WHITE
    CAPTION_TITLEBAR_H = 34

    # 滚动条（Win11 细圆角滑块，无箭头）
    SCROLLBAR_HIT = 14             # 命中区宽度（视觉更细）
    SCROLLBAR_THUMB_W = 8
    SCROLLBAR_THUMB_MIN = 36
    SCROLLBAR_THUMB = Primitives.GRAY_550
    SCROLLBAR_THUMB_HOVER = Primitives.GRAY_575
    SCROLLBAR_THUMB_DRAG = Primitives.GRAY_650
    SCROLLBAR_FADE_IDLE = 1.2      # 滚动停止后多久淡出（秒）
    SCROLLBAR_THUMB_SNAP = 4       # 滑块几何取桶（像素）：缩放期压 AA 缓存键多样性
    SCROLLBAR_FADE_LEVELS = 16     # 淡入淡出可见度量化级数（round(t*N)/N）

    # 侧栏导航
    NAV_ITEM_H = 38
    NAV_RADIUS = Primitives.RADIUS_MD
    NAV_PILL_PAD = 10              # 胶囊左右缩进

    # 分段控件
    SEGMENT_H = 34
    SEGMENT_RADIUS = Primitives.RADIUS_FULL
    SEGMENT_PAD = 4

    # 卡片 / 输入
    CARD_RADIUS = Primitives.RADIUS_LG
    CARD_PAD = Primitives.SPACE_4
    INPUT_H = 34

    # 下拉选择器（DropDown 字段 + 自绘弹层）
    DROPDOWN_RADIUS = Primitives.RADIUS_SM
    DROPDOWN_PAD_X = 10             # 字段内文字左留白
    DROPDOWN_ICON = Primitives.ICON_SM   # 右侧 chevron 图标区
    DROPDOWN_POPUP_SCREEN_RATIO = 0.55   # 弹层限高：屏幕可用高比例
    DROPDOWN_POPUP_MAX_ROWS = 12         # 弹层限高：最多可见行数

    # 焦点环（2px + 2px 偏移，主色）
    FOCUS_RING_WIDTH = 2
    FOCUS_RING_OFFSET = 2
    FOCUS_RING = Primitives.GREEN_600

    # 缩放 / 高频重绘的尾沿防抖（毫秒）。
    # 仅允许用于「纯绘制类」Configure 处理器；布局 / 状态同步类 handler
    # 必须保持同步，禁止引用本令牌（否则内容宽度、断点状态会滞后失同步）。
    DEBOUNCE_PAINT_MS = 40

    # 禁用
    OPACITY_DISABLED = 0.5


# ── 配色方案 v7 语义层（Win11 控件习惯 + 冷灰表面 + 墨绿品牌）──
class Colors:
    """Layer 2：语义颜色 —— 主体是 Primitive 的别名，改主题主要动两处。

    命名遵循 --{category}-{item}-{state}：组件要颜色一律取这里，页面不散落
    硬编码 hex。绝大多数条目是 Primitive 别名；ANOMALY_* / JUMP_LINE 等
    文本高亮语义色与个别状态色暂为独立值（未纳入 Primitive 色阶）。
    """

    # 表面
    BG_MAIN = Primitives.GRAY_100
    BG_CARD = Primitives.WHITE
    BG_SIDEBAR = Primitives.GRAY_200
    BG_SUBTLE = Primitives.GRAY_100
    BG_HOVER = "#E8E8ED"
    BG_HEADER = Primitives.GREEN_800  # 深墨绿：推荐面板等深色面
    FG_HEADER = "#F7F7F8"             # 深色面上的文字（中性白）
    FG_ON_ACCENT = Primitives.WHITE   # 主色 / 深色面上的图标与文字
    HEADER_TEXT = "#C7D7D0"           # 深墨绿面上的副标题
    HEADER_MUTED = "#93A9A1"          # 深墨绿面上的说明文字
    HEADER_TRACK = "#33544B"          # 深墨绿面上的进度条轨道
    FIELD_BG = Primitives.GRAY_100    # 输入框 / 分段控件轨道底色
    SHADOW = "#E4E4E8"                # 卡片底部微阴影

    # 边框
    BORDER = Primitives.GRAY_300
    BORDER_LIGHT = Primitives.GRAY_350
    BORDER_STRONG = Primitives.GRAY_400

    # 文字
    TEXT_STRONG = Primitives.GRAY_900
    TEXT_PRIMARY = Primitives.GRAY_800
    TEXT_SECONDARY = Primitives.GRAY_700
    TEXT_MUTED = Primitives.GRAY_600
    TEXT_FAINT = Primitives.GRAY_500

    # 主色（青黛墨绿，品牌识别色）
    PRIMARY = Primitives.GREEN_600
    PRIMARY_HOVER = Primitives.GREEN_700
    PRIMARY_SOFT = Primitives.GREEN_50
    PRIMARY_SOFT_FG = Primitives.GREEN_750
    PRIMARY_SOFT_BORDER = Primitives.GREEN_200

    # 黄铜点缀（推荐 / 首选小面积强调）
    GOLD = Primitives.GOLD_500
    GOLD_BRIGHT = Primitives.GOLD_300

    # 语义色
    SUCCESS = Primitives.GREEN_OK_600
    SUCCESS_BG = Primitives.GREEN_OK_50
    SUCCESS_BORDER = Primitives.GREEN_300
    WARNING = Primitives.AMBER_700
    WARNING_BG = Primitives.AMBER_50
    WARNING_BORDER = Primitives.AMBER_100
    DANGER = Primitives.RED_700
    DANGER_BG = Primitives.RED_50
    DANGER_BORDER = Primitives.RED_100

    # 控件状态
    DISABLED_BG = "#ECECEF"
    DISABLED_FG = Primitives.GRAY_500
    # 行焦点高亮用中性冷灰：与「推荐 / 当前选中的编码方案」的墨绿彻底分开。
    TREE_SELECT = "#E5E5EA"
    TREE_HEADING_BG = Primitives.WHITE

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
