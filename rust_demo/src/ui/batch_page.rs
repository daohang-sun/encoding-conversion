//! 工作区 03「批量文本修复」：批量检测文本乱码 → 预览前后差异 → 统一覆盖（带 .bak）或另存到目录。

use gpui::prelude::*;
use gpui::{
    AnyElement, Context, ScrollHandle, SharedString, Window, div, px,
};

use super::app::{AppView, BusyKind, StatusKind};
use super::theme::*;
use super::widgets::{self, BtnKind};
use crate::core::batchtext::{self, FileFixDetection};
use crate::core::encodings;

pub struct BatchRow {
    pub path: String,
    pub det: Option<FileFixDetection>,
    pub selected: bool,
    pub applied: Option<String>,
}

pub struct BatchState {
    pub rows: Vec<BatchRow>,
    pub list_scroll: ScrollHandle,
    pub selected: Option<usize>,
    pub overwrite: bool,
    pub out_dir: String,
    pub last_summary: String,
    pub last_report: String,
    pub results: Vec<String>,
}

impl BatchState {
    pub fn new() -> Self {
        Self {
            rows: Vec::new(),
            list_scroll: ScrollHandle::new(),
            selected: None,
            overwrite: true,
            out_dir: String::new(),
            last_summary: String::new(),
            last_report: String::new(),
            results: Vec::new(),
        }
    }
}

impl AppView {
    pub fn batch_meta(&self) -> String {
        let n = self.bt.rows.len();
        if n == 0 {
            return "尚未添加文件".into();
        }
        let fixable = self.bt.rows.iter().filter(|r| r.det.as_ref().map(|d| d.fixable()).unwrap_or(false)).count();
        format!("共 {n} 个文件 · 可修复 {fixable} 项")
    }

    pub fn batch_add_files(&mut self, cx: &mut Context<Self>) {
        if self.is_busy() {
            return;
        }
        let picked = rfd::FileDialog::new()
            .add_filter(
                "文本文件",
                &[
                    "txt", "log", "csv", "tsv", "md", "json", "xml", "ini", "yaml", "yml", "html",
                    "htm", "js", "ts", "py", "rs", "c", "h", "cpp", "java", "srt", "ass", "vtt",
                    "lrc", "toml", "cfg", "conf", "sql", "css", "properties", "nfo",
                ],
            )
            .add_filter("所有文件", &["*"])
            .pick_files();
        if let Some(files) = picked {
            let paths: Vec<String> = files.iter().map(|p| p.to_string_lossy().into_owned()).collect();
            self.batch_add_paths(paths, cx);
        }
    }

    pub fn batch_add_folder(&mut self, cx: &mut Context<Self>) {
        if self.is_busy() {
            return;
        }
        if let Some(dir) = rfd::FileDialog::new().pick_folder() {
            let root = dir.to_string_lossy().into_owned();
            let mut paths: Vec<String> = Vec::new();
            let mut stack = vec![dir];
            let mut visited = 0usize;
            while let Some(cur) = stack.pop() {
                if visited > 200 || paths.len() >= 2000 {
                    break;
                }
                visited += 1;
                let Ok(rd) = std::fs::read_dir(&cur) else { continue };
                for e in rd.flatten() {
                    let p = e.path();
                    let Ok(ft) = e.file_type() else { continue };
                    if ft.is_dir() {
                        let name = e.file_name().to_string_lossy().to_lowercase();
                        if name == ".git" || name == "node_modules" || name == "target" || name == "$recycle.bin" {
                            continue;
                        }
                        stack.push(p);
                    } else if ft.is_file() && batchtext::is_text_ext(&p.to_string_lossy()) {
                        paths.push(p.to_string_lossy().into_owned());
                    }
                }
            }
            let _ = root;
            if paths.is_empty() {
                self.set_warn("目录中没有可批量检测的文本文件");
                self.show_toast(cx, "目录中没有可批量检测的文本文件", StatusKind::Warning, None, 3000);
                cx.notify();
                return;
            }
            self.batch_add_paths(paths, cx);
        }
    }

    pub fn batch_add_paths(&mut self, paths: Vec<String>, cx: &mut Context<Self>) {
        let mut added = 0usize;
        for p in paths {
            if self.bt.rows.iter().any(|r| r.path == p) {
                continue;
            }
            self.bt.rows.push(BatchRow { path: p, det: None, selected: false, applied: None });
            added += 1;
        }
        if added == 0 {
            self.set_warn("路径已在批量列表中");
            cx.notify();
            return;
        }
        self.set_ok(format!("已添加 {added} 个文件，正在检测…"));
        self.batch_detect(cx);
    }

    pub fn batch_detect(&mut self, cx: &mut Context<Self>) {
        if self.is_busy() || self.bt.rows.is_empty() {
            return;
        }
        self.set_status("正在检测批量文件的编码与乱码…", StatusKind::Busy);
        self.busy = Some(BusyKind::Batch);
        let mut fixable = 0usize;
        for i in 0..self.bt.rows.len() {
            if self.bt.rows[i].det.is_some() {
                if self.bt.rows[i].det.as_ref().map(|d| d.fixable()).unwrap_or(false) {
                    fixable += 1;
                }
                continue;
            }
            let det = batchtext::detect_file_fix(&self.bt.rows[i].path);
            if det.fixable() {
                fixable += 1;
                self.bt.rows[i].selected = true;
            }
            self.bt.rows[i].det = Some(det);
        }
        self.busy = None;
        if self.bt.selected.is_none() {
            self.bt.selected = self.bt.rows.iter().position(|r| r.det.as_ref().map(|d| d.fixable()).unwrap_or(false)).or(if self.bt.rows.is_empty() { None } else { Some(0) });
        }
        let msg = format!("检测完成：{} 个文件，可修复 {} 项", self.bt.rows.len(), fixable);
        crate::core::log::info("batch", &msg);
        self.set_ok(msg.clone());
        if fixable > 0 {
            self.show_toast(cx, msg, StatusKind::Success, None, 3500);
        }
        cx.notify();
    }

    pub fn batch_clear(&mut self, cx: &mut Context<Self>) {
        if self.is_busy() {
            return;
        }
        self.bt.rows.clear();
        self.bt.selected = None;
        self.bt.results.clear();
        self.bt.last_summary.clear();
        self.set_ok("已清空批量列表");
        cx.notify();
    }

    pub fn batch_toggle_row(&mut self, idx: usize, select_only: bool, cx: &mut Context<Self>) {
        if idx >= self.bt.rows.len() {
            return;
        }
        self.bt.selected = Some(idx);
        if !select_only {
            let fixable = self.bt.rows[idx].det.as_ref().map(|d| d.fixable()).unwrap_or(false);
            if fixable {
                self.bt.rows[idx].selected = !self.bt.rows[idx].selected;
            }
        }
        cx.notify();
    }

    pub fn batch_select_all(&mut self, on: bool, cx: &mut Context<Self>) {
        for r in &mut self.bt.rows {
            let fixable = r.det.as_ref().map(|d| d.fixable()).unwrap_or(false);
            r.selected = on && fixable;
        }
        cx.notify();
    }

    pub fn batch_choose_out_dir(&mut self, cx: &mut Context<Self>) {
        if let Some(dir) = rfd::FileDialog::new().pick_folder() {
            self.bt.out_dir = dir.to_string_lossy().into_owned();
            self.bt.overwrite = false;
            cx.notify();
        }
    }

    pub fn batch_build_report(&self) -> String {
        let mut md = String::from("# 批量文本修复预演报告\n\n");
        md.push_str(&format!(
            "- 保存方式：{}\n- 文件总数：{}，勾选可修复：{}\n\n",
            if self.bt.overwrite {
                "覆盖原文件（自动备份 .bak）".to_string()
            } else if self.bt.out_dir.trim().is_empty() {
                "另存到目录（尚未选择目录）".to_string()
            } else {
                format!("另存到目录：{}", self.bt.out_dir.trim())
            },
            self.bt.rows.len(),
            self.bt.rows.iter().filter(|r| r.selected && r.det.as_ref().map(|d| d.fixable()).unwrap_or(false)).count()
        ));
        md.push_str("## 将修复\n\n");
        let mut n = 0;
        for r in &self.bt.rows {
            let Some(d) = &r.det else { continue };
            if !(r.selected && d.fixable()) {
                continue;
            }
            n += 1;
            let f = d.fix.as_ref().unwrap();
            md.push_str(&format!(
                "{n}. `{}`：{} → {}（{}）\n",
                r.path,
                d.codec.as_deref().map(encodings::display_name).unwrap_or_default(),
                encodings::display_name(&f.target_codec),
                f.description
            ));
        }
        if n == 0 {
            md.push_str("（未勾选任何可修复文件）\n");
        }
        md.push_str("\n## 跳过 / 未勾选\n\n");
        let mut skipped = 0;
        for r in &self.bt.rows {
            if r.selected && r.det.as_ref().map(|d| d.fixable()).unwrap_or(false) {
                continue;
            }
            skipped += 1;
            let reason = r
                .det
                .as_ref()
                .and_then(|d| d.skip_reason.clone())
                .unwrap_or_else(|| "未勾选".into());
            md.push_str(&format!("- `{}`：{reason}\n", r.path));
        }
        if skipped == 0 {
            md.push_str("（无）\n");
        }
        md
    }

    pub fn batch_request_apply(&mut self, cx: &mut Context<Self>) {
        if self.is_busy() {
            return;
        }
        let chosen = self
            .bt
            .rows
            .iter()
            .filter(|r| r.selected && r.det.as_ref().map(|d| d.fixable()).unwrap_or(false))
            .count();
        if chosen == 0 {
            self.set_warn("请先勾选至少一个可修复的文件");
            self.show_toast(cx, "请先勾选至少一个可修复的文件", StatusKind::Warning, None, 3000);
            cx.notify();
            return;
        }
        if !self.bt.overwrite && self.bt.out_dir.trim().is_empty() {
            self.set_warn("请先选择另存目录，或切换为覆盖原文件（带 .bak 备份）");
            cx.notify();
            return;
        }
        let report = self.batch_build_report();
        self.bt.last_report = report.clone();
        self.last_preview_report = Some(report.clone());
        let action = if self.bt.overwrite {
            "覆盖原文件（自动生成 .bak 备份）".to_string()
        } else {
            format!("另存到目录 {}", self.bt.out_dir.trim())
        };
        let details = format!("{report}\n\n## 执行方式\n\n{action}\n");
        self.show_confirm_dialog_details(
            cx,
            "批量文本修复 · 预演确认",
            format!("将修复 {chosen} 个文件 → {action}。\n\n请核对下方预演清单，确认后执行；可复制或导出预演报告。"),
            Some(&details),
            Some("取消"),
            "确认执行修复",
            StatusKind::Idle,
            super::dialogs::ConfirmAction::BatchTextApply,
        );
        if let Some(super::dialogs::DialogState::Message(m)) = &mut self.dialog {
            m.export_preview = true;
        }
        cx.notify();
    }

    pub fn batch_apply_now(&mut self, cx: &mut Context<Self>) {
        if self.is_busy() {
            return;
        }
        self.set_status("正在批量修复文本内容（写入临时文件 + 备份）…", StatusKind::Busy);
        self.busy = Some(BusyKind::Batch);
        let out_dir_opt = if self.bt.overwrite { None } else { Some(self.bt.out_dir.clone()) };
        let mut ok_n = 0usize;
        let mut fail_n = 0usize;
        let mut entries: Vec<batchtext::BatchEntry> = Vec::new();
        let mut results: Vec<String> = Vec::new();
        for r in &mut self.bt.rows {
            if !(r.selected && r.det.as_ref().map(|d| d.fixable()).unwrap_or(false)) {
                continue;
            }
            let det = r.det.clone().unwrap();
            match batchtext::apply_file_fix(&det, out_dir_opt.as_deref()) {
                Ok((dest, bak)) => {
                    ok_n += 1;
                    entries.push(batchtext::BatchEntry { target: dest.clone(), backup: bak.clone() });
                    r.applied = Some(dest.clone());
                    r.selected = false;
                    let line = format!("✔ {} → {}{}", det.path, dest, if bak.is_some() { "（已备份 .bak）" } else { "" });
                    crate::core::log::info("batch", &line);
                    results.push(line);
                }
                Err(e) => {
                    fail_n += 1;
                    let line = format!("✘ {}：{e}", det.path);
                    crate::core::log::error("batch", &line);
                    results.push(line);
                }
            }
        }
        batchtext::append_batch(&entries);
        self.busy = None;
        self.bt.results = results;
        self.bt.last_summary = format!(
            "本次批量修复：成功 {ok_n} 项，失败 {fail_n} 项{}",
            if self.bt.overwrite && ok_n > 0 { "；可点「回滚上次批量修复」用 .bak 还原" } else { "" }
        );
        let msg = self.bt.last_summary.clone();
        let kind = if fail_n > 0 { StatusKind::Warning } else { StatusKind::Success };
        self.set_status(msg.clone(), kind);
        self.show_toast(cx, msg, kind, None, 5000);
        cx.notify();
    }

    pub fn batch_rollback_last(&mut self, cx: &mut Context<Self>) {
        if self.is_busy() {
            return;
        }
        match batchtext::rollback_last_batch() {
            Ok((restored, failed)) => {
                let msg = if failed > 0 {
                    format!("已回滚上次批量修复：恢复 {restored} 项，失败 {failed} 项")
                } else {
                    format!("已回滚上次批量修复：恢复 {restored} 项")
                };
                crate::core::log::info("batch", &msg);
                self.bt.last_summary = msg.clone();
                self.set_ok(msg.clone());
                self.show_toast(cx, msg, if failed > 0 { StatusKind::Warning } else { StatusKind::Success }, None, 4000);
            }
            Err(e) => {
                self.set_warn(e.clone());
                self.show_toast(cx, e, StatusKind::Warning, None, 3500);
            }
        }
        cx.notify();
    }

    pub fn batch_export_report(&mut self, cx: &mut Context<Self>) {
        let report = if self.bt.last_report.is_empty() { self.batch_build_report() } else { self.bt.last_report.clone() };
        let default = "batch_text_report.md";
        let Some(path) = rfd::FileDialog::new().set_file_name(default).add_filter("Markdown", &["md"]).save_file() else {
            return;
        };
        let mut p = path.to_string_lossy().into_owned();
        if !p.to_lowercase().ends_with(".md") {
            p.push_str(".md");
        }
        match std::fs::write(&p, &report) {
            Ok(_) => {
                self.set_ok(format!("批量修复报告已导出：{p}"));
                self.show_toast(cx, format!("报告已导出：{p}"), StatusKind::Success, None, 4000);
            }
            Err(e) => {
                self.set_warn(format!("导出失败：{e}"));
                self.show_toast(cx, format!("导出失败：{e}"), StatusKind::Error, None, 4500);
            }
        }
        cx.notify();
    }

    // ------------------------------------------------------------------ 渲染

    pub fn render_batch(&mut self, _window: &mut Window, cx: &mut Context<Self>) -> AnyElement {
        let mut root = div().flex().flex_col().flex_1().min_h_0().w_full().h_full().overflow_hidden();
        root = root.child(
            div()
                .flex()
                .flex_col()
                .flex_none()
                .px(px(28.0))
                .pt(px(12.0))
                .pb(px(12.0))
                .child(
                    div()
                        .flex()
                        .items_center()
                        .gap(px(8.0))
                        .child(div().w(px(16.0)).h(px(3.0)).rounded(px(1.5)).bg(GOLD))
                        .child(
                            div()
                                .text_size(px(F_EYEBROW))
                                .line_height(px(13.0))
                                .font_weight(gpui::FontWeight::BOLD)
                                .text_color(GOLD)
                                .child("工作区 03 · 批量文本修复"),
                        ),
                )
                .child(
                    div()
                        .mt(px(4.0))
                        .text_size(px(F_HERO))
                        .line_height(px(30.0))
                        .font_weight(gpui::FontWeight::BOLD)
                        .text_color(TEXT_STRONG)
                        .child("批量文本修复"),
                )
                .child(
                    div()
                        .mt(px(4.0))
                        .text_size(px(F_SMALL))
                        .line_height(px(18.0))
                        .text_color(TEXT_SECONDARY)
                        .child("批量检测文本文件的双重编码乱码，核对修复前后差异，再统一覆盖（自动 .bak）或另存到目录。"),
                ),
        );
        let body = div()
            .flex()
            .flex_row()
            .flex_1()
            .min_h_0()
            .w_full()
            .px(px(28.0))
            .pb(px(14.0))
            .gap(px(14.0))
            .child(self.render_batch_left(cx))
            .child(self.render_batch_right(cx));
        root = root.child(body);
        root.into_any_element()
    }

    fn render_batch_left(&mut self, cx: &mut Context<Self>) -> AnyElement {
        let idle = !self.is_busy();
        let mut card = widgets::card()
            .flex()
            .flex_col()
            .flex_none()
            .w(px(430.0))
            .h_full()
            .overflow_hidden();
        // 工具条
        card = card.child(
            div()
                .flex()
                .items_center()
                .flex_none()
                .gap(px(6.0))
                .px(px(14.0))
                .pt(px(12.0))
                .pb(px(8.0))
                .child(widgets::btn("添加文件", BtnKind::Secondary, 10.0, 5.0, idle, true, cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                    this.batch_add_files(cx);
                })))
                .child(widgets::btn("添加文件夹", BtnKind::Secondary, 10.0, 5.0, idle, true, cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                    this.batch_add_folder(cx);
                })))
                .child(widgets::btn("重新检测", BtnKind::Ghost, 8.0, 5.0, idle && !self.bt.rows.is_empty(), true, cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                    for r in &mut this.bt.rows {
                        r.det = None;
                        r.applied = None;
                    }
                    this.bt.results.clear();
                    this.batch_detect(cx);
                })))
                .child(div().flex_1())
                .child(widgets::btn("清空", BtnKind::Ghost, 8.0, 5.0, idle && !self.bt.rows.is_empty(), true, cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                    this.batch_clear(cx);
                }))),
        );
        // 全选 / 取消
        card = card.child(
            div()
                .flex()
                .items_center()
                .flex_none()
                .gap(px(10.0))
                .px(px(16.0))
                .pb(px(6.0))
                .child(widgets::btn("全选可修复", BtnKind::GhostPrimary, 8.0, 4.0, idle && !self.bt.rows.is_empty(), true, cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| this.batch_select_all(true, cx))))
                .child(widgets::btn("取消选中", BtnKind::Ghost, 8.0, 4.0, idle && !self.bt.rows.is_empty(), true, cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| this.batch_select_all(false, cx))))
                .child(div().flex_1())
                .child(div().text_size(px(F_SMALL)).text_color(TEXT_MUTED).child(self.batch_meta())),
        );
        // 列表
        let mut list = div()
            .flex()
            .flex_col()
            .flex_1()
            .min_h_0()
            .id("batch-list")
            .overflow_y_scroll()
            .track_scroll(&self.bt.list_scroll)
            .px(px(10.0))
            .pb(px(10.0));
        if self.bt.rows.is_empty() {
            list = list.child(
                div()
                    .flex()
                    .flex_col()
                    .items_center()
                    .justify_center()
                    .py(px(40.0))
                    .px(px(16.0))
                    .gap(px(6.0))
                    .text_size(px(F_SMALL))
                    .line_height(px(18.0))
                    .text_color(TEXT_MUTED)
                    .child("尚未添加文件")
                    .child("点上方「添加文件 / 添加文件夹」，自动检测文本乱码并列出可修复项。"),
            );
        }
        for i in 0..self.bt.rows.len() {
            let row = &self.bt.rows[i];
            let fixable = row.det.as_ref().map(|d| d.fixable()).unwrap_or(false);
            let selected = self.bt.selected == Some(i);
            let path = row.path.clone();
            let name = std::path::Path::new(&path)
                .file_name()
                .map(|s| s.to_string_lossy().into_owned())
                .unwrap_or_else(|| path.clone());
            let meta = if row.applied.is_some() {
                format!("已修复 → {}", row.applied.clone().unwrap_or_default())
            } else if let Some(d) = &row.det {
                if let Some(f) = &d.fix {
                    format!(
                        "可修复：{} → {}",
                        d.codec.as_deref().map(encodings::display_name).unwrap_or_default(),
                        encodings::display_name(&f.target_codec)
                    )
                } else {
                    d.skip_reason.clone().unwrap_or_else(|| "无需修复".into())
                }
            } else {
                "待检测…".into()
            };
            let checked = row.selected;
            let mut r = div()
                .flex()
                .items_center()
                .flex_none()
                .gap(px(8.0))
                .px(px(8.0))
                .py(px(6.0))
                .mb(px(2.0))
                .rounded(px(9.0))
                .cursor_pointer()
                .on_mouse_down(gpui::MouseButton::Left, cx.listener(move |this, _ev: &gpui::MouseDownEvent, _window, cx| {
                    this.batch_toggle_row(i, false, cx);
                }));
            if selected {
                r = r.bg(TREE_SELECT);
            } else {
                r = r.hover(|s| s.bg(BG_SUBTLE));
            }
            let mark = if row.applied.is_some() {
                "✔"
            } else if fixable {
                if checked { "☑" } else { "☐" }
            } else {
                "·"
            };
            let mark_color = if row.applied.is_some() {
                SUCCESS
            } else if fixable {
                if checked { PRIMARY } else { TEXT_MUTED }
            } else {
                TEXT_FAINT
            };
            r = r
                .child(div().flex_none().w(px(16.0)).text_size(px(13.0)).text_color(mark_color).child(mark))
                .child(
                    div()
                        .flex()
                        .flex_col()
                        .flex_1()
                        .min_w_0()
                        .child(
                            div()
                                .text_size(px(F_SMALL))
                                .line_height(px(16.0))
                                .font_weight(gpui::FontWeight::BOLD)
                                .text_color(if fixable || row.applied.is_some() { TEXT_PRIMARY } else { TEXT_SECONDARY })
                                .truncate()
                                .child(SharedString::from(name)),
                        )
                        .child(
                            div()
                                .text_size(px(F_SMALL))
                                .line_height(px(15.0))
                                .text_color(if fixable { PRIMARY_SOFT_FG } else { TEXT_MUTED })
                                .truncate()
                                .child(SharedString::from(meta)),
                        ),
                );
            list = list.child(r);
        }
        card = card.child(list);
        card.into_any_element()
    }

    fn render_batch_right(&mut self, cx: &mut Context<Self>) -> AnyElement {
        let idle = !self.is_busy();
        let mut card = widgets::card().flex().flex_col().flex_1().min_w_0().h_full().overflow_hidden();
        let selected_row = self.bt.selected.and_then(|i| self.bt.rows.get(i));
        if let Some(row) = selected_row {
            let path = row.path.clone();
            let det = row.det.clone();
            let applied = row.applied.clone();
            card = card.child(
                div()
                    .flex()
                    .items_center()
                    .flex_none()
                    .px(px(18.0))
                    .pt(px(14.0))
                    .pb(px(8.0))
                    .gap(px(8.0))
                    .child(
                        div()
                            .flex_1()
                            .min_w_0()
                            .truncate()
                            .text_size(px(F_TITLE))
                            .line_height(px(20.0))
                            .font_weight(gpui::FontWeight::BOLD)
                            .text_color(TEXT_STRONG)
                            .child(SharedString::from(path.clone())),
                    )
                    .child(
                        div()
                            .flex_none()
                            .text_size(px(F_SMALL))
                            .text_color(TEXT_MUTED)
                            .child(match &det {
                                Some(d) if d.fixable() => format!(
                                    "{} 字节 · {} → {}",
                                    d.file_size,
                                    d.codec.as_deref().map(encodings::display_name).unwrap_or_default(),
                                    d.fix.as_ref().map(|f| encodings::display_name(&f.target_codec)).unwrap_or_default()
                                ),
                                Some(d) => d.skip_reason.clone().unwrap_or_else(|| "无修复建议".into()),
                                None => "尚未检测".into(),
                            }),
                    ),
            );
            if let Some(d) = &det {
                if let Some(f) = &d.fix {
                    card = card.child(
                        div()
                            .flex_none()
                            .mx(px(18.0))
                            .mb(px(8.0))
                            .px(px(12.0))
                            .py(px(8.0))
                            .rounded(px(10.0))
                            .bg(SUCCESS_BG)
                            .border_1()
                            .border_color(SUCCESS_BORDER)
                            .text_size(px(F_SMALL))
                            .line_height(px(17.0))
                            .text_color(SUCCESS)
                            .whitespace_normal()
                            .child(format!(
                                "自动修复建议：{}（文本质量 {:.2} → {:.2}）{}",
                                f.description,
                                f.quality_before,
                                f.quality_after,
                                if applied.is_some() { " · 已应用本次修复" } else { "" }
                            )),
                    );
                }
                // 前后对比
                let (before, after) = (d.before_preview.clone(), d.after_preview.clone());
                let pane = |title: &str, text: String| {
                    div()
                        .flex()
                        .flex_col()
                        .flex_1()
                        .min_w_0()
                        .child(
                            div()
                                .pb(px(4.0))
                                .text_size(px(F_SMALL))
                                .font_weight(gpui::FontWeight::BOLD)
                                .text_color(TEXT_SECONDARY)
                                .child(title.to_string()),
                        )
                        .child(
                            div()
                                .flex_1()
                                .min_h_0()
                                .p(px(10.0))
                                .rounded(px(10.0))
                                .bg(FIELD_BG)
                                .border_1()
                                .border_color(BORDER_LIGHT)
                                .font_family(FONT_MONO)
                                .text_size(px(F_MONO_SMALL))
                                .line_height(px(18.0))
                                .text_color(TEXT_PRIMARY)
                                .whitespace_normal()
                                .overflow_hidden()
                                .child(SharedString::from(if text.is_empty() { "（空）".to_string() } else { text })),
                        )
                };
                card = card.child(
                    div()
                        .flex()
                        .flex_row()
                        .flex_1()
                        .min_h_0()
                        .gap(px(10.0))
                        .px(px(18.0))
                        .pb(px(10.0))
                        .child(pane("修复前（当前编码解读）", before))
                        .child(pane("修复后（预览）", after)),
                );
            } else {
                card = card.child(
                    div()
                        .flex_1()
                        .flex()
                        .items_center()
                        .justify_center()
                        .text_size(px(F_SMALL))
                        .text_color(TEXT_MUTED)
                        .child("检测中…"),
                );
            }
        } else {
            card = card.child(
                div()
                    .flex_1()
                    .flex()
                    .flex_col()
                    .items_center()
                    .justify_center()
                    .gap(px(6.0))
                    .text_size(px(F_SMALL))
                    .text_color(TEXT_MUTED)
                    .child("选择左侧文件查看修复前后对比")
                    .child("可批量修复双重编码乱码（如 UTF-8 被按 Latin-1 / GBK 解读）"),
            );
        }
        // 底部操作区
        let selected_n = self
            .bt
            .rows
            .iter()
            .filter(|r| r.selected && r.det.as_ref().map(|d| d.fixable()).unwrap_or(false))
            .count();
        let overwrite = self.bt.overwrite;
        let out_dir_label = if self.bt.out_dir.is_empty() { "（未选择）".to_string() } else { self.bt.out_dir.clone() };
        let mut footer = div()
            .flex()
            .flex_col()
            .flex_none()
            .gap(px(6.0))
            .px(px(18.0))
            .pt(px(8.0))
            .pb(px(12.0))
            .border_t_1()
            .border_color(BORDER_LIGHT);
        footer = footer.child(
            div()
                .flex()
                .items_center()
                .flex_none()
                .gap(px(12.0))
                .child(widgets::btn(
                    if overwrite { "● 覆盖原文件（自动 .bak）" } else { "○ 覆盖原文件（自动 .bak）" },
                    if overwrite { BtnKind::Soft } else { BtnKind::Ghost },
                    10.0,
                    5.0,
                    idle,
                    true,
                    cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                        this.bt.overwrite = true;
                        cx.notify();
                    }),
                ))
                .child(widgets::btn(
                    if !overwrite { "● 另存到目录" } else { "○ 另存到目录" },
                    if !overwrite { BtnKind::Soft } else { BtnKind::Ghost },
                    10.0,
                    5.0,
                    idle,
                    true,
                    cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                        this.bt.overwrite = false;
                        if this.bt.out_dir.is_empty() {
                            this.batch_choose_out_dir(cx);
                        }
                        cx.notify();
                    }),
                ))
                .child(widgets::btn("选择目录…", BtnKind::Ghost, 8.0, 5.0, idle, true, cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                    this.batch_choose_out_dir(cx);
                })))
                .child(
                    div()
                        .flex_1()
                        .min_w_0()
                        .truncate()
                        .text_size(px(F_SMALL))
                        .text_color(if overwrite { TEXT_MUTED } else { TEXT_SECONDARY })
                        .child(if overwrite { "保存时按修复目标编码写回，并自动生成原文件的 .bak 备份".to_string() } else { format!("另存目录：{out_dir_label}") }),
                ),
        );
        footer = footer.child(
            div()
                .flex()
                .items_center()
                .flex_none()
                .gap(px(8.0))
                .child(
                    div()
                        .flex_1()
                        .min_w_0()
                        .text_size(px(F_SMALL))
                        .line_height(px(16.0))
                        .text_color(TEXT_SECONDARY)
                        .whitespace_normal()
                        .child(if self.bt.last_summary.is_empty() {
                            format!("已勾选 {selected_n} 项可修复文件 · 点「开始批量修复」先查看预演确认")
                        } else {
                            self.bt.last_summary.clone()
                        }),
                )
                .child(widgets::btn("导出报告", BtnKind::Ghost, 9.0, 5.0, idle && !self.bt.rows.is_empty(), true, cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                    this.batch_export_report(cx);
                })))
                .child(widgets::btn("回滚上次批量修复", BtnKind::Ghost, 9.0, 5.0, idle, true, cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                    this.batch_rollback_last(cx);
                })))
                .child(widgets::btn("开始批量修复", BtnKind::Primary, 16.0, 6.0, idle && selected_n > 0, true, cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                    this.batch_request_apply(cx);
                }))),
        );
        if !self.bt.results.is_empty() {
            let lines: Vec<String> = self.bt.results.iter().take(6).cloned().collect();
            footer = footer.child(
                div()
                    .flex()
                    .flex_col()
                    .flex_none()
                    .gap(px(2.0))
                    .text_size(px(F_SMALL))
                    .line_height(px(16.0))
                    .text_color(TEXT_SECONDARY)
                    .children(lines.into_iter().map(|l| div().truncate().child(SharedString::from(l)))),
            );
        }
        card = card.child(footer);
        card.into_any_element()
    }
}
