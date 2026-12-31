//! 文本诊断页：文件信息、推荐编码、候选列表、可疑字符条、工具栏、内容预览与全部交互逻辑。

use std::sync::{Arc, Mutex};
use std::time::Instant;

use gpui::prelude::*;
use gpui::Focusable as _;
use gpui::{
    AnyElement, BoxShadow, Context, Rgba, SharedString, Window, div,
    point, px,
};

use super::app::{AppView, BusyKind, Page, StatusKind, elide_middle};
use super::theme::*;
use super::widgets::{self, BtnKind};
use crate::core::config::PREVIEW_MAX_LINES;
use crate::core::encodings::display_name;
use crate::core::probe::{self, Anomaly, ProbeResult};
use crate::core::textio;

const PREVIEW_MAX_CHARS: usize = 200_000;
const ANOMALY_TAG_LIMIT: usize = 400;
const FULL_READ_SOFT_LIMIT: u64 = 5 * 1024 * 1024;
const FULL_READ_HARD_LIMIT: u64 = 64 * 1024 * 1024;

impl AppView {
    // ------------------------------------------------------------------ 逻辑

    pub fn preview_status_meta(&self) -> String {
        let Some(path) = &self.pv.path else {
            return String::new();
        };
        let base = std::path::Path::new(path)
            .file_name()
            .map(|s| s.to_string_lossy().into_owned())
            .unwrap_or_else(|| path.clone());
        let mut text = format!("{} · {}", elide_middle(&base, 26), textio::human_size(self.pv.file_size));
        if !self.pv.selected_codec.is_empty() {
            text.push_str(&format!(" · 已预览 {}", display_name(&self.pv.selected_codec)));
        }
        text
    }

    fn preview_filtered(&self) -> Vec<ProbeResult> {
        self.pv
            .results
            .iter()
            .filter(|r| match self.pv.filter {
                1 => r.strict_ok,
                2 => !r.anomalies.is_empty(),
                _ => true,
            })
            .cloned()
            .collect()
    }

    fn preview_filter_label(&self) -> &'static str {
        match self.pv.filter {
            1 => "仅严格成功",
            2 => "仅异常>0",
            _ => "显示全部",
        }
    }

    pub fn preview_open_dialog(&mut self, cx: &mut Context<Self>) {
        if self.is_busy() && self.busy != Some(BusyKind::Probe) {
            self.set_warn("请先等待当前保存/读取任务完成，再打开其他文件");
            cx.notify();
            return;
        }
        let picked = rfd::FileDialog::new()
            .add_filter(
                "文本文件",
                &[
                    "txt", "log", "csv", "md", "json", "xml", "ini", "yaml", "yml", "html", "htm", "js",
                    "ts", "py", "rs", "c", "h", "cpp", "java", "sh", "bat", "ps1",
                ],
            )
            .add_filter("所有文件", &["*"])
            .pick_file();
        if let Some(path) = picked {
            let p = path.to_string_lossy().into_owned();
            self.preview_start_probe(&p, None, None, None, cx);
        }
    }

    pub fn preview_open_recent_path(&mut self, path: &str, cx: &mut Context<Self>) {
        if !std::path::Path::new(path).exists() {
            self.recent = crate::core::recent::remove_recent(path, None);
            self.show_message_dialog(
                cx,
                "提示",
                format!("文件不存在：\n{path}"),
                None,
                StatusKind::Warning,
            );
            cx.notify();
            return;
        }
        self.page = Page::Preview;
        self.add_menu_open = false;
        self.close_menu();
        self.preview_start_probe(path, None, None, None, cx);
    }

    pub fn preview_start_probe(
        &mut self,
        path: &str,
        prefer_codec: Option<&str>,
        origin: Option<&str>,
        origin_codec: Option<&str>,
        cx: &mut Context<Self>,
    ) {
        if self.is_busy() && self.busy != Some(BusyKind::Probe) {
            self.set_warn("请先等待当前保存/读取任务完成，再打开其他文件");
            cx.notify();
            return;
        }
        self.page = Page::Preview;
        self.close_menu();
        self.add_menu_open = false;
        let pv = &mut self.pv;
        pv.delivered = false;
        pv.return_context = if origin == Some("rename") {
            let code = origin_codec
                .or(prefer_codec)
                .unwrap_or("")
                .to_string();
            Some(("rename".to_string(), code))
        } else {
            None
        };
        pv.path = Some(path.to_string());
        let base = std::path::Path::new(path)
            .file_name()
            .map(|s| s.to_string_lossy().into_owned())
            .unwrap_or_else(|| path.to_string());
        pv.file_name = elide_middle(&base, 34);
        pv.file_meta = "读取中…".to_string();
        pv.file_size = 0;
        pv.results.clear();
        pv.selected_codec.clear();
        pv.filter = 0;
        pv.filter_open = false;
        pv.full_text = None;
        pv.full_codec = None;
        pv.editable = false;
        pv.jump_line = None;
        pv.anomaly_index = 0;
        pv.lines_count = 0;
        pv.rendered_chars = 0;
        pv.truncated_render = false;
        pv.fix = None;
        pv.fix_preview = false;

        self.set_status("正在后台探测文本编码…", StatusKind::Busy);
        self.busy = Some(BusyKind::Probe);
        let started = Instant::now();
        let slot: Arc<Mutex<Option<Result<(Vec<ProbeResult>, u64, f64), String>>>> = Arc::new(Mutex::new(None));
        let path_s = path.to_string();
        {
            let slot = slot.clone();
            std::thread::spawn(move || {
                let outcome = (|| -> Result<(Vec<ProbeResult>, u64, f64), String> {
                    let head = textio::read_head(&path_s, textio::DEFAULT_READ_LIMIT).map_err(|e| e.to_string())?;
                    let size = std::fs::metadata(&path_s).map(|m| m.len()).unwrap_or(head.len() as u64);
                    let cands: Vec<String> = crate::core::encodings::candidate_encodings()
                        .iter()
                        .map(|s| s.to_string())
                        .collect();
                    let results = probe::probe_all(&head, Some(&cands), &path_s, Some(probe::PROBE_TEXT_LIMIT));
                    let elapsed = started.elapsed().as_secs_f64();
                    Ok((results, size, elapsed))
                })();
                if let Ok(mut g) = slot.lock() {
                    *g = Some(outcome);
                }
            });
        }
        let prefer_s = prefer_codec.or(origin_codec).unwrap_or("").to_string();
        self.pending_probe = Some(super::app::PendingProbe { slot, prefer: prefer_s });
        self.ensure_busy_spin(cx);
        cx.spawn(async move |this, cx| {
            loop {
                cx.background_executor()
                    .timer(std::time::Duration::from_millis(50))
                    .await;
                let done = this
                    .update(cx, |this, cx| this.poll_background_probe(cx))
                    .unwrap_or(true);
                if done {
                    break;
                }
            }
        })
        .detach();
        cx.notify();
    }

    /// 后台探测轮询（结果为 Some 时在 UI 线程收尾，返回 true 结束轮询）。
    pub fn poll_background_probe(&mut self, cx: &mut Context<Self>) -> bool {
        let Some(pending) = self.pending_probe.as_ref() else {
            return true;
        };
        let taken = pending.slot.lock().ok().and_then(|mut g| g.take());
        let Some(outcome) = taken else {
            return false;
        };
        let prefer = pending.prefer.clone();
        self.pending_probe = None;
        let Some(path) = self.pv.path.clone() else {
            self.busy = None;
            return true;
        };
        self.finish_preview_probe(&path, outcome, &prefer, cx);
        true
    }

    pub fn finish_preview_probe(
        &mut self,
        path: &str,
        outcome: Result<(Vec<ProbeResult>, u64, f64), String>,
        prefer: &str,
        cx: &mut Context<Self>,
    ) {
        self.busy = None;
        let (results, size, elapsed) = match outcome {
            Ok(v) => v,
            Err(e) => {
                self.pv.path = None;
                self.pv.file_meta.clear();
                let msg = format!("探测失败：{e}");
                self.set_status(msg.clone(), StatusKind::Error);
                self.log_error(&format!("探测失败: {} ({})", path, e));
                self.show_toast(cx, msg, StatusKind::Error, None, 5000);
                self.refresh_status_meta();
                cx.notify();
                return;
            }
        };
        self.pv.file_size = size;
        self.pv.file_meta = format!("{} · 检测耗时 {:.1} 秒", textio::human_size(size), elapsed);
        self.recent = crate::core::recent::add_recent(path, None);
        if results.is_empty() {
            self.pv.results.clear();
            self.pv.selected_codec.clear();
            self.set_warn("探测完成：未找到可用候选编码");
            self.refresh_status_meta();
            cx.notify();
            return;
        }
        let target = results
            .iter()
            .find(|r| r.codec == prefer)
            .map(|r| r.codec.clone())
            .unwrap_or_else(|| results[0].codec.clone());
        let top = results[0].clone();
        let ambiguity = probe::cyrillic_ambiguity(&results);
        self.pv.results = results;
        self.preview_select_codec(&target, cx);
        let extra = if ambiguity.is_some() { "；前两名需人工判别" } else { "" };
        let kind = if ambiguity.is_some() { StatusKind::Warning } else { StatusKind::Idle };
        self.set_status(
            format!(
                "探测完成：共 {} 种候选，推荐 {}（评分 {:.1}）{}",
                self.pv.results.len(),
                top.display_name,
                top.score,
                extra
            ),
            kind,
        );
        self.refresh_status_meta();
        cx.notify();
    }

    pub fn preview_select_codec(&mut self, codec: &str, cx: &mut Context<Self>) {
        self.pv.selected_codec = codec.to_string();
        self.pv.jump_line = None;
        self.pv.anomaly_index = 0;
        self.pv.fix_preview = false;
        self.pv.fix = None;
        // 自动检测：当前编码解出的文本是否是可还原的双重编码乱码
        if let Some(res) = self.pv.selected_result() {
            let text = res.text.clone();
            if let Some(fix) = crate::core::autofix::detect_text_fix(&text, codec) {
                crate::core::log::info(
                    "autofix",
                    &format!(
                        "文本自动检测：{}（当前编码 {}，建议目标 {}，质量 {:.2} → {:.2}）",
                        fix.description, codec, fix.target_codec, fix.quality_before, fix.quality_after
                    ),
                );
                self.pv.fix = Some(fix);
            }
        }
        self.preview_rebuild_stats();
        cx.notify();
    }

    /// 切换「修复预览」：只在内存里显示修复后的文本，不落盘。
    pub fn preview_toggle_fix_preview(&mut self, cx: &mut Context<Self>) {
        if self.pv.fix.is_none() {
            return;
        }
        self.pv.fix_preview = !self.pv.fix_preview;
        self.pv.jump_line = None;
        self.pv.anomaly_index = 0;
        let msg = if self.pv.fix_preview {
            "正在预览自动修复结果（尚未保存）"
        } else {
            "已恢复为原编码的预览"
        };
        self.set_ok(msg);
        self.preview_rebuild_stats();
        cx.notify();
    }

    /// 保存自动修复后的文本：overwrite=false 另存为副本；true 覆盖原文件（保存对话框默认勾选备份 .bak）。
    pub fn preview_save_fixed(&mut self, overwrite: bool, cx: &mut Context<Self>) {
        if self.is_busy() {
            self.set_warn("请先等待当前任务完成");
            cx.notify();
            return;
        }
        let Some(fix) = self.pv.fix.clone() else {
            self.set_warn("当前文件没有可用的自动修复方案");
            cx.notify();
            return;
        };
        let Some(path) = self.pv.path.clone() else {
            return;
        };
        let codec = self.pv.selected_codec.clone();
        let data = match textio::read_all(&path) {
            Ok(d) => d,
            Err(e) => {
                let msg = format!("读取原文件失败：{e}");
                self.set_warn(msg.clone());
                self.show_toast(cx, msg, StatusKind::Error, None, 5000);
                cx.notify();
                return;
            }
        };
        let full = match textio::decode_text(&data, &codec, "replace") {
            Ok(t) => t,
            Err(e) => {
                let msg = format!("按当前编码解码全文失败：{}", e.reason);
                self.set_warn(msg.clone());
                self.show_toast(cx, msg, StatusKind::Error, None, 5000);
                cx.notify();
                return;
            }
        };
        let fixed_full = match crate::core::autofix::apply_text_fix(&full, &fix.mid_codec, &fix.target_codec) {
            Ok(t) => t,
            Err(e) => {
                let msg = format!("自动修复失败：{e}");
                self.set_warn(msg.clone());
                self.show_toast(cx, msg, StatusKind::Error, None, 5000);
                cx.notify();
                return;
            }
        };
        self.save_ctx = Some(super::dialogs::SaveCtx {
            codec: codec.clone(),
            full_text: fixed_full,
            introduced: 0,
            strict_ok: true,
            err_offset: 0,
            err_reason: String::new(),
        });
        let dest = if overwrite {
            path.clone()
        } else {
            self.default_save_path(&fix.target_codec, "utf-8")
        };
        crate::core::log::info(
            "autofix",
            &format!(
                "文本自动修复：{}（{} -> {}，{}）",
                if overwrite { "覆盖原文件（带备份）" } else { "另存为副本" },
                codec,
                fix.target_codec,
                dest
            ),
        );
        self.open_save_dialog(dest, false, cx);
        if overwrite {
            self.set_ok("将覆盖原文件：保存前自动生成 .bak 备份（可在对话框中修改路径 / 取消）");
        } else {
            self.set_ok("将修复结果另存为副本（可在对话框中修改路径与编码）");
        }
        cx.notify();
    }

    fn preview_rebuild_stats(&mut self) {
        let (text, _full) = self.preview_render_text();
        let chars = text.chars().count();
        let lines = count_lines(&text);
        self.pv.rendered_chars = chars;
        self.pv.lines_count = lines;
        let sel_full = self
            .pv
            .full_text
            .as_ref()
            .map(|_| self.pv.full_codec.as_deref() == Some(self.pv.selected_codec.as_str()))
            .unwrap_or(false);
        self.pv.truncated_render = if sel_full {
            false
        } else {
            match self.pv.selected_result() {
                Some(_) => {
                    let (limited, _) = self.preview_render_text();
                    let full_chars = self
                        .pv
                        .selected_result()
                        .map(|r| r.text.chars().count())
                        .unwrap_or(0);
                    limited.chars().count() < full_chars || self.pv.lines_count >= PREVIEW_MAX_LINES
                }
                None => false,
            }
        };
        self.preview_find_recompute();
    }

    fn preview_find_recompute(&mut self) {
        self.pv.find_matches.clear();
        let q = self.pv.find_query.trim().to_lowercase();
        if q.is_empty() || q.starts_with(':') {
            return;
        }
        let qchars: Vec<char> = q.chars().collect();
        let (text, _) = self.preview_render_text();
        for (li, line) in text.split('\n').enumerate() {
            let line = line.strip_suffix('\r').unwrap_or(line);
            let low: Vec<char> = line.chars().map(|c| c.to_lowercase().next().unwrap_or(c)).collect();
            if low.len() < qchars.len() {
                continue;
            }
            let mut i = 0;
            while i + qchars.len() <= low.len() {
                if low[i..i + qchars.len()] == qchars[..] {
                    self.pv.find_matches.push((li + 1, i, qchars.len()));
                    i += qchars.len();
                } else {
                    i += 1;
                }
            }
        }
        if self.pv.find_index >= self.pv.find_matches.len() {
            self.pv.find_index = 0;
        }
    }

    // ---- 页内查找 / 跳转 / 剪贴板诊断 / 修复对比

    pub fn preview_find_focus(&mut self, window: &mut Window, cx: &mut Context<Self>) {
        if self.pv.path.is_none() {
            return;
        }
        self.pv.find_open = true;
        self.close_menu();
        let h = self.search_input.read(cx).focus_handle(cx);
        window.focus(&h, cx);
        cx.notify();
    }

    pub fn preview_find_changed(&mut self, text: &str, cx: &mut Context<Self>) {
        self.pv.find_query = text.to_string();
        self.pv.find_index = 0;
        let q = text.trim().to_string();
        if let Some(line_no) = q.strip_prefix(':').and_then(|s| s.parse::<usize>().ok()) {
            self.preview_goto_line(line_no);
            cx.notify();
            return;
        }
        self.preview_recompute_matches_only();
        if let Some((line, _, _)) = self.pv.find_matches.first().cloned() {
            self.preview_goto_line(line);
        }
        cx.notify();
    }

    fn preview_recompute_matches_only(&mut self) {
        self.pv.find_matches.clear();
        let q = self.pv.find_query.trim().to_lowercase();
        if q.is_empty() || q.starts_with(':') {
            return;
        }
        let qchars: Vec<char> = q.chars().collect();
        let (text, _) = self.preview_render_text();
        for (li, line) in text.split('\n').enumerate() {
            let line = line.strip_suffix('\r').unwrap_or(line);
            let low: Vec<char> = line.chars().map(|c| c.to_lowercase().next().unwrap_or(c)).collect();
            if low.len() < qchars.len() {
                continue;
            }
            let mut i = 0;
            while i + qchars.len() <= low.len() {
                if low[i..i + qchars.len()] == qchars[..] {
                    self.pv.find_matches.push((li + 1, i, qchars.len()));
                    i += qchars.len();
                } else {
                    i += 1;
                }
            }
        }
    }

    pub fn preview_find_next(&mut self, back: bool, cx: &mut Context<Self>) {
        let n = self.pv.find_matches.len();
        if n == 0 {
            return;
        }
        let cur = self.pv.find_index % n;
        let next = if back { (cur + n - 1) % n } else { (cur + 1) % n };
        self.pv.find_index = next;
        let (line, _, _) = self.pv.find_matches[next];
        self.preview_goto_line(line);
        cx.notify();
    }

    pub fn preview_goto_line(&mut self, line_no: usize) {
        let total = self.pv.lines_count.max(1);
        let l = line_no.clamp(1, total);
        self.pv.jump_line = Some(l);
        let y = l.saturating_sub(1) as f32 * 19.0;
        self.pv_scroll.set_offset(gpui::point(gpui::px(0.0), gpui::px(-y)));
    }

    pub fn preview_toggle_fix_compare(&mut self, cx: &mut Context<Self>) {
        if self.pv.fix.is_none() {
            return;
        }
        self.pv.fix_compare = !self.pv.fix_compare;
        cx.notify();
    }

    pub fn preview_clipboard_diagnose(&mut self, cx: &mut Context<Self>) {
        let Some(text) = cx.read_from_clipboard().and_then(|c| c.text()) else {
            self.set_warn("剪贴板中没有文本");
            self.show_toast(cx, "剪贴板中没有文本", StatusKind::Warning, None, 3000);
            cx.notify();
            return;
        };
        if text.is_empty() {
            self.set_warn("剪贴板中没有文本");
            cx.notify();
            return;
        }
        let dir = crate::core::config::get_user_dir().join("clipboard");
        let _ = std::fs::create_dir_all(&dir);
        let p = dir.join("clipboard.txt");
        if let Err(e) = std::fs::write(&p, text.as_bytes()) {
            self.set_warn(format!("写入剪贴板临时文件失败：{e}"));
            cx.notify();
            return;
        }
        let path = p.to_string_lossy().into_owned();
        self.page = Page::Preview;
        self.close_menu();
        self.preview_start_probe(&path, Some("utf-8"), None, None, cx);
        self.set_status("已载入剪贴板文本，正在诊断…", StatusKind::Busy);
        self.show_toast(cx, "已载入剪贴板文本，正在诊断…", StatusKind::Busy, None, 3000);
        cx.notify();
    }

    /// 当前应显示的预览文本（可能是截断后的；修复预览时为修复后的文本）。
    pub fn preview_render_text(&self) -> (String, bool) {
        if self.pv.fix_preview {
            if let Some(fix) = &self.pv.fix {
                return (fix.text.clone(), false);
            }
        }
        let Some(res) = self.pv.selected_result() else {
            return (String::new(), false);
        };
        let full_matches = self
            .pv
            .full_text
            .as_ref()
            .filter(|_| self.pv.full_codec.as_deref() == Some(res.codec.as_str()));
        if let Some(full) = full_matches {
            return (full.clone(), true);
        }
        let base = res.text.as_str();
        let mut lines: Vec<&str> = base.split('\n').collect();
        let mut limited = false;
        if lines.len() > PREVIEW_MAX_LINES {
            lines.truncate(PREVIEW_MAX_LINES);
            limited = true;
        }
        let mut out = lines.join("\n");
        let chars: Vec<char> = out.chars().collect();
        if chars.len() > PREVIEW_MAX_CHARS {
            out = chars[..PREVIEW_MAX_CHARS].iter().collect();
            limited = true;
        }
        let _ = limited;
        (out, false)
    }

    pub fn preview_set_filter(&mut self, idx: usize, cx: &mut Context<Self>) {
        self.pv.filter = idx;
        self.pv.filter_open = false;
        let filtered = self.preview_filtered();
        if filtered.is_empty() {
            self.pv.selected_codec.clear();
            self.pv.full_text = None;
            self.pv.full_codec = None;
            self.pv.fix = None;
            self.pv.fix_preview = false;
            self.preview_rebuild_stats();
            cx.notify();
            return;
        }
        if !filtered.iter().any(|r| r.codec == self.pv.selected_codec) {
            let codec = filtered[0].codec.clone();
            self.preview_select_codec(&codec, cx);
        } else {
            cx.notify();
        }
        self.refresh_status_meta();
    }

    pub fn preview_reprobe(&mut self, cx: &mut Context<Self>) {
        if self.is_busy() {
            return;
        }
        let Some(path) = self.pv.path.clone() else {
            return;
        };
        let prefer = if self.pv.selected_codec.is_empty() {
            None
        } else {
            Some(self.pv.selected_codec.clone())
        };
        if let Some((_, code)) = self.pv.return_context.clone() {
            self.preview_start_probe(&path, prefer.as_deref(), Some("rename"), Some(&code), cx);
        } else {
            self.preview_start_probe(&path, prefer.as_deref(), None, None, cx);
        }
    }

    pub fn preview_toggle_editable(&mut self, cx: &mut Context<Self>) {
        if self.is_busy() {
            return;
        }
        if self.pv.selected_codec.is_empty() {
            return;
        }
        self.pv.editable = !self.pv.editable;
        if self.pv.editable {
            self.set_ok("预览区已解锁编辑：修改仅用于临时查看，不会写回原文件；保存请用「另存为…」");
        } else {
            self.set_ok("预览区已恢复只读");
        }
        cx.notify();
    }

    pub(super) fn guard_full_read(&mut self, action: &str, cx: &mut Context<Self>) -> bool {
        let size = self.pv.file_size.max(
            self.pv
                .path
                .as_ref()
                .and_then(|p| std::fs::metadata(p).ok())
                .map(|m| m.len())
                .unwrap_or(0),
        );
        if size > FULL_READ_HARD_LIMIT {
            let msg = format!(
                "文件大小 {} 超过上限 {}，无法{}。请先拆分文件，或只使用预览与诊断报告功能。",
                textio::human_size(size),
                textio::human_size(FULL_READ_HARD_LIMIT),
                action
            );
            self.set_status(msg.clone(), StatusKind::Error);
            self.show_toast(cx, msg, StatusKind::Error, None, 7000);
            cx.notify();
            return false;
        }
        if size > FULL_READ_SOFT_LIMIT {
            let msg = format!(
                "文件大小 {}，{}需要把整个文件读入内存，可能需要数秒到数十秒。\n\n是否继续？",
                textio::human_size(size),
                action
            );
            let action_id = if action.contains("复制") {
                super::dialogs::ConfirmAction::CopyText
            } else if action.contains("转码保存") {
                super::dialogs::ConfirmAction::SaveSoft
            } else {
                super::dialogs::ConfirmAction::FullText
            };
            self.show_confirm_dialog(cx, "确认", msg, Some("取消"), "继续", StatusKind::Warning, action_id);
            return false;
        }
        true
    }

    pub fn preview_show_full(&mut self, cx: &mut Context<Self>) {
        if self.is_busy() {
            return;
        }
        let (Some(path), codec) = (self.pv.path.clone(), self.pv.selected_codec.clone()) else {
            self.set_warn("请先打开文件并在左侧选择一种编码");
            self.show_toast(cx, "请先打开文件并在左侧选择一种编码", StatusKind::Warning, None, 3000);
            cx.notify();
            return;
        };
        if codec.is_empty() {
            self.set_warn("请先打开文件并在左侧选择一种编码");
            self.show_toast(cx, "请先打开文件并在左侧选择一种编码", StatusKind::Warning, None, 3000);
            cx.notify();
            return;
        }
        if !self.guard_full_read("显示全文", cx) {
            return;
        }
        self.preview_show_full_inner(&path, &codec, cx);
    }

    pub fn preview_show_full_inner(&mut self, path: &str, codec: &str, cx: &mut Context<Self>) {
        self.set_status(format!("正在读取全文（{codec}）…"), StatusKind::Busy);
        self.busy = Some(BusyKind::FullText);
        match textio::read_full_text(path, codec) {
            Ok(text) => {
                self.busy = None;
                let len = text.chars().count();
                if self.pv.selected_codec == codec {
                    self.pv.full_text = Some(text);
                    self.pv.full_codec = Some(codec.to_string());
                    self.preview_rebuild_stats();
                    self.set_ok(format!("已显示全文（{}，{} 字符）", display_name(codec), len));
                } else {
                    self.set_warn(format!(
                        "全文已加载（{}），但当前选中的编码已变化，未切换预览",
                        display_name(codec)
                    ));
                }
            }
            Err(e) => {
                self.busy = None;
                self.set_status(format!("读取全文失败：{e}"), StatusKind::Error);
                self.show_toast(cx, format!("读取全文失败：{e}"), StatusKind::Error, None, 5000);
            }
        }
        cx.notify();
    }

    pub fn preview_copy_text(&mut self, cx: &mut Context<Self>) {
        if self.is_busy() {
            return;
        }
        let (Some(path), codec) = (self.pv.path.clone(), self.pv.selected_codec.clone()) else {
            self.set_warn("请先打开文件并在左侧选择一种编码");
            self.show_toast(cx, "请先打开文件并在左侧选择一种编码", StatusKind::Warning, None, 3000);
            cx.notify();
            return;
        };
        if codec.is_empty() {
            self.set_warn("请先打开文件并在左侧选择一种编码");
            self.show_toast(cx, "请先打开文件并在左侧选择一种编码", StatusKind::Warning, None, 3000);
            cx.notify();
            return;
        }
        if !self.guard_full_read("复制全文", cx) {
            return;
        }
        self.preview_copy_inner(&path, &codec, cx);
    }

    pub fn preview_copy_inner(&mut self, path: &str, codec: &str, cx: &mut Context<Self>) {
        self.set_status("正在读取全文用于复制…", StatusKind::Busy);
        self.busy = Some(BusyKind::Copy);
        match textio::read_full_text(path, codec) {
            Ok(text) => {
                self.busy = None;
                let n = text.chars().count();
                cx.write_to_clipboard(gpui::ClipboardItem::new_string(text));
                self.log_info(&format!("已复制 {} 字符到剪贴板", n));
                let msg = format!("已复制 {n} 个字符到剪贴板");
                self.set_status(msg.clone(), StatusKind::Success);
                self.show_toast(cx, msg, StatusKind::Success, None, 3500);
            }
            Err(e) => {
                self.busy = None;
                self.show_toast(cx, format!("复制失败：{e}"), StatusKind::Error, None, 5000);
            }
        }
        cx.notify();
    }

    pub fn preview_open_external(&mut self, notepad: bool, cx: &mut Context<Self>) {
        let Some(path) = self.pv.path.clone() else {
            self.show_toast(cx, "请先打开文件", StatusKind::Warning, None, 3000);
            return;
        };
        let res = if notepad {
            super::app::open_in_notepad(&path)
        } else {
            super::app::open_in_default(&path)
        };
        match res {
            Ok(()) => {
                if notepad {
                    self.set_ok(format!("已用记事本打开：{path}"));
                } else {
                    self.set_ok(format!("已在默认程序中打开：{path}"));
                }
            }
            Err(e) => {
                if notepad {
                    self.show_toast(cx, format!("无法用记事本打开：{e}"), StatusKind::Error, None, 4000);
                } else {
                    self.show_toast(cx, format!("无法打开文件：{e}"), StatusKind::Error, None, 4000);
                }
            }
        }
        cx.notify();
    }

    pub fn preview_export_report(&mut self, _window: &mut Window, cx: &mut Context<Self>) {
        let Some(path) = self.pv.path.clone() else {
            self.show_toast(cx, "请先打开并探测一个文本文件", StatusKind::Warning, None, 3000);
            return;
        };
        if self.pv.results.is_empty() {
            self.show_toast(cx, "请先打开并探测一个文本文件", StatusKind::Warning, None, 3000);
            return;
        }
        let p = std::path::Path::new(&path);
        let stem = p.file_stem().map(|s| s.to_string_lossy().into_owned()).unwrap_or_default();
        let dir = p.parent().map(|d| d.to_path_buf()).unwrap_or_default();
        let default_name = format!("{stem}_encoding_report.md");
        let picked = rfd::FileDialog::new()
            .set_directory(dir)
            .set_file_name(&default_name)
            .add_filter("Markdown", &["md"])
            .add_filter("JSON", &["json"])
            .save_file();
        let Some(dest) = picked else {
            return;
        };
        let mut dest_str = dest.to_string_lossy().into_owned();
        if dest.extension().is_none() {
            dest_str.push_str(".md");
        }
        let data = match textio::read_head(&path, textio::DEFAULT_READ_LIMIT) {
            Ok(d) => d,
            Err(e) => {
                self.show_toast(cx, format!("导出失败：{e}"), StatusKind::Error, None, 5000);
                cx.notify();
                return;
            }
        };
        let report = crate::core::report::build_report(&path, &data, &self.pv.results);
        match crate::core::report::export_report(&dest_str, &report) {
            Ok(out) => {
                self.log_info(&format!("诊断报告已导出: {out}"));
                let msg = format!("诊断报告已导出：{out}");
                self.set_status(msg.clone(), StatusKind::Success);
                self.show_toast(cx, msg, StatusKind::Success, None, 4500);
            }
            Err(e) => {
                self.show_toast(cx, format!("导出失败：{e}"), StatusKind::Error, None, 5000);
            }
        }
        self.reload_log_if_visible();
        cx.notify();
    }

    pub fn preview_apply_to_rename(&mut self, cx: &mut Context<Self>) {
        let codec = self.pv.selected_codec.clone();
        if self.pv.path.is_none() || codec.is_empty() {
            self.set_warn("请先打开文件并在左侧选择一种编码");
            self.show_toast(cx, "请先打开文件并在左侧选择一种编码", StatusKind::Warning, None, 3000);
            cx.notify();
            return;
        }
        self.apply_encoding_to_rename(&codec, cx);
        self.pv.delivered = true;
        self.log_info(&format!("已将编码 {codec} 应用到文件名转换"));
        self.show_toast(
            cx,
            format!("已将编码 {codec} 写入文件名转换的源编码"),
            StatusKind::Success,
            None,
            3500,
        );
        cx.notify();
    }

    pub fn apply_encoding_to_rename(&mut self, codec: &str, cx: &mut Context<Self>) {
        // 与 RenamePage.apply_encoding_from_preview 对齐
        let old_src = self.wb.src.clone();
        let old_dst = self.wb.dst.clone();
        let mut note = String::new();
        let norm = |s: &str| crate::core::encodings::normalize(s);
        self.manual_encoding = true;
        let mut dst = old_dst.clone();
        if norm(&old_dst) == norm(codec) {
            let alt = if norm(&old_src) != norm(codec) {
                old_src.clone()
            } else if norm(codec) != "utf-8" {
                "utf-8".to_string()
            } else {
                "gbk".to_string()
            };
            dst = alt.clone();
            note = format!("（目标编码已自动换为 {}，避免与源编码相同）", display_name(&alt));
        }
        self.wb.set_encoding(Some(codec), Some(&dst));
        self.set_ok(format!("已将编码 {codec} 写入文件名转换的源编码{note}"));
        cx.notify();
    }

    pub fn preview_return_to_rename(&mut self, cx: &mut Context<Self>) {
        let codec = self.pv.selected_codec.clone();
        if self.pv.path.is_none() || codec.is_empty() {
            self.set_warn("请先打开文件并在左侧选择一种编码");
            self.show_toast(cx, "请先打开文件并在左侧选择一种编码", StatusKind::Warning, None, 3000);
            cx.notify();
            return;
        }
        self.return_encoding_from_preview(&codec, cx);
        self.pv.delivered = true;
        self.log_info(&format!("已带回编码 {codec} 返回文件名转换"));
        cx.notify();
    }

    pub fn return_encoding_from_preview(&mut self, codec: &str, cx: &mut Context<Self>) {
        let file_path = self.pv.path.clone().unwrap_or_default();
        let scoped = self
            .pv
            .return_context
            .as_ref()
            .map(|(origin, _)| origin == "rename")
            .unwrap_or(false);
        let path_arg = if scoped { file_path } else { String::new() };
        let res = self.wb.apply_returned_encoding(codec, &path_arg);
        match res {
            "unchanged" => {
                self.set_ok(format!("编码未变（{codec}），已有扫描结果保持可用"));
                self.show_toast(cx, format!("已带回编码 {codec}，结果保持可用"), StatusKind::Success, None, 3500);
            }
            "override_set" => {
                let msg = if self.wb.rows.len() > 1 {
                    format!("已仅将该文件的源编码设为 {codec}，其余文件保持原方案与结果")
                } else {
                    format!("已仅将该文件的源编码设为 {codec}")
                };
                self.set_ok(msg);
                self.show_toast(cx, format!("已带回编码 {codec}"), StatusKind::Success, None, 3500);
            }
            "override_cleared" => {
                self.set_ok(format!(
                    "该文件已恢复跟随全局源编码：{}",
                    display_name(&self.wb.src)
                ));
                self.show_toast(cx, "已恢复跟随全局源编码", StatusKind::Busy, None, 3000);
            }
            "changed" => {
                self.set_warn(format!("源编码已改为 {codec}，旧结果已过期，请点击「重新扫描」"));
                self.show_toast(
                    cx,
                    format!("源编码已更新为 {codec}，请重新扫描"),
                    StatusKind::Warning,
                    None,
                    4000,
                );
            }
            "out_of_scope" => {
                self.set_warn("该文件不在当前任务列表中，未改动文件名转换的编码设置；可先在左侧「+」添加它再带回编码");
                self.show_toast(cx, "该文件不在当前任务中，未应用带回的编码", StatusKind::Busy, None, 3500);
            }
            "seeded" => {
                self.manual_encoding = true;
                self.wb.set_filter(crate::core::workbench::FILTER_ALL);
                self.wb.set_query("");
                self.search_input.update(cx, |i, cx| i.clear(cx));
                if self.wb.same_encoding() {
                    let alt = if crate::core::encodings::normalize(&self.wb.src) != "gbk" {
                        "gbk"
                    } else {
                        "utf-8"
                    };
                    let alt = alt.to_string();
                    self.wb.set_encoding(None, Some(&alt));
                }
                self.refresh_schemes_apply(false);
                let dst = self.wb.dst.clone();
                self.set_ok(format!(
                    "已以该文件作为唯一来源，源编码 {codec}、目标编码 {dst}；点击「扫描预览」开始"
                ));
                self.show_toast(cx, format!("已带回编码 {codec}，点击「扫描预览」开始"), StatusKind::Busy, None, 3500);
            }
            _ => {}
        }
        self.page = Page::Rename;
        self.add_menu_open = false;
        self.close_menu();
        self.refresh_status_meta();
    }

    pub fn preview_locate_anomaly(&mut self, cx: &mut Context<Self>) {
        let Some(res) = self.pv.selected_result().cloned() else {
            return;
        };
        let rendered_chars = self.pv.rendered_chars;
        let visible: Vec<Anomaly> = res
            .anomalies
            .iter()
            .filter(|a| a.start < rendered_chars)
            .take(ANOMALY_TAG_LIMIT)
            .cloned()
            .collect();
        if visible.is_empty() {
            self.show_toast(
                cx,
                "该片段位于未加载的预览范围之外，请先在「更多」中选择「用此编码显示全文」",
                StatusKind::Busy,
                None,
                4000,
            );
            cx.notify();
            return;
        }
        let idx = self.pv.anomaly_index % visible.len();
        let a = &visible[idx];
        let line = a.line.max(1);
        self.pv.jump_line = Some(line);
        let y = (line.saturating_sub(1)) as f32 * 19.0;
        self.pv_scroll.set_offset(point(px(0.0), px(-y)));
        self.pv.anomaly_index = (idx + 1) % visible.len();
        cx.notify();
    }

    // ------------------------------------------------------------------ 渲染

    pub fn render_preview(&mut self, _window: &mut Window, cx: &mut Context<Self>) -> AnyElement {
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
                                .child("工作区 02 · 文本诊断"),
                        ),
                )
                .child(
                    div()
                        .mt(px(4.0))
                        .text_size(px(F_HERO))
                        .line_height(px(30.0))
                        .font_weight(gpui::FontWeight::BOLD)
                        .text_color(TEXT_STRONG)
                        .child("文本诊断与预览"),
                )
                .child(
                    div()
                        .mt(px(4.0))
                        .text_size(px(F_SMALL))
                        .line_height(px(18.0))
                        .text_color(TEXT_SECONDARY)
                        .child("识别文件的真实编码：点选候选即可即时预览，确认后可另存，或把编码带回文件名转换。"),
                ),
        );

        let content_w = self.window_width - SIDEBAR_W - if self.rail_hidden { 24.0 } else { RAIL_W };
        let narrow = content_w < 700.0;
        let left_w = if narrow { 236.0 } else { 340.0 };

        let body = div()
            .flex()
            .flex_row()
            .flex_1()
            .min_h_0()
            .w_full()
            .px(px(28.0))
            .pb(px(14.0))
            .child(self.render_preview_left(left_w, narrow, cx))
            .child(
                div()
                    .flex()
                    .flex_col()
                    .flex_1()
                    .min_w_0()
                    .h_full()
                    .pl(px(if narrow { 12.0 } else { 16.0 }))
                    .child(self.render_suspicious_banner(cx))
                    .child(self.render_autofix_banner(cx))
                    .child(self.render_preview_toolbar(cx))
                    .child(self.render_preview_content(cx)),
            );
        root = root.child(body);
        root.into_any_element()
    }

    fn render_preview_left(&mut self, left_w: f32, _narrow: bool, cx: &mut Context<Self>) -> AnyElement {
        let has_file = self.pv.path.is_some();
        let name = if has_file && !self.pv.file_name.is_empty() {
            self.pv.file_name.clone()
        } else {
            "尚未打开文件".to_string()
        };
        let meta = if !has_file {
            "打开文本文件后显示大小与耗时".to_string()
        } else if self.pv.file_meta.is_empty() {
            "读取中…".to_string()
        } else {
            self.pv.file_meta.clone()
        };

        let mut card = widgets::card()
            .flex()
            .flex_col()
            .flex_none()
            .w(px(left_w))
            .h_full()
            .overflow_hidden();

        // 文件信息
        card = card.child(
            div()
                .flex()
                .items_center()
                .flex_none()
                .px(px(18.0))
                .pt(px(16.0))
                .pb(px(12.0))
                .gap(px(10.0))
                .child(
                    div()
                        .flex()
                        .items_center()
                        .justify_center()
                        .flex_none()
                        .size(px(44.0))
                        .rounded(px(13.0))
                        .bg(PRIMARY_SOFT)
                        .child(widgets::icon(super::icons::DOC, 21.0, PRIMARY_SOFT_FG)),
                )
                .child(
                    div()
                        .flex()
                        .flex_col()
                        .flex_1()
                        .min_w_0()
                        .child(
                            div()
                                .text_size(px(F_BODY))
                                .line_height(px(19.0))
                                .font_weight(gpui::FontWeight::BOLD)
                                .text_color(TEXT_PRIMARY)
                                .truncate()
                                .child(name),
                        )
                        .child(
                            div()
                                .mt(px(2.0))
                                .text_size(px(F_SMALL))
                                .line_height(px(16.0))
                                .text_color(TEXT_MUTED)
                                .truncate()
                                .child(meta),
                        ),
                ),
        );

        // 推荐编码卡
        let top = self.pv.results.first().cloned();
        let ambiguity = if self.pv.results.len() >= 2 {
            probe::cyrillic_ambiguity(&self.pv.results)
        } else {
            None
        };
        let (rbg, rborder) = if top.is_none() {
            (BG_SUBTLE, BORDER)
        } else if ambiguity.is_some() {
            (WARNING_BG, WARNING_BORDER)
        } else {
            (PRIMARY_SOFT, PRIMARY_SOFT_BORDER)
        };
        let acc = if top.is_none() {
            TEXT_MUTED
        } else if ambiguity.is_some() {
            WARNING
        } else {
            PRIMARY
        };
        let value_color = if top.is_none() {
            TEXT_MUTED
        } else if ambiguity.is_some() {
            WARNING
        } else {
            PRIMARY_HOVER
        };
        let sub_color = if top.is_none() {
            TEXT_MUTED
        } else if ambiguity.is_some() {
            WARNING
        } else {
            PRIMARY_SOFT_FG
        };

        let (value_text, sub_text) = match &top {
            None => {
                let sub = if !has_file {
                    "打开文件后显示推荐编码"
                } else if self.pv.file_meta == "读取中…" || self.pv.file_meta.is_empty() {
                    "正在探测编码…"
                } else {
                    "未得到候选编码，可尝试切换编码组合或检查文件是否损坏"
                };
                ("—".to_string(), sub.to_string())
            }
            Some(t) => {
                let conf = t.plausibility * 100.0;
                let sub = if let Some(amb) = &ambiguity {
                    amb.clone()
                } else if self.pv.results.len() == 1 {
                    format!("置信度 {:.1}% · 唯一候选", conf)
                } else {
                    let second = &self.pv.results[1];
                    let gap = t.score - second.score;
                    let gap_text = if gap >= 10.0 {
                        "与第二名差距明显".to_string()
                    } else {
                        format!("领先第二名 {:.1} 分", gap)
                    };
                    format!("置信度 {:.1}% · {}", conf, gap_text)
                };
                (t.display_name.clone(), sub)
            }
        };

        let mut rec = div()
            .flex()
            .flex_col()
            .flex_none()
            .rounded(px(13.0))
            .bg(rbg)
            .border_1()
            .border_color(rborder)
            .px(px(14.0))
            .py(px(12.0))
            .child(
                div()
                    .text_size(px(F_EYEBROW))
                    .line_height(px(13.0))
                    .font_weight(gpui::FontWeight::BOLD)
                    .text_color(acc)
                    .child("推荐编码"),
            );
        let mut value_row = div()
            .mt(px(5.0))
            .mb(px(4.0))
            .flex()
            .flex_row()
            .items_center()
            .gap(px(8.0))
            .child(
                div()
                    .flex_none()
                    .text_size(px(F_TITLE))
                    .line_height(px(20.0))
                    .font_weight(gpui::FontWeight::BOLD)
                    .text_color(value_color)
                    .child(value_text),
            );
        if top.is_some() {
            let pill_el = if ambiguity.is_some() {
                widgets::pill("需人工判别", WARNING_BORDER, WARNING, 10.67, true, 8.0, 3.0)
            } else {
                widgets::pill("首选", GOLD_BRIGHT, BG_HEADER, 10.67, true, 8.0, 3.0)
            };
            value_row = value_row.child(pill_el);
        }
        rec = rec.child(value_row).child(
            div()
                .text_size(px(F_SMALL))
                .line_height(px(17.0))
                .text_color(sub_color)
                .whitespace_normal()
                .child(sub_text),
        );
        card = card.child(div().flex_none().px(px(16.0)).pb(px(10.0)).child(rec));

        // 候选头
        let filtered = self.preview_filtered();
        let total = self.pv.results.len();
        let cand_title = if !has_file || total == 0 {
            if has_file && total == 0 && !self.pv.file_meta.is_empty() && self.pv.file_meta != "读取中…" && self.pv.results.is_empty() && self.pv.path.is_some() {
                "全部候选（0 项）".to_string()
            } else {
                "全部候选".to_string()
            }
        } else if self.pv.filter != 0 {
            format!("筛选结果（{} / {} 项）", filtered.len(), total)
        } else {
            format!("全部候选（共 {} 项）", total)
        };
        let filter_label = self.preview_filter_label();
        let filter_open = self.pv.filter_open;

        card = card.child(
            div()
                .flex()
                .items_center()
                .flex_none()
                .px(px(18.0))
                .pt(px(2.0))
                .pb(px(6.0))
                .gap(px(8.0))
                .child(
                    div()
                        .flex_1()
                        .min_w_0()
                        .truncate()
                        .text_size(px(F_SMALL))
                        .line_height(px(17.0))
                        .font_weight(gpui::FontWeight::BOLD)
                        .text_color(TEXT_MUTED)
                        .child(cand_title),
                )
                .child(
                    div()
                        .flex()
                        .items_center()
                        .flex_none()
                        .h(px(28.0))
                        .px(px(8.0))
                        .gap(px(4.0))
                        .rounded(px(8.0))
                        .cursor_pointer()
                        .text_size(px(F_SMALL))
                        .line_height(px(16.0))
                        .text_color(TEXT_SECONDARY)
                        .hover(|s| s.bg(BG_SUBTLE))
                        .on_mouse_down(gpui::MouseButton::Left, cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                            this.pv.filter_open = !this.pv.filter_open;
                            this.close_menu();
                            cx.notify();
                        }))
                        .child(filter_label)
                        .child(widgets::icon(super::icons::CHEVRON_DOWN, 12.0, TEXT_MUTED)),
                ),
        );
        if filter_open {
            let mut opts = div()
                .flex()
                .flex_col()
                .flex_none()
                .mx(px(12.0))
                .mb(px(6.0))
                .rounded(px(10.0))
                .bg(BG_CARD)
                .border_1()
                .border_color(BORDER)
                .shadow(vec![BoxShadow::new(px(0.0), px(4.0), Rgba { r: 0.0, g: 0.0, b: 0.0, a: 0.14 }.into())]);
            let labels = ["显示全部", "仅严格成功", "仅异常>0"];
            for (i, label) in labels.iter().enumerate() {
                let sel = self.pv.filter == i;
                let mut row = div()
                    .flex()
                    .items_center()
                    .flex_none()
                    .h(px(28.0))
                    .px(px(10.0))
                    .text_size(px(F_SMALL))
                    .line_height(px(17.0))
                    .cursor_pointer()
                    .hover(|s| s.bg(BG_SUBTLE))
                    .on_mouse_down(gpui::MouseButton::Left, cx.listener(move |this, _ev: &gpui::MouseDownEvent, _window, cx| {
                        this.preview_set_filter(i, cx);
                    }))
                    .child(*label);
                if sel {
                    row = row.bg(PRIMARY_SOFT).text_color(PRIMARY_SOFT_FG).font_weight(gpui::FontWeight::BOLD);
                } else {
                    row = row.text_color(TEXT_PRIMARY);
                }
                opts = opts.child(row);
            }
            card = card.child(opts);
        }

        // 候选列表
        let mut list = div()
            .flex()
            .flex_col()
            .flex_1()
            .min_h_0()
            .px(px(8.0))
            .pb(px(10.0))
            .gap(px(1.0))
            .id("pv-cands")
            .overflow_y_scroll()
            .track_scroll(&self.pv_cand_scroll);
        if filtered.is_empty() {
            let msg = if !has_file {
                "打开文件后，这里会按置信度从高到低列出候选编码"
            } else if self.pv.results.is_empty() {
                if self.pv.file_meta == "读取中…" || self.pv.file_meta.is_empty() {
                    "正在后台探测编码…"
                } else {
                    "未得到候选编码结果"
                }
            } else {
                "当前过滤器下没有候选项，请切换过滤器"
            };
            list = list.child(
                div()
                    .flex()
                    .flex_col()
                    .flex_none()
                    .items_center()
                    .px(px(10.0))
                    .py(px(28.0))
                    .text_size(px(F_SMALL))
                    .line_height(px(18.0))
                    .text_color(TEXT_MUTED)
                    .whitespace_normal()
                    .child(msg),
            );
        } else {
            let top_codec = self.pv.results.first().map(|r| r.codec.clone());
            for res in &filtered {
                let sel = res.codec == self.pv.selected_codec;
                let is_top = top_codec.as_deref() == Some(res.codec.as_str());
                let codec = res.codec.clone();
                let name_color = if sel { TEXT_STRONG } else { TEXT_PRIMARY };
                let score_color = if sel { TEXT_SECONDARY } else { TEXT_MUTED };
                let track = if sel { BORDER_STRONG } else { BORDER };
                let fill = if sel { TEXT_SECONDARY } else { TEXT_FAINT };
                let mut row = div()
                    .relative()
                    .flex()
                    .items_center()
                    .flex_none()
                    .h(px(40.0))
                    .w_full()
                    .px(px(16.0))
                    .gap(px(8.0))
                    .rounded(px(10.0))
                    .border_1()
                    .cursor_pointer();
                row = if sel {
                    row.bg(TREE_SELECT).border_color(BORDER)
                } else {
                    row.border_color(gpui::transparent_black()).hover(|s| s.bg(BG_SUBTLE).border_color(BORDER_LIGHT))
                };
                if sel {
                    row = row.child(
                        div()
                            .absolute()
                            .left(px(5.0))
                            .top(px(11.0))
                            .w(px(3.0))
                            .h(px(18.0))
                            .rounded(px(1.5))
                            .bg(TEXT_SECONDARY),
                    );
                }
                row = row
                    .on_mouse_down(gpui::MouseButton::Left, cx.listener(move |this, _ev: &gpui::MouseDownEvent, _window, cx| {
                        this.preview_select_codec(&codec, cx);
                    }))
                    .child(
                        div()
                            .flex_none()
                            .text_size(px(F_SMALL))
                            .line_height(px(17.0))
                            .font_weight(gpui::FontWeight::BOLD)
                            .text_color(name_color)
                            .child(res.display_name.clone()),
                    );
                if is_top {
                    row = row.child(widgets::pill("推荐", PRIMARY, FG_ON_ACCENT, 10.67, true, 6.0, 2.0));
                }
                row = row
                    .child(
                        div().flex_1().flex().justify_end().child(widgets::meter_fixed(
                            56.0,
                            5.0,
                            (res.score / 100.0) as f32,
                            fill,
                            track,
                        )),
                    )
                    .child(
                        div()
                            .flex_none()
                            .w(px(46.0))
                            .text_align(gpui::TextAlign::Right)
                            .text_size(px(F_SMALL))
                            .line_height(px(16.0))
                            .text_color(score_color)
                            .child(format!("{:.1}%", res.score)),
                    );
                list = list.child(row);
            }
        }
        card = card.child(list);
        card.into_any_element()
    }

    fn render_suspicious_banner(&mut self, cx: &mut Context<Self>) -> AnyElement {
        if self.pv.fix_preview {
            return div().into_any_element();
        }
        let res = self.pv.selected_result().cloned();
        let anomalies: Vec<Anomaly> = res
            .map(|r| {
                r.anomalies
                    .iter()
                    .filter(|a| a.start < self.pv.rendered_chars.max(1))
                    .take(ANOMALY_TAG_LIMIT)
                    .cloned()
                    .collect()
            })
            .unwrap_or_default();
        if anomalies.is_empty() {
            return div().into_any_element();
        }
        let mut lines: Vec<usize> = anomalies.iter().map(|a| a.line).collect();
        lines.sort();
        lines.dedup();
        let detail = if lines.len() <= 3 {
            let s: Vec<String> = lines.iter().map(|l| l.to_string()).collect();
            format!("集中在第 {} 行，可能是混合编码或文件截断损坏。", s.join("、"))
        } else {
            let s: Vec<String> = lines.iter().take(4).map(|l| l.to_string()).collect();
            format!("分布在多个位置（如第 {} 行等），可能是混合编码或文件截断损坏。", s.join("、"))
        };
        let idx = self.pv.anomaly_index % anomalies.len();
        let next_line = anomalies[idx].line;
        let idle = !self.is_busy();
        div()
            .flex()
            .items_center()
            .flex_none()
            .mb(px(12.0))
            .px(px(16.0))
            .py(px(10.0))
            .gap(px(10.0))
            .rounded(px(13.0))
            .bg(WARNING_BG)
            .border_1()
            .border_color(WARNING_BORDER)
            .child(
                div()
                    .flex()
                    .flex_col()
                    .flex_1()
                    .min_w_0()
                    .child(
                        div()
                            .text_size(px(F_SMALL))
                            .line_height(px(17.0))
                            .font_weight(gpui::FontWeight::BOLD)
                            .text_color(WARNING)
                            .child(format!("发现 {} 处可疑字符", anomalies.len())),
                    )
                    .child(
                        div()
                            .text_size(px(F_SMALL))
                            .line_height(px(17.0))
                            .text_color(WARNING)
                            .whitespace_normal()
                            .child(detail),
                    ),
            )
            .child(widgets::btn(
                format!("定位到第 {next_line} 行"),
                BtnKind::Secondary,
                12.0,
                5.0,
                idle,
                true,
                cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                    this.preview_locate_anomaly(cx);
                }),
            ))
            .into_any_element()
    }

    /// 自动修复建议条：检测到文本可被自动还原时显示（A5：页面内提示条 + 按钮）。
    fn render_autofix_banner(&mut self, cx: &mut Context<Self>) -> AnyElement {
        let Some(fix) = self.pv.fix.clone() else {
            return div().into_any_element();
        };
        let idle = !self.is_busy();
        let previewing = self.pv.fix_preview;
        let (bg, border, fg) = if previewing {
            (PRIMARY_SOFT, PRIMARY_SOFT_BORDER, PRIMARY_SOFT_FG)
        } else {
            (SUCCESS_BG, SUCCESS_BORDER, SUCCESS)
        };
        let title = if previewing {
            "正在预览自动修复结果（尚未保存）".to_string()
        } else {
            format!("自动检测到文本乱码：可还原为 {}", fix.target_display())
        };
        let detail = format!(
            "{}（文本质量 {:.2} → {:.2}）。修复只影响预览，不写回原文件；确认后可另存副本，或覆盖原文件（自动备份 .bak）。",
            fix.description, fix.quality_before, fix.quality_after
        );
        let mut buttons = div()
            .flex()
            .items_center()
            .justify_end()
            .flex_none()
            .gap(px(8.0))
            .pt(px(8.0));
        buttons = buttons.child(widgets::btn(
            if self.pv.fix_compare { "关闭对比" } else { "并排对比" },
            BtnKind::Ghost,
            10.0,
            5.0,
            idle,
            true,
            cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                this.preview_toggle_fix_compare(cx);
            }),
        ));
        if previewing {
            buttons = buttons.child(widgets::btn(
                "恢复原预览",
                BtnKind::Secondary,
                12.0,
                5.0,
                idle,
                true,
                cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                    this.preview_toggle_fix_preview(cx);
                }),
            ));
        } else {
            buttons = buttons.child(widgets::btn(
                "修复预览",
                BtnKind::Secondary,
                12.0,
                5.0,
                idle,
                true,
                cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                    this.preview_toggle_fix_preview(cx);
                }),
            ));
        }
        buttons = buttons
            .child(widgets::btn(
                "另存为修复结果…",
                BtnKind::Primary,
                12.0,
                5.0,
                idle,
                true,
                cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                    this.preview_save_fixed(false, cx);
                }),
            ))
            .child(widgets::btn(
                "覆盖原文件（备份 .bak）",
                BtnKind::Secondary,
                12.0,
                5.0,
                idle,
                true,
                cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                    this.preview_save_fixed(true, cx);
                }),
            ));
        div()
            .flex()
            .flex_col()
            .flex_none()
            .mb(px(12.0))
            .px(px(16.0))
            .py(px(10.0))
            .rounded(px(13.0))
            .bg(bg)
            .border_1()
            .border_color(border)
            .child(
                div()
                    .text_size(px(F_SMALL))
                    .line_height(px(17.0))
                    .font_weight(gpui::FontWeight::BOLD)
                    .text_color(fg)
                    .whitespace_normal()
                    .child(title),
            )
            .child(
                div()
                    .text_size(px(F_SMALL))
                    .line_height(px(17.0))
                    .text_color(fg)
                    .whitespace_normal()
                    .child(detail),
            )
            .child(buttons)
            .into_any_element()
    }

    fn preview_toolbar_hint(&self) -> String {
        let selected = self.pv.selected_codec.clone();
        let has_file = self.pv.path.is_some();
        if !has_file {
            return "打开文件后，点选左侧候选编码即可切换预览".to_string();
        }
        if let Some((_, origin_codec)) = &self.pv.return_context {
            if selected.is_empty() {
                return "点选左侧候选编码即可即时切换预览".to_string();
            }
            if crate::core::encodings::normalize(&selected) == crate::core::encodings::normalize(origin_codec) {
                return format!(
                    "与源编码（{}）一致，可直接「带回编码并返回」",
                    display_name(origin_codec)
                );
            }
            return format!(
                "与源编码（{}）不同：点「带回编码并返回」仅将该文件的源编码设为 {}",
                display_name(origin_codec),
                display_name(&selected)
            );
        }
        if selected.is_empty() {
            if self.pv.results.is_empty() {
                "未找到可用候选编码".to_string()
            } else {
                "点选左侧候选编码即可即时切换预览".to_string()
            }
        } else {
            "点选左侧候选编码即可即时切换预览".to_string()
        }
    }

    fn render_preview_toolbar(&mut self, cx: &mut Context<Self>) -> AnyElement {
        let idle = !self.is_busy();
        let has_file = self.pv.path.is_some();
        let has_codec = has_file && !self.pv.selected_codec.is_empty();
        let codec_label = if self.pv.selected_codec.is_empty() {
            "—".to_string()
        } else {
            display_name(&self.pv.selected_codec)
        };
        let hint = self.preview_toolbar_hint();
        let return_mode = self.pv.return_context.is_some();
        let context_label = if return_mode { "带回编码并返回" } else { "应用到文件名转换" };

        let mut actions = div().flex().items_center().flex_none().mt(px(10.0)).gap(px(8.0));
        actions = actions
            .child(widgets::btn(
                "复制全文",
                BtnKind::Ghost,
                10.0,
                5.0,
                idle && has_codec,
                true,
                cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                    this.preview_copy_text(cx);
                }),
            ))
            .child(widgets::btn(
                context_label,
                BtnKind::Soft,
                12.0,
                5.0,
                idle && has_codec,
                true,
                cx.listener(move |this, _ev: &gpui::MouseDownEvent, _window, cx| {
                    if return_mode {
                        this.preview_return_to_rename(cx);
                    } else {
                        this.preview_apply_to_rename(cx);
                    }
                }),
            ))
            .child(widgets::btn(
                "另存为…",
                BtnKind::Primary,
                14.0,
                5.0,
                idle && has_codec,
                true,
                cx.listener(|this, _ev: &gpui::MouseDownEvent, window, cx| {
                    this.preview_save_as(window, cx);
                }),
            ))
            .child(widgets::btn(
                "剪贴板诊断",
                BtnKind::Ghost,
                10.0,
                5.0,
                idle,
                true,
                cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                    this.preview_clipboard_diagnose(cx);
                }),
            ))
            .child(widgets::btn(
                "更多 ▾",
                BtnKind::Ghost,
                10.0,
                5.0,
                idle && has_file,
                true,
                cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                    this.preview_more_menu(cx);
                }),
            ));

        div()
            .flex()
            .flex_col()
            .flex_none()
            .mb(px(12.0))
            .px(px(16.0))
            .py(px(10.0))
            .rounded(px(14.0))
            .bg(BG_CARD)
            .border_1()
            .border_color(BORDER)
            .shadow(vec![BoxShadow::new(px(0.0), px(2.0), SHADOW.into())])
            .child(
                div()
                    .flex()
                    .items_center()
                    .flex_none()
                    .gap(px(8.0))
                    .child(
                        div()
                            .flex_none()
                            .text_size(px(F_SMALL))
                            .line_height(px(17.0))
                            .text_color(TEXT_MUTED)
                            .child("当前预览"),
                    )
                    .child(widgets::pill(codec_label, PRIMARY, FG_ON_ACCENT, F_SMALL, true, 10.0, 4.0))
                    .child(
                        div()
                            .flex_1()
                            .min_w_0()
                            .text_size(px(F_SMALL))
                            .line_height(px(17.0))
                            .text_color(TEXT_MUTED)
                            .truncate()
                            .child(hint),
                    ),
            )
            .child(actions)
            .child(self.render_find_bar(cx))
            .into_any_element()
    }

    fn render_find_bar(&mut self, cx: &mut Context<Self>) -> AnyElement {
        let q = self.pv.find_query.clone();
        let total = self.pv.find_matches.len();
        let idx = if total > 0 { self.pv.find_index % total + 1 } else { 0 };
        let idle = !self.is_busy();
        let status = if q.trim().is_empty() {
            "查找 / :行号 跳转".to_string()
        } else if q.trim().starts_with(':') {
            format!("跳转第 {} 行", self.pv.jump_line.unwrap_or(0))
        } else if total == 0 {
            "无匹配".to_string()
        } else {
            format!("{idx}/{total}")
        };
        div()
            .flex()
            .items_center()
            .flex_none()
            .mt(px(8.0))
            .gap(px(6.0))
            .child(
                div()
                    .flex()
                    .items_center()
                    .flex_none()
                    .w(px(230.0))
                    .h(px(28.0))
                    .px(px(8.0))
                    .gap(px(6.0))
                    .rounded(px(8.0))
                    .bg(FIELD_BG)
                    .border_1()
                    .border_color(BORDER)
                    .cursor_text()
                    .on_mouse_down(
                        gpui::MouseButton::Left,
                        cx.listener(|this, _ev: &gpui::MouseDownEvent, window, cx| {
                            let h = this.search_input.read(cx).focus_handle(cx);
                            window.focus(&h, cx);
                            cx.stop_propagation();
                        }),
                    )
                    .child(
                        div()
                            .flex()
                            .items_center()
                            .justify_center()
                            .flex_none()
                            .child(widgets::icon(super::icons::SEARCH, 13.0, TEXT_MUTED)),
                    )
                    .child(self.search_input.clone()),
            )
            .child(
                div()
                    .flex_none()
                    .text_size(px(F_SMALL))
                    .text_color(TEXT_MUTED)
                    .child(status),
            )
            .child(widgets::btn(
                "上一处",
                BtnKind::Ghost,
                6.0,
                3.0,
                idle && total > 0,
                false,
                cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                    this.preview_find_next(true, cx);
                }),
            ))
            .child(widgets::btn(
                "下一处",
                BtnKind::Ghost,
                6.0,
                3.0,
                idle && total > 0,
                false,
                cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                    this.preview_find_next(false, cx);
                }),
            ))
            .into_any_element()
    }

    fn render_preview_content(&mut self, cx: &mut Context<Self>) -> AnyElement {
        let idle = !self.is_busy();
        let has_file = self.pv.path.is_some();
        let selected = !self.pv.selected_codec.is_empty();
        let full_loaded = self
            .pv
            .full_text
            .as_ref()
            .map(|_| self.pv.full_codec.as_deref() == Some(self.pv.selected_codec.as_str()))
            .unwrap_or(false);

        let meta = if selected {
            let mut s = format!("{} · 共 {} 行", display_name(&self.pv.selected_codec), self.pv.lines_count);
            if full_loaded {
                s.push_str(" · 全文");
            }
            s
        } else {
            String::new()
        };

        let mut head = div()
            .flex()
            .items_center()
            .flex_none()
            .px(px(18.0))
            .pt(px(14.0))
            .pb(px(8.0))
            .gap(px(8.0))
            .child(
                div()
                    .flex_none()
                    .text_size(px(F_SMALL))
                    .line_height(px(17.0))
                    .font_weight(gpui::FontWeight::BOLD)
                    .text_color(TEXT_PRIMARY)
                    .child("内容预览"),
            );
        if !full_loaded {
            head = head.child(
                div()
                    .flex_none()
                    .text_size(px(F_SMALL))
                    .line_height(px(17.0))
                    .text_color(TEXT_FAINT)
                    .child("仅读取前 20 万字符"),
            );
        }
        head = head
            .child(div().flex_1())
            .child(
                div()
                    .flex_none()
                    .text_size(px(F_SMALL))
                    .line_height(px(17.0))
                    .text_color(TEXT_MUTED)
                    .child(meta),
            )
            .child(div().w(px(10.0)))
            .child(widgets::checkbox(
                "可编辑",
                self.pv.editable,
                idle && selected,
                cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                    this.preview_toggle_editable(cx);
                }),
            ));

        // 内容体
        let mut content = div()
            .flex()
            .flex_col()
            .flex_1()
            .min_h_0()
            .mx(px(18.0))
            .mb(px(8.0))
            .rounded(px(12.0))
            .bg(FIELD_BG)
            .border_1()
            .border_color(BORDER_LIGHT)
            .overflow_hidden();

        if !has_file {
            content = content.child(
                div()
                    .flex()
                    .flex_col()
                    .flex_1()
                    .min_h_0()
                    .items_center()
                    .justify_center()
                    .px(px(24.0))
                    .gap(px(4.0))
                    .child(
                        div()
                            .flex()
                            .items_center()
                            .justify_center()
                            .size(px(56.0))
                            .rounded_full()
                            .bg(FIELD_BG)
                            .child(
                                div()
                                    .flex()
                                    .items_center()
                                    .justify_center()
                                    .size(px(52.0))
                                    .rounded_full()
                                    .bg(BG_CARD)
                                    .border_1()
                                    .border_color(BORDER_LIGHT)
                                    .child(widgets::icon(super::icons::DOC, 26.0, PRIMARY)),
                            ),
                    )
                    .child(
                        div()
                            .mt(px(8.0))
                            .text_size(px(F_TITLE))
                            .line_height(px(20.0))
                            .font_weight(gpui::FontWeight::BOLD)
                            .text_color(TEXT_STRONG)
                            .child("尚未打开文件"),
                    )
                    .child(
                        div()
                            .mt(px(4.0))
                            .text_size(px(F_SMALL))
                            .line_height(px(19.0))
                            .text_color(TEXT_MUTED)
                            .text_align(gpui::TextAlign::Center)
                            .whitespace_normal()
                            .child("把单个文本文件拖进窗口、点击左侧「最近处理」，或点击下方按钮选择文件。\n探测完成后，左侧会按置信度列出候选编码，点选即可切换右侧预览。"),
                    )
                    .child(
                        div().mt(px(10.0)).child(widgets::btn(
                            "打开文本文件…",
                            BtnKind::Primary,
                            18.0,
                            7.0,
                            idle,
                            true,
                            cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                                this.preview_open_dialog(cx);
                            }),
                        )),
                    ),
            );
        } else if !selected {
            let msg = if self.pv.results.is_empty() {
                "未得到任何候选编码结果"
            } else {
                "当前过滤器下没有候选项，请切换过滤器"
            };
            content = content.child(
                div()
                    .flex()
                    .flex_1()
                    .items_center()
                    .justify_center()
                    .px(px(20.0))
                    .text_size(px(F_SMALL))
                    .line_height(px(18.0))
                    .text_color(TEXT_SECONDARY)
                    .whitespace_normal()
                    .child(msg),
            );
        } else if self.pv.fix_compare && self.pv.fix.is_some() {
            let orig = self.pv.selected_result().map(|r| r.text.clone()).unwrap_or_default();
            let fixed = self.pv.fix.as_ref().map(|f| f.text.clone()).unwrap_or_default();
            content = content.child(render_compare_panes(&orig, &fixed));
        } else {
            let (text, _full) = self.preview_render_text();
            let anomalies: Vec<Anomaly> = if self.pv.fix_preview {
                Vec::new()
            } else {
                self.pv
                    .selected_result()
                    .map(|r| {
                        r.anomalies
                            .iter()
                            .filter(|a| a.start < self.pv.rendered_chars.max(1))
                            .take(ANOMALY_TAG_LIMIT)
                            .cloned()
                            .collect()
                    })
                    .unwrap_or_default()
            };
            let jump = self.pv.jump_line;
            let mut lines_el = div()
                .flex()
                .flex_col()
                .flex_none()
                .w_full()
                .p(px(4.0));
            let mut char_pos: usize = 0;
            let mut line_no: usize = 0;
            for raw in text.split('\n') {
                line_no += 1;
                let line = raw.strip_suffix('\r').unwrap_or(raw);
                let line_len = line.chars().count();
                let line_start = char_pos;
                char_pos += line_len + 1;
                if line_no > 100_000 {
                    break;
                }
                let mut row = div()
                    .flex()
                    .flex_row()
                    .items_start()
                    .flex_none()
                    .w_full()
                    .rounded(px(4.0));
                if jump == Some(line_no) {
                    row = row.bg(JUMP_LINE_BG);
                }
                let mut line_box = div()
                    .flex()
                    .flex_row()
                    .flex_wrap()
                    .flex_1()
                    .min_w_0()
                    .px(px(8.0))
                    .py(px(4.0))
                    .font_family(FONT_MONO)
                    .text_size(px(F_MONO))
                    .line_height(px(19.0));
                if line.is_empty() {
                    line_box = line_box.child(
                        div()
                            .font_family(FONT_MONO)
                            .text_size(px(F_MONO))
                            .line_height(px(19.0))
                            .text_color(TEXT_FAINT)
                            .child(" "),
                    );
                } else {
                    for seg in line_segments(line, line_start, &anomalies) {
                        let mut s = div()
                            .font_family(FONT_MONO)
                            .text_size(px(F_MONO))
                            .line_height(px(19.0))
                            .whitespace_normal()
                            .text_color(seg.color.unwrap_or(TEXT_PRIMARY))
                            .child(seg.text);
                        if let Some(bg) = seg.bg {
                            s = s.bg(bg);
                        }
                        line_box = line_box.child(s);
                    }
                }
                row = row
                    .child(
                        div()
                            .flex_none()
                            .w(px(46.0))
                            .px(px(6.0))
                            .py(px(4.0))
                            .font_family(FONT_MONO)
                            .text_size(px(F_MONO_SMALL))
                            .line_height(px(19.0))
                            .text_color(TEXT_FAINT)
                            .text_align(gpui::TextAlign::Right)
                            .child(SharedString::from(line_no.to_string())),
                    )
                    .child(line_box);
                lines_el = lines_el.child(row);
            }
            content = content.child(
                div()
                    .size_full()
                    .id("pv-content")
                    .overflow_scroll()
                    .track_scroll(&self.pv_scroll)
                    .child(lines_el),
            );
        }

        // 底部提示
        let hint = self.preview_hint(full_loaded, selected, has_file);
        div()
            .flex()
            .flex_col()
            .flex_1()
            .min_h_0()
            .rounded(px(16.0))
            .bg(BG_CARD)
            .border_1()
            .border_color(BORDER)
            .shadow(vec![BoxShadow::new(px(0.0), px(2.0), SHADOW.into())])
            .child(head)
            .child(content)
            .child(
                div()
                    .flex_none()
                    .px(px(18.0))
                    .pb(px(10.0))
                    .text_size(px(F_SMALL))
                    .line_height(px(17.0))
                    .text_color(TEXT_MUTED)
                    .whitespace_normal()
                    .child(hint),
            )
            .into_any_element()
    }

    fn preview_hint(&self, full_loaded: bool, selected: bool, has_file: bool) -> String {
        if !has_file || !selected {
            return String::new();
        }
        if self.pv.fix_preview {
            return "正在显示自动修复结果预览（尚未保存）；可点「另存为修复结果…」或「覆盖原文件（备份 .bak）」".to_string();
        }
        let res_truncated = self
            .pv
            .selected_result()
            .map(|r| r.text_truncated)
            .unwrap_or(false);
        if full_loaded {
            return format!("已显示全文（共 {} 行）", self.pv.lines_count);
        }
        if self.pv.truncated_render {
            return "仅显示前 2000 行 / 200000 字符，可在「更多」中选择「用此编码显示全文」加载完整内容".to_string();
        }
        if res_truncated {
            return "探测结果仅保留前 200000 字符，可在「更多」中选择「用此编码显示全文」加载完整内容".to_string();
        }
        format!("已显示全部 {} 行", self.pv.lines_count)
    }
}

fn render_compare_panes(orig: &str, fixed: &str) -> AnyElement {
    let pane = |title: &str, text: &str, bg: Rgba| {
        let lines: String = text
            .split('\n')
            .take(400)
            .enumerate()
            .map(|(i, l)| format!("{:>4}  {}", i + 1, l.strip_suffix('\r').unwrap_or(l)))
            .collect::<Vec<_>>()
            .join("\n");
        div()
            .flex()
            .flex_col()
            .flex_1()
            .min_w_0()
            .min_h_0()
            .gap(px(4.0))
            .child(
                div()
                    .flex_none()
                    .text_size(px(F_SMALL))
                    .font_weight(gpui::FontWeight::BOLD)
                    .text_color(TEXT_SECONDARY)
                    .child(title.to_string()),
            )
            .child(
                div()
                    .flex_1()
                    .min_h_0()
                    .w_full()
                    .p(px(8.0))
                    .rounded(px(8.0))
                    .bg(bg)
                    .border_1()
                    .border_color(BORDER_LIGHT)
                    .overflow_hidden()
                    .font_family(FONT_MONO)
                    .text_size(px(F_MONO_SMALL))
                    .line_height(px(18.0))
                    .text_color(TEXT_PRIMARY)
                    .whitespace_normal()
                    .child(SharedString::from(lines)),
            )
    };
    div()
        .size_full()
        .flex()
        .flex_row()
        .gap(px(10.0))
        .p(px(10.0))
        .items_start()
        .child(pane("原文本（当前编码解读）", orig, FIELD_BG))
        .child(pane("自动修复后（预览）", fixed, PRIMARY_SOFT))
        .into_any_element()
}

struct Seg {
    text: String,
    color: Option<Rgba>,
    bg: Option<Rgba>,
}

fn anomaly_colors(kind: &str) -> (Rgba, Option<Rgba>) {
    match kind {
        "mojibake" => (ANOMALY_MOJIBAKE, Some(ANOMALY_MOJIBAKE_BG)),
        "replacement" | "surrogate" => (ANOMALY_REPLACEMENT, None),
        "control" => (ANOMALY_CONTROL, None),
        "c1" => (ANOMALY_C1, None),
        "pua" => (ANOMALY_PUA, None),
        "invisible" => (ANOMALY_INVISIBLE, None),
        _ => (ANOMALY_UNASSIGNED, None),
    }
}

fn line_segments(line: &str, line_start: usize, anomalies: &[Anomaly]) -> Vec<Seg> {
    let chars: Vec<char> = line.chars().collect();
    let len = chars.len();
    if len == 0 {
        return Vec::new();
    }
    let line_end = line_start + len;
    // 收集与本行相交的异常区间（相对行首的字符范围）
    let mut spans: Vec<(usize, usize, Rgba, Option<Rgba>)> = Vec::new();
    for a in anomalies {
        if a.end <= line_start || a.start >= line_end {
            continue;
        }
        let s = a.start.saturating_sub(line_start).min(len);
        let e = a.end.saturating_sub(line_start).min(len);
        if e > s {
            let (color, bg) = anomaly_colors(&a.kind);
            spans.push((s, e, color, bg));
        }
    }
    if spans.is_empty() {
        return vec![Seg { text: line.to_string(), color: None, bg: None }];
    }
    spans.sort_by_key(|s| s.0);
    let mut segs: Vec<Seg> = Vec::new();
    let mut pos = 0usize;
    for (s, e, color, bg) in spans {
        if s > pos {
            let t: String = chars[pos..s].iter().collect();
            segs.push(Seg { text: t, color: None, bg: None });
        }
        let start = s.max(pos);
        if e > start {
            let t: String = chars[start..e].iter().collect();
            segs.push(Seg { text: t, color: Some(color), bg });
            pos = e;
        }
    }
    if pos < len {
        let t: String = chars[pos..len].iter().collect();
        segs.push(Seg { text: t, color: None, bg: None });
    }
    segs
}

fn count_lines(text: &str) -> usize {
    if text.is_empty() {
        return 0;
    }
    let mut n = text.matches('\n').count();
    if !text.ends_with('\n') {
        n += 1;
    }
    n
}
