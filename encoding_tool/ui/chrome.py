# -*- coding: utf-8 -*-
"""无边框窗口控制（macOS 风格窗口）：红绿灯按钮、拖动移动、边缘缩放、
最大化 / 还原动画、拖拽贴边（顶 = 最大化，左右 = 半屏）、Win11 圆角与投影。

设计要点：
* 仅 Windows 启用 ``overrideredirect``；其他平台或 ``ENCODING_TOOL_NATIVE_WINDOW=1``
  时自动退化为原生窗口，测试与非 Windows 环境不受影响。
* 标题栏由 ``main_window`` 构建，本模块只提供 ``traffic_lights()`` 控件与
  ``attach_titlebar()`` / ``make_draggable()`` 拖动绑定。
* 缩放用 8 个贴边把手（上边仅左右角，与 macOS 一致），以 ``place`` 挂在根窗口
  顶层；``install_handles()`` 幂等，可在 DPI 重建后重复调用。
* 所有 Win32 调用均在 try/except 内，任何一步失败只降级不崩窗。
"""

from __future__ import annotations

import ctypes
import logging
import os
import sys
import time
import tkinter as tk
from ctypes import wintypes

from ..config import Colors
from .animation import animate_geometry, parse_geometry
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


def _darken(hex_color: str, factor: float = 0.72) -> str:
    c = hex_color.lstrip("#")
    try:
        r, g, b = int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)
    except (ValueError, IndexError):
        return hex_color
    return f"#{int(r * factor):02x}{int(g * factor):02x}{int(b * factor):02x}"


class FramelessWindow:
    """把一个 ``tk.Tk`` 变成 macOS 风格的无边框窗口。"""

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
        self._lights: list[tk.Canvas] = []
        self._lights_frame: tk.Frame | None = None
        self._lights_hover = False
        self._lights_hover_after = None
        self._inactive = False          # 窗口失焦时红绿灯变灰（macOS 惯例）
        self._focus_after = None
        self._scale = 1.0
        if IS_WINDOWS and os.environ.get("ENCODING_TOOL_NATIVE_WINDOW") != "1":
            self._enable()
        # 失焦变灰：FocusOut 后延时确认（点击窗口内控件会先经过 FocusOut）
        try:
            root.bind("<FocusIn>", self._schedule_focus_check, add="+")
            root.bind("<FocusOut>", self._schedule_focus_check, add="+")
        except Exception:
            pass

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
            hwnd = int(self.root.winfo_id())
            parent = ctypes.windll.user32.GetParent(hwnd)
            return int(parent or hwnd)
        except Exception:
            return 0

    def _win32_setup(self) -> None:
        hwnd = self._hwnd()
        if not hwnd:
            return
        user32 = ctypes.windll.user32
        # 保证出现在任务栏 / Alt+Tab（WS_POPUP 默认可能被排除）
        try:
            style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style | WS_EX_APPWINDOW)
        except Exception:
            pass
        # Win11 圆角
        try:
            dwm = ctypes.windll.dwmapi
            pref = ctypes.c_int(DWMWCP_ROUND)
            dwm.DwmSetWindowAttribute(
                hwnd, DWMWA_WINDOW_CORNER_PREFERENCE,
                ctypes.byref(pref), ctypes.sizeof(pref),
            )
        except Exception:
            pass
        # 扩展 1px DWM 边框，让系统画出窗口投影（无边框窗口默认没有）
        try:
            class MARGINS(ctypes.Structure):
                _fields_ = [
                    ("cxLeftWidth", ctypes.c_int),
                    ("cxRightWidth", ctypes.c_int),
                    ("cyTopHeight", ctypes.c_int),
                    ("cyBottomHeight", ctypes.c_int),
                ]

            margins = MARGINS(1, 1, 1, 1)
            ctypes.windll.dwmapi.DwmExtendFrameIntoClientArea(
                hwnd, ctypes.byref(margins),
            )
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

    # ── 红绿灯按钮 ─────────────────────────────────────────────
    def traffic_lights(self, parent) -> tk.Frame:
        """创建 macOS 风格红绿灯按钮组，返回可 ``pack(side=LEFT)`` 的容器。"""
        size = self.px(12)
        gap = self.px(8)
        pad_l = self.px(13)
        pad_r = self.px(10)
        frame = tk.Frame(parent, bg=parent.cget("bg"))
        frame.pack(side=tk.LEFT, padx=(pad_l, pad_r), pady=(self.px(6), 0))
        frame.pack_propagate(False)
        frame.configure(width=size * 3 + gap * 2, height=self.px(22))

        specs = (
            ("close", Colors.TRAFFIC_CLOSE, Colors.TRAFFIC_CLOSE_RING),
            ("min", Colors.TRAFFIC_MIN, Colors.TRAFFIC_MIN_RING),
            ("max", Colors.TRAFFIC_MAX, Colors.TRAFFIC_MAX_RING),
        )
        self._lights = []
        self._lights_frame = frame
        for kind, fill, ring in specs:
            c = tk.Canvas(
                frame, width=size, height=size, bg=frame.cget("bg"),
                highlightthickness=0, bd=0, cursor="hand2",
            )
            c.pack(side=tk.LEFT, padx=(0 if kind == "close" else gap, 0))
            c._tl_kind = kind          # type: ignore[attr-defined]
            c._tl_fill = fill          # type: ignore[attr-defined]
            c._tl_ring = ring          # type: ignore[attr-defined]
            c._tl_hot = False          # type: ignore[attr-defined]
            c.bind("<Button-1>", lambda _e, k=kind: self._traffic_click(k))
            c.bind("<Enter>", lambda _e, k=kind: self._traffic_enter(k))
            c.bind("<Leave>", lambda _e: self._traffic_schedule_leave())
            self._lights.append(c)

        # 组容器可拖动（按钮之间的空隙）
        self.make_draggable(frame)
        self._paint_lights()
        # 启动后补一次焦点判定：窗口未被激活时按失焦样式显示
        try:
            if self._focus_after is not None:
                self.root.after_cancel(self._focus_after)
            self._focus_after = self.root.after(80, self._check_focus)
        except Exception:
            self._focus_after = None
        return frame

    def _schedule_focus_check(self, _event=None) -> None:
        if self._focus_after is not None:
            try:
                self.root.after_cancel(self._focus_after)
            except Exception:
                pass
        try:
            self._focus_after = self.root.after(40, self._check_focus)
        except Exception:
            self._focus_after = None

    def _check_focus(self) -> None:
        self._focus_after = None
        try:
            # focus_displayof：本应用内持有焦点的控件；应用失焦时为空
            focused = self.root.focus_displayof() is not None
        except Exception:
            focused = True
        inactive = not focused
        if inactive != self._inactive:
            self._inactive = inactive
            if inactive:
                self._lights_hover = False
            self._paint_lights()

    def _set_lights_hover(self, hover: bool) -> None:
        if self._lights_hover == bool(hover):
            return
        self._lights_hover = bool(hover)
        if not hover:
            for c in self._lights:
                c._tl_hot = False      # type: ignore[attr-defined]
        self._paint_lights()

    def _traffic_enter(self, kind: str) -> None:
        for c in self._lights:
            c._tl_hot = getattr(c, "_tl_kind", None) == kind  # type: ignore[attr-defined]
        self._set_lights_hover(True)

    def _traffic_schedule_leave(self) -> None:
        """指针可能只是在三个按钮之间移动：延迟用 winfo_containing 判定是否离开整组。"""
        for c in self._lights:
            c._tl_hot = False          # type: ignore[attr-defined]
        if self._lights_hover_after is not None:
            try:
                self.root.after_cancel(self._lights_hover_after)
            except Exception:
                pass
        try:
            self._lights_hover_after = self.root.after(30, self._check_lights_hover)
        except Exception:
            self._lights_hover_after = None

    def _check_lights_hover(self) -> None:
        self._lights_hover_after = None
        try:
            x, y = self.root.winfo_pointerxy()
            widget = self.root.winfo_containing(x, y)
        except Exception:
            widget = None
        inside = False
        node = widget
        while node is not None:
            if node is self._lights_frame or any(node is c for c in self._lights):
                inside = True
                break
            node = getattr(node, "master", None)
        self._set_lights_hover(inside)

    def _paint_lights(self) -> None:
        size = self.px(12)
        glyph_w = max(1, self.px(1.2))
        for c in self._lights:
            try:
                if not c.winfo_exists():
                    continue
                kind = c._tl_kind            # type: ignore[attr-defined]
                fill = c._tl_fill            # type: ignore[attr-defined]
                ring = c._tl_ring            # type: ignore[attr-defined]
                hot = getattr(c, "_tl_hot", False)
                c.delete("all")
                if self._inactive:
                    # 失焦：三盏灯统一变灰、不显示符号（macOS 惯例）
                    c.create_oval(0, 0, size - 1, size - 1,
                                  fill="#D9D9DC", outline="#C9C9CD", width=1)
                    continue
                paint = _darken(fill, 0.88) if hot else fill
                c.create_oval(0, 0, size - 1, size - 1,
                              fill=paint, outline=ring, width=1)
                show_glyph = hot or self._lights_hover
                if not show_glyph:
                    continue
                glyph = _darken(ring, 0.62)
                m = size / 2.0
                arm = size * 0.22
                if kind == "close":
                    c.create_line(m - arm, m - arm, m + arm, m + arm,
                                  fill=glyph, width=glyph_w, capstyle=tk.ROUND)
                    c.create_line(m - arm, m + arm, m + arm, m - arm,
                                  fill=glyph, width=glyph_w, capstyle=tk.ROUND)
                elif kind == "min":
                    c.create_line(m - arm, m, m + arm, m,
                                  fill=glyph, width=glyph_w, capstyle=tk.ROUND)
                else:
                    if self.maximized:
                        # 已最大化：向内的双箭头（还原语义）
                        a = arm * 0.9
                        c.create_line(m - a, m - a, m + a, m + a,
                                      fill=glyph, width=glyph_w, capstyle=tk.ROUND)
                        c.create_line(m + a, m - a, m - a, m + a,
                                      fill=glyph, width=glyph_w, capstyle=tk.ROUND)
                        for sx, sy in ((-1, -1), (1, 1)):
                            c.create_line(
                                m + sx * a, m + sy * a,
                                m + sx * a - sx * arm * 0.9, m + sy * a,
                                fill=glyph, width=glyph_w, capstyle=tk.ROUND,
                            )
                            c.create_line(
                                m + sx * a, m + sy * a,
                                m + sx * a, m + sy * a - sy * arm * 0.9,
                                fill=glyph, width=glyph_w, capstyle=tk.ROUND,
                            )
                    else:
                        c.create_line(m - arm, m, m + arm, m,
                                      fill=glyph, width=glyph_w, capstyle=tk.ROUND)
                        c.create_line(m, m - arm, m, m + arm,
                                      fill=glyph, width=glyph_w, capstyle=tk.ROUND)
            except Exception:
                continue

    def _traffic_click(self, kind: str) -> None:
        try:
            if kind == "close":
                self.on_close()
            elif kind == "min":
                self.minimize()
            else:
                self.toggle_maximize()
        except Exception:
            _log.exception("红绿灯按钮动作失败")

    # ── 最小化 / 最大化 / 还原 ──────────────────────────────────
    def minimize(self) -> None:
        hwnd = self._hwnd()
        if hwnd:
            try:
                # 必须用 Async：dnd.py 子类化了窗口过程（Python WndProc），
                # 同步 ShowWindow 会在 ctypes 释放 GIL 期间同步派发消息并回调
                # Python，嵌套 Save/RestoreThread 失衡会直接崩掉解释器。
                user32 = ctypes.windll.user32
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

    def maximize(self) -> None:
        if self.maximized:
            return
        self._restore_rect = parse_geometry(self.root.geometry())
        left, top, right, bottom = get_work_area(self.root)
        target = (right - left, bottom - top, left, top)
        self.maximized = True
        self._paint_lights()
        animate_geometry(self.root, target, duration=0.14, easing="ease_out")

    def restore(self, *, animate: bool = True) -> None:
        if not self.maximized and self._restore_rect is None:
            return
        rect = self._restore_rect
        self.maximized = False
        self._paint_lights()
        if rect is None or rect[0] <= 0 or rect[1] <= 0:
            left, top, right, bottom = get_work_area(self.root)
            rect = (int((right - left) * 0.86), int((bottom - top) * 0.86),
                    left + int((right - left) * 0.07),
                    top + int((bottom - top) * 0.07))
        if animate:
            animate_geometry(self.root, rect, duration=0.14, easing="ease_out")
        else:
            w, h, x, y = rect
            self.root.geometry(f"{w}x{h}+{x}+{y}")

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
        self._paint_lights()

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
                    self._paint_lights()
                    animate_geometry(
                        self.root, (work_w, work_h, left, top),
                        duration=0.12, easing="ease_out",
                    )
            elif snap == "left":
                self.maximized = False
                self._paint_lights()
                animate_geometry(
                    self.root, (work_w // 2, work_h, left, top),
                    duration=0.12, easing="ease_out",
                )
            elif snap == "right":
                self.maximized = False
                self._paint_lights()
                animate_geometry(
                    self.root, (work_w - work_w // 2, work_h, left + work_w // 2, top),
                    duration=0.12, easing="ease_out",
                )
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
        # 取消进行中的几何动画，避免与手动缩放打架
        tw = getattr(self.root, "_geom_tween", None)
        if tw is not None:
            try:
                tw.cancel()
            except Exception:
                pass
            self.root._geom_tween = None
        self._handle_zone = zone
        self._resize_start_rect = (w, h, x, y, gx, gy)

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
        try:
            self.root.geometry(f"{w}x{h}+{x}+{y}")
        except Exception:
            pass

    def _resize_end(self, _event=None) -> None:
        self._handle_zone = None
        self._resize_start_rect = None

    # ── 生命周期 ───────────────────────────────────────────────
    def shutdown(self) -> None:
        self.remove_handles()
        for attr in ("_geom_tween",):
            tw = getattr(self.root, attr, None)
            if tw is not None:
                try:
                    tw.cancel()
                except Exception:
                    pass
        # 清掉本窗口调度的 after（焦点判定 / 红绿灯悬停），避免销毁后残响
        for attr in ("_focus_after", "_lights_hover_after"):
            aid = getattr(self, attr, None)
            if aid is not None:
                try:
                    self.root.after_cancel(aid)
                except Exception:
                    pass
                setattr(self, attr, None)
        try:
            from .animation import cancel_all
            cancel_all(self.root)
        except Exception:
            pass
