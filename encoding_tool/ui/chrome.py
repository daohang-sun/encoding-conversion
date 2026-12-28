# -*- coding: utf-8 -*-
"""无边框窗口控制（Win11 风格）：标题栏按钮、拖动移动、边缘缩放、
最大化 / 还原、拖拽贴边（顶 = 最大化，左右 = 半屏）、圆角与投影。

最大化 / 还原 / 贴边**即时落位**：Tk 下改窗口尺寸会让数百个子窗口整窗重排
重绘（2× DPI 实测单步 190–320ms），逐帧 geometry() 补间只会把一次卡顿摊成
一串更明显的卡顿，因此不做几何动画（与系统「最大化即时完成」的体验一致）。

设计要点：
* 仅 Windows 启用 ``overrideredirect``；其他平台或 ``ENCODING_TOOL_NATIVE_WINDOW=1``
  时自动退化为原生窗口，测试与非 Windows 环境不受影响。
* 标题栏由 ``main_window`` 构建，本模块只提供 ``caption_buttons()``（最小化 /
  最大化·还原 / 关闭，Segoe Fluent Icons 字形，悬停 / 按下按动效令牌过渡）与
  ``attach_titlebar()`` / ``make_draggable()`` 拖动绑定。
* 缩放用 8 个贴边把手（上边仅左右角），以 ``place`` 挂在根窗口顶层；
  ``install_handles()`` 幂等，可在 DPI 重建后重复调用。
* 所有 Win32 调用均在 try/except 内，任何一步失败只降级不崩窗。
"""

from __future__ import annotations

import ctypes
import logging
import os
import sys
import time
import tkinter as tk
import tkinter.font as tkfont

from ..config import Colors, Components, Motion, Primitives
from .animation import parse_geometry, tween_color
from .theme import get_dpi_scale, get_work_area

_log = logging.getLogger("encoding_tool.ui.chrome")

IS_WINDOWS = sys.platform == "win32"

# Win32 常量
GWL_EXSTYLE = -20
WS_EX_APPWINDOW = 0x00040000
SW_MINIMIZE = 6
SW_RESTORE = 9
DWMWA_WINDOW_CORNER_PREFERENCE = 33   # Win11 21H2+
DWMWCP_ROUND = 2
HANDLE_ZONE_PX = 6                    # 缩放把手宽度（逻辑像素）


class _MARGINS(ctypes.Structure):
    _fields_ = [
        ("cxLeftWidth", ctypes.c_int),
        ("cxRightWidth", ctypes.c_int),
        ("cyTopHeight", ctypes.c_int),
        ("cyBottomHeight", ctypes.c_int),
    ]


_win32_types_ready = False


def _setup_win32_types():
    """声明本模块用到的 Win32 调用签名，返回 ``(user32, dwmapi)``。

    64 位下句柄 / LONG_PTR 必须按指针宽度声明：未声明时 ctypes 默认按
    ``c_int`` 截断返回值（如 ``GetParent`` 返回的 HWND），极端句柄值会
    被截成无效窗口句柄。``dwmapi`` 在极老系统可能加载失败，由调用方降级。
    """
    global _win32_types_ready
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    dwmapi = ctypes.windll.dwmapi
    if _win32_types_ready:
        return user32, dwmapi
    get_long = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
    set_long = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
    get_long.argtypes = [wintypes.HWND, ctypes.c_int]
    get_long.restype = ctypes.c_ssize_t
    set_long.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    set_long.restype = ctypes.c_ssize_t
    user32.GetParent.argtypes = [wintypes.HWND]
    user32.GetParent.restype = wintypes.HWND
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.ShowWindow.restype = wintypes.BOOL
    show_async = getattr(user32, "ShowWindowAsync", None)
    if show_async is not None:
        show_async.argtypes = [wintypes.HWND, ctypes.c_int]
        show_async.restype = wintypes.BOOL
    dwmapi.DwmSetWindowAttribute.argtypes = [
        wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
    ]
    dwmapi.DwmSetWindowAttribute.restype = ctypes.c_long
    dwmapi.DwmExtendFrameIntoClientArea.argtypes = [wintypes.HWND, ctypes.c_void_p]
    dwmapi.DwmExtendFrameIntoClientArea.restype = ctypes.c_long
    _win32_types_ready = True
    return user32, dwmapi


class FramelessWindow:
    """把一个 ``tk.Tk`` 变成 Win11 风格的无边框窗口。"""

    def __init__(self, root: tk.Tk, *, on_close=None) -> None:
        self.root = root
        self.on_close = on_close or root.destroy
        self.enabled = False
        self.maximized = False
        self._restore_rect: tuple[int, int, int, int] | None = None
        self._handles: list[tk.Widget] = []
        self._handle_zone: str | None = None
        self._drag_origin: tuple[int, int, int, int] | None = None  # x, y, px, py
        self._drag_snap: str | None = None
        self._drag_work: tuple[int, int, int, int] | None = None
        self._resize_start_rect: tuple[int, int, int, int, int, int] | None = None
        # 缩放节流：拖把手时按 ~12.5fps 应用几何（丢中间帧、尾帧必落位），
        # 防止每个鼠标移动都触发整窗重排+重绘、把输入队列拖垮（「卡卡的」主因之一）
        self._resize_last_t = 0.0
        self._resize_pending: tuple[int, int, int, int] | None = None
        self._resize_after = None
        # Win11 标题栏按钮（min / max / close）
        self._caption_btns: dict[str, dict] = {}
        self._caption_glyphs: dict[str, str] = {}
        self._caption_font_family: str | None = None
        self._scale = 1.0
        if IS_WINDOWS and os.environ.get("ENCODING_TOOL_NATIVE_WINDOW") != "1":
            self._enable()

    # ── 启用 / Win32 基础 ───────────────────────────────────────
    def _enable(self) -> None:
        try:
            self._scale = get_dpi_scale(self.root)
        except Exception:
            self._scale = 1.0
        try:
            self.root.overrideredirect(True)
            self.enabled = True
        except Exception as exc:
            _log.warning("启用无边框失败，退回原生窗口: %s", exc)
            self.enabled = False
            return
        try:
            self._win32_setup()
        except Exception as exc:
            _log.info("Win32 窗口增强（圆角/投影/任务栏）失败（不影响使用）: %s", exc)
        # 注意：apply_app_icon 的 iconbitmap() 会重建顶层窗口 HWND，
        # 预设的 exstyle / DWM 属性随之丢失；主窗口构建完成后必须再 refresh_win32()。
        # 系统 Alt+F4 在无边框窗口上不派发 SC_CLOSE，这里补绑定。
        try:
            self.root.bind(
                "<Alt-F4>",
                lambda _e: (self.on_close(), "break")[1],
                add="+",
            )
        except Exception:
            pass

    def _hwnd(self) -> int:
        try:
            return int(self.root.wm_frame(), 16)
        except Exception:
            pass
        try:
            user32 = ctypes.windll.user32
            try:
                _setup_win32_types()
            except Exception:
                pass
            hwnd = int(self.root.winfo_id())
            parent = user32.GetParent(hwnd)
            return int(parent or hwnd)
        except Exception:
            return 0

    def _win32_setup(self) -> None:
        hwnd = self._hwnd()
        if not hwnd:
            return
        user32 = ctypes.windll.user32
        try:
            _user32, dwmapi = _setup_win32_types()
        except Exception:
            dwmapi = None
        get_long = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
        set_long = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
        # 保证出现在任务栏 / Alt+Tab（WS_POPUP 默认可能被排除）
        try:
            style = get_long(hwnd, GWL_EXSTYLE)
            set_long(hwnd, GWL_EXSTYLE, style | WS_EX_APPWINDOW)
        except Exception:
            pass
        if dwmapi is None:
            return
        # Win11 圆角
        try:
            pref = ctypes.c_int(DWMWCP_ROUND)
            dwmapi.DwmSetWindowAttribute(
                hwnd, DWMWA_WINDOW_CORNER_PREFERENCE,
                ctypes.byref(pref), ctypes.sizeof(pref),
            )
        except Exception:
            pass
        # 扩展 1px DWM 边框，让系统画出窗口投影（无边框窗口默认没有）
        try:
            margins = _MARGINS(1, 1, 1, 1)
            dwmapi.DwmExtendFrameIntoClientArea(hwnd, ctypes.byref(margins))
        except Exception:
            pass

    def refresh_win32(self) -> None:
        """重建窗口后（iconbitmap 会换 HWND）重新挂载 exstyle / 圆角 / 投影。"""
        if not self.enabled:
            return
        try:
            self._win32_setup()
        except Exception as exc:
            _log.info("刷新 Win32 窗口属性失败（不影响使用）: %s", exc)

    def px(self, value: float) -> int:
        return max(1, int(round(float(value) * self._scale)))

    # ── Win11 标题栏按钮（最小化 / 最大化·还原 / 关闭）──────────
    # 字形来自 Segoe Fluent Icons（Win11）/ Segoe MDL2 Assets（Win10 回退），
    # 字体光栅化自带灰度抗锯齿，比 canvas 画线干净。
    _GLYPH_MIN = ""     # ChromeMinimize
    _GLYPH_MAX = ""     # ChromeMaximize
    _GLYPH_RESTORE = "" # ChromeRestore
    _GLYPH_CLOSE = ""   # ChromeClose
    _GLYPH_FALLBACK = {"min": "—", "max": "☐", "close": "✕"}

    def _resolve_glyph_font(self) -> str | None:
        """探测可用的系统图标字体；都不可用时返回 None（走 ASCII 兜底）。"""
        if self._caption_font_family is not None:
            return self._caption_font_family or None
        default_w = tkfont.Font().measure(self._GLYPH_MIN)
        for family in ("Segoe Fluent Icons", "Segoe MDL2 Assets"):
            try:
                f = tkfont.Font(family=family, size=Components.CAPTION_GLYPH_PT)
                w = f.measure(self._GLYPH_MIN)
                if w > 0 and w != default_w:
                    self._caption_font_family = family
                    return family
            except Exception:
                continue
        self._caption_font_family = ""
        return None

    def caption_buttons(self, parent) -> tk.Frame:
        """创建 Win11 风格标题栏按钮组，返回可 ``pack(side=RIGHT)`` 的容器。

        悬停 / 按下底色按动效令牌平滑过渡（color 150ms / press 100ms），
        关闭钮悬停整钮变红、字形转白（Windows 11 惯例）。
        """
        bg = parent.cget("bg")
        frame = tk.Frame(parent, bg=bg)
        frame.pack(side=tk.RIGHT, fill=tk.Y)
        self._caption_bg_cache = str(bg)
        family = self._resolve_glyph_font()

        specs = (("min", self._GLYPH_MIN), ("max", self._GLYPH_MAX),
                 ("close", self._GLYPH_CLOSE))
        self._caption_btns = {}
        for kind, glyph in specs:
            if family is None:
                glyph = self._GLYPH_FALLBACK[kind]
            btn = tk.Frame(frame, bg=bg, width=self.px(Components.CAPTION_W),
                           cursor="hand2")
            btn.pack(side=tk.LEFT, fill=tk.Y)
            btn.pack_propagate(False)
            font = (tkfont.Font(family=family, size=Components.CAPTION_GLYPH_PT)
                    if family else tkfont.Font(size=Components.CAPTION_GLYPH_PT))
            lbl = tk.Label(btn, text=glyph, font=font, bg=bg,
                           fg=Components.CAPTION_GLYPH)
            lbl.place(relx=0.5, rely=0.5, anchor="center")
            state = {"hover": False, "pressed": False}
            self._caption_btns[kind] = {"btn": btn, "lbl": lbl, "state": state,
                                        "glyph": glyph}
            for w in (btn, lbl):
                w.bind("<Enter>", lambda _e, k=kind: self._caption_enter(k))
                w.bind("<Leave>", lambda _e, k=kind: self._caption_leave(k))
                w.bind("<Button-1>", lambda _e, k=kind: self._caption_press(k))
                w.bind("<ButtonRelease-1>",
                       lambda _e, k=kind: self._caption_release(k))
        self._sync_caption_glyph()
        return frame

    def _caption_colors(self, kind: str, state: dict) -> tuple[str, str, str]:
        """返回 (bg, fg)：按 Win11 状态表（默认 / 悬停 / 按下）。"""
        if kind == "close":
            if state["pressed"]:
                return Components.CAPTION_CLOSE_PRESS, Components.CAPTION_GLYPH_ON_RED
            if state["hover"]:
                return Components.CAPTION_CLOSE_HOVER, Components.CAPTION_GLYPH_ON_RED
            return self._caption_base_bg(), Components.CAPTION_GLYPH
        if state["pressed"]:
            return Components.CAPTION_PRESS, Components.CAPTION_GLYPH_HOVER
        if state["hover"]:
            return Components.CAPTION_HOVER, Components.CAPTION_GLYPH
        return self._caption_base_bg(), Components.CAPTION_GLYPH

    def _caption_base_bg(self) -> str:
        return getattr(self, "_caption_bg_cache", Colors.BG_CARD)

    def _caption_tween(self, kind: str, target_bg: str, target_fg: str) -> None:
        item = self._caption_btns.get(kind)
        if item is None:
            return
        lbl = item["lbl"]
        try:
            cur_bg = lbl.cget("bg")
            cur_fg = lbl.cget("fg")
        except Exception:
            return
        dur = (Primitives.DUR_PRESS if item["state"]["pressed"]
               else Primitives.DUR_COLOR)
        easing = Primitives.EASE_IN_OUT
        if Motion.enabled():
            tween_color(self.root, lbl, "bg", cur_bg, target_bg,
                        duration=dur, easing=easing, attr="_cap_bg")
            tween_color(self.root, lbl, "fg", cur_fg, target_fg,
                        duration=dur, easing=easing, attr="_cap_fg")
        else:
            lbl.configure(bg=target_bg, fg=target_fg)

    def _caption_enter(self, kind: str) -> None:
        item = self._caption_btns.get(kind)
        if item is None:
            return
        item["state"]["hover"] = True
        bg, fg = self._caption_colors(kind, item["state"])
        self._caption_tween(kind, bg, fg)

    def _caption_leave(self, kind: str) -> None:
        item = self._caption_btns.get(kind)
        if item is None:
            return
        item["state"]["hover"] = False
        item["state"]["pressed"] = False
        bg, fg = self._caption_colors(kind, item["state"])
        self._caption_tween(kind, bg, fg)

    def _caption_press(self, kind: str) -> None:
        item = self._caption_btns.get(kind)
        if item is None:
            return
        item["state"]["pressed"] = True
        bg, fg = self._caption_colors(kind, item["state"])
        self._caption_tween(kind, bg, fg)

    def _caption_release(self, kind: str) -> None:
        item = self._caption_btns.get(kind)
        if item is None:
            return
        was_pressed = item["state"]["pressed"]
        item["state"]["pressed"] = False
        bg, fg = self._caption_colors(kind, item["state"])
        self._caption_tween(kind, bg, fg)
        if not was_pressed:
            return
        # 按下后拖到别处松开 = 取消（稳定交互态，不误触发）
        try:
            x, y = self.root.winfo_pointerxy()
            widget = self.root.winfo_containing(x, y)
        except Exception:
            widget = None
        node = widget
        inside = False
        while node is not None:
            if node is item["btn"] or node is item["lbl"]:
                inside = True
                break
            node = getattr(node, "master", None)
        if inside:
            self._caption_click(kind)

    def _sync_caption_glyph(self) -> None:
        """最大化 / 还原后切换 + ↔ 双窗格字形。"""
        item = self._caption_btns.get("max")
        if item is None:
            return
        glyph = self._GLYPH_RESTORE if self.maximized else self._GLYPH_MAX
        # 失败时缓存的是 ""（不是 None），必须用真值判断，否则回退分支是死代码
        if not self._caption_font_family:
            glyph = "▢" if self.maximized else self._GLYPH_FALLBACK["max"]
        try:
            if item["lbl"].cget("text") != glyph:
                item["lbl"].configure(text=glyph)
        except Exception:
            pass

    def _caption_click(self, kind: str) -> None:
        try:
            if kind == "close":
                self.on_close()
            elif kind == "min":
                self.minimize()
            else:
                self.toggle_maximize()
        except Exception:
            _log.exception("标题栏按钮动作失败")

    # ── 最小化 / 最大化 / 还原 ──────────────────────────────────
    def minimize(self) -> None:
        hwnd = self._hwnd()
        if hwnd:
            try:
                # 必须用 Async：dnd.py 子类化了窗口过程（Python WndProc），
                # 同步 ShowWindow 会在 ctypes 释放 GIL 期间同步派发消息并回调
                # Python，嵌套 Save/RestoreThread 失衡会直接崩掉解释器。
                user32 = ctypes.windll.user32
                try:
                    _setup_win32_types()
                except Exception:
                    pass
                show_async = getattr(user32, "ShowWindowAsync", user32.ShowWindow)
                show_async(hwnd, SW_MINIMIZE)
                return
            except Exception:
                _log.debug("ShowWindowAsync 最小化失败，回退 iconify", exc_info=True)
        try:
            self.root.iconify()
        except Exception:
            pass

    def toggle_maximize(self) -> None:
        if self.maximized:
            self.restore()
        else:
            self.maximize()

    def _apply_rect(self, rect: tuple[int, int, int, int]) -> None:
        """一次性落位几何 (w, h, x, y)；不做逐帧补间（见模块说明）。"""
        w, h, x, y = (int(v) for v in rect)
        try:
            self.root.geometry(f"{w}x{h}+{x}+{y}")
        except Exception:
            _log.debug("设置窗口几何失败", exc_info=True)

    def maximize(self) -> None:
        if self.maximized:
            return
        self._restore_rect = parse_geometry(self.root.geometry())
        left, top, right, bottom = get_work_area(self.root)
        self.maximized = True
        self._sync_caption_glyph()
        self._apply_rect((right - left, bottom - top, left, top))

    def restore(self, *, animate: bool = True) -> None:
        if not self.maximized and self._restore_rect is None:
            return
        rect = self._restore_rect
        self.maximized = False
        self._sync_caption_glyph()
        if rect is None or rect[0] <= 0 or rect[1] <= 0:
            left, top, right, bottom = get_work_area(self.root)
            rect = (int((right - left) * 0.86), int((bottom - top) * 0.86),
                    left + int((right - left) * 0.07),
                    top + int((bottom - top) * 0.07))
        # animate 参数保留兼容（旧调用方）；几何动画已移除，始终即时落位
        self._apply_rect(rect)

    # ── 标题栏拖动 ─────────────────────────────────────────────
    def attach_titlebar(self, *widgets) -> None:
        for w in widgets:
            if w is None:
                continue
            self.make_draggable(w)

    def make_draggable(self, widget) -> None:
        try:
            widget.bind("<Button-1>", self._drag_start, add="+")
            widget.bind("<B1-Motion>", self._drag_move, add="+")
            widget.bind("<ButtonRelease-1>", self._drag_end, add="+")
            widget.bind("<Double-Button-1>", self._drag_double, add="+")
        except Exception:
            pass

    def _drag_double(self, _event=None) -> str:
        self.toggle_maximize()
        return "break"

    def _drag_start(self, event) -> str | None:
        if not self.enabled or self._handle_zone is not None:
            return None
        try:
            if self.root.focus_get() is None:
                self.root.focus_force()
        except Exception:
            pass
        # 从最大化状态开始拖动：先还原到指针下的比例位置（Windows / macOS 惯例）
        if self.maximized:
            self._restore_under_pointer(event.x_root, event.y_root)
        w, h, x, y = parse_geometry(self.root.geometry())
        self._drag_origin = (x, y, event.x_root, event.y_root)
        self._drag_snap = None
        try:
            self._drag_work = get_work_area(self.root)
        except Exception:
            self._drag_work = None
        return None

    def _restore_under_pointer(self, px_root: int, py_root: int) -> None:
        left, top, right, bottom = get_work_area(self.root)
        work_w, work_h = right - left, bottom - top
        old_w, old_h, old_x, old_y = parse_geometry(self.root.geometry())
        ratio = 0.5 if old_w <= 0 else (px_root - old_x) / old_w
        ratio = min(0.9, max(0.1, ratio))
        new_w = int(work_w * 0.86)
        new_h = int(work_h * 0.86)
        new_x = int(px_root - ratio * new_w)
        new_y = int(py_root - self.px(18))
        new_x = min(max(new_x, left), right - new_w)
        new_y = min(max(new_y, top), bottom - new_h)
        self.maximized = False
        self._restore_rect = (old_w, old_h, old_x, old_y) if old_w > 0 else None
        self.root.geometry(f"{new_w}x{new_h}+{new_x}+{new_y}")
        self._sync_caption_glyph()

    def _drag_move(self, event) -> None:
        if self._drag_origin is None:
            return
        x0, y0, px0, py0 = self._drag_origin
        nx = x0 + (event.x_root - px0)
        ny = y0 + (event.y_root - py0)
        # 顶边贴靠 → 预备最大化；左右边 → 预备半屏（仅记录，松手时生效）
        work = self._drag_work
        if work is None:
            try:
                work = get_work_area(self.root)
            except Exception:
                work = None
        self._drag_snap = None
        if work is not None:
            left, top, right, bottom = work
            if event.y_root <= top + self.px(4):
                self._drag_snap = "max"
            elif event.x_root <= left + self.px(4):
                self._drag_snap = "left"
            elif event.x_root >= right - self.px(4):
                self._drag_snap = "right"
        try:
            self.root.geometry(f"+{nx}+{ny}")
        except Exception:
            pass

    def _drag_end(self, _event=None) -> None:
        snap = self._drag_snap
        self._drag_origin = None
        self._drag_snap = None
        if snap is None:
            return
        left, top, right, bottom = get_work_area(self.root)
        work_w, work_h = right - left, bottom - top
        try:
            if snap == "max":
                if not self.maximized:
                    self._restore_rect = parse_geometry(self.root.geometry())
                    self.maximized = True
                    self._sync_caption_glyph()
                    self._apply_rect((work_w, work_h, left, top))
            elif snap == "left":
                self.maximized = False
                self._sync_caption_glyph()
                self._apply_rect((work_w // 2, work_h, left, top))
            elif snap == "right":
                self.maximized = False
                self._sync_caption_glyph()
                self._apply_rect((work_w - work_w // 2, work_h, left + work_w // 2, top))
        except Exception:
            _log.debug("贴边生效失败", exc_info=True)

    # ── 边缘缩放把手 ───────────────────────────────────────────
    def install_handles(self) -> None:
        """在根窗口四边与四角放置缩放把手；幂等，可在 DPI 重建后重复调用。"""
        self.remove_handles()
        if not self.enabled:
            return
        s = self.px(HANDLE_ZONE_PX)
        zones: dict[str, dict] = {
            "w":  {"x": 0, "relheight": 1.0, "width": s},
            "e":  {"relx": 1.0, "x": -s, "relheight": 1.0, "width": s},
            "s":  {"relwidth": 1.0, "rely": 1.0, "y": -s, "height": s},
            "nw": {"x": 0, "y": 0, "width": s, "height": s},
            "ne": {"relx": 1.0, "x": -s, "y": 0, "width": s, "height": s},
            "sw": {"x": 0, "rely": 1.0, "y": -s, "width": s, "height": s},
            "se": {"relx": 1.0, "x": -s, "rely": 1.0, "y": -s,
                   "width": s, "height": s},
        }
        cursor_for = {
            "w": "sb_h_double_arrow", "e": "sb_h_double_arrow",
            "s": "sb_v_double_arrow",
            "nw": "sizing", "ne": "sizing", "sw": "sizing", "se": "sizing",
        }
        for zone, place_kw in zones.items():
            h = tk.Frame(self.root, bg=self.root.cget("bg"),
                         cursor=cursor_for[zone], bd=0, highlightthickness=0)
            h._resize_zone = zone
            h.place(**place_kw)
            h.bind("<Button-1>", lambda _e, z=zone: self._resize_start(z, _e))
            h.bind("<B1-Motion>", self._resize_move)
            h.bind("<ButtonRelease-1>", self._resize_end)
            try:
                h.lift()
            except Exception:
                pass
            self._handles.append(h)

    def remove_handles(self) -> None:
        for h in self._handles:
            try:
                h.destroy()
            except Exception:
                pass
        self._handles = []
        self._handle_zone = None
        self._resize_start_rect = None

    def _resize_start(self, zone: str, event=None) -> None:
        if not self.enabled:
            return
        w, h, x, y = parse_geometry(self.root.geometry())
        # 起点取自按下事件的根坐标（与后续 Motion 同源，合成事件也可用）
        if event is not None:
            gx, gy = event.x_root, event.y_root
        else:
            try:
                gx, gy = self.root.winfo_pointerx(), self.root.winfo_pointery()
            except Exception:
                return
        self._handle_zone = zone
        self._resize_start_rect = (w, h, x, y, gx, gy)
        self._resize_last_t = 0.0
        self._resize_pending = None
        if self._resize_after is not None:
            try:
                self.root.after_cancel(self._resize_after)
            except Exception:
                pass
            self._resize_after = None

    def _resize_move(self, event) -> None:
        zone = self._handle_zone
        rect = getattr(self, "_resize_start_rect", None)
        if zone is None or rect is None:
            return
        w0, h0, x0, y0, gx0, gy0 = rect
        dx = event.x_root - gx0
        dy = event.y_root - gy0
        try:
            min_w = int(self.root.winfo_minwidth())
            min_h = int(self.root.winfo_minheight())
        except Exception:
            min_w, min_h = 400, 300
        w, h, x, y = w0, h0, x0, y0
        if "e" in zone:
            w = max(min_w, w0 + dx)
        if "s" in zone:
            h = max(min_h, h0 + dy)
        if "w" in zone:
            w = max(min_w, w0 - dx)
            x = x0 + (w0 - w)
        if "n" in zone:
            h = max(min_h, h0 - dy)
            y = y0 + (h0 - h)
        self._resize_apply_throttled((w, h, x, y))

    def _resize_apply_throttled(self, geom: tuple[int, int, int, int]) -> None:
        """≤12.5fps 应用缩放几何：帧间隔内的移动只挂起，尾帧由 after 兜底。"""
        self._resize_pending = geom
        now = time.monotonic()
        interval = 0.08
        remain = interval - (now - self._resize_last_t)
        if remain <= 0:
            self._resize_flush()
            if self._resize_after is not None:
                try:
                    self.root.after_cancel(self._resize_after)
                except Exception:
                    pass
                self._resize_after = None
            return
        if self._resize_after is None:
            try:
                self._resize_after = self.root.after(
                    max(1, int(remain * 1000)), self._resize_flush_ticked)
            except Exception:
                self._resize_after = None

    def _resize_flush_ticked(self) -> None:
        self._resize_after = None
        self._resize_flush()

    def _resize_flush(self) -> None:
        geom = self._resize_pending
        if geom is None:
            return
        self._resize_pending = None
        self._resize_last_t = time.monotonic()
        try:
            self.root.geometry(f"{geom[0]}x{geom[1]}+{geom[2]}+{geom[3]}")
        except Exception:
            pass

    def _resize_end(self, _event=None) -> None:
        # 松手：立即落位最后一帧（尾帧必须精确，不等节流窗口）
        if self._resize_after is not None:
            try:
                self.root.after_cancel(self._resize_after)
            except Exception:
                pass
            self._resize_after = None
        self._resize_flush()
        self._handle_zone = None
        self._resize_start_rect = None

    # ── 生命周期 ───────────────────────────────────────────────
    def shutdown(self) -> None:
        if self._resize_after is not None:
            try:
                self.root.after_cancel(self._resize_after)
            except Exception:
                pass
            self._resize_after = None
        self.remove_handles()
        try:
            from .animation import cancel_all
            cancel_all(self.root)
        except Exception:
            pass
