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
    """设置窗口左上角（标题栏）与 Windows 任务栏使用的图标。

    Tk 的 iconbitmap 只按默认尺寸取图标，在高 DPI 下容易被系统放大发虚；
    Windows 下再按系统小 / 大图标尺寸显式 LoadImage 并 WM_SETICON，
    让标题栏与任务栏都拿到与目标像素一一对应的清晰帧。
    """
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
    if sys.platform == "win32":
        try:
            _apply_win32_icons(root, str(icon))
        except Exception as exc:
            _log.info("Win32 图标设置回退到 Tk 默认: %s", exc)


def _setup_user32_types(user32) -> None:
    """为 user32 调用补全参数 / 返回类型（64 位下句柄与指针不被截断）。"""
    try:
        import ctypes
        from ctypes import wintypes

        hmonitor = getattr(wintypes, "HMONITOR", wintypes.HANDLE)
        hicon = getattr(wintypes, "HICON", wintypes.HANDLE)
        user32.GetParent.argtypes = [wintypes.HWND]
        user32.GetParent.restype = wintypes.HWND
        user32.GetSystemMetrics.argtypes = [ctypes.c_int]
        user32.GetSystemMetrics.restype = ctypes.c_int
        user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
        user32.MonitorFromWindow.restype = hmonitor
        user32.GetMonitorInfoW.argtypes = [hmonitor, ctypes.c_void_p]
        user32.GetMonitorInfoW.restype = wintypes.BOOL
        user32.SystemParametersInfoW.argtypes = [
            wintypes.UINT, wintypes.UINT, ctypes.c_void_p, wintypes.UINT,
        ]
        user32.SystemParametersInfoW.restype = wintypes.BOOL
        user32.DestroyIcon.argtypes = [hicon]
        user32.DestroyIcon.restype = wintypes.BOOL
    except Exception:
        pass


def _apply_win32_icons(root, icon_path: str) -> None:
    """按系统 DPI 对应的小 / 大图标尺寸，把 app.ico 的精确帧挂到窗口上。"""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    _setup_user32_types(user32)
    try:
        shell32 = ctypes.windll.shell32
        # 任务栏固定使用本应用自己的图标分组（避免被合并进 Python 图标）
        shell32.SetCurrentProcessExplicitAppUserModelID("EncodingTool.Desktop")
    except Exception:
        pass

    user32.LoadImageW.argtypes = [
        wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
        ctypes.c_int, ctypes.c_int, wintypes.UINT,
    ]
    user32.LoadImageW.restype = wintypes.HANDLE
    user32.SendMessageW.argtypes = [
        wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
    ]
    user32.SendMessageW.restype = wintypes.LPARAM

    # TkTopLevel 才是带标题栏 / 任务栏按钮的顶层窗口（winfo_id 是内部 TkChild）
    hwnd = 0
    try:
        hwnd = int(root.wm_frame(), 16)
    except Exception:
        try:
            hwnd = int(user32.GetParent(root.winfo_id()) or 0)
        except Exception:
            hwnd = 0
    if not hwnd:
        return

    # SM_CXSMICON=49（标题栏 / 任务栏小图标），SM_CXICON=11（Alt+Tab / 大图标）
    cx_small = int(user32.GetSystemMetrics(49) or 16)
    cx_big = int(user32.GetSystemMetrics(11) or 32)
    IMAGE_ICON = 1
    LR_LOADFROMFILE = 0x10
    WM_SETICON = 0x0080
    ICON_SMALL, ICON_BIG = 0, 1

    loaded = []
    for size, kind in ((cx_small, ICON_SMALL), (cx_big, ICON_BIG)):
        handle = user32.LoadImageW(
            None, icon_path, IMAGE_ICON, size, size, LR_LOADFROMFILE,
        )
        if not handle:
            continue
        user32.SendMessageW(hwnd, WM_SETICON, kind, handle)
        loaded.append(handle)
    if loaded:
        # 窗口已改挂新图标：释放上一次重建遗留的旧 HICON，避免句柄累积泄漏
        prev = getattr(root, "_app_hicons", None)
        if isinstance(prev, list):
            for old in prev:
                try:
                    user32.DestroyIcon(old)
                except Exception:
                    pass
        root._app_hicons = loaded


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
            _setup_user32_types(user32)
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
            _setup_user32_types(user32)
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
            rowheight=self.px(38),
            font=self.fonts["body"],
            borderwidth=0,
            relief="flat",
        )
        style.configure(
            "Work.Treeview.Heading",
            font=self.fonts["small_bold"],
            foreground=Colors.TEXT_MUTED,
            background=Colors.TREE_HEADING_BG,
            bordercolor=Colors.BORDER_LIGHT,
            lightcolor=Colors.BORDER_LIGHT,
            darkcolor=Colors.BORDER_LIGHT,
            borderwidth=0,
            relief="flat",
            padding=(self.px(10), self.px(10)),
        )
        style.map(
            "Work.Treeview",
            background=[("selected", Colors.TREE_SELECT)],
            foreground=[("selected", Colors.TEXT_PRIMARY)],
        )
        style.map(
            "Work.Treeview.Heading",
            background=[("active", Colors.BG_SUBTLE)],
        )

        # 下拉框
        style.configure(
            "TCombobox",
            font=self.fonts["body"],
            fieldbackground=Colors.FIELD_BG,
            background=Colors.FIELD_BG,
            foreground=Colors.TEXT_PRIMARY,
            arrowcolor=Colors.TEXT_SECONDARY,
            bordercolor=Colors.BORDER,
            lightcolor=Colors.FIELD_BG,
            darkcolor=Colors.FIELD_BG,
            padding=(self.px(9), self.px(4)),
            arrowsize=self.px(10),
            relief="flat",
        )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", Colors.FIELD_BG), ("disabled", Colors.BG_SUBTLE)],
            foreground=[("readonly", Colors.TEXT_PRIMARY), ("disabled", Colors.TEXT_FAINT)],
            background=[("active", Colors.FIELD_BG), ("disabled", Colors.BG_SUBTLE)],
            selectbackground=[("readonly", Colors.FIELD_BG)],
            selectforeground=[("readonly", Colors.TEXT_PRIMARY)],
            bordercolor=[("focus", Colors.PRIMARY_SOFT_BORDER), ("active", Colors.BORDER_STRONG),
                         ("disabled", Colors.BORDER)],
            lightcolor=[("readonly", Colors.FIELD_BG), ("disabled", Colors.BG_SUBTLE)],
            darkcolor=[("readonly", Colors.FIELD_BG), ("disabled", Colors.BG_SUBTLE)],
            arrowcolor=[("disabled", Colors.TEXT_FAINT)],
        )

        # 进度条（仅状态栏使用）
        style.configure(
            "Work.Horizontal.TProgressbar",
            troughcolor=Colors.BG_SUBTLE,
            background=Colors.PRIMARY,
            bordercolor=Colors.BG_SUBTLE,
            lightcolor=Colors.PRIMARY,
            darkcolor=Colors.PRIMARY,
            thickness=self.px(6),
        )

        # 滚动条
        for orient in ("Vertical", "Horizontal"):
            name = f"Work.{orient}.TScrollbar"
            style.configure(
                name,
                width=self.px(9),
                background=Colors.BORDER_STRONG,
                troughcolor=Colors.BG_CARD,
                bordercolor=Colors.BG_CARD,
                lightcolor=Colors.BORDER_STRONG,
                darkcolor=Colors.BORDER_STRONG,
                arrowcolor=Colors.TEXT_MUTED,
                arrowsize=self.px(8),
                gripcount=0,
                borderwidth=0,
                relief="flat",
            )
            style.map(
                name,
                background=[("active", Colors.TEXT_MUTED), ("pressed", Colors.PRIMARY)],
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
    # 最小尺寸必须随工作区收敛，否则小屏幕下窗口被撑出可视区域。
    # 下限按各页面实际占用推算：左侧导航栏 216 + 右侧上下文栏 170 + 诊断页
    # 左栏 236 + 预览区最小可读宽度 300 + 各处内边距约 78 ≈ 1000 逻辑像素。
    # 低于这个宽度预览区会被压成一条缝；窄于工作区时仍按工作区收敛。
    min_w = min(theme.px(1000), int(work_w * 0.9), width)
    min_h = min(theme.px(560), int(work_h * 0.9), height)
    root.minsize(max(theme.px(720), min_w), max(theme.px(460), min_h))
