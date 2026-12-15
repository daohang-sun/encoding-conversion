# -*- coding: utf-8 -*-
"""Windows 文件拖拽打开（T-G）：接管顶层窗口的 WM_DROPFILES 消息。

Tkinter 标准库没有跨平台拖拽接口；Windows 下通过 Shell 的 DragAcceptFiles +
窗口过程子类化接收 WM_DROPFILES。启用失败（非 Windows / 权限受限 / 打包差异）
只记日志，不影响其他功能。
"""

from __future__ import annotations

import ctypes
import logging
import sys
from ctypes import wintypes

_log = logging.getLogger("encoding_tool.dnd")

_WM_DROPFILES = 0x0233
_GWLP_WNDPROC = -4


class DropHandler:
    """把拖入窗口的路径列表转交给 callback(paths)。"""

    def __init__(self, root, callback):
        self.root = root
        self.callback = callback
        self._enabled = False
        self._hwnd = None
        self._old_proc = None
        self._set_long = None
        self._wndproc_ref = None
        self._shell32 = None
        self._paused = False

    def enable(self) -> bool:
        if sys.platform != "win32":
            return False
        try:
            user32 = ctypes.windll.user32
            shell32 = ctypes.windll.shell32
            self.root.update_idletasks()
            base_hwnd = self.root.winfo_id()
            try:
                hwnd = user32.GetParent(base_hwnd) or base_hwnd
            except Exception:
                hwnd = base_hwnd

            get_long = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
            set_long = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
            get_long.restype = ctypes.c_ssize_t
            get_long.argtypes = [wintypes.HWND, ctypes.c_int]
            set_long.restype = ctypes.c_ssize_t
            set_long.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
            call_proc = user32.CallWindowProcW
            call_proc.restype = ctypes.c_ssize_t
            call_proc.argtypes = [
                ctypes.c_void_p, wintypes.HWND, wintypes.UINT,
                ctypes.c_size_t, ctypes.c_ssize_t,
            ]
            shell32.DragAcceptFiles.argtypes = [wintypes.HWND, wintypes.BOOL]
            shell32.DragAcceptFiles.restype = None
            shell32.DragFinish.argtypes = [wintypes.HANDLE]
            shell32.DragFinish.restype = None
            shell32.DragQueryFileW.argtypes = [
                wintypes.HANDLE, wintypes.UINT, wintypes.LPWSTR, wintypes.UINT,
            ]
            shell32.DragQueryFileW.restype = wintypes.UINT

            old_proc = get_long(hwnd, _GWLP_WNDPROC)
            if not old_proc:
                return False
            proc_type = ctypes.WINFUNCTYPE(
                ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT,
                ctypes.c_size_t, ctypes.c_ssize_t,
            )
            handler = self

            def wndproc(h, msg, wparam, lparam):
                if msg == _WM_DROPFILES:
                    try:
                        paths = handler._extract_paths(wparam)
                        if paths:
                            handler.root.after(0, lambda p=paths: handler._dispatch(p))
                    except Exception:
                        _log.exception("处理拖拽文件失败")
                    finally:
                        try:
                            shell32.DragFinish(wintypes.HANDLE(wparam))
                        except Exception:
                            pass
                    return 0
                return call_proc(old_proc, h, msg, wparam, lparam)

            self._wndproc_ref = proc_type(wndproc)
            set_long(hwnd, _GWLP_WNDPROC, ctypes.cast(self._wndproc_ref, ctypes.c_void_p).value)
            shell32.DragAcceptFiles(hwnd, True)
            self._hwnd = hwnd
            self._old_proc = old_proc
            self._set_long = set_long
            self._shell32 = shell32
            self._enabled = True
            return True
        except Exception as exc:
            _log.warning("启用文件拖拽失败: %s", exc)
            return False

    def pause(self) -> None:
        """缩放窗口期间临时摘掉窗口过程钩子。

        Windows 在拖动窗口边框时会向顶层窗口洪水般发送 WM_SIZE /
        WM_NCCALCSIZE / WM_WINDOWPOSCHANGING，每条都经 ctypes 回调进入 Python；
        实测这部分占缩放耗时约 40%。拖拽文件与缩放不会同时发生，暂停无副作用。
        """
        if not self._enabled or self._paused:
            return
        try:
            self._set_long(self._hwnd, _GWLP_WNDPROC, self._old_proc)
            self._paused = True
        except Exception:
            pass

    def resume(self) -> None:
        if not self._enabled or not self._paused:
            return
        try:
            self._set_long(
                self._hwnd, _GWLP_WNDPROC,
                ctypes.cast(self._wndproc_ref, ctypes.c_void_p).value,
            )
            self._paused = False
        except Exception:
            pass

    def _extract_paths(self, hdrop_value) -> list[str]:
        hdrop = wintypes.HANDLE(hdrop_value)
        query = self._shell32.DragQueryFileW
        count = query(hdrop, 0xFFFFFFFF, None, 0)
        paths: list[str] = []
        for i in range(count):
            length = query(hdrop, i, None, 0)
            if not length:
                continue
            buf = ctypes.create_unicode_buffer(length + 1)
            query(hdrop, i, buf, length + 1)
            if buf.value:
                paths.append(buf.value)
        return paths

    def _dispatch(self, paths: list[str]) -> None:
        try:
            if not self.root.winfo_exists():
                return
        except Exception:
            return
        try:
            self.callback(paths)
        except Exception:
            _log.exception("拖拽回调执行失败")

    def disable(self) -> None:
        if not self._enabled:
            return
        try:
            self._shell32.DragAcceptFiles(self._hwnd, False)
        except Exception:
            pass
        try:
            if self._old_proc:
                self._set_long(self._hwnd, _GWLP_WNDPROC, self._old_proc)
        except Exception:
            pass
        self._enabled = False
