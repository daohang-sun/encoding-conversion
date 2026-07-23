#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
文件名编码转换工具 - GBK ↔ Shift JIS
支持批量转换乱码文件名，支持文件和文件夹递归处理。

功能：
- 文件 / 文件夹选择（可多选）
- 递归子目录处理
- 编码预览与批量重命名
- 高清 DPI 适配
"""

import os
import sys
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

# ── 高清 DPI 适配（必须在创建 Tk 实例之前调用） ──────────────────────
if sys.platform == 'win32':
    try:
        from ctypes import windll
        # Per-monitor DPI awareness v2（Windows 10 1703+）
        windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            windll.shcore.SetProcessDpiAwareness(1)  # System DPI awareness
        except Exception:
            pass  # 旧版 Windows，无法设置则忽略


# ── 配色方案 ──────────────────────────────────────────────────────
class Colors:
    """集中管理所有颜色，方便统一调换"""
    BG_MAIN       = "#f0f2f5"   # 主背景（浅灰）
    BG_CARD       = "#ffffff"   # 卡片背景（白）
    BG_HEADER     = "#2c3e50"   # 顶部标题栏背景（深蓝灰）
    FG_HEADER     = "#ffffff"   # 顶部标题栏文字
    TEXT_PRIMARY  = "#2c3e50"   # 主文字
    TEXT_SECONDARY = "#7f8c8d"  # 辅助文字
    ACCENT        = "#3498db"   # 强调色（蓝）
    ACCENT_HOVER  = "#2980b9"   # 强调色悬停
    SUCCESS       = "#27ae60"   # 成功（绿）
    DANGER        = "#e74c3c"   # 危险（红）
    WARNING       = "#f39c12"   # 警告（橙）
    BORDER        = "#dce1e6"   # 边框
    TREE_STRIPE   = "#f8f9fa"   # 列表斑马纹
    TREE_SELECT   = "#3498db"   # 列表选中


class RenameApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("文件名编码转换 - GBK ↔ Shift JIS")
        self.root.configure(bg=Colors.BG_MAIN)

        # ── 窗口 ──────────────────────────────────────────────
        self._set_initial_window_size()

        # ── 字体（固定大小，DPI 感知已由系统处理）────────────
        self.fonts = self._create_fonts()

        # ── 变量 ──────────────────────────────────────────────
        self.items: list[tuple[str, str, str]] = []
        self.selected_paths: list[str] = []
        self.recursive     = tk.BooleanVar(value=True)
        self.src_encoding  = tk.StringVar(value="shift_jis")
        self.target_encoding = tk.StringVar(value="gbk")
        self.rename_history: list[list[tuple[str, str]]] = []  # 批量撤销栈

        # ── 构建界面 ──────────────────────────────────────────
        self._build_header()
        self._build_settings_card()
        self._build_path_card()
        self._build_file_list_card()
        self._build_action_bar()
        self._build_status_bar()

        # 窗口最小尺寸
        self.root.update_idletasks()
        self.root.minsize(1400, 960)

    # ──────────────────────────────────────────────────────────
    #  窗口 & 字体
    # ──────────────────────────────────────────────────────────
    def _set_initial_window_size(self):
        """居中窗口，固定尺寸"""
        w, h = 1400, 960
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        x = (sw - w) // 2
        y = (sh - h) // 2
        self.root.geometry(f"{w}x{h}+{x}+{y}")

    def _create_fonts(self) -> dict:
        """根据操作系统创建固定大小的字体（DPI 由 SetProcessDpiAwareness 处理）"""
        if os.name == 'nt':
            return {
                'header':   ('Microsoft YaHei UI', 11, 'bold'),
                'section':  ('Microsoft YaHei UI', 9,  'bold'),
                'body':     ('Microsoft YaHei UI', 9),
                'small':    ('Microsoft YaHei UI', 8),
                'mono':     ('Consolas', 9),
            }
        else:
            return {
                'header':   ('Helvetica', 11, 'bold'),
                'section':  ('Helvetica', 9,  'bold'),
                'body':     ('Helvetica', 9),
                'small':    ('Helvetica', 8),
                'mono':     ('Monaco', 9),
            }

    # ──────────────────────────────────────────────────────────
    #  UI 构建
    # ──────────────────────────────────────────────────────────
    def _build_header(self):
        """顶部标题栏"""
        header = tk.Frame(self.root, bg=Colors.BG_HEADER, height=40)
        header.pack(fill=tk.X)
        header.pack_propagate(False)

        inner = tk.Frame(header, bg=Colors.BG_HEADER)
        inner.pack(fill=tk.BOTH, expand=True, padx=20)

        tk.Label(
            inner, text="编码转换工具",
            font=self.fonts['header'], fg=Colors.FG_HEADER, bg=Colors.BG_HEADER
        ).pack(side=tk.LEFT, pady=2)

        tk.Label(
            inner, text="GBK ↔ Shift JIS",
            font=self.fonts['small'], fg="#95a5a6", bg=Colors.BG_HEADER
        ).pack(side=tk.LEFT, padx=(10, 0), pady=10)

    def _build_settings_card(self):
        """编码设置卡片"""
        card, _ = self._create_card(self.root, pady=(10, 5))

        # 标题
        tk.Label(
            card, text="▎编码设置", font=self.fonts['section'],
            fg=Colors.TEXT_PRIMARY, bg=Colors.BG_CARD
        ).pack(anchor=tk.W, padx=16, pady=(12, 8))

        row = tk.Frame(card, bg=Colors.BG_CARD)
        row.pack(fill=tk.X, padx=16, pady=(0, 4))

        # 源编码
        tk.Label(row, text="源编码（乱码名称的原始编码）",
                 font=self.fonts['body'], fg=Colors.TEXT_SECONDARY, bg=Colors.BG_CARD
                 ).pack(side=tk.LEFT)
        src_combo = ttk.Combobox(
            row, textvariable=self.src_encoding,
            values=['gbk', 'shift_jis', 'utf-8', 'gb2312', 'cp932', 'euc-jp'],
            width=13, state='readonly', font=self.fonts['body']
        )
        src_combo.pack(side=tk.LEFT, padx=(6, 20))

        # 目标编码
        tk.Label(row, text="目标编码（正确的编码）",
                 font=self.fonts['body'], fg=Colors.TEXT_SECONDARY, bg=Colors.BG_CARD
                 ).pack(side=tk.LEFT)
        tgt_combo = ttk.Combobox(
            row, textvariable=self.target_encoding,
            values=['gbk', 'shift_jis', 'utf-8', 'gb2312', 'cp932', 'euc-jp'],
            width=13, state='readonly', font=self.fonts['body']
        )
        tgt_combo.pack(side=tk.LEFT, padx=(6, 20))

        # 递归复选框（ttk 样式更大）
        cb_style = ttk.Style()
        cb_style.configure('Recursive.TCheckbutton',
                           font=(self.fonts['body'][0], self.fonts['body'][1] + 2),
                           background=Colors.BG_CARD)
        cb = ttk.Checkbutton(
            row, text="递归处理子目录", variable=self.recursive,
            style='Recursive.TCheckbutton', cursor='hand2'
        )
        cb.pack(side=tk.LEFT, padx=(10, 0))

    def _build_path_card(self):
        """路径选择卡片"""
        card, _ = self._create_card(self.root, pady=5)

        tk.Label(
            card, text="▎路径选择", font=self.fonts['section'],
            fg=Colors.TEXT_PRIMARY, bg=Colors.BG_CARD
        ).pack(anchor=tk.W, padx=16, pady=(12, 6))

        # 按钮行
        btn_row = tk.Frame(card, bg=Colors.BG_CARD)
        btn_row.pack(fill=tk.X, padx=16, pady=(0, 6))

        self._make_button(btn_row, "📂 选择文件",   self.select_files,   Colors.ACCENT)
        self._make_button(btn_row, "📁 选择文件夹", self.select_folder,  "#16a085")
        self._make_button(btn_row, "🔄 刷新预览",   self.refresh_preview, "#8e44ad")
        self._make_button(btn_row, "✕ 清空列表",   self.clear_paths,    Colors.DANGER, side=tk.RIGHT)

        # 路径列表框
        list_container = tk.Frame(card, bg=Colors.BORDER)
        list_container.pack(fill=tk.X, padx=16, pady=(0, 12))

        self.path_listbox = tk.Listbox(
            list_container, height=3,
            bg=Colors.BG_CARD, fg=Colors.TEXT_PRIMARY,
            selectbackground=Colors.ACCENT,
            selectforeground='#ffffff',
            font=self.fonts['small'],
            borderwidth=0, highlightthickness=0,
            relief='flat'
        )
        path_scroll = tk.Scrollbar(list_container, orient=tk.VERTICAL,
                                    command=self.path_listbox.yview)
        self.path_listbox.config(yscrollcommand=path_scroll.set)
        self.path_listbox.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(1,0), pady=1)
        path_scroll.pack(side=tk.RIGHT, fill=tk.Y)

    def _build_file_list_card(self):
        """文件列表卡片"""
        card, card_outer = self._create_card(self.root, pady=5)
        # 让文件列表卡片占据剩余空间
        card_outer.pack_configure(expand=True, fill=tk.BOTH)

        # 标题行
        title_row = tk.Frame(card, bg=Colors.BG_CARD)
        title_row.pack(fill=tk.X, padx=16, pady=(12, 6))

        tk.Label(
            title_row, text="▎文件列表", font=self.fonts['section'],
            fg=Colors.TEXT_PRIMARY, bg=Colors.BG_CARD
        ).pack(side=tk.LEFT)

        self.count_label = tk.Label(
            title_row, text="（暂无项目）", font=self.fonts['small'],
            fg=Colors.TEXT_SECONDARY, bg=Colors.BG_CARD
        )
        self.count_label.pack(side=tk.LEFT, padx=(6, 0))

        # Treeview 容器
        tree_container = tk.Frame(card, bg=Colors.BORDER)
        tree_container.pack(fill=tk.BOTH, expand=True, padx=16, pady=(0, 12))

        style = ttk.Style()
        style.configure(
            'Modern.Treeview',
            background=Colors.BG_CARD,
            foreground=Colors.TEXT_PRIMARY,
            fieldbackground=Colors.BG_CARD,
            rowheight=26,
            font=self.fonts['body'],
            borderwidth=0
        )
        style.configure(
            'Modern.Treeview.Heading',
            font=self.fonts['section'],
            foreground=Colors.TEXT_PRIMARY,
            background='#ecf0f1',
            borderwidth=0,
            padding=(8, 6)
        )
        style.map('Modern.Treeview',
                  background=[('selected', Colors.TREE_SELECT)],
                  foreground=[('selected', '#ffffff')])

        columns = ('original', 'new')
        self.tree = ttk.Treeview(
            tree_container, columns=columns, show='headings',
            selectmode='extended', style='Modern.Treeview'
        )
        self.tree.heading('original', text='  原始文件名')
        self.tree.heading('new',      text='  转换后文件名')
        self.tree.column('original', width=420, anchor=tk.W)
        self.tree.column('new',      width=420, anchor=tk.W)

        vsb = tk.Scrollbar(tree_container, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)

        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(1,0), pady=1)
        vsb.pack(side=tk.RIGHT, fill=tk.Y, padx=(0,1), pady=1)

    def _build_action_bar(self):
        """底部操作栏"""
        bar = tk.Frame(self.root, bg=Colors.BG_MAIN)
        bar.pack(fill=tk.X, padx=20, pady=(8, 4))

        btn_frame = tk.Frame(bar, bg=Colors.BG_MAIN)
        btn_frame.pack(side=tk.LEFT)

        self._make_button(btn_frame, "☑ 全选",     self.select_all,      "#5d6d7e")
        self._make_button(btn_frame, "☐ 取消全选", self.deselect_all,    "#5d6d7e")

        # 主操作按钮（突出）
        self._make_button(btn_frame, "▶ 执行重命名", self.rename_selected,
                          Colors.SUCCESS, bold=True)

        # 撤销按钮
        self._make_button(btn_frame, "↩ 撤销重命名", self.undo_last,
                          Colors.WARNING, bold=True)

        self._make_button(bar, "退出", self.root.quit, "#95a5a6", side=tk.RIGHT)

    def _build_status_bar(self):
        """状态栏"""
        status_frame = tk.Frame(self.root, bg='#ecf0f1', height=28)
        status_frame.pack(fill=tk.X, side=tk.BOTTOM)
        status_frame.pack_propagate(False)

        self.status_var = tk.StringVar(value="就绪 — 请选择文件或文件夹开始")
        tk.Label(
            status_frame, textvariable=self.status_var,
            font=self.fonts['small'], fg=Colors.TEXT_SECONDARY,
            bg='#ecf0f1', anchor=tk.W
        ).pack(side=tk.LEFT, fill=tk.X, padx=12, pady=4)

    # ──────────────────────────────────────────────────────────
    #  辅助方法
    # ──────────────────────────────────────────────────────────
    def _create_card(self, parent, pady=5) -> tuple[tk.Frame, tk.Frame]:
        """创建一个白色卡片容器。返回 (inner, outer)"""
        outer = tk.Frame(parent, bg=Colors.BG_MAIN)
        outer.pack(fill=tk.X, padx=20, pady=pady)

        inner = tk.Frame(outer, bg=Colors.BG_CARD,
                         highlightbackground=Colors.BORDER,
                         highlightthickness=1)
        inner.pack(fill=tk.BOTH, expand=True)
        return inner, outer

    def _make_button(self, parent, text, command, color, *,
                     side=tk.LEFT, bold=False):
        """创建统一样式的按钮"""
        btn = tk.Button(
            parent, text=text, command=command,
            font=self.fonts['section'] if bold else self.fonts['body'],
            fg='#ffffff', bg=color,
            activebackground=self._darken(color),
            activeforeground='#ffffff',
            borderwidth=0, padx=10, pady=3,
            cursor='hand2', relief='flat'
        )
        btn.pack(side=side, padx=3)
        # 悬停效果
        btn.bind('<Enter>', lambda e, b=btn, c=self._darken(color): b.configure(bg=c))
        btn.bind('<Leave>', lambda e, b=btn, c=color: b.configure(bg=c))
        return btn

    @staticmethod
    def _darken(hex_color: str, factor: float = 0.85) -> str:
        """将 hex 颜色变暗"""
        c = hex_color.lstrip('#')
        r, g, b = int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)
        r, g, b = int(r * factor), int(g * factor), int(b * factor)
        return f'#{r:02x}{g:02x}{b:02x}'

    # ──────────────────────────────────────────────────────────
    #  核心逻辑（与原版一致）
    # ──────────────────────────────────────────────────────────
    def convert_name(self, name: str) -> str | None:
        """转换单个文件名"""
        try:
            raw_bytes = name.encode(self.src_encoding.get())
            return raw_bytes.decode(self.target_encoding.get())
        except (UnicodeEncodeError, UnicodeDecodeError):
            return None

    def collect_items(self, paths: list[str]) -> list[tuple[str, str, str]]:
        """收集所有需要处理的项目"""
        items = []
        for path in paths:
            if not os.path.exists(path):
                continue
            if os.path.isfile(path):
                name = os.path.basename(path)
                new_name = self.convert_name(name)
                if new_name and new_name != name:
                    items.append((path, name, new_name))
            elif os.path.isdir(path):
                name = os.path.basename(path)
                new_name = self.convert_name(name)
                if new_name and new_name != name:
                    items.append((path, name, new_name))
                if self.recursive.get():
                    for root_dir, dirs, files in os.walk(path):
                        for d in dirs:
                            full = os.path.join(root_dir, d)
                            new_d = self.convert_name(d)
                            if new_d and new_d != d:
                                items.append((full, d, new_d))
                        for f in files:
                            full = os.path.join(root_dir, f)
                            new_f = self.convert_name(f)
                            if new_f and new_f != f:
                                items.append((full, f, new_f))
        items.sort(key=lambda x: x[0].count(os.sep), reverse=True)
        return items

    def select_files(self):
        paths = filedialog.askopenfilenames(title="选择文件（可多选）")
        if paths:
            self.selected_paths.extend(paths)
            self._update_path_listbox()
            self.refresh_preview()

    def select_folder(self):
        path = filedialog.askdirectory(title="选择文件夹")
        if path:
            self.selected_paths.append(path)
            self._update_path_listbox()
            self.refresh_preview()

    def clear_paths(self):
        self.selected_paths.clear()
        self._update_path_listbox()
        self.items.clear()
        self._clear_tree()
        self.status_var.set("已清空路径列表")
        self.count_label.config(text="（暂无项目）")

    def _update_path_listbox(self):
        self.path_listbox.delete(0, tk.END)
        for p in self.selected_paths:
            self.path_listbox.insert(tk.END, p)

    def _clear_tree(self):
        for row in self.tree.get_children():
            self.tree.delete(row)

    def refresh_preview(self):
        self._clear_tree()

        if not self.selected_paths:
            self.items = []
            self.status_var.set("请先选择文件或文件夹")
            self.count_label.config(text="（暂无项目）")
            return

        self.items = self.collect_items(self.selected_paths)

        if not self.items:
            self.status_var.set("没有需要重命名的项目")
            self.count_label.config(text="（0 项）")
            return

        for _, old_name, new_name in self.items:
            self.tree.insert('', tk.END, values=(old_name, new_name))

        self.status_var.set(f"找到 {len(self.items)} 个需要重命名的项目")
        self.count_label.config(text=f"（共 {len(self.items)} 项）")

    def select_all(self):
        for child in self.tree.get_children():
            self.tree.selection_add(child)
        self.status_var.set(f"已全选 {len(self.tree.get_children())} 项")

    def deselect_all(self):
        self.tree.selection_remove(self.tree.selection())
        self.status_var.set("已取消全选")

    def rename_selected(self):
        selected = self.tree.selection()
        if not selected:
            messagebox.showwarning("警告", "请先选择要重命名的项目。")
            return

        if not messagebox.askyesno("确认重命名",
                                    f"确定要重命名选中的 {len(selected)} 个项目吗？\n\n此操作不可撤销。"):
            return

        indices = [self.tree.index(item) for item in selected]
        indices.sort(reverse=True)

        success = 0
        failed = 0
        batch = []  # 记录本次成功的重命名，用于撤销
        for idx in indices:
            old_path, old_name, new_name = self.items[idx]
            new_path = os.path.join(os.path.dirname(old_path), new_name)
            try:
                os.rename(old_path, new_path)
                batch.append((old_path, new_path))
                success += 1
            except Exception as e:
                failed += 1
                messagebox.showerror("重命名失败",
                                     f"{old_path}\n→ {new_path}\n\n{str(e)}")

        if batch:
            self.rename_history.append(batch)

        self.status_var.set(f"完成：成功 {success} 项" +
                            (f"，失败 {failed} 项" if failed else "") +
                            (f" | 可撤销 {len(self.rename_history)} 批" if self.rename_history else ""))
        messagebox.showinfo("操作完成",
                            f"成功重命名：{success} 项\n" +
                            (f"失败：{failed} 项\n" if failed else "") +
                            "\n列表已自动刷新。")
        self.refresh_preview()

    def undo_last(self):
        """撤销最近一次重命名操作"""
        if not self.rename_history:
            messagebox.showinfo("提示", "没有可撤销的操作。")
            return

        batch = self.rename_history.pop()
        if not messagebox.askyesno("确认撤销",
                                    f"确定要撤销最近一次重命名吗？\n\n"
                                    f"共 {len(batch)} 个项目将被恢复为原名。\n"
                                    f"剩余可撤销批次：{len(self.rename_history)}"):
            self.rename_history.append(batch)  # 放回去
            return

        undone = 0
        failed = 0
        for old_path, new_path in reversed(batch):
            try:
                if os.path.exists(new_path):
                    os.rename(new_path, old_path)
                    undone += 1
                else:
                    failed += 1
            except Exception as e:
                failed += 1
                messagebox.showerror("撤销失败",
                                     f"{new_path}\n→ {old_path}\n\n{str(e)}")

        self.status_var.set(
            f"已撤销 {undone} 项重命名" +
            (f"，{failed} 项失败" if failed else "") +
            (f" | 可撤销 {len(self.rename_history)} 批" if self.rename_history else "")
        )
        messagebox.showinfo("撤销完成",
                            f"成功恢复：{undone} 项\n" +
                            (f"失败：{failed} 项\n" if failed else "") +
                            "\n列表已自动刷新。")
        self.refresh_preview()


# ── 入口 ─────────────────────────────────────────────────────────
if __name__ == "__main__":
    root = tk.Tk()
    app = RenameApp(root)
    root.mainloop()
