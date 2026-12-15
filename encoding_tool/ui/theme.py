# -*- coding: utf-8 -*-
"""界面主题 v3：DPI 设置/缩放、ttk 样式集中配置、窗口工作区计算。"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

from ..config import Colors, get_font_specs

_log = logging.getLogger("encoding_tool.theme")


def app_icon_path() -> Path | None:
    """返回程序图标路径；兼容源码运行与 PyInstaller 绿色版。"""
    candidates: list[Path] = []
    if getattr(sys, "frozen", False):
        bundle = Path(getattr(sys, "_MEIPASS", ""))
        if str(bundle):
            candidates += [bundle / "app.ico", bundle.parent / "app.ico"]
        candidates.append(Path(sys.executable).resolve().parent / "app.ico")
    else:
        candidates.append(Path(__file__).resolve().parents[2] / "packaging" / "app.ico")
    for path in candidates:
        try:
            if path.is_file():
                return path
        except OSError:
            continue
    return None


def apply_app_icon(root) -> None:
    """设置窗口左上角与 Windows 任务栏使用的图标。"""
    icon = app_icon_path()
    if icon is None:
        _log.warning("未找到程序图标，窗口将使用系统默认图标")
        return
    try:
        root.iconbitmap(default=str(icon))
        root.iconbitmap(str(icon))
    except Exception as exc:
        # 非 Windows 或部分 Tk 构建不支持 iconbitmap，不影响功能。
        _log.info("设置窗口图标失败: %s", exc)


_dpi_level_cache: str | None = None


def setup_dpi() -> str:
    """完整 DPI 感知回退链（v2 → v1 → user32），进程内只设置一次。"""
    global _dpi_level_cache
    if _dpi_level_cache is None:
        _dpi_level_cache = _setup_dpi_once()
    return _dpi_level_cache


def _setup_dpi_once() -> str:
    """真正执行 DPI 感知设置；重复调用会因权限被拒，故由 setup_dpi 缓存。"""
    if sys.platform != "win32":
        return "not-windows"
    level = "none"
    try:
        from ctypes import windll
    except Exception as exc:  # pragma: no cover - 非 Windows
        _log.warning("无法加载 windll: %s", exc)
        return level

    # 1) Per-monitor DPI awareness v2
    try:
        hr = windll.shcore.SetProcessDpiAwareness(2)
        if hr == 0:
            level = "per-monitor-v2"
            _log.info("DPI 感知设置成功: per-monitor v2")
            return level
        _log.warning("SetProcessDpiAwareness(2) 返回 HRESULT=0x%08X", hr & 0xFFFFFFFF)
    except Exception as exc:
        _log.warning("SetProcessDpiAwareness(2) 失败: %s", exc)

    # 2) System DPI awareness v1
    try:
        hr = windll.shcore.SetProcessDpiAwareness(1)
        if hr == 0:
            level = "system-v1"
            _log.info("DPI 感知回退成功: system v1")
            return level
        _log.warning("SetProcessDpiAwareness(1) 返回 HRESULT=0x%08X", hr & 0xFFFFFFFF)
    except Exception as exc:
        _log.warning("SetProcessDpiAwareness(1) 失败: %s", exc)

    # 3) 旧版 user32 回退
    try:
        if windll.user32.SetProcessDPIAware():
            level = "user32"
            _log.info("DPI 感知回退成功: user32.SetProcessDPIAware")
            return level
        _log.warning("user32.SetProcessDPIAware 返回失败")
    except Exception as exc:
        _log.warning("user32.SetProcessDPIAware 失败: %s", exc)
    _log.error("所有 DPI 感知设置均失败，使用系统默认")
    return level


def get_dpi_scale(root) -> float:
    """根据实际显示器 DPI 计算像素缩放系数（96 DPI = 1.0）。

    多显示器场景下 Tk 的 winfo_fpixels 可能滞后；Windows 10 1607+ 优先用
    GetDpiForWindow 查询窗口当前所在显示器 DPI，失败时回退到 winfo_fpixels。
    """
    scale: float | None = None
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.windll.user32
            get_dpi_for_window = getattr(user32, "GetDpiForWindow", None)
            if get_dpi_for_window is not None:
                get_dpi_for_window.argtypes = [wintypes.HWND]
                get_dpi_for_window.restype = wintypes.UINT
                hwnd = root.winfo_id()
                try:
                    hwnd = user32.GetParent(hwnd) or hwnd
                except Exception:
                    pass
                dpi = int(get_dpi_for_window(wintypes.HWND(hwnd)))
                if dpi > 0:
                    scale = dpi / 96.0
        except Exception:
            scale = None
    if scale is None:
        try:
            scale = float(root.winfo_fpixels("1i")) / 96.0
        except Exception:
            return 1.0
    if scale < 1.0:
        return 1.0
    if scale > 3.0:
        return 3.0
    return round(scale, 2)


def get_work_area(root) -> tuple[int, int, int, int]:
    """返回当前窗口所在显示器的工作区 (left, top, right, bottom)。"""
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            root.update_idletasks()
            user32 = ctypes.windll.user32
            hwnd = root.winfo_id()
            parent = user32.GetParent(hwnd)
            hwnd_use = parent or hwnd
            monitor = user32.MonitorFromWindow(hwnd_use, 2)  # MONITOR_DEFAULTTONEAREST
            if monitor:
                class MONITORINFO(ctypes.Structure):
                    _fields_ = [
                        ("cbSize", wintypes.DWORD),
                        ("rcMonitor", wintypes.RECT),
                        ("rcWork", wintypes.RECT),
                        ("dwFlags", wintypes.DWORD),
                    ]

                info = MONITORINFO()
                info.cbSize = ctypes.sizeof(MONITORINFO)
                if user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
                    work = info.rcWork
                    if work.right > work.left and work.bottom > work.top:
                        return work.left, work.top, work.right, work.bottom
        except Exception as exc:
            _log.warning("GetMonitorInfo 失败，回退到 SystemParametersInfo: %s", exc)
        try:
            import ctypes
            from ctypes import wintypes

            rect = wintypes.RECT()
            if ctypes.windll.user32.SystemParametersInfoW(48, 0, ctypes.byref(rect), 0):
                if rect.right > rect.left and rect.bottom > rect.top:
                    return rect.left, rect.top, rect.right, rect.bottom
        except Exception as exc:
            _log.warning("获取系统工作区失败: %s", exc)
    return 0, 0, root.winfo_screenwidth(), root.winfo_screenheight()


class Theme:
    """集中管理缩放、字体、ttk 样式。"""

    def __init__(self, root):
        self.root = root
        self.scale = get_dpi_scale(root)
        self.colors = Colors
        self.fonts = get_font_specs()
        self._configure_styles()

    def px(self, value) -> int:
        return max(1, int(round(float(value) * self.scale)))

    def px_tuple(self, values):
        if isinstance(values, (tuple, list)):
            return tuple(self.px(v) for v in values)
        return self.px(values)

    @staticmethod
    def darken(hex_color: str, factor: float = 0.85) -> str:
        c = hex_color.lstrip("#")
        r, g, b = int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)
        r, g, b = int(r * factor), int(g * factor), int(b * factor)
        return f"#{r:02x}{g:02x}{b:02x}"

    def hover_color(self, color: str) -> str:
        if color.lower() == Colors.PRIMARY.lower():
            return Colors.PRIMARY_HOVER
        return self.darken(color)

    def _configure_styles(self) -> None:
        from tkinter import ttk

        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except Exception:
            try:
                style.theme_use(style.theme_use())
            except Exception:
                pass

        # Treeview：审核表 / 候选表统一扁平样式
        style.configure(
            "Work.Treeview",
            background=Colors.BG_CARD,
            foreground=Colors.TEXT_PRIMARY,
            fieldbackground=Colors.BG_CARD,
            rowheight=self.px(36),
            font=self.fonts["body"],
            borderwidth=0,
            relief="flat",
        )
        style.configure(
            "Work.Treeview.Heading",
            font=self.fonts["small_bold"],
            foreground=Colors.TEXT_MUTED,
            background=Colors.TREE_HEADING_BG,
            bordercolor=Colors.TREE_HEADING_BG,
            lightcolor=Colors.TREE_HEADING_BG,
            darkcolor=Colors.TREE_HEADING_BG,
            borderwidth=0,
            relief="flat",
            padding=(self.px(8), self.px(9)),
        )
        style.map(
            "Work.Treeview",
            background=[("selected", Colors.TREE_SELECT)],
            foreground=[("selected", Colors.TEXT_PRIMARY)],
        )
        style.map(
            "Work.Treeview.Heading",
            background=[("active", Colors.TAB_HOVER)],
        )

        # 下拉框
        style.configure(
            "TCombobox",
            font=self.fonts["body"],
            fieldbackground=Colors.BG_CARD,
            background=Colors.BG_CARD,
            foreground=Colors.TEXT_PRIMARY,
            arrowcolor=Colors.TEXT_MUTED,
            bordercolor=Colors.BORDER_STRONG,
            lightcolor=Colors.BG_CARD,
            darkcolor=Colors.BG_CARD,
            padding=(self.px(8), self.px(4)),
            arrowsize=self.px(12),
        )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", Colors.BG_CARD), ("disabled", Colors.BG_SUBTLE)],
            foreground=[("readonly", Colors.TEXT_PRIMARY), ("disabled", Colors.TEXT_FAINT)],
            background=[("active", Colors.BG_CARD), ("disabled", Colors.BG_SUBTLE)],
            selectbackground=[("readonly", Colors.BG_CARD)],
            selectforeground=[("readonly", Colors.TEXT_PRIMARY)],
            bordercolor=[("focus", Colors.PRIMARY), ("disabled", Colors.BORDER)],
            arrowcolor=[("disabled", Colors.TEXT_FAINT)],
        )

        # 进度条（仅状态栏使用）
        style.configure(
            "Work.Horizontal.TProgressbar",
            troughcolor=Colors.BORDER,
            background=Colors.PRIMARY,
            bordercolor=Colors.BORDER,
            lightcolor=Colors.PRIMARY,
            darkcolor=Colors.PRIMARY,
            thickness=self.px(6),
        )

        # 滚动条
        for orient in ("Vertical", "Horizontal"):
            name = f"Work.{orient}.TScrollbar"
            style.configure(
                name,
                width=self.px(10),
                background=Colors.BORDER_STRONG,
                troughcolor=Colors.BG_CARD,
                bordercolor=Colors.BG_CARD,
                lightcolor=Colors.BORDER_STRONG,
                darkcolor=Colors.BORDER_STRONG,
                arrowcolor=Colors.TEXT_MUTED,
                arrowsize=self.px(10),
                gripcount=0,
                borderwidth=0,
                relief="flat",
            )
            style.map(
                name,
                background=[("active", Colors.TEXT_FAINT), ("pressed", Colors.PRIMARY)],
            )


def initial_window_size(root, theme: Theme, need_w: int = 1360, need_h: int = 880) -> None:
    """按显示器工作区约束初始窗口尺寸并居中。"""
    left, top, right, bottom = get_work_area(root)
    work_w = max(1, right - left)
    work_h = max(1, bottom - top)
    width = min(theme.px(need_w), int(work_w * 0.92))
    height = min(theme.px(need_h), int(work_h * 0.92))
    width = max(1, width)
    height = max(1, height)
    x = left + max(0, (work_w - width) // 2)
    y = top + max(0, (work_h - height) // 2)
    root.geometry(f"{width}x{height}+{x}+{y}")
    # 最小尺寸必须随工作区收敛，否则 800×600 屏幕下窗口被撑出可视区域；
    # 各页面自身负责在窄窗口下重排（换行 / 上下布局）。
    min_w = min(theme.px(720), int(work_w * 0.9), width)
    min_h = min(theme.px(460), int(work_h * 0.9), height)
    root.minsize(max(theme.px(560), min_w), max(theme.px(380), min_h))
