# -*- coding: utf-8 -*-
"""轻量补间动画引擎：缓动曲线 + ``root.after`` 驱动（约 60 FPS）。

供页面切换、轻提示入场、按钮悬停变色、窗口几何过渡等动效统一使用：

* ``Tween`` 是一次动画的句柄，可随时 ``cancel()``；
* 控件销毁 / 窗口关闭后动画自动终止（回调异常即停），不留悬挂的 after；
* ``tween_color`` 平滑过渡控件颜色配置项，替代瞬间跳变的悬停反馈；
* ``animate_geometry`` 在 ``geometry()`` 字符串单位内插值，避免 DPI 单位混用。

本模块只依赖 ``tkinter`` 与标准库，不持有全局单例，测试可直接构造。
"""

from __future__ import annotations

import logging
import re
import time
from typing import Callable

_log = logging.getLogger("encoding_tool.ui.animation")

# ── 缓动曲线：t ∈ [0, 1] → eased（back_out 会短暂越界，用于回弹入场）──


def linear(t: float) -> float:
    return t


def ease_out(t: float) -> float:
    """三次缓出：快起慢收，适合大多数 UI 过渡。"""
    return 1.0 - (1.0 - t) ** 3


def ease_in_out(t: float) -> float:
    return t * t * (3.0 - 2.0 * t)


def ease_out_back(t: float) -> float:
    """缓出 + 轻微过冲回弹，用于 Toast 等「弹入」效果。"""
    c1 = 1.70158
    c3 = c1 + 1.0
    return 1.0 + c3 * (t - 1.0) ** 3 + c1 * (t - 1.0) ** 2


EASINGS: dict[str, Callable[[float], float]] = {
    "linear": linear,
    "ease_out": ease_out,
    "ease_in_out": ease_in_out,
    "ease_out_back": ease_out_back,
}

# 运行中的动画强引用：防止 Tween 被 GC 后 Tcl after 回调变成
# "invalid command name"（窗口销毁时会向 stderr 刷屏）。
_LIVE: set["Tween"] = set()


def _motion_enabled() -> bool:
    """系统 / 环境变量的「减少动态效果」开关（config.Motion，懒加载防环）。"""
    try:
        from ..config import Motion
        return Motion.enabled()
    except Exception:
        return True


class Tween:
    """一次补间动画：从创建起按 duration 秒推进，逐帧回调 on_update(t)。"""

    def __init__(
        self,
        root,
        duration: float,
        on_update: Callable[[float], None],
        *,
        easing: str = "ease_out",
        on_done: Callable[[], None] | None = None,
        fps: int = 60,
    ) -> None:
        self._root = root
        # 归一化到顶层窗口：控件作为宿主时 cancel_all 也要能按 root 匹配
        try:
            self._anchor = root.winfo_toplevel()
        except Exception:
            self._anchor = root
        self._duration = max(0.016, float(duration))
        self._on_update = on_update
        self._easing = EASINGS.get(easing, ease_out)
        self._on_done = on_done
        self._interval = max(8, int(1000 / max(10, fps)))
        self._after_id = None
        self._cancelled = False
        self._t0 = time.monotonic()
        _LIVE.add(self)
        # 减少动态效果（系统设置 / 环境变量）：直接跳到终态，不调度帧
        if not _motion_enabled():
            self._cancelled = True
            _LIVE.discard(self)
            try:
                self._on_update(1.0)
            except Exception:
                pass
            if self._on_done is not None:
                try:
                    self._on_done()
                except Exception:
                    pass
            return
        try:
            # after 统一挂在顶层窗口上：宿主控件若先销毁，_step 会因回调
            # 抛错自行终止；反之挂在控件上会在 destroy 时留下失效命令名噪音。
            self._after_id = self._anchor.after(0, self._step)
        except Exception:
            self._cancelled = True
            self._after_id = None
            _LIVE.discard(self)

    @property
    def cancelled(self) -> bool:
        return self._cancelled

    def _retire(self) -> None:
        self._cancelled = True
        _LIVE.discard(self)

    def _step(self) -> None:
        self._after_id = None
        if self._cancelled:
            return
        t = min(1.0, (time.monotonic() - self._t0) / self._duration)
        try:
            self._on_update(self._easing(t))
        except Exception as exc:
            # 控件已销毁或状态异常：终止本动画，避免 after 循环空转刷屏。
            _log.debug("动画帧回调失败，已终止: %s", exc)
            self._retire()
            return
        if t >= 1.0:
            self._retire()
            if self._on_done is not None:
                try:
                    self._on_done()
                except Exception as exc:
                    _log.debug("动画完成回调失败: %s", exc)
            return
        try:
            self._after_id = self._anchor.after(self._interval, self._step)
        except Exception:
            self._retire()
            self._after_id = None

    def cancel(self) -> None:
        if self._after_id is not None:
            try:
                self._anchor.after_cancel(self._after_id)
            except Exception:
                pass
            self._after_id = None
        self._retire()


def tween(
    root,
    duration: float,
    on_update: Callable[[float], None],
    *,
    easing: str = "ease_out",
    on_done: Callable[[], None] | None = None,
    fps: int = 60,
) -> Tween:
    """启动一次补间动画并返回句柄。"""
    return Tween(root, duration, on_update, easing=easing, on_done=on_done, fps=fps)


def cancel_all(root) -> int:
    """取消绑定到指定 root 的全部运行中动画（窗口关闭时调用）。

    不这么做，root.destroy 后残留的 after 会以 "invalid command name"
    刷 stderr（测试日志噪音）。返回取消数量。
    """
    count = 0
    for tw in list(_LIVE):
        if getattr(tw, "_anchor", None) is root:
            try:
                tw.cancel()
            except Exception:
                pass
            count += 1
    return count


def fade_in_window(parent, win, *, duration: float = 0.16) -> None:
    """把 Toplevel 从全透明淡入到不透明（Apple 风格弹窗入场）。

    调用前应先 ``win.attributes("-alpha", 0.0)``（未映射时设置避免闪烁）。
    after 宿主用 parent：对话框先销毁时动画在父窗口侧自行终止，不留残响；
    任何异常路径都保证最终 alpha=1，不会留下看不见的窗口。
    """

    def apply(t: float) -> None:
        try:
            win.attributes("-alpha", 0.0 if t < 0.0 else min(1.0, t))
        except Exception:
            pass

    def done() -> None:
        try:
            win.attributes("-alpha", 1.0)
        except Exception:
            pass

    try:
        tween(parent, duration, apply, easing="ease_out", on_done=done)
    except Exception:
        done()


# ── 颜色插值 ────────────────────────────────────────────────────


def _parse_hex(color: str) -> tuple[int, int, int]:
    c = color.lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


def mix_color(color_from: str, color_to: str, t: float) -> str:
    """在两个 ``#RRGGBB`` 颜色之间线性插值，t 钳制到 [0, 1]。"""
    t = 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)
    try:
        r1, g1, b1 = _parse_hex(color_from)
        r2, g2, b2 = _parse_hex(color_to)
    except (ValueError, IndexError):
        return color_to if t >= 0.5 else color_from
    r = int(round(r1 + (r2 - r1) * t))
    g = int(round(g1 + (g2 - g1) * t))
    b = int(round(b1 + (b2 - b1) * t))
    return f"#{r:02x}{g:02x}{b:02x}"


def tween_color(
    root,
    widget,
    key: str,
    color_from: str,
    color_to: str,
    *,
    duration: float = 0.10,
    easing: str = "ease_out",
    attr: str = "_color_tween",
) -> Tween | None:
    """把 ``widget[key]`` 从 color_from 平滑过渡到 color_to。

    同一控件同一配置项的旧动画会被取消（存放在 widget 的 attr 槽位），
    适合按钮悬停这种高频触发的场景。widget 已销毁时返回 None。
    """
    prev = getattr(widget, attr, None)
    if prev is not None:
        try:
            prev.cancel()
        except Exception:
            pass
    if color_from == color_to:
        try:
            widget.configure(**{key: color_to})
        except Exception:
            pass
        setattr(widget, attr, None)
        return None

    def apply(t: float) -> None:
        widget.configure(**{key: mix_color(color_from, color_to, t)})

    tw = tween(root, duration, apply, easing=easing)
    setattr(widget, attr, tw)
    return tw


# ── 窗口几何过渡（最大化 / 还原 / 贴边）─────────────────────────


_GEOM_RE = re.compile(r"^(\d+)x(\d+)([+-]\d+)([+-]\d+)$")


def parse_geometry(geom: str) -> tuple[int, int, int, int]:
    """解析 ``WxH+X+Y``（坐标可为负）为 (w, h, x, y)；失败返回 (0, 0, 0, 0)。"""
    m = _GEOM_RE.match(str(geom).strip())
    if m is None:
        return 0, 0, 0, 0
    return int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4))


def animate_geometry(
    root,
    target: tuple[int, int, int, int],
    *,
    duration: float = 0.16,
    easing: str = "ease_out",
    on_done: Callable[[], None] | None = None,
    attr: str = "_geom_tween",
) -> Tween | None:
    """把窗口几何从当前值平滑过渡到 (w, h, x, y)。

    读写都走 ``geometry()``，保证与 Tk 的 DPI 单位一致；旧的几何动画会被取消。
    """
    prev = getattr(root, attr, None)
    if prev is not None:
        try:
            prev.cancel()
        except Exception:
            pass
    w0, h0, x0, y0 = parse_geometry(root.geometry())
    w1, h1, x1, y1 = (int(v) for v in target)
    if (w0, h0, x0, y0) == (w1, h1, x1, y1):
        setattr(root, attr, None)
        if on_done is not None:
            try:
                on_done()
            except Exception:
                pass
        return None

    def apply(t: float) -> None:
        w = int(round(w0 + (w1 - w0) * t))
        h = int(round(h0 + (h1 - h0) * t))
        x = int(round(x0 + (x1 - x0) * t))
        y = int(round(y0 + (y1 - y0) * t))
        root.geometry(f"{w}x{h}+{x}+{y}")

    tw = tween(root, duration, apply, easing=easing, on_done=on_done)
    setattr(root, attr, tw)
    return tw
