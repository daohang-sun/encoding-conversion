# -*- coding: utf-8 -*-
"""对话框：汇总结果、错误详情、另存为选项。"""

from __future__ import annotations

import os
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from ..config import CANDIDATE_ENCODINGS, Colors
from .animation import fade_in_window
from ..core.encodings import normalize
from .widgets import CheckBox, FlatButton, RoundedBox

_BOM_CODECS = {"utf-8", "utf-8-sig", "utf-16", "utf-16-le", "utf-16-be", "utf-32"}


def ask_yes_no(parent, title: str, message: str) -> bool:
    return bool(messagebox.askyesno(title, message, parent=parent))


def show_info(parent, title: str, message: str) -> None:
    messagebox.showinfo(title, message, parent=parent)


def show_warning(parent, title: str, message: str) -> None:
    messagebox.showwarning(title, message, parent=parent)


def show_error(parent, title: str, message: str) -> None:
    messagebox.showerror(title, message, parent=parent)


def show_text_dialog(parent, theme, title: str, message: str, details: str = "",
                     kind: str = "info") -> None:
    """单个结果汇总对话框（B-04），details 可滚动显示。"""
    win = tk.Toplevel(parent)
    win.title(title)
    win.configure(bg=Colors.BG_CARD)
    win.transient(parent)
    win.resizable(True, True)

    pad = theme.px(14)
    tk.Label(
        win,
        text=message,
        font=theme.fonts["body"],
        fg=Colors.TEXT_PRIMARY,
        bg=Colors.BG_CARD,
        justify=tk.LEFT,
        anchor=tk.W,
        wraplength=theme.px(620),
    ).pack(fill=tk.X, padx=pad, pady=(pad, theme.px(8)))

    if details:
        box = RoundedBox(win, theme, bg=Colors.FIELD_BG, border=Colors.BORDER_LIGHT,
                         radius=12, shadow=False, auto_height=True)
        box.pack(fill=tk.BOTH, expand=True, padx=pad, pady=(0, theme.px(8)))
        frame = tk.Frame(box.body, bg=Colors.FIELD_BG)
        frame.pack(fill=tk.BOTH, expand=True, padx=theme.px(6), pady=theme.px(6))
        text = tk.Text(
            frame,
            height=min(14, max(4, details.count("\n") + 1)),
            width=74,
            font=theme.fonts["mono"],
            bg=Colors.FIELD_BG,
            fg=Colors.TEXT_PRIMARY,
            relief="flat",
            borderwidth=0,
            highlightthickness=0,
            wrap=tk.NONE,
        )
        vsb = ttk.Scrollbar(frame, orient=tk.VERTICAL, command=text.yview,
                            style="Work.Vertical.TScrollbar")
        hsb = ttk.Scrollbar(frame, orient=tk.HORIZONTAL, command=text.xview,
                            style="Work.Horizontal.TScrollbar")
        text.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        text.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        frame.grid_rowconfigure(0, weight=1)
        frame.grid_columnconfigure(0, weight=1)
        text.insert("1.0", details)
        text.configure(state=tk.DISABLED)

    btn_frame = tk.Frame(win, bg=Colors.BG_CARD)
    btn_frame.pack(fill=tk.X, padx=pad, pady=(0, pad))
    ok = FlatButton(
        btn_frame, theme, "确定", win.destroy,
        variant="danger" if kind == "error" else "primary", padx=18, pady=5,
    )
    ok.pack(side=tk.RIGHT)
    if details:
        def copy_details():
            try:
                win.clipboard_clear()
                win.clipboard_append(details)
                win.update_idletasks()
            except Exception:
                pass

        FlatButton(
            btn_frame, theme, "复制详情", copy_details,
            variant="secondary", padx=10, pady=4, font_key="small",
        ).pack(side=tk.RIGHT, padx=(0, theme.px(8)))
    win.bind("<Return>", lambda e: win.destroy())
    win.bind("<Escape>", lambda e: win.destroy())
    try:
        win.update_idletasks()
        # 居中于父窗口
        px = parent.winfo_rootx() + max(0, (parent.winfo_width() - win.winfo_reqwidth()) // 2)
        py = parent.winfo_rooty() + max(0, (parent.winfo_height() - win.winfo_reqheight()) // 3)
        win.geometry(f"+{px}+{py}")
    except Exception:
        pass
    # Apple 风格弹窗入场：映射前置全透明，可见后 160ms 淡入
    try:
        win.attributes("-alpha", 0.0)
    except Exception:
        pass
    try:
        win.wait_visibility(win)
    except Exception:
        pass
    try:
        fade_in_window(parent, win)
    except Exception:
        try:
            win.attributes("-alpha", 1.0)
        except Exception:
            pass
    try:
        win.grab_set()
        win.lift()
        win.focus_force()
    except Exception:
        pass
    parent.wait_window(win)


def ask_save_options(parent, theme, default_path: str, default_codec: str = "utf-8") -> dict | None:
    """另存为选项对话框：目标路径、目标编码、BOM、换行、备份。"""
    win = tk.Toplevel(parent)
    win.title("另存为（转码保存）")
    win.configure(bg=Colors.BG_CARD)
    win.transient(parent)
    win.resizable(False, False)

    path_var = tk.StringVar(value=default_path)
    codec_var = tk.StringVar(value=default_codec)
    bom_var = tk.BooleanVar(value=default_codec == "utf-8-sig")
    newline_label = tk.StringVar(value="保持原样")
    backup_var = tk.BooleanVar(value=True)
    result: dict = {}

    body = tk.Frame(win, bg=Colors.BG_CARD)
    body.pack(fill=tk.BOTH, expand=True, padx=theme.px(16), pady=theme.px(14))

    def row_label(text, row):
        tk.Label(
            body, text=text, font=theme.fonts["body"],
            fg=Colors.TEXT_PRIMARY, bg=Colors.BG_CARD, anchor=tk.W,
        ).grid(row=row, column=0, sticky="w", pady=theme.px(5), padx=(0, theme.px(10)))

    row_label("目标路径", 0)
    path_entry = tk.Entry(
        body, textvariable=path_var, font=theme.fonts["body"], width=48,
        relief="flat", highlightthickness=1, highlightbackground=Colors.BORDER,
        highlightcolor=Colors.PRIMARY, bg=Colors.FIELD_BG, fg=Colors.TEXT_PRIMARY,
        insertbackground=Colors.TEXT_PRIMARY, bd=0,
    )
    path_entry.grid(row=0, column=1, sticky="ew", pady=theme.px(5), ipady=theme.px(4))

    def browse():
        directory = os.path.dirname(path_var.get()) or None
        initial = os.path.basename(path_var.get()) or None
        chosen = filedialog.asksaveasfilename(
            parent=win, title="选择保存位置", initialdir=directory, initialfile=initial,
        )
        if chosen:
            path_var.set(chosen)

    FlatButton(
        body, theme, "浏览…", browse, variant="primary", padx=10, pady=4,
    ).grid(row=0, column=2, padx=(theme.px(6), 0), pady=theme.px(5))

    row_label("目标编码", 1)
    codec_combo = ttk.Combobox(
        body, textvariable=codec_var, values=CANDIDATE_ENCODINGS,
        state="readonly", width=24, font=theme.fonts["body"],
    )
    codec_combo.grid(row=1, column=1, sticky="w", pady=theme.px(5))

    row_label("换行策略", 2)
    nl_combo = ttk.Combobox(
        body, textvariable=newline_label, values=["保持原样", "LF", "CRLF"],
        state="readonly", width=24, font=theme.fonts["body"],
    )
    nl_combo.grid(row=2, column=1, sticky="w", pady=theme.px(5))

    row_label("选项", 3)
    opt_frame = tk.Frame(body, bg=Colors.BG_CARD)
    opt_frame.grid(row=3, column=1, columnspan=2, sticky="w", pady=theme.px(5))
    bom_cb = CheckBox(
        opt_frame, theme, text="写入 BOM", variable=bom_var, bg=Colors.BG_CARD,
        font_key="body",
    )
    bom_cb.pack(side=tk.LEFT, padx=(0, theme.px(14)))
    CheckBox(
        opt_frame, theme, text="保存前备份原文件（.bak）", variable=backup_var,
        bg=Colors.BG_CARD, font_key="body",
    ).pack(side=tk.LEFT)

    bom_note_var = tk.StringVar(value="")
    tk.Label(
        body, textvariable=bom_note_var, font=theme.fonts["small"],
        fg=Colors.TEXT_SECONDARY, bg=Colors.BG_CARD, anchor=tk.W,
    ).grid(row=4, column=1, columnspan=2, sticky="w", pady=(0, theme.px(2)))

    def sync_bom_state(*_args):
        codec = normalize(codec_var.get())
        if codec == "utf-8-sig":
            bom_var.set(True)
            bom_cb.configure(state=tk.DISABLED)
            bom_note_var.set("utf-8-sig 固定写入 BOM")
        elif codec in _BOM_CODECS:
            bom_cb.configure(state=tk.NORMAL)
            bom_note_var.set("可勾选为 Unicode 编码写入 BOM")
        else:
            bom_var.set(False)
            bom_cb.configure(state=tk.DISABLED)
            bom_note_var.set(f"{codec} 不支持 BOM，写文件时不会添加 BOM")

    codec_combo.bind("<<ComboboxSelected>>", sync_bom_state)
    sync_bom_state()

    tk.Label(
        body,
        text="保存使用临时文件 + 原子替换；如目标已存在且勾选备份，将先生成 .bak（重名加时间戳）。",
        font=theme.fonts["small"], fg=Colors.TEXT_SECONDARY, bg=Colors.BG_CARD,
        justify=tk.LEFT, anchor=tk.W, wraplength=theme.px(520),
    ).grid(row=5, column=0, columnspan=3, sticky="w", pady=(theme.px(8), 0))
    body.grid_columnconfigure(1, weight=1)

    btn_frame = tk.Frame(win, bg=Colors.BG_CARD)
    btn_frame.pack(fill=tk.X, padx=theme.px(16), pady=(0, theme.px(14)))

    def on_ok():
        path = path_var.get().strip()
        if not path:
            messagebox.showwarning("提示", "目标路径不能为空。", parent=win)
            return
        nl_map = {"保持原样": "keep", "LF": "LF", "CRLF": "CRLF"}
        result.update({
            "path": path,
            "encoding": codec_var.get(),
            "write_bom": bool(bom_var.get()),
            "newline": nl_map.get(newline_label.get(), "keep"),
            "backup": bool(backup_var.get()),
        })
        win.destroy()

    FlatButton(
        btn_frame, theme, "取消", win.destroy, variant="secondary",
        padx=16, pady=5, font_key="body",
    ).pack(side=tk.RIGHT, padx=(theme.px(6), 0))
    FlatButton(
        btn_frame, theme, "保存", on_ok, variant="success",
        padx=18, pady=5, font_key="button",
    ).pack(side=tk.RIGHT)

    win.bind("<Escape>", lambda e: win.destroy())
    path_entry.bind("<Return>", lambda e: on_ok())
    try:
        win.update_idletasks()
        px = parent.winfo_rootx() + max(0, (parent.winfo_width() - win.winfo_reqwidth()) // 2)
        py = parent.winfo_rooty() + max(0, (parent.winfo_height() - win.winfo_reqheight()) // 3)
        win.geometry(f"+{px}+{py}")
        path_entry.focus_set()
        base = os.path.basename(path_var.get())
        stem_len = len(os.path.splitext(base)[0])
        if base and stem_len:
            start = len(path_var.get()) - len(base)
            path_entry.selection_range(start, start + stem_len)
    except Exception:
        pass
    # Apple 风格弹窗入场：映射前置全透明，可见后 160ms 淡入
    try:
        win.attributes("-alpha", 0.0)
    except Exception:
        pass
    try:
        win.wait_visibility(win)
    except Exception:
        pass
    try:
        fade_in_window(parent, win)
    except Exception:
        try:
            win.attributes("-alpha", 1.0)
        except Exception:
            pass
    try:
        win.grab_set()
        win.lift()
        win.focus_force()
    except Exception:
        pass
    parent.wait_window(win)
    return result or None
