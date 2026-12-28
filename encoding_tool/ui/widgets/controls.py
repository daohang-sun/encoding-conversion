# -*- coding: utf-8 -*-
"""交互控件：胶囊标签、复选框、扁平按钮、分段控件与步骤徽标等小组件。"""

from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont

from ...config import Colors, Components, Motion, Primitives
from .. import shapes
from ..animation import mix_color, tween
from ._base import draw_icon, draw_round_rect, parent_bg

class Pill(tk.Canvas):
    """圆角胶囊标签 / 徽标，支持 textvariable 与动态改色。"""

    def __init__(self, parent, theme, text: str = "", *, textvariable=None,
                 bg: str = Colors.PRIMARY_SOFT, fg: str = Colors.PRIMARY_SOFT_FG,
                 font_key: str = "small_bold", padx: int = 8, pady: int = 3):
        self.theme = theme
        self._text = text
        self._var = textvariable
        self._bg = bg
        self._fg = fg
        self._padx = padx
        self._pady = pady
        self._font = tkfont.Font(font=theme.fonts.get(font_key, theme.fonts["small"]))
        self._pill_ready = False
        super().__init__(parent, bg=parent_bg(parent), bd=0, highlightthickness=0,
                         width=1, height=1)
        if textvariable is not None:
            textvariable.trace_add("write", lambda *_a: self._refresh_text())
        self._pill_ready = True
        self._refresh_text()

    def _refresh_text(self) -> None:
        if self._var is not None:
            self._text = self._var.get()
        self._redraw()

    def _redraw(self) -> None:
        shapes.aa_clear(self)
        px = self.theme.px
        tw = self._font.measure(self._text) if self._text else 0
        w = max(1, tw + 2 * px(self._padx))
        h = max(1, self._font.metrics("linespace") + 2 * px(self._pady))
        self.configure(width=w, height=h)
        shapes.draw_pill(self, 0, 0, w, h, fill=self._bg,
                         bg=str(self.cget("bg")))
        if self._text:
            self.create_text(w / 2.0, h / 2.0, text=self._text, font=self._font,
                             fill=self._fg, anchor="center")

    def configure(self, cnf=None, **kw):
        if not getattr(self, "_pill_ready", False):
            return super().configure(cnf, **kw)
        if isinstance(cnf, dict):
            kw = {**cnf, **kw}
        elif cnf is not None:
            return super().configure(cnf)
        dirty = False
        if "text" in kw:
            self._text = str(kw.pop("text"))
            self._var = None
            dirty = True
        for key in ("bg", "background"):
            if key in kw:
                self._bg = kw.pop(key)
                dirty = True
        if "fg" in kw:
            self._fg = kw.pop("fg")
            dirty = True
        if "cursor" in kw:
            super().configure(cursor=kw.pop("cursor"))
        if dirty:
            self._refresh_text()
        if kw:
            return super().configure(**kw)

    config = configure

    def cget(self, key):
        if key == "text":
            return self._text
        if key in ("bg", "background"):
            return self._bg
        if key == "fg":
            return self._fg
        return super().cget(key)


class CheckBox(tk.Canvas):
    """圆角复选框；兼容 tk.Checkbutton 的 variable / command / configure(state)。"""

    def __init__(self, parent, theme, text: str = "", variable=None, command=None, *,
                 bg: str | None = None, font_key: str = "small"):
        self.theme = theme
        self._text = text
        self._var = variable if variable is not None else tk.BooleanVar(value=False)
        self._command = command
        self._state = tk.NORMAL
        self._font = tkfont.Font(font=theme.fonts.get(font_key, theme.fonts["small"]))
        self._box = theme.px(18)
        self._gap = theme.px(7)
        self._ready = False
        super().__init__(parent, bg=bg or parent_bg(parent), bd=0, highlightthickness=0,
                         width=1, height=1, cursor="hand2", takefocus=0)
        try:
            self._var.trace_add("write", lambda *_a: self._draw())
        except Exception:
            pass
        self.bind("<Button-1>", self._toggle)
        self._ready = True
        self._resize()
        self._draw()

    def _resize(self) -> None:
        tw = self._font.measure(self._text) if self._text else 0
        w = self._box + (self._gap + tw if self._text else 0) + 2
        h = max(self._box, self._font.metrics("linespace")) + 2
        self.configure(width=max(1, w), height=max(1, h))

    def _draw(self) -> None:
        shapes.aa_clear(self)
        try:
            w = int(self.cget("width"))
            h = int(self.cget("height"))
        except Exception:
            return
        px = self.theme.px
        x1, y1 = 1, (h - self._box) // 2 + 1
        box_w = self._box - 2
        center_y = y1 + box_w / 2.0
        checked = bool(self._var.get())
        disabled = str(self._state) == tk.DISABLED
        bg = str(self.cget("bg"))
        if checked:
            fill = Colors.PRIMARY if not disabled else Colors.TEXT_FAINT
            shapes.draw_rrect(self, x1, y1, box_w, box_w, px(5), fill=fill, bg=bg)
            draw_icon(self, "check", Colors.FG_ON_ACCENT, self._box - px(8),
                      cx=x1 + box_w / 2.0, cy=center_y, stroke=2.0)
        else:
            fill = Colors.BG_CARD if not disabled else Colors.FIELD_BG
            edge = Colors.BORDER_STRONG if not disabled else Colors.BORDER
            # 描边与填充分两层叠绘，边缘都走超采样抗锯齿
            shapes.draw_rring(self, x1, y1, box_w, box_w, px(5),
                              thickness=1, fill=edge, bg=bg)
            inset = 1
            shapes.draw_rrect(self, x1 + inset, y1 + inset,
                              box_w - 2 * inset, box_w - 2 * inset,
                              max(1, px(5) - inset), fill=fill, bg=edge)
        if self._text:
            fg = Colors.TEXT_PRIMARY if not disabled else Colors.DISABLED_FG
            self.create_text(x1 + box_w + self._gap, h / 2.0, text=self._text,
                             font=self._font, fill=fg, anchor="w")

    def _toggle(self, _event=None) -> None:
        if str(self._state) == tk.DISABLED:
            return
        try:
            self._var.set(not bool(self._var.get()))
        except Exception:
            return
        if self._command is not None:
            try:
                self._command()
            except Exception:
                pass

    def configure(self, cnf=None, **kw):
        if not getattr(self, "_ready", False):
            return super().configure(cnf, **kw)
        if isinstance(cnf, dict):
            kw = {**cnf, **kw}
        elif cnf is not None:
            return super().configure(cnf)
        dirty = False
        if "state" in kw:
            self._state = kw.pop("state")
            super().configure(cursor="hand2" if str(self._state) != tk.DISABLED else "arrow")
            dirty = True
        if "text" in kw:
            self._text = str(kw.pop("text"))
            self._resize()
            dirty = True
        for key in ("bg", "background"):
            if key in kw:
                super().configure(bg=kw.pop(key))
                dirty = True
        if "cursor" in kw:
            super().configure(cursor=kw.pop("cursor"))
        if dirty:
            self._draw()
        if kw:
            return super().configure(**kw)

    config = configure

    def cget(self, key):
        if key == "state":
            return self._state
        return super().cget(key)


def _button_style(variant: str, theme) -> dict:
    styles = {
        "primary": {"bg": Colors.PRIMARY, "fg": Colors.FG_HEADER, "hover": Colors.PRIMARY_HOVER,
                    "border": Colors.PRIMARY},
        "secondary": {"bg": Colors.BG_CARD, "fg": Colors.TEXT_PRIMARY, "hover": Colors.BG_SUBTLE,
                      "border": Colors.BORDER_STRONG},
        "ghost": {"bg": None, "fg": Colors.TEXT_SECONDARY, "hover": Colors.BG_SUBTLE,
                  "border": None},
        "ghost_primary": {"bg": None, "fg": Colors.PRIMARY_SOFT_FG, "hover": Colors.PRIMARY_SOFT,
                          "border": None},
        "soft": {"bg": Colors.PRIMARY_SOFT, "fg": Colors.PRIMARY_SOFT_FG,
                 "hover": Colors.PRIMARY_SOFT_BORDER, "border": Colors.PRIMARY_SOFT_BORDER},
        "success": {"bg": Colors.SUCCESS, "fg": Colors.FG_HEADER, "hover": theme.darken(Colors.SUCCESS),
                    "border": Colors.SUCCESS},
        "danger": {"bg": Colors.DANGER, "fg": Colors.FG_HEADER, "hover": theme.darken(Colors.DANGER),
                   "border": Colors.DANGER},
    }
    return dict(styles.get(variant, styles["secondary"]))


class FlatButton(tk.Canvas):
    """圆角胶囊按钮；支持悬停 / 聚焦 / 禁用态与动态换文案、换样式。"""

    def __init__(self, parent, theme, text: str = "", command=None, variant: str = "secondary",
                 *, padx: int = 12, pady: int = 6, font_key: str = "small_bold",
                 bg: str | None = None):
        self.theme = theme
        self._variant = variant
        self._bg_override = bg
        self._parent_bg = bg or parent_bg(parent)
        self._style = _button_style(variant, theme)
        self._enabled = True
        self._hover = False
        self._hover_t = 0.0            # 悬停颜色过渡进度 0..1（平滑变色）
        self._hover_tween = None
        self._pressed = False
        self._pressed_t = 0.0          # 按下加深进度 0..1（<100ms 反馈，不位移）
        self._pressed_tween = None
        self._focused = False
        self._command = command
        self._text = text or ""
        self._font_key = font_key
        self._padx = padx
        self._pady = pady
        self._font = tkfont.Font(font=theme.fonts.get(font_key, theme.fonts["body"]))
        super().__init__(parent, bg=self._parent_bg, bd=0, highlightthickness=0,
                         width=1, height=1, cursor="hand2", takefocus=1)
        self._measure()
        self._draw()
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Return>", self._on_click)
        self.bind("<space>", self._on_click)
        self.bind("<FocusIn>", self._on_focus_in)
        self.bind("<FocusOut>", self._on_focus_out)

    # ── 尺寸与绘制 ──────────────────────────────────────────────
    def _measure(self) -> None:
        px = self.theme.px
        self._text_w = self._font.measure(self._text) if self._text else 0
        has_border = bool(self._style.get("border")) and self._variant not in ("ghost", "ghost_primary")
        self._has_border = has_border
        w = self._text_w + 2 * px(self._padx) + (2 if has_border else 0)
        h = max(px(30), self._font.metrics("linespace") + 2 * px(self._pady) + (2 if has_border else 0))
        self._btn_w = max(1, w)
        self._btn_h = max(1, h)
        self.configure(width=self._btn_w, height=self._btn_h)

    def _resolve_bg(self, style) -> str:
        return style.get("bg") or self._bg_override or self._parent_bg

    def _draw(self) -> None:
        self.delete("all")
        w, h = self._btn_w, self._btn_h
        px = self.theme.px
        style = self._style
        r = min(h / 2.0, px(15))
        disabled = not self._enabled
        if disabled:
            fill = Colors.DISABLED_BG
            fg = Colors.DISABLED_FG
            outline = ""
        else:
            # 悬停底色按 _hover_t 平滑过渡（约 100ms），避免瞬间跳变
            base = self._resolve_bg(style)
            t = min(1.0, max(0.0, self._hover_t))
            fill = mix_color(base, style["hover"], t)
            pt = min(1.0, max(0.0, self._pressed_t))
            if pt > 0.0:
                # 按下：颜色加深（稳定交互态，不改布局边界）
                fill = mix_color(fill, self.theme.darken(fill, 0.86), pt)
            fg = style["fg"]
            outline = style.get("border") or ""
            # ghost 静止时不画底（画布底色与父级一致，过渡期用插值色）
            if self._variant in ("ghost", "ghost_primary"):
                outline = ""
                if t <= 0.01:
                    fill = ""
        if fill or outline:
            draw_round_rect(self, 0.5, 0.5, w - 0.5, h - 0.5, r,
                            fill=fill, outline=outline or "",
                            width=1 if outline else 0)
        if self._focused and not disabled:
            ring = Colors.GOLD_BRIGHT if self._variant in ("primary", "success", "danger") \
                else Colors.PRIMARY_SOFT_BORDER
            draw_round_rect(self, 1.0, 1.0, w - 1.0, h - 1.0, max(1.0, r - 1),
                            fill="", outline=ring, width=2)
        if self._text:
            self.create_text(w / 2.0, h / 2.0, text=self._text, font=self._font,
                             fill=fg, anchor="center")

    # ── 事件 ────────────────────────────────────────────────────
    @property
    def enabled(self) -> bool:
        return self._enabled

    def _on_enter(self, _event=None) -> None:
        if self._enabled:
            self._hover = True
            self._start_hover_tween(1.0)

    def _on_leave(self, _event=None) -> None:
        self._hover = False
        self._start_hover_tween(0.0)

    def _on_press(self, _event=None) -> None:
        if self._enabled:
            self._pressed = True
            self._start_pressed_tween(1.0)
            self._on_click()

    def _on_release(self, _event=None) -> None:
        if self._pressed:
            self._pressed = False
            self._start_pressed_tween(0.0)

    def _start_pressed_tween(self, target: float) -> None:
        if self._pressed_tween is not None:
            try:
                self._pressed_tween.cancel()
            except Exception:
                pass
            self._pressed_tween = None
        start = self._pressed_t
        if abs(start - target) < 0.01 or not Motion.enabled():
            self._pressed_t = target
            self._pressed_tween = None
            self._draw()
            return

        def apply(t: float) -> None:
            self._pressed_t = start + (target - start) * t
            self._draw()

        def done() -> None:
            self._pressed_t = target
            self._pressed_tween = None
            self._draw()

        self._pressed_tween = tween(
            self, Primitives.DUR_PRESS, apply,
            easing=Primitives.EASE_IN_OUT, on_done=done,
        )

    def _start_hover_tween(self, target: float) -> None:
        """把悬停进度平滑推向 target（约 100ms），避免底色瞬间跳变。"""
        if self._hover_tween is not None:
            try:
                self._hover_tween.cancel()
            except Exception:
                pass
            self._hover_tween = None
        start = self._hover_t
        if abs(start - target) < 0.01:
            self._hover_t = target
            self._draw()
            return
        try:
            def apply(t: float) -> None:
                self._hover_t = start + (target - start) * t
                self._draw()

            def done() -> None:
                self._hover_t = target
                self._hover_tween = None
                self._draw()

            self._hover_tween = tween(
                self, 0.10, apply, easing="ease_out", on_done=done,
            )
        except Exception:
            self._hover_t = target
            self._hover_tween = None
            self._draw()

    def _on_click(self, _event=None):
        if self._enabled and self._command is not None:
            self._command()

    def _on_focus_in(self, _event=None) -> None:
        self._focused = True
        self._draw()

    def _on_focus_out(self, _event=None) -> None:
        self._focused = False
        self._draw()

    def set_enabled(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == self._enabled:
            return
        self._enabled = enabled
        if not enabled:
            self._hover = False
            self._focused = False
        self.configure(cursor="hand2" if enabled else "arrow")
        self._draw()

    def set_text(self, text: str) -> None:
        text = text or ""
        if text == self._text:
            return
        self._text = text
        self._measure()
        self._draw()

    def set_command(self, command) -> None:
        self._command = command

    def set_variant(self, variant: str, bg: str | None = None) -> None:
        self._variant = variant
        if bg is not None:
            self._bg_override = bg
            self._parent_bg = bg
        self._style = _button_style(variant, self.theme)
        self._measure()
        self._draw()

    def set_bg(self, bg: str) -> None:
        """用于透明（ghost）按钮放置在不同底色的容器上。"""
        self._parent_bg = bg
        self._bg_override = bg
        try:
            super().configure(bg=bg)
        except Exception:
            pass
        self._draw()

    def configure(self, cnf=None, **kw):
        # 兼容极少数把 FlatButton 当 Frame 改背景的旧调用
        if isinstance(cnf, dict) and ("bg" in cnf or "background" in cnf) and not kw:
            kw = dict(cnf)
            cnf = None
        if "bg" in kw or "background" in kw:
            bg = kw.pop("bg", None) or kw.pop("background", None)
            if bg:
                self.set_bg(bg)
        if cnf is not None or kw:
            return super().configure(cnf, **kw)

    config = configure


class SegmentedControl(tk.Canvas):
    """胶囊分段控件：浅色轨道 + 白色滑块，点击 / 键盘可选。"""

    def __init__(self, parent, theme, items, command=None, *, bg: str | None = None):
        self.theme = theme
        self._command = command
        self._order = [k for k, _ in items]
        self._labels = {k: str(v) for k, v in items}
        self._selected = items[0][0] if items else None
        self._font = tkfont.Font(font=theme.fonts["small"])
        self._font_bold = tkfont.Font(font=theme.fonts["small_bold"])
        self._pad_x = theme.px(13)
        self._track_h = theme.px(Components.SEGMENT_H)
        self._tab_spans: list[tuple[str, int, int]] = []
        self._total_w = 1
        super().__init__(parent, bg=bg or parent_bg(parent), bd=0, highlightthickness=0,
                         width=1, height=self._track_h, cursor="hand2")
        self.bind("<Button-1>", self._on_click)
        self._layout()

    def _layout(self) -> None:
        px = self.theme.px
        self._tab_widths: dict[str, int] = {}
        total = 2 * px(Components.SEGMENT_PAD)
        for key in self._order:
            text = self._labels.get(key, "")
            w = max(self._font.measure(text), self._font_bold.measure(text)) + 2 * self._pad_x
            self._tab_widths[key] = max(px(36), w)
            total += self._tab_widths[key]
        self._total_w = max(1, total)
        self.configure(width=self._total_w, height=self._track_h)
        self._draw()

    def _draw(self, *, live: bool = False) -> None:
        """重绘轨道 + 滑块（滑块几何由 _pill_x/_pill_w 驱动，动画逐帧更新）。

        ``live=True`` 用于动画中间帧：走矢量圆角（约 0.2ms/帧）；静止帧走
        4× 超采样贴图（约 16ms/帧）。分段滑块每帧宽度都在变，AA 贴图每帧
        都是缓存未命中 —— 动画里逐帧重渲染会把 200ms 的滑动拖成平均
        40ms/帧（最长近 90ms）的卡顿，因此只在静止态用 AA 贴图。
        """
        shapes.aa_clear(self)
        px = self.theme.px
        h = self._track_h
        w = self._total_w
        seg_pad = px(Components.SEGMENT_PAD)
        if live:
            draw_round_rect(self, 0.5, 0.5, w - 0.5, h - 0.5, h / 2.0,
                            fill=Colors.FIELD_BG)
        else:
            shapes.draw_pill(self, 0, 0, w, h, fill=Colors.FIELD_BG,
                             bg=str(self.cget("bg")))
        # 分段跨度（布局期算好，绘制只读）
        x = seg_pad
        self._tab_spans = []
        for key in self._order:
            tw = self._tab_widths.get(key, px(40))
            self._tab_spans.append((key, x, x + tw))
            x += tw
        # 白色滑块（静止态超采样抗锯齿；动画期用矢量圆角）
        pill_x = getattr(self, "_pill_x", None)
        pill_w = getattr(self, "_pill_w", None)
        if pill_x is None or pill_w is None:
            span = self._span_of(self._selected)
            if span is not None:
                _, x1, x2 = span
                pill_x, pill_w = x1 + 1, (x2 - x1) - 2
            else:
                pill_x, pill_w = 0, 0
            self._pill_x, self._pill_w = pill_x, pill_w
        if pill_w > 0:
            pill_h = h - 2 * seg_pad
            if live:
                draw_round_rect(self, pill_x + 0.5, seg_pad + 0.5,
                                pill_x + pill_w - 0.5, seg_pad + pill_h - 0.5,
                                pill_h / 2.0, fill=Colors.BG_CARD,
                                outline=Colors.BORDER, width=1)
            else:
                shapes.draw_pill(self, pill_x, seg_pad, pill_w, pill_h,
                                 fill=Colors.BG_CARD, bg=Colors.FIELD_BG)
                # 细描边：叠加一层同几何描边环
                shapes.draw_rring(self, pill_x, seg_pad, pill_w, pill_h,
                                  pill_h / 2.0, thickness=1,
                                  fill=Colors.BORDER, bg=Colors.FIELD_BG)
        for key, x1, x2 in self._tab_spans:
            selected = key == self._selected
            fg = Colors.TEXT_PRIMARY if selected else Colors.TEXT_SECONDARY
            font = self._font_bold if selected else self._font
            self.create_text((x1 + x2) / 2.0, h / 2.0,
                             text=self._labels.get(key, ""),
                             font=font, fill=fg, anchor="center")

    def _span_of(self, key):
        if key is None:
            return None
        for k, x1, x2 in self._tab_spans:
            if k == key:
                return k, x1, x2
        return None

    def _on_click(self, event) -> None:
        x = int(getattr(event, "x", 0))
        for key, x1, x2 in self._tab_spans:
            if x1 <= x < x2:
                self._on_click_key(key)
                return

    def _on_click_key(self, key: str) -> None:
        if key == self._selected:
            return
        self.set_selected(key)
        if self._command:
            self._command(key)

    @property
    def selected(self) -> str | None:
        return self._selected

    def set_selected(self, key: str) -> None:
        if key not in self._labels or key == self._selected:
            if key in self._labels:
                self._selected = key
            return
        # 快速连点：取消进行中的滑动，直接以新目标重开（可中断，终态显式）
        if getattr(self, "_seg_tween", None) is not None:
            try:
                self._seg_tween.cancel()
            except Exception:
                pass
            self._seg_tween = None
        old_span = self._span_of(self._selected)
        self._selected = key
        new_span = self._span_of(key)
        if old_span is None or new_span is None:
            self._pill_x = self._pill_w = None
            self._draw()
            return
        x0 = old_span[1] + 1
        w0 = (old_span[2] - old_span[1]) - 2
        x1 = new_span[1] + 1
        w1 = (new_span[2] - new_span[1]) - 2
        def apply(t: float) -> None:
            self._pill_x = x0 + (x1 - x0) * t
            self._pill_w = w0 + (w1 - w0) * t
            self._draw(live=True)

        def done() -> None:
            self._pill_x, self._pill_w = float(x1), float(w1)
            self._seg_tween = None
            self._draw()

        self._pill_x, self._pill_w = float(x0), float(w0)
        if Motion.enabled():
            self._seg_tween = tween(
                self, Primitives.DUR_SEGMENT, apply,
                easing=Primitives.EASE_OUT, on_done=done,
            )
        else:
            done()

    def set_labels(self, mapping: dict[str, str]) -> None:
        changed = False
        for key, text in mapping.items():
            if key in self._labels and self._labels[key] != str(text):
                self._labels[key] = str(text)
                changed = True
        if changed:
            self._layout()


def make_step_badge(parent, theme, number: int, *, active: bool = True) -> tk.Canvas:
    size = theme.px(26)
    bg = parent_bg(parent)
    canvas = tk.Canvas(parent, width=size, height=size, bg=bg,
                       highlightthickness=0, bd=0)
    if active:
        shapes.draw_circle(canvas, size / 2.0, size / 2.0, size,
                           fill=Colors.PRIMARY, bg=bg)
        canvas.create_text(size / 2, size / 2, text=str(number),
                           fill=Colors.FG_ON_ACCENT, font=theme.fonts["small_bold"])
    else:
        shapes.draw_circle(canvas, size / 2.0, size / 2.0, size,
                           fill=Colors.BG_SUBTLE, bg=bg)
        canvas.create_text(size / 2, size / 2, text=str(number),
                           fill=Colors.TEXT_MUTED, font=theme.fonts["small_bold"])
    return canvas


def make_pill(parent, theme, text: str = "", *, bg: str = Colors.PRIMARY_SOFT,
              fg: str = Colors.PRIMARY_SOFT_FG, textvariable=None,
              font_key: str = "small_bold", padx: int = 8, pady: int = 3):
    return Pill(parent, theme, text, textvariable=textvariable, bg=bg, fg=fg,
                font_key=font_key, padx=padx, pady=pady)


def make_kbd(parent, theme, text: str):
    return Pill(parent, theme, text, bg=Colors.BG_SUBTLE, fg=Colors.TEXT_SECONDARY,
                font_key="small_bold", padx=9, pady=4)
