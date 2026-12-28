# -*- coding: utf-8 -*-
"""自绘弹出菜单（StyledMenu）与只读下拉选择器（DropDown）。"""

from __future__ import annotations

import sys
import tkinter as tk
import tkinter.font as tkfont

from ...config import Colors, Components, Motion, Primitives
from .. import shapes
from ..animation import mix_color, tween
from ._base import draw_icon, draw_round_rect, parent_bg

# Windows 透明色键（弹层圆角抠图用）；此处为技术色值，不参与主题配色。
_TRANSPARENT_KEY = "#FE00FE"

class StyledMenu(tk.Toplevel):
    """主题化弹出菜单：替代系统原生 tk.Menu 的老式外观。

    仅实现本项目需要的子集：``add_command`` / ``add_separator`` /
    ``add_section`` / ``delete`` / ``entryconfigure`` / ``show``。
    使用矩形取色与 hover 反馈，风格与 v4 卡片一致；支持方向键与 Esc。

    注意：弹层**不调用 grab_set**。Tk grab 会在系统层面捕获鼠标，导致弹层
    打开期间点击窗口标题栏（最小化 / 最大化 / 关闭）被吞掉。改为应用级
    ``bind_all("<Button-1>")`` 判断点击是否在菜单外，「点外部关闭」不再
    劫持窗口按钮；宿主窗口移动 / 缩放 / 最小化时自动收起弹层。
    """

    # 当前正在显示的弹层（同一时刻最多一个）
    _active: "StyledMenu | None" = None

    def __init__(self, master, theme, *, min_width: int = 190,
                 max_height: int | None = None, checked: str | None = None):
        super().__init__(master)
        self.theme = theme
        self._items: list[dict] = []
        self._rows: list[tk.Frame | None] = []
        self._selected = -1
        self._min_width = theme.px(min_width)
        self._visible = False
        self._ignore_global_click = False
        self._prev_focus = None
        self._host_top = None
        self._host_geom: tuple[int, int, int, int] | None = None
        # ── 以下为可选能力（默认关闭，普通菜单渲染路径与原先完全一致）──
        # max_height：弹层内容限高（像素），超出部分滚动查看；
        # checked：常驻选中标记的选项文案（✓ + PRIMARY_SOFT 行底）。
        self._max_height = int(max_height) if max_height else None
        self._checked_label = checked
        self._view_canvas: tk.Canvas | None = None   # 限高时的滚动视口
        self._rows_host: tk.Frame | None = None      # 行容器（位于视口内）
        self._rows_win = None
        self.withdraw()
        self.overrideredirect(True)
        # 圆角弹层：Windows 下用透明色抠出圆角；其它平台退回细边框方块
        self._menu_pad = theme.px(6)
        self._key_color = _TRANSPARENT_KEY
        self._transparent = False
        self.configure(bg=Colors.BORDER)
        if sys.platform == "win32":
            try:
                self.configure(bg=self._key_color)
                self.attributes("-transparentcolor", self._key_color)
                self._transparent = True
            except Exception:
                self.configure(bg=Colors.BORDER)
                self._transparent = False
        canvas_bg = self._key_color if self._transparent else Colors.BORDER
        self._canvas = tk.Canvas(self, bg=canvas_bg, bd=0, highlightthickness=0,
                                 width=1, height=1)
        self._canvas.pack(fill=tk.BOTH, expand=True)
        self.body = tk.Frame(self._canvas, bg=Colors.BG_CARD, bd=0,
                             highlightthickness=0)
        self._body_win = self._canvas.create_window(
            0, 0, window=self.body, anchor="nw")
        self._menu_shape: tuple[int, int] | None = None

        self.bind("<Escape>", lambda _e: self.hide())
        self.bind("<Up>", lambda _e: self._move(-1))
        self.bind("<Down>", lambda _e: self._move(1))
        self.bind("<Return>", lambda _e: self._activate())
        self.bind("<ButtonPress>", self._on_press)

        # 外点关闭：全局监听 Tk 内任意点击（不抓取鼠标，不影响系统标题栏）
        self._ensure_global_click(master)
        # 宿主窗口移动 / 缩放 / 最小化时收起弹层，避免残留在屏幕最上层。
        # 监听只挂在宿主上一次性分发到当前活动菜单，避免每个菜单实例各绑一份
        # 导致销毁后回调与对象无法释放。
        try:
            # 宿主是 master 所在的顶层窗口（Toplevel.winfo_toplevel 会返回自身）
            top = master.winfo_toplevel()
            self._host_top = top
            StyledMenu._ensure_host_watch(top)
        except Exception:
            self._host_top = None

    @staticmethod
    def _ensure_host_watch(top) -> None:
        try:
            if getattr(top, "_styled_menu_host_bound", False):
                return
            top.bind("<Configure>", StyledMenu._dispatch_host_changed, add="+")
            top.bind("<Unmap>", StyledMenu._dispatch_host_changed, add="+")
            top._styled_menu_host_bound = True
        except Exception:
            pass

    @staticmethod
    def _dispatch_host_changed(event) -> None:
        menu = StyledMenu._active
        if menu is None or not getattr(menu, "_visible", False):
            return
        try:
            menu._on_host_changed(event)
        except Exception:
            pass

    @classmethod
    def dismiss_active(cls) -> bool:
        """收起当前打开的弹层；返回是否确实有关闭动作（供 Esc 优先关闭菜单）。"""
        menu = cls._active
        if menu is not None and getattr(menu, "_visible", False):
            try:
                menu.hide()
            except Exception:
                cls._active = None
            return True
        return False

    @staticmethod
    def _ensure_global_click(master) -> None:
        """每个 Tk 解释器只挂一次全局点击监听（避免多菜单 / DPI 重建重复叠加）。

        守卫 key 必须是**解释器身份**（``master._root()``）而不是
        ``winfo_toplevel()``：``bind_all`` 挂的是应用级 ``all`` 标签，而对话框
        （Toplevel）里的 DropDown 会以自己的 toplevel 为 key 再注册一次 ——
        同一次点击里两个 handler 依次消费 ``_ignore_global_click``，
        第二个直接把刚打开的弹层关掉，整会话所有下拉/菜单都点不开。
        """
        try:
            root = master._root()
        except Exception:
            root = master
        try:
            if getattr(root, "_styled_menu_global_bound", False):
                return
            root.bind_all("<Button-1>", StyledMenu._dispatch_global_click, add="+")
            root._styled_menu_global_bound = True
        except Exception:
            pass

    @staticmethod
    def _dispatch_global_click(event) -> None:
        menu = StyledMenu._active
        if menu is None or not getattr(menu, "_visible", False):
            return
        try:
            menu._on_global_click(event)
        except Exception:
            pass

    # ── 兼容 tk.Menu 的填充接口 ─────────────────────────────────
    def add_command(self, *, label: str, command=None, state=tk.NORMAL) -> None:
        self._items.append({"type": "cmd", "label": label,
                            "command": command, "state": state})

    def add_separator(self) -> None:
        self._items.append({"type": "sep"})

    def add_section(self, text: str) -> None:
        self._items.append({"type": "section", "label": text})

    def delete(self, first, last=None) -> None:
        if first == 0 and (last is None or last == tk.END):
            self._items.clear()
        else:
            end = len(self._items) if last in (None, tk.END) else int(last) + 1
            self._items[int(first):end] = []

    def entryconfigure(self, index, *, state=None) -> None:
        try:
            item = self._items[int(index)]
        except (IndexError, ValueError, TypeError):
            return
        if state is not None:
            item["state"] = state
        if self._visible:
            self._render()
            self.update_idletasks()
            if self._max_height:
                self._sync_viewport()
                self.update_idletasks()
            w, h = self._measure()
            self._shape_menu(w, h)

    # ── 渲染 ────────────────────────────────────────────────────
    def _shape_menu(self, w: int, h: int) -> None:
        """调整弹层尺寸并绘制圆角底板（body 内缩于圆角内部）。"""
        pad = self._menu_pad
        self._menu_shape = (w, h)
        try:
            self._canvas.configure(width=w, height=h)
            self._canvas.delete("card")
            # 底部微阴影 + 圆角白底
            draw_round_rect(self._canvas, 2, 3, w - 2, h - 1, self.theme.px(11),
                            fill=Colors.SHADOW, tags=("card",))
            draw_round_rect(self._canvas, 1, 1, w - 1, h - 3, self.theme.px(11),
                            fill=Colors.BG_CARD, outline=Colors.BORDER, width=1,
                            tags=("card",))
            self._canvas.coords(self._body_win, pad, pad)
            self._canvas.itemconfigure(self._body_win, width=max(1, w - 2 * pad),
                                       height=max(1, h - 2 * pad))
            self._canvas.tag_raise(self._body_win)
        except Exception:
            pass

    def _render(self) -> None:
        # 限高模式：行放进 body 内的滚动视口；未限高直接 pack 进 body（原路径）
        container = self.body
        if self._max_height:
            self._ensure_viewport()
            container = self._rows_host
        for child in list(container.winfo_children()):
            child.destroy()
        self._rows = []
        theme = self.theme
        checked = self._checked_label
        for item in self._items:
            if item["type"] == "sep":
                line = tk.Frame(container, bg=Colors.BORDER_LIGHT, height=1,
                                bd=0, highlightthickness=0)
                line.pack(fill=tk.X, padx=theme.px(8), pady=theme.px(4))
                self._rows.append(None)
                continue
            if item["type"] == "section":
                tk.Label(
                    container, text=item["label"], font=theme.fonts["tiny"],
                    fg=Colors.TEXT_FAINT, bg=Colors.BG_CARD, anchor=tk.W,
                ).pack(fill=tk.X, padx=theme.px(14), pady=(theme.px(8), theme.px(2)))
                self._rows.append(None)
                continue
            enabled = item.get("state", tk.NORMAL) != tk.DISABLED
            # 选中态常驻标记：PRIMARY_SOFT 行底 + PRIMARY 墨绿 ✓ 前缀
            is_checked = (checked is not None and enabled
                          and item["label"] == checked)
            row_bg = Colors.PRIMARY_SOFT if is_checked else Colors.BG_CARD
            row = tk.Frame(container, bg=row_bg, bd=0, highlightthickness=0,
                           cursor="hand2" if enabled else "arrow")
            row.pack(fill=tk.X, padx=theme.px(4), pady=theme.px(1))
            if is_checked:
                row._drop_checked = True   # 悬停不覆盖选中底
                tk.Label(
                    row, text="✓", font=theme.fonts["small"],
                    fg=Colors.PRIMARY, bg=row_bg, anchor=tk.W,
                ).pack(side=tk.LEFT, padx=(theme.px(10), 0), pady=theme.px(7))
            fg = Colors.TEXT_PRIMARY if enabled else Colors.DISABLED_FG
            lbl = tk.Label(
                row, text=item["label"], font=theme.fonts["small"],
                fg=fg, bg=row_bg, anchor=tk.W, justify=tk.LEFT,
            )
            lbl.pack(fill=tk.X,
                     padx=(theme.px(4) if is_checked else theme.px(10), theme.px(10)),
                     pady=theme.px(7))
            self._rows.append(row)
            if not enabled:
                continue
            for w in (row, lbl):
                w.bind("<Button-1>", lambda _e, i=item: self._run(i))
                w.bind("<Enter>", lambda _e, r=row: self._highlight(r))
                w.bind("<Leave>", lambda _e, r=row: self._unhighlight(r))
        self._selected = -1
        if self._max_height:
            self._bind_wheel_recursive()

    # ── 限高滚动视口（opt-in，max_height=None 时完全不启用）────────
    def _ensure_viewport(self) -> None:
        """在 body 内建 Canvas + 行容器（ScrollFrame 同构的最小版）。"""
        if self._view_canvas is not None:
            return
        self._view_canvas = tk.Canvas(
            self.body, bg=Colors.BG_CARD, bd=0, highlightthickness=0,
            width=1, height=1,
        )
        self._view_canvas.pack(fill=tk.BOTH, expand=True)
        self._rows_host = tk.Frame(
            self._view_canvas, bg=Colors.BG_CARD, bd=0, highlightthickness=0,
        )
        self._rows_win = self._view_canvas.create_window(
            (0, 0), window=self._rows_host, anchor="nw")
        self._view_canvas.bind("<Configure>", self._on_view_configure)

    def _on_view_configure(self, event) -> None:
        """视口尺寸变化时同步行容器宽度与 scrollregion。"""
        if self._rows_host is None:
            return
        try:
            w = max(1, int(event.width))
            vis = max(1, int(event.height))
            req = int(self._rows_host.winfo_reqheight())
            self._view_canvas.itemconfigure(self._rows_win, width=w,
                                            height=max(1, req))
            self._view_canvas.configure(
                scrollregion=(0, 0, w, max(req, vis)))
        except Exception:
            pass

    def _sync_viewport(self) -> None:
        """按内容与限高设置视口高度（show / entryconfigure 渲染后调用）。"""
        if not self._max_height or self._view_canvas is None \
                or self._rows_host is None:
            return
        try:
            self.update_idletasks()
            cw = int(self._rows_host.winfo_reqwidth())
            ch = int(self._rows_host.winfo_reqheight())
            vis = min(ch, self._max_height)
            w = max(1, cw)
            self._view_canvas.configure(width=w, height=max(1, vis))
            self._view_canvas.itemconfigure(self._rows_win, width=w,
                                            height=max(1, ch))
            self._view_canvas.configure(scrollregion=(0, 0, w, max(1, ch)))
        except Exception:
            pass

    def _bind_wheel_recursive(self) -> None:
        """把滚轮绑到弹层子控件 + 自身（Windows 滚轮不冒泡）。

        长寿命控件（Toplevel / 画布 / 行容器）只绑**一次**：每次打开都
        ``add="+"`` 会让 handler 随打开次数线性叠加，一旦某个事件目标没有
        自己的绑定，滚轮就会 N 倍速。行控件每次渲染都重建，天然无叠加。
        ``on_wheel`` 运行时才取 ``self._view_canvas``，首个闭包可安全复用。
        """
        if self._view_canvas is None:
            return

        def on_wheel(event):
            try:
                view = getattr(self, "_view_canvas", None)
                if view is None:
                    return "break"
                steps = int(-event.delta / 120) or (
                    -1 if event.delta > 0 else 1)
                view.yview_scroll(steps, "units")
            except Exception:
                pass
            return "break"

        if not getattr(self, "_wheel_host_bound", False):
            hosts = (self, getattr(self, "_canvas", None),
                     getattr(self, "body", None), self._view_canvas,
                     getattr(self, "_rows_host", None))
            for host in hosts:
                if host is None:
                    continue
                try:
                    host.bind("<MouseWheel>", on_wheel, add="+")
                except Exception:
                    pass
            self._wheel_host_bound = True

        def walk(widget):
            for child in widget.winfo_children():
                try:
                    child.bind("<MouseWheel>", on_wheel, add="+")
                except Exception:
                    pass
                walk(child)
        rows_host = getattr(self, "_rows_host", None)
        try:
            walk(rows_host if rows_host is not None else self)
        except Exception:
            pass

    def _scroll_row_into_view(self, row) -> None:
        """把选中行滚入限高视口的可见区。"""
        if not self._max_height or self._view_canvas is None \
                or self._rows_host is None or row is None:
            return
        try:
            self.update_idletasks()
            total = int(self._rows_host.winfo_reqheight())
            if total < 1:
                return
            y = int(row.winfo_y())
            h = int(row.winfo_height())
            vis = int(self._view_canvas.winfo_height())
            frac0, frac1 = self._view_canvas.yview()
            top, bot = frac0 * total, frac1 * total
            if y < top + 1:
                self._view_canvas.yview_moveto(max(0, y) / total)
            elif y + h > bot - 1:
                self._view_canvas.yview_moveto(
                    max(0.0, (y + h - vis)) / total)
        except Exception:
            pass

    def _measure(self) -> tuple[int, int]:
        """渲染后测量弹层尺寸（限高模式从行容器取内容尺寸）。"""
        pad = self._menu_pad
        if self._max_height and self._rows_host is not None:
            cw = int(self._rows_host.winfo_reqwidth())
            ch = int(self._rows_host.winfo_reqheight())
            w = max(self._min_width, cw + 2 * pad)
            h = min(ch, self._max_height) + 2 * pad + 2
            return w, h
        w = max(self._min_width, int(self.body.winfo_reqwidth()) + 2 * pad)
        h = int(self.body.winfo_reqheight()) + 2 * pad + 2
        return w, h

    def _highlight(self, row) -> None:
        if getattr(row, "_drop_checked", False):
            return   # 选中行悬停不覆盖 PRIMARY_SOFT 底
        for child in row.winfo_children():
            try:
                child.configure(bg=Colors.BG_SUBTLE)
            except Exception:
                pass
        try:
            row.configure(bg=Colors.BG_SUBTLE)
        except Exception:
            pass

    def _unhighlight(self, row) -> None:
        if getattr(row, "_drop_checked", False):
            return
        for child in row.winfo_children():
            try:
                child.configure(bg=Colors.BG_CARD)
            except Exception:
                pass
        try:
            row.configure(bg=Colors.BG_CARD)
        except Exception:
            pass

    def _run(self, item) -> None:
        self.hide()
        cmd = item.get("command")
        if cmd:
            self.after(1, cmd)

    def _move(self, step: int) -> None:
        cmd_indices = [i for i, it in enumerate(self._items)
                       if it["type"] == "cmd" and it.get("state", tk.NORMAL) != tk.DISABLED]
        if not cmd_indices:
            return
        if self._selected not in cmd_indices:
            self._selected = cmd_indices[0]
        else:
            pos = cmd_indices.index(self._selected)
            self._selected = cmd_indices[(pos + step) % len(cmd_indices)]
        for i, row in enumerate(self._rows):
            if row is None:
                continue
            (self._highlight if i == self._selected else self._unhighlight)(row)
        # 键盘移动后把选中行滚入限高视口
        if 0 <= self._selected < len(self._rows):
            self._scroll_row_into_view(self._rows[self._selected])

    def _activate(self) -> None:
        if 0 <= self._selected < len(self._items):
            self._run(self._items[self._selected])

    def _on_press(self, event) -> None:
        # 弹层内按下不关闭；点击菜单外由 _on_global_click 处理
        if self._is_inside(getattr(event, "widget", None)):
            return
        self.hide()

    def _is_inside(self, widget) -> bool:
        """事件目标控件是否位于本弹层窗口内。"""
        w = widget
        seen = 0
        while w is not None and seen < 64:
            if w is self:
                return True
            try:
                w = w.master
            except Exception:
                break
            seen += 1
        return False

    def _on_global_click(self, event) -> None:
        """应用内任意鼠标左键按下：点在弹层外则收起。"""
        if not self._visible:
            return
        if self._ignore_global_click:
            # 打开本菜单的那一次点击本身（菜单按钮的 <Button-1> 先于全局绑定触发）
            self._ignore_global_click = False
            return
        if self._is_inside(getattr(event, "widget", None)):
            return
        self.hide()

    def _clear_ignore_click(self) -> None:
        self._ignore_global_click = False

    def _on_host_changed(self, event) -> None:
        """宿主窗口移动 / 缩放 / 最小化时收起弹层。

        Windows 上窗口激活 / 置顶等也可能派发无几何变化的 <Configure>，
        因此只有几何真的变化或窗口不再可见时才收起，避免弹层被误关。
        """
        if not self._visible:
            return
        if getattr(event, "widget", None) is not self._host_top:
            return
        top = self._host_top
        try:
            mapped = bool(top.winfo_ismapped())
            now = (top.winfo_rootx(), top.winfo_rooty(),
                   top.winfo_width(), top.winfo_height())
        except Exception:
            self.hide()
            return
        if mapped and self._host_geom is not None and now == self._host_geom:
            return
        self.hide()

    def show(self, x: int, y: int) -> None:
        if self._visible:
            self.hide()
        if StyledMenu._active is not None and StyledMenu._active is not self:
            StyledMenu._active.hide()
        self._render()
        self.update_idletasks()
        if self._max_height:
            self._sync_viewport()
            self.update_idletasks()
        w, h = self._measure()
        self._shape_menu(w, h)
        self.update_idletasks()
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        x = max(0, min(int(x), sw - w - 4))
        y = max(0, min(int(y), sh - h - 4))
        try:
            top = self._host_top
            if top is not None:
                self._host_geom = (top.winfo_rootx(), top.winfo_rooty(),
                                   top.winfo_width(), top.winfo_height())
        except Exception:
            self._host_geom = None
        self.geometry(f"{w}x{h}+{x}+{y}")
        self.deiconify()
        self.lift()
        try:
            self.attributes("-topmost", True)
        except Exception:
            pass
        self._visible = True
        StyledMenu._active = self
        # 打开时把选中项滚入视野（限高弹层；需在映射后取行坐标）
        if self._max_height and self._checked_label is not None:
            try:
                self.update_idletasks()
            except Exception:
                pass
            for i, item in enumerate(self._items):
                if item["type"] == "cmd" and item["label"] == self._checked_label:
                    if i < len(self._rows) and self._rows[i] is not None:
                        self._scroll_row_into_view(self._rows[i])
                    break
        # 记住打开前的键盘焦点，关闭时还回去（否则键盘用户关掉菜单就丢焦点）
        try:
            self._prev_focus = self._host_top.focus_get() if self._host_top else None
        except Exception:
            self._prev_focus = None
        # 让方向键 / Enter 直接作用到菜单（overrideredirect 弹层不会自动取得键盘焦点）
        try:
            self.focus_force()
        except Exception:
            pass
        # 打开菜单的这次点击会继续派发到全局 <Button-1> 监听，先忽略一次
        self._ignore_global_click = True
        try:
            self.after_idle(self._clear_ignore_click)
        except Exception:
            pass

    def tk_popup(self, x: int, y: int) -> None:
        self.show(x, y)

    def hide(self) -> None:
        if not self._visible:
            return
        self._visible = False
        self._ignore_global_click = False
        if StyledMenu._active is self:
            StyledMenu._active = None
        try:
            self.grab_release()
        except Exception:
            pass
        try:
            self.withdraw()
        except Exception:
            pass
        # 焦点还给打开菜单前的控件；没有记录或控件已销毁时退回宿主窗口本身，
        # 否则焦点会留在已 withdraw 的弹层上，键盘用户再也按不到任何东西。
        prev = getattr(self, "_prev_focus", None)
        self._prev_focus = None
        target = None
        if prev is not None:
            try:
                if prev.winfo_exists():
                    target = prev
            except Exception:
                target = None
        if target is None:
            try:
                if self._host_top is not None and self._host_top.winfo_exists():
                    target = self._host_top
            except Exception:
                target = None
        if target is not None:
            try:
                target.focus_set()
            except Exception:
                pass
            # 宿主窗口未映射 / 未激活时 focus_set 可能不生效；此时若焦点仍卡在
            # 已 withdraw 的弹层上，键盘就彻底失联，必须强制归还。
            try:
                if self.focus_get() is self:
                    target.focus_force()
            except Exception:
                pass

    def destroy(self) -> None:
        """销毁前先收起并清理活动引用，避免残留悬空的 _active。"""
        try:
            self.hide()
        except Exception:
            pass
        if StyledMenu._active is self:
            StyledMenu._active = None
        try:
            super().destroy()
        except Exception:
            pass

    def grab_release(self) -> None:
        try:
            super().grab_release()
        except Exception:
            pass


class _DropDownList(StyledMenu):
    """DropDown 专用弹层。

    完整继承 StyledMenu 已验证的机制：overrideredirect + transparentcolor
    超采样圆角底板、绝不 grab_set（保护标题栏按钮与模态对话框的 grab）、
    bind_all 点外关闭、宿主 <Configure>/<Unmap> 几何变化收起、Esc / 方向键 /
    Return、同一时刻单一 ``_active``、show() 前记 ``_prev_focus`` / hide()
    焦点归还、``_run()`` 先 hide 再异步执行命令。

    在此之上只启用 StyledMenu 的 opt-in 能力（普通菜单默认关闭、渲染路径
    不变）：``max_height`` 限高 + 滚轮滚动，``checked`` 选中态常驻标记
    （✓ + PRIMARY_SOFT 行底，悬停不覆盖）。
    """

    def __init__(self, master, theme, *, min_width: int = 190,
                 max_height: int | None = None, checked: str | None = None):
        super().__init__(master, theme, min_width=min_width,
                         max_height=max_height, checked=checked)

    def set_checked(self, label: str | None) -> None:
        """更新选中标记（DropDown 每次打开弹层前调用）。"""
        self._checked_label = None if label is None else str(label)


class DropDown(tk.Canvas):
    """只读下拉选择器：圆角字段 + 当前值 + ▾ chevron（替代 ttk.Combobox）。

    * 与 FlatButton 同一套自绘风格：悬停 / 按下经 tween 平滑变色
      （DUR_COLOR / DUR_PRESS），``Motion.enabled()`` 为 False 时直接跳终态。
    * 弹层复用 StyledMenu 机制（见 :class:`_DropDownList`），限高 + 滚轮，
      选中项带 ✓ + PRIMARY_SOFT 高亮。
    * ``textvariable`` 双向同步：外部 ``var.set``（swap 按钮、preset 复位、
      测试注入）自动刷新显示且**不触发** command；用户在弹层选中时先
      ``var.set(value)`` 再 ``command(value)``，组件内部 set 带防重入标志。
    * ``width`` 为字符宽度（与 ttk.Combobox 一致：**文字区**宽度），按当前
      字体换算成固定请求宽度，保证同列多行宽度一致；chevron 在其外侧。
    """

    def __init__(self, master, theme, *, values=None, groups=None,
                 textvariable=None, initial=None, command=None, width=None,
                 font_key: str = "body", state: str = "readonly",
                 min_popup_width=None):
        self.theme = theme
        self._command = command
        self._state = str(state)
        self._font_key = font_key
        self._min_popup_width = int(min_popup_width) if min_popup_width else None
        # groups 优先于 values（分组选项：逐组 add_section + add_command）
        if groups:
            self._groups = [(str(name), [str(v) for v in items])
                            for name, items in groups]
            self._values = [v for _g, items in self._groups for v in items]
        else:
            self._groups = None
            self._values = [str(v) for v in (values or ())]
        self._var = textvariable
        self._value = ""
        init = "" if initial is None else str(initial)
        if self._var is not None:
            if not self._var.get() and init:
                self._var.set(init)
            self._value = self._var.get()
        else:
            self._value = init
        self._font = tkfont.Font(
            font=theme.fonts.get(font_key, theme.fonts["body"]))
        px = theme.px
        self._pad_l = px(Components.DROPDOWN_PAD_X)
        self._pad_r = px(8)
        self._icon_w = px(Components.DROPDOWN_ICON)
        self._gap = px(6)
        self._radius = px(Components.DROPDOWN_RADIUS)
        self._char_w = max(1, self._font.measure("0"))
        self._box_h = max(px(Components.INPUT_H),
                          self._font.metrics("linespace") + 2 * px(8))
        self._fixed_w = self._char_w * int(width) if width else 0
        self._field_w = 1
        self._ready = False
        self._hover = False
        self._hover_t = 0.0              # 悬停颜色过渡进度 0..1
        self._hover_tween = None
        self._pressed = False
        self._pressed_t = 0.0            # 按下加深进度 0..1
        self._pressed_tween = None
        self._focused = False
        self._menu: _DropDownList | None = None
        self._setting = False            # 防重入：内部 set 期间 trace 不回灌
        self._trace_name = None
        super().__init__(master, bg=parent_bg(master), bd=0,
                         highlightthickness=0, width=1, height=1,
                         cursor="arrow" if str(state) == tk.DISABLED else "hand2",
                         takefocus=1)
        if self._var is not None:
            try:
                self._trace_name = self._var.trace_add("write",
                                                       self._on_var_write)
            except Exception:
                self._trace_name = None
        self._measure_width()
        self._ready = True
        self._draw()
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Return>", self._open)
        self.bind("<space>", self._open)
        self.bind("<FocusIn>", self._on_focus_in)
        self.bind("<FocusOut>", self._on_focus_out)

    # ── 值与变量同步 ────────────────────────────────────────────
    @property
    def _enabled(self) -> bool:
        return str(self._state) != tk.DISABLED

    def get(self) -> str:
        """当前值（与 ttk.Combobox.get() 语义一致，读 textvariable）。"""
        if self._var is not None:
            try:
                return self._var.get()
            except Exception:
                return self._value
        return self._value

    def set(self, value, notify: bool = False) -> None:
        """写入当前值；notify=True 时随后触发 command（用户选中路径）。"""
        value = "" if value is None else str(value)
        self._setting = True
        try:
            if self._var is not None:
                self._var.set(value)
            self._value = value
        finally:
            self._setting = False
        if self._ready:
            self._measure_width()
            self._draw()
        if notify and self._command is not None:
            try:
                self._command(value)
            except Exception:
                pass

    def _on_var_write(self, *_args) -> None:
        """textvariable 外部写入（swap / preset 复位 / 测试）→ 只刷新显示。

        绝不触发 command：preset 选中后把 var 复位为占位符不会形成回环。
        """
        if self._setting:
            return
        try:
            if not self.winfo_exists():
                return
        except Exception:
            return
        try:
            self._value = self._var.get()
        except Exception:
            return
        if self._ready:
            self._measure_width()
            self._draw()

    def _pick(self, value: str) -> None:
        """弹层点选：先 var.set（防重入）再 command。"""
        self.set(str(value), notify=True)

    # ── 尺寸与绘制 ──────────────────────────────────────────────
    def _measure_width(self) -> None:
        px = self.theme.px
        self._char_w = max(1, self._font.measure("0"))
        if self._fixed_w > 0:
            # ttk.Combobox width 语义：width 是**文字区**的字符宽（entry 宽），
            # chevron 与内外留白在其外侧；这样与原生下拉的截断行为一致
            w = (self._fixed_w + self._pad_l + self._gap
                 + self._icon_w + self._pad_r)
        else:
            text = self.get()
            tw = self._font.measure(text) if text else 0
            w = self._pad_l + tw + self._gap + self._icon_w + self._pad_r
        self._box_h = max(px(Components.INPUT_H),
                          self._font.metrics("linespace") + 2 * px(8))
        self._field_w = max(1, int(round(w)))
        super().configure(width=self._field_w, height=self._box_h)

    def _truncate(self, text: str, avail: int) -> str:
        """按可用宽度截断文本（超出加省略号）。"""
        if not text or avail <= 0:
            return text
        if self._font.measure(text) <= avail:
            return text
        ell = "…"
        while text and self._font.measure(text + ell) > avail:
            text = text[:-1]
        return (text + ell) if text else ""

    def _draw(self) -> None:
        shapes.aa_clear(self)
        # 像素尺寸由 _measure_width 维护（cget("width") 返回字符宽度语义）
        w = max(1, int(getattr(self, "_field_w", 1)))
        h = max(1, int(getattr(self, "_box_h", 1)))
        bg = str(tk.Canvas.cget(self, "bg"))
        disabled = not self._enabled
        if disabled:
            fill = Colors.BG_SUBTLE
            edge = Colors.BORDER
            fg = Colors.TEXT_FAINT
            icon_color = Colors.TEXT_FAINT
        else:
            t = min(1.0, max(0.0, self._hover_t))
            fill = mix_color(Colors.FIELD_BG, Colors.BG_HOVER, t)
            pt = min(1.0, max(0.0, self._pressed_t))
            if pt > 0.0:
                # 按下：颜色加深（稳定交互态，不改布局边界）
                fill = mix_color(fill, self.theme.darken(fill, 0.92), pt)
            edge = mix_color(Colors.BORDER, Colors.BORDER_STRONG, t)
            fg = Colors.TEXT_PRIMARY
            icon_color = Colors.TEXT_SECONDARY
        r = min(self._radius, (h - 2) / 2.0, (w - 2) / 2.0)
        # 描边与填充分两层叠绘（与 CheckBox 同一模式，边缘超采样抗锯齿）
        if w >= 4 and h >= 4:
            shapes.draw_rring(self, 1, 1, w - 2, h - 2, r,
                              thickness=1, fill=edge, bg=bg)
            shapes.draw_rrect(self, 2, 2, w - 4, h - 4, max(1.0, r - 1),
                              fill=fill, bg=edge)
        # 当前值（固定宽度字段内超宽截断）
        avail = w - self._pad_l - self._gap - self._icon_w - self._pad_r
        text = self._truncate(self.get() or "", avail)
        if text:
            self.create_text(self._pad_l, h / 2.0, text=text, font=self._font,
                             fill=fg, anchor="w")
        # ▾ chevron（复用 widgets 既有图标路径）
        draw_icon(self, "chevron_down", icon_color, self._icon_w,
                  cx=w - self._pad_r - self._icon_w / 2.0, cy=h / 2.0,
                  stroke=1.6)
        # 聚焦环（与 FlatButton 一致的主色细环）
        if self._focused and not disabled and w >= 8 and h >= 8:
            off = Components.FOCUS_RING_OFFSET
            shapes.draw_rring(self, off, off, w - 2 * off, h - 2 * off,
                              max(1.0, r - off),
                              thickness=Components.FOCUS_RING_WIDTH,
                              fill=Colors.PRIMARY_SOFT_BORDER, bg=fill)

    # ── 悬停 / 按下动效 ─────────────────────────────────────────
    def _on_enter(self, _event=None) -> None:
        if self._enabled:
            self._hover = True
            self._start_hover_tween(1.0)

    def _on_leave(self, _event=None) -> None:
        self._hover = False
        self._start_hover_tween(0.0)
        if self._pressed:
            self._pressed = False
            self._start_pressed_tween(0.0)

    def _on_press(self, _event=None) -> None:
        if not self._enabled:
            return
        self._pressed = True
        self._start_pressed_tween(1.0)
        self._open()

    def _on_release(self, _event=None) -> None:
        if self._pressed:
            self._pressed = False
            self._start_pressed_tween(0.0)

    def _on_focus_in(self, _event=None) -> None:
        self._focused = True
        self._draw()

    def _on_focus_out(self, _event=None) -> None:
        self._focused = False
        self._draw()

    def _start_hover_tween(self, target: float) -> None:
        """把悬停进度平滑推向 target（DUR_COLOR，Motion 关闭时直跳终态）。"""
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

        def apply(t: float) -> None:
            self._hover_t = start + (target - start) * t
            self._draw()

        def done() -> None:
            self._hover_t = target
            self._hover_tween = None
            self._draw()

        try:
            self._hover_tween = tween(
                self, Primitives.DUR_COLOR, apply,
                easing=Primitives.EASE_OUT, on_done=done,
            )
        except Exception:
            self._hover_t = target
            self._hover_tween = None
            self._draw()

    def _start_pressed_tween(self, target: float) -> None:
        """按下加深进度（DUR_PRESS，不改布局边界）。"""
        if self._pressed_tween is not None:
            try:
                self._pressed_tween.cancel()
            except Exception:
                pass
            self._pressed_tween = None
        start = self._pressed_t
        if abs(start - target) < 0.01:
            self._pressed_t = target
            self._draw()
            return

        def apply(t: float) -> None:
            self._pressed_t = start + (target - start) * t
            self._draw()

        def done() -> None:
            self._pressed_t = target
            self._pressed_tween = None
            self._draw()

        try:
            self._pressed_tween = tween(
                self, Primitives.DUR_PRESS, apply,
                easing=Primitives.EASE_IN_OUT, on_done=done,
            )
        except Exception:
            self._pressed_t = target
            self._pressed_tween = None
            self._draw()

    # ── 弹层 ────────────────────────────────────────────────────
    def _popup_max_height(self) -> int:
        """限高：屏幕可用高 × 比例 与 12 行行高 取小（DPI 变化后重建时重算）。"""
        px = self.theme.px
        try:
            screen_h = int(self.winfo_toplevel().winfo_screenheight())
        except Exception:
            screen_h = 768
        small = tkfont.Font(font=self.theme.fonts["small"])
        row_h = small.metrics("linespace") + 2 * px(7) + 2 * px(1)
        cap = int(screen_h * Components.DROPDOWN_POPUP_SCREEN_RATIO)
        rows_cap = row_h * Components.DROPDOWN_POPUP_MAX_ROWS
        return max(row_h, min(cap, rows_cap))

    def _mk_cmd(self, value: str):
        return lambda v=value: self._pick(v)

    def _open(self, _event=None) -> None:
        """点击字段 → 弹层在字段正下方左对齐展开（再次点击收起）。"""
        if not self._enabled:
            return
        if self._menu is not None and self._menu._visible:
            self._menu.hide()
            return
        if self._menu is None:
            scale = max(0.01, float(getattr(self.theme, "scale", 1.0) or 1.0))
            field_logical = max(1, int(round(self._field_w / scale)))
            self._menu = _DropDownList(
                self, self.theme,
                min_width=max(field_logical, self._min_popup_width or 0),
                max_height=self._popup_max_height(),
            )
        # 字段宽度可能被 configure 改过：每次打开前刷新弹层最小宽度
        try:
            scale = max(0.01, float(getattr(self.theme, "scale", 1.0) or 1.0))
            self._menu._min_width = self.theme.px(
                max(1, int(round(self._field_w / scale)),
                    self._min_popup_width or 0))
        except Exception:
            pass
        self._menu.delete(0, tk.END)
        self._menu.set_checked(self.get())
        if self._groups:
            for name, items in self._groups:
                self._menu.add_section(name)
                for v in items:
                    self._menu.add_command(label=v, command=self._mk_cmd(v))
        else:
            for v in self._values:
                self._menu.add_command(label=v, command=self._mk_cmd(v))
        # 字段正下方左对齐；x/y 越界钳制由 show() 现有逻辑处理
        self._menu.show(self.winfo_rootx(),
                        self.winfo_rooty() + self.winfo_height())

    # ── configure / cget（兼容 ttk.Combobox 常用项）──────────────
    def configure(self, cnf=None, **kw):
        if not getattr(self, "_ready", False):
            return super().configure(cnf, **kw)
        if isinstance(cnf, dict):
            kw = {**cnf, **kw}
        elif cnf is not None:
            return super().configure(cnf)
        dirty = False
        if "state" in kw:
            self._state = str(kw.pop("state"))
            super().configure(
                cursor="hand2" if self._enabled else "arrow")
            dirty = True
        if "values" in kw:
            vals = kw.pop("values")
            self._groups = None
            self._values = [str(v) for v in (vals or ())]
        if "textvariable" in kw:
            if self._var is not None and self._trace_name:
                try:
                    self._var.trace_remove("write", self._trace_name)
                except Exception:
                    pass
            self._var = kw.pop("textvariable")
            self._trace_name = None
            if self._var is not None:
                try:
                    self._trace_name = self._var.trace_add(
                        "write", self._on_var_write)
                except Exception:
                    self._trace_name = None
                try:
                    self._value = self._var.get()
                except Exception:
                    pass
            dirty = True
        if "font" in kw:
            spec = kw.pop("font")
            self._font = tkfont.Font(font=spec)
            dirty = True
        if "width" in kw:
            wchars = kw.pop("width")
            self._fixed_w = (max(1, self._font.measure("0")) * int(wchars)
                             if wchars else 0)
            dirty = True
        if dirty:
            self._measure_width()
            self._draw()
        if kw:
            return super().configure(**kw)

    config = configure

    def cget(self, key):
        if key == "state":
            return self._state
        if key == "values":
            return list(self._values)
        if key == "textvariable":
            return self._var
        if key == "font":
            return self._font
        if key == "width":
            if self._fixed_w and self._char_w:
                return int(round(self._fixed_w / self._char_w))
            return 0
        return super().cget(key)

    def destroy(self) -> None:
        if self._menu is not None:
            try:
                self._menu.destroy()
            except Exception:
                pass
            self._menu = None
        if self._var is not None and self._trace_name:
            try:
                self._var.trace_remove("write", self._trace_name)
            except Exception:
                pass
            self._trace_name = None
        super().destroy()
