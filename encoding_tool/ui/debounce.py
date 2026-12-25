# -*- coding: utf-8 -*-
"""尾沿防抖（trailing debounce）：把连续的「纯绘制类」Configure 合并成一次绘制。

语义（重要）——**单定时器 + 每事件续期**：同一 ``(widget, key)`` 至多一个
挂起定时器；每次调用都先 ``after_cancel`` 旧定时器、再从**本次调用**起重新
计时。因此：

* 连续事件期间不执行任何回调（缩放突发被合并）；
* 最后一次事件之后**必然恰好执行一次**回调 —— 尾沿保证最终状态正确，
  不存在「缩放结束后仍是旧尺寸画面」的漏绘；
* ``flush()`` 立即执行挂起回调（同步收尾 / 测试用），``cancel()`` 丢弃。

定时器宿主是**根窗口**而不是 widget 本身：``widget.after`` 注册的 Tcl 回调
命令挂在 widget 的命令表上，widget 一旦销毁命令即被删除，定时器到期会向
stderr 刷 ``invalid command name``（见 ScrollBar 闲置淡出的历史噪音）；挂到
根窗口则回调命令存活到到期，再由 ``winfo_exists()`` 守卫静默丢弃 —— 挂起
时长 ≤ delay_ms，自然过期，销毁后无需手动清理。

仅供「纯绘制」路径使用：布局 / 状态同步类 handler 必须保持同步
（见 ``config.Components.DEBOUNCE_PAINT_MS`` 的注释）。
"""

from __future__ import annotations

import logging

_log = logging.getLogger("encoding_tool.ui.debounce")

# pending 表挂载的属性名：dict[key] = (after_id, fn)
_PENDING_ATTR = "_deb_trailing"


def _pending(widget) -> dict:
    table = getattr(widget, _PENDING_ATTR, None)
    if table is None:
        table = {}
        try:
            setattr(widget, _PENDING_ATTR, table)
        except Exception:          # pragma: no cover - 防御性
            pass
    return table


def _host(widget):
    """定时器宿主：控件取其根窗口，页面级对象取持有的 root。

    根窗口的 Tcl 命令表只随窗口整体销毁失效（届时事件循环也停止，定时器
    不会再触发），因此回调命令不会先于定时器被删除，无 invalid command 噪音。
    """
    # tkinter 控件：_root() 沿 master 链走到 Tk 根
    root_fn = getattr(widget, "_root", None)
    if callable(root_fn):
        try:
            host = root_fn()
            if host is not None and hasattr(host, "after"):
                return host
        except Exception:
            pass
    # 页面级对象（PreviewPage / RenamePage 等）：持有 self.root
    for attr in ("root", "master"):
        host = getattr(widget, attr, None)
        if host is not None and hasattr(host, "after"):
            return host
    raise TypeError(f"对象 {type(widget).__name__!r} 无法作为防抖宿主")


def _alive(widget) -> bool:
    """回调执行前的存活守卫：控件查 winfo_exists，页面级对象视为存活。"""
    winfo_exists = getattr(widget, "winfo_exists", None)
    if not callable(winfo_exists):
        return True                # 页面级对象：随窗口整体销毁
    try:
        return bool(winfo_exists())
    except Exception:
        return False               # 解释器 / 控件已不可查询：静默丢弃


def debounce(widget, key, delay_ms, fn) -> None:
    """尾沿防抖：``delay_ms`` 内再次调用则续期，最后一次之后恰好执行一次 ``fn``。"""
    table = _pending(widget)
    prev = table.get(key)
    if prev is not None:
        try:
            _host(widget).after_cancel(prev[0])
        except Exception:
            pass
        table.pop(key, None)

    host = _host(widget)
    holder: dict = {"id": None}

    def _fire() -> None:
        entry = table.get(key)
        # 只认领属于本定时器的挂起项：被续期 / flush / cancel 过的旧定时器
        # 若因 after_cancel 失败仍触发，这里直接丢弃，绝不误执行也不误清新项。
        if entry is None or entry[0] != holder["id"]:
            return
        table.pop(key, None)
        if not _alive(widget):
            return                 # widget 已销毁：静默丢弃，无任何 Tcl 噪音
        try:
            fn()
        except Exception as exc:
            _log.debug("防抖回调执行失败(%s): %s", key, exc)

    try:
        holder["id"] = host.after(int(delay_ms), _fire)
    except Exception:
        return                     # 窗口已销毁：放弃调度（无挂起项残留）
    table[key] = (holder["id"], fn)


def cancel(widget, key) -> None:
    """丢弃挂起的防抖回调（不执行）。无挂起项时为无操作。"""
    table = getattr(widget, _PENDING_ATTR, None)
    if not table:
        return
    entry = table.pop(key, None)
    if entry is None:
        return
    try:
        _host(widget).after_cancel(entry[0])
    except Exception:
        pass


def flush(widget, key) -> None:
    """立即执行挂起的防抖回调并清空（同步收尾 / 测试用）。"""
    table = getattr(widget, _PENDING_ATTR, None)
    if not table:
        return
    entry = table.pop(key, None)
    if entry is None:
        return
    try:
        _host(widget).after_cancel(entry[0])
    except Exception:
        pass
    if not _alive(widget):
        return
    try:
        entry[1]()
    except Exception as exc:
        _log.debug("防抖回调 flush 失败(%s): %s", key, exc)


def has_pending(widget, key) -> bool | None:
    """是否存在挂起的防抖项（测试 / 调试用）；无 pending 表时返回 None。"""
    table = getattr(widget, _PENDING_ATTR, None)
    if table is None:
        return None
    return key in table
