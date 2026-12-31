//! 文件名转换页：编码方案卡、预览审核执行卡、页脚操作栏与全部交互逻辑。

use gpui::prelude::*;
use gpui::{
    AnyElement, BoxShadow, Context, Div, Focusable as _, MouseButton, Rgba, ScrollHandle,
    SharedString, Window, div, px,
};

use super::app::{AppView, BusyKind, Page, StatusKind};
use super::theme::*;
use super::widgets::{self, BtnKind};
use crate::core::encodings::{display_name, normalize};
use crate::core::renamer;
use crate::core::schemes::{self, Scheme};
use crate::core::workbench::{FILTER_ALL, Row};
use crate::core::workbench::WorkbenchState;

pub const SCHEME_HELP: &str = "编码方案怎么选？\n\n\
· 源编码：乱码文件名被错误显示时使用的编码；目标编码：原文件名实际编码。\n\
· 上方候选方案按文件名结构自动打分，分数越高越可能是正确组合；点选任一方案即可切换下方预览。\n\
· 常见场景：\n\
   - 日文文件名在中文系统上显示为乱码：Shift_JIS → GBK，或 Shift_JIS → UTF-8。\n\
   - 中文文件名在日文系统上显示为乱码：GBK → Shift_JIS，或 GBK → UTF-8。\n\
   - 西欧文件名乱码：latin-1 → UTF-8。\n\
· 操作说明：\n\
   1. 先扫描预览，核对「原文件名 → 转换后的文件名」是否符合预期。\n\
   2. 勾选要执行的项目，点击「执行重命名」；执行后可用「撤销上次」或右下角「撤销」恢复。\n\
   3. 扫描结果过期或修改了编码后，需要重新扫描再执行。\n\
· 右键列表中的项目可以：预览诊断、查看详情、自动编号避让（冲突项）、重试执行（执行失败项），\n\
   或恢复跟随全局源编码（单文件编码覆盖项）。";

impl AppView {
    // ------------------------------------------------------------------ 逻辑

    pub fn rename_status_meta(&self) -> String {
        let Some(_) = &self.wb.scan_result else {
            return String::new();
        };
        if self.wb.stale {
            return "上次扫描结果已过期".to_string();
        }
        let secs = self.wb.last_scan_at.unwrap_or(0.0) as i64 + 8 * 3600;
        let (_y, _mo, _d, h, mi, _s) = crate::core::textio::civil_from_unix(secs);
        let mut text = format!("上次扫描：{h:02}:{mi:02} · {} 项", self.wb.rows.len());
        if let Some(ms) = self.wb.last_scan_ms {
            text.push_str(&format!(" · 耗时 {:.1} 秒", ms as f64 / 1000.0));
        }
        text
    }

    pub fn on_search_changed(&mut self, text: &str, cx: &mut Context<Self>) {
        if self.page == Page::Preview {
            self.preview_find_changed(text, cx);
            return;
        }
        if self.page == Page::BatchText {
            return;
        }
        self.wb.set_query(text.trim());
        cx.notify();
    }

    pub fn refresh_schemes(&mut self) {
        self.refresh_schemes_apply(!self.manual_encoding);
    }

    pub fn refresh_schemes_apply(&mut self, apply: bool) {
        if self.wb.paths.is_empty() {
            self.schemes.clear();
            return;
        }
        let names = schemes::collect_names(&self.wb.paths, self.wb.recursive, 600);
        self.schemes = schemes::rank_schemes(&names, schemes::SRC_CODECS, schemes::DST_CODECS, schemes::RANK_LIMIT);
        if apply {
            // 方案规则优先（即使没有候选方案，目录 / 扩展名规则也应生效）
            if let Some((rule, matched)) = crate::core::rules::match_rule_for_paths(&self.wb.paths) {
                self.manual_encoding = true;
                self.wb.set_encoding(Some(&rule.src), Some(&rule.dst));
                let msg = format!(
                    "已应用方案规则（{}）：{} → {}",
                    rule.pattern,
                    display_name(&rule.src),
                    display_name(&rule.dst)
                );
                crate::core::log::info("rules", &format!("规则命中 {}（{}）：{} → {}", rule.pattern, matched, rule.src, rule.dst));
                self.set_ok(msg);
                return;
            }
            if !self.schemes.is_empty() {
                let top = self.schemes[0].clone();
                self.wb.set_encoding(Some(&top.src), Some(&top.dst));
            }
        }
    }

    /// 采用指定方案（最近方案标签等入口）。
    pub fn rename_apply_scheme(&mut self, src: &str, dst: &str, cx: &mut Context<Self>) {
        if self.is_busy() {
            return;
        }
        self.manual_encoding = true;
        self.wb.set_encoding(Some(src), Some(dst));
        self.recent_schemes = crate::core::rules::push_recent(src, dst).recent;
        let label = format!("{} → {}", display_name(src), display_name(dst));
        let note = if self.wb.stale { "；旧扫描结果已过期，请点「重新扫描」" } else { "" };
        self.set_ok(format!("已选择编码方案：{label}{note}"));
        cx.notify();
    }

    fn scheme_selected(&self, s: &Scheme) -> bool {
        normalize(&self.wb.src) == normalize(&s.src) && normalize(&self.wb.dst) == normalize(&s.dst)
    }

    pub fn rename_pick_files(&mut self, cx: &mut Context<Self>) {
        if let Some(files) = rfd::FileDialog::new().pick_files() {
            let paths: Vec<String> = files.iter().map(|p| p.to_string_lossy().into_owned()).collect();
            self.rename_add_paths(&paths, cx);
        }
    }

    pub fn rename_pick_folder(&mut self, cx: &mut Context<Self>) {
        if let Some(dir) = rfd::FileDialog::new().pick_folder() {
            let p = dir.to_string_lossy().into_owned();
            self.page = Page::Rename;
            self.rename_add_paths(&[p], cx);
        }
    }

    pub fn rename_add_paths(&mut self, paths: &[String], cx: &mut Context<Self>) {
        self.page = Page::Rename;
        let added = self.wb.add_paths(paths);
        if added.is_empty() {
            self.set_warn("路径已在列表中，未重复添加");
            cx.notify();
            return;
        }
        self.set_ok(format!("已添加 {} 个路径", added.len()));
        self.refresh_schemes();
        if self.wb.scan_result.is_none() && self.wb.can_scan() {
            self.rename_start_scan(false, cx);
        }
        self.refresh_status_meta();
        cx.notify();
    }

    pub fn rename_remove_path(&mut self, path: &str, cx: &mut Context<Self>) {
        if self.is_busy() {
            return;
        }
        if self.wb.remove_path(path) {
            self.set_ok("已移除路径");
            self.refresh_schemes();
        }
        cx.notify();
    }

    pub fn rename_clear_paths(&mut self, cx: &mut Context<Self>) {
        if self.is_busy() {
            return;
        }
        if self.wb.clear_paths() {
            self.wb.set_filter(FILTER_ALL);
            self.wb.set_query("");
            self.search_input.update(cx, |i, cx| i.clear(cx));
            self.manual_encoding = false;
            self.schemes.clear();
            self.set_ok("已清空路径列表");
        }
        cx.notify();
    }

    pub fn rename_select_scheme(&mut self, idx: usize, cx: &mut Context<Self>) {
        if self.is_busy() {
            return;
        }
        let Some(s) = self.schemes.get(idx).cloned() else {
            return;
        };
        self.manual_encoding = true;
        let src = s.src.clone();
        let dst = s.dst.clone();
        self.wb.set_encoding(Some(&src), Some(&dst));
        self.recent_schemes = crate::core::rules::push_recent(&src, &dst).recent;
        let (mode, label, _) = self.wb.primary_action();
        let note = if self.wb.stale {
            "；旧结果已过期，请点击「重新扫描」".to_string()
        } else if mode == "scan" && self.wb.can_scan() {
            format!("；点击「{label}」开始扫描")
        } else {
            String::new()
        };
        self.set_ok(format!("已选择编码方案：{}{}", s.label(), note));
        cx.notify();
    }

    pub fn rename_set_recursive(&mut self, recursive: bool, cx: &mut Context<Self>) {
        if self.is_busy() || self.wb.recursive == recursive {
            return;
        }
        self.wb.set_recursive(recursive);
        self.refresh_schemes_apply(false);
        self.set_ok(format!("递归子目录：{}", if recursive { "开" } else { "关" }));
        cx.notify();
    }

    pub fn rename_start_scan(&mut self, manual: bool, cx: &mut Context<Self>) {
        if self.is_busy() {
            self.set_warn("后台任务进行中，请等待完成或按 Esc 取消");
            cx.notify();
            return;
        }
        if self.wb.same_encoding() {
            self.set_warn("源编码与目标编码相同，请修改后再扫描");
            cx.notify();
            return;
        }
        if self.wb.paths.is_empty() {
            self.set_warn("请先添加文件或文件夹");
            self.show_toast(cx, "请先添加文件或文件夹", StatusKind::Warning, None, 3000);
            cx.notify();
            return;
        }
        if manual {
            self.manual_encoding = true;
        }
        self.set_status("正在后台扫描…", StatusKind::Busy);
        self.busy = Some(BusyKind::Scan);
        let slot: std::sync::Arc<std::sync::Mutex<Option<(renamer::ScanResult, renamer::Plan, u64)>>> =
            std::sync::Arc::new(std::sync::Mutex::new(None));
        let paths = self.wb.paths.clone();
        let rec = self.wb.recursive;
        let src = self.wb.src.clone();
        let dst = self.wb.dst.clone();
        let overrides = self.wb.overrides.clone();
        let started = std::time::Instant::now();
        {
            let slot = slot.clone();
            std::thread::spawn(move || {
                let result = renamer::scan(&paths, rec, &src, &dst, &overrides);
                let plan = renamer::plan(&result.items);
                let elapsed = started.elapsed().as_millis() as u64;
                if let Ok(mut g) = slot.lock() {
                    *g = Some((result, plan, elapsed));
                }
            });
        }
        self.pending_scan = Some(super::app::PendingScan { slot });
        self.ensure_busy_spin(cx);
        cx.spawn(async move |this, cx| {
            loop {
                cx.background_executor()
                    .timer(std::time::Duration::from_millis(60))
                    .await;
                let done = this
                    .update(cx, |this, cx| this.poll_background_scan(cx))
                    .unwrap_or(true);
                if done {
                    break;
                }
            }
        })
        .detach();
        cx.notify();
    }

    /// 后台扫描轮询：结果为 Some 时在 UI 线程收尾（返回 true 结束轮询）。
    pub fn poll_background_scan(&mut self, cx: &mut Context<Self>) -> bool {
        let Some(pending) = self.pending_scan.as_ref() else {
            return true;
        };
        let taken = pending.slot.lock().ok().and_then(|mut g| g.take());
        let Some((result, plan, elapsed)) = taken else {
            return false;
        };
        self.pending_scan = None;
        self.finish_rename_scan(result, plan, elapsed, cx);
        true
    }

    pub fn finish_rename_scan(
        &mut self,
        result: renamer::ScanResult,
        plan: renamer::Plan,
        elapsed: u64,
        cx: &mut Context<Self>,
    ) {
        let warnings = result.warnings.clone();
        let cancelled = result.cancelled;
        let ok_count = result.items.iter().filter(|it| it.ok).count();
        let conflict_count = plan.conflicts.len();
        let failed_count = result.failed.len();
        let unchanged = result.unchanged;
        let _ = ok_count;
        self.wb.on_scan_result(result, plan, Some(elapsed), None);
        self.busy = None;

        for w in &warnings {
            crate::core::log::warning("scan", w);
        }
        crate::core::log::info(
            "scan",
            &format!(
                "扫描完成：可转换 {}，冲突 {}，失败 {}，耗时 {} ms",
                self.wb.count("ready"),
                conflict_count,
                failed_count,
                elapsed
            ),
        );
        let mut parts: Vec<String> = Vec::new();
        parts.push(format!("可转换 {} 项", self.wb.count("ready")));
        if conflict_count > 0 {
            parts.push(format!("冲突 {} 项", conflict_count));
        }
        if failed_count > 0 {
            parts.push(format!("无法转换 {} 项", failed_count));
        }
        if unchanged > 0 {
            parts.push(format!("无需处理 {} 项", unchanged));
        }
        if !warnings.is_empty() {
            parts.push(format!("警告 {} 条", warnings.len()));
        }
        if cancelled {
            parts.push("已取消".to_string());
        }
        let stale = self.wb.stale;
        let mut msg = format!("扫描完成：{}", parts.join("，"));
        if stale {
            msg.push_str("（配置已变更，结果已过期）");
        }
        let kind = if stale || cancelled { StatusKind::Warning } else { StatusKind::Idle };
        self.set_status(msg, kind);
        if cancelled {
            self.show_toast(cx, "扫描已取消，保留已扫描到的部分结果", StatusKind::Busy, None, 3500);
        }
        self.reload_log_if_visible();
        cx.notify();
    }

    /// 生成执行前预演报告（Markdown）。
    fn build_execute_preview(&self, plan: &renamer::Plan) -> String {
        let mut md = String::from("# 文件名转换 · 执行前预演报告\n\n");
        md.push_str(&format!(
            "- 编码方案：{} → {}\n- 本次勾选可执行：{} 项\n- 冲突跳过：{} 项\n\n",
            display_name(&self.wb.src),
            display_name(&self.wb.dst),
            plan.ready.len(),
            plan.conflicts.len()
        ));
        md.push_str("## 将重命名\n\n");
        for (i, p) in plan.ready.iter().enumerate() {
            let new_name = p
                .item
                .new_name
                .clone()
                .or_else(|| std::path::Path::new(&p.new_path).file_name().map(|s| s.to_string_lossy().into_owned()))
                .unwrap_or_default();
            let ov = self
                .wb
                .overrides
                .get(&renamer::norm_key(&p.item.path))
                .map(|c| format!("（单文件源编码覆盖：{}）", display_name(c)))
                .unwrap_or_default();
            md.push_str(&format!("{}. `{}` → `{}`{}\n", i + 1, p.item.name, new_name, ov));
        }
        if plan.ready.is_empty() {
            md.push_str("（无）\n");
        }
        if !plan.conflicts.is_empty() {
            md.push_str("\n## 跳过（冲突 / 无法执行）\n\n");
            for c in &plan.conflicts {
                md.push_str(&format!("- `{}`：{}\n", c.item.name, c.conflict_reason));
            }
        }
        md.push_str("\n> 执行后写入撤销日志，可用「撤销上次」整批回滚。\n");
        md
    }

    /// 点击主按钮 / Enter：先弹出执行前预演确认，确认后再真正执行。
    pub fn rename_execute_selected(&mut self, cx: &mut Context<Self>) {
        if self.is_busy() {
            return;
        }
        let selected = self.wb.selected_ready_rows();
        if selected.is_empty() {
            self.set_warn("请先勾选要重命名的项目");
            self.show_toast(cx, "请先勾选要重命名的项目", StatusKind::Warning, None, 3000);
            cx.notify();
            return;
        }
        let items: Vec<crate::core::renamer::ScanItem> = selected.iter().map(|r| r.item.clone()).collect();
        let plan = renamer::plan(&items);
        if plan.ready.is_empty() {
            let msg = "选中项均无法执行（冲突 / 失败），未重命名任何文件";
            self.set_warn(msg);
            self.show_toast(
                cx,
                "选中项均无法执行（冲突 / 失败），未重命名任何文件；双击行可查看原因",
                StatusKind::Warning,
                None,
                4500,
            );
            cx.notify();
            return;
        }
        let md = self.build_execute_preview(&plan);
        self.last_preview_report = Some(md.clone());
        self.show_confirm_dialog_details(
            cx,
            "执行前预演（确认）",
            format!(
                "将重命名 {} 项（{} → {}），跳过冲突 {} 项。\n\n请核对下方预演清单，确认后执行；可复制或导出预演报告。",
                plan.ready.len(),
                display_name(&self.wb.src),
                display_name(&self.wb.dst),
                plan.conflicts.len()
            ),
            Some(&md),
            Some("取消"),
            "确认执行",
            StatusKind::Idle,
            super::dialogs::ConfirmAction::ExecuteRename,
        );
        if let Some(super::dialogs::DialogState::Message(m)) = &mut self.dialog {
            m.export_preview = true;
        }
        cx.notify();
    }

    /// 预演确认后的真正执行（由确认对话框触发）。
    pub fn rename_execute_now(&mut self, cx: &mut Context<Self>) {
        if self.is_busy() {
            return;
        }
        let selected = self.wb.selected_ready_rows();
        if selected.is_empty() {
            return;
        }
        let items: Vec<crate::core::renamer::ScanItem> = selected.iter().map(|r| r.item.clone()).collect();
        let plan = renamer::plan(&items);
        if plan.ready.is_empty() {
            return;
        }
        let skipped: Vec<(String, String, String)> = plan
            .conflicts
            .iter()
            .map(|p| (p.old_path.clone(), p.new_path.clone(), p.conflict_reason.clone()))
            .collect();
        self.set_status(format!("正在后台重命名 {} 项…", plan.ready.len()), StatusKind::Busy);
        self.busy = Some(BusyKind::Execute);
        let result = renamer::execute(&plan, None);
        self.busy = None;
        let skipped_n = skipped.len();
        self.wb.on_execute_done(&result, skipped_n, &skipped);
        self.undo_available = renamer::has_undoable_batch(None);
        crate::core::log::info(
            "execute",
            &format!(
                "重命名完成：成功 {}，失败 {}，跳过 {}",
                result.success.len(),
                result.failed.len(),
                skipped_n
            ),
        );
        let success_n = result.success.len();
        let failed_n = result.failed.len();
        let cancelled = result.cancelled;
        let total_skipped = self.wb.last_execution.as_ref().map(|e| e.skipped).unwrap_or(skipped_n).max(skipped_n);
        let mut msg = format!("重命名完成：成功重命名 {success_n} 项");
        if total_skipped > 0 {
            msg.push_str(&format!("，跳过 {total_skipped} 项"));
        }
        if failed_n > 0 {
            msg.push_str(&format!("，失败 {failed_n} 项（见列表原因，可右键重试）"));
        }
        if cancelled {
            msg.push_str("，已按请求取消部分项目");
        }
        let has_issue = failed_n > 0 || cancelled;
        if success_n > 0 {
            self.set_status(msg.clone(), if has_issue { StatusKind::Warning } else { StatusKind::Success });
            let mut tmsg = format!("已重命名 {success_n} 项");
            if total_skipped > 0 {
                tmsg.push_str(&format!("，跳过 {total_skipped} 项"));
            }
            if failed_n > 0 {
                tmsg.push_str(&format!("，{failed_n} 项失败（可重试）"));
            }
            if cancelled {
                tmsg.push_str("，已取消剩余项目");
            }
            self.show_toast(
                cx,
                tmsg,
                if has_issue { StatusKind::Warning } else { StatusKind::Success },
                Some("撤销"),
                7000,
            );
        } else {
            self.set_status(msg.clone(), StatusKind::Warning);
            self.show_toast(cx, msg, StatusKind::Warning, None, 4500);
        }
        self.reload_log_if_visible();
        cx.notify();
    }

    pub fn rename_undo_last(&mut self, cx: &mut Context<Self>) {
        if self.is_busy() {
            return;
        }
        if !renamer::has_undoable_batch(None) {
            self.set_warn("没有可撤销的操作");
            self.show_toast(cx, "没有可撤销的操作", StatusKind::Busy, None, 3000);
            cx.notify();
            return;
        }
        self.set_status("正在后台撤销最近一次重命名…", StatusKind::Busy);
        self.busy = Some(BusyKind::Undo);
        let res = renamer::undo_last(None);
        self.busy = None;
        if !res.error.is_empty() {
            self.log_error(&format!("撤销失败: {}", res.error));
            self.set_status(format!("撤销失败：{}", res.error), StatusKind::Error);
            self.show_toast(cx, format!("撤销失败：{}", res.error), StatusKind::Error, None, 5000);
            cx.notify();
            return;
        }
        if !res.had_batch {
            self.set_warn("没有可撤销的操作");
            self.show_toast(cx, "没有可撤销的操作", StatusKind::Busy, None, 3000);
            cx.notify();
            return;
        }
        let restored = self.wb.on_undo_done(&res);
        self.undo_available = renamer::has_undoable_batch(None);
        crate::core::log::info(
            "undo",
            &format!(
                "撤销完成：恢复 {}，失败 {}，剩余批次 {}",
                res.restored.len(),
                res.failed.len(),
                res.batches_remaining
            ),
        );
        let n = res.restored.len();
        let f = res.failed.len();
        let mut msg = format!("已撤销 {n} 项重命名");
        if f > 0 {
            msg.push_str(&format!("，{f} 项失败"));
        }
        if res.batches_remaining > 0 {
            msg.push_str(&format!("（仍可撤销 {} 批）", res.batches_remaining));
        }
        self.set_status(msg.clone(), if f > 0 { StatusKind::Warning } else { StatusKind::Success });
        self.show_toast(cx, msg, if f > 0 { StatusKind::Warning } else { StatusKind::Success }, None, 4500);
        if !restored.is_empty() {
            self.rename_start_scan(false, cx);
        }
        self.reload_log_if_visible();
        cx.notify();
    }

    pub fn rename_set_filter(&mut self, filter: &str, cx: &mut Context<Self>) {
        if self.is_busy() {
            return;
        }
        self.wb.set_filter(filter);
        let label = match filter {
            "ready" => "可转换",
            "conflict" => "需确认",
            "failed" => "失败",
            _ => "全部",
        };
        let n = self.wb.visible_rows().len();
        self.set_ok(format!("过滤器：{label}（显示 {n} 项）"));
        cx.notify();
    }

    pub fn rename_select_all(&mut self, cx: &mut Context<Self>) {
        if self.is_busy() {
            return;
        }
        let n = self.wb.select_ready_visible();
        if n == 0 {
            if self.wb.has_visible_ready() {
                self.set_warn("当前列表没有可转换的项目");
            } else if self.wb.has_ready_selection() {
                self.set_warn("没有更多可转换的项目");
            } else {
                self.set_warn("当前筛选 / 搜索条件下没有可转换的项目");
            }
        } else {
            self.set_ok(format!("已选中当前列表中的 {n} 项可转换项目"));
        }
        cx.notify();
    }

    pub fn rename_deselect_all(&mut self, cx: &mut Context<Self>) {
        if self.is_busy() {
            return;
        }
        self.wb.deselect_all();
        self.set_ok("已取消全选");
        cx.notify();
    }

    /// 页面主按钮（扫描预览 / 执行重命名）统一入口：按钮点击与 Enter 快捷键共用。
    pub fn rename_primary_action(&mut self, cx: &mut Context<Self>) {
        if self.is_busy() {
            return;
        }
        let (mode, _, can) = self.wb.primary_action();
        if !can {
            return;
        }
        if mode == "execute" {
            self.rename_execute_selected(cx);
        } else {
            self.rename_start_scan(true, cx);
        }
    }

    // ------------------------------------------------------------------ 自动检测 / 一键修复

    /// 「一键修复」/「采用推荐并全选」：采用自动检测出的推荐方案 → 扫描（若需要）→ 勾选可转换项。
    /// 按 A2 档位：只自动选方案与勾选，实际重命名仍需用户点「执行重命名」。
    pub fn rename_autofix_apply(&mut self, cx: &mut Context<Self>) {
        if self.is_busy() {
            self.set_warn("后台任务进行中，请等待完成或按 Esc 取消");
            cx.notify();
            return;
        }
        let decision = crate::core::autofix::decide_name_autofix(&self.schemes);
        let Some(s) = decision.scheme.clone() else {
            self.set_warn("未识别出可用的编码方案");
            cx.notify();
            return;
        };
        if !decision.has_action() {
            self.set_warn("自动检测置信度不足，请人工选择编码方案");
            cx.notify();
            return;
        }
        self.manual_encoding = true;
        self.wb.set_encoding(Some(&s.src), Some(&s.dst));
        self.recent_schemes = crate::core::rules::push_recent(&s.src, &s.dst).recent;
        crate::core::log::info(
            "autofix",
            &format!(
                "文件名自动修复：采用方案 {}（{}，领先 {:.1} 分，可转换 {}/{}）",
                s.label(),
                decision.level.label(),
                decision.gap,
                s.convertible,
                s.total
            ),
        );
        if self.wb.scan_result.is_none() || self.wb.stale {
            self.rename_start_scan(true, cx);
            return;
        }
        let n = self.wb.select_all_ready();
        let msg = if n > 0 {
            format!("已采用推荐方案 {} 并勾选 {} 项，点「执行重命名」完成修复", s.label(), n)
        } else {
            format!("已采用推荐方案 {}；当前没有可转换项", s.label())
        };
        self.set_ok(msg.clone());
        self.show_toast(cx, msg, StatusKind::Success, None, 4500);
        cx.notify();
    }

    // ------------------------------------------------------------------ 目录监控

    fn scan_dir_snapshot(dir: &str) -> std::collections::HashSet<String> {
        let mut out = std::collections::HashSet::new();
        let mut stack = vec![std::path::PathBuf::from(dir)];
        let mut visited = 0usize;
        let mut files = 0usize;
        while let Some(cur) = stack.pop() {
            if visited >= 200 || files >= 8000 {
                break;
            }
            visited += 1;
            let Ok(rd) = std::fs::read_dir(&cur) else {
                continue;
            };
            for entry in rd.flatten() {
                let p = entry.path();
                let Ok(ft) = entry.file_type() else {
                    continue;
                };
                if ft.is_dir() {
                    if !ft.is_symlink() {
                        stack.push(p);
                    }
                } else if ft.is_file() {
                    out.insert(p.to_string_lossy().into_owned());
                    files += 1;
                    if files >= 8000 {
                        return out;
                    }
                }
            }
        }
        out
    }

    pub fn toggle_monitor_dir(&mut self, cx: &mut Context<Self>) {
        if !self.monitor_dirs.is_empty() {
            self.stop_all_monitor_dirs(cx);
            return;
        }
        let Some(picked) = rfd::FileDialog::new().pick_folder() else {
            return;
        };
        let dir = picked.to_string_lossy().into_owned();
        self.start_monitor_dir(dir, cx);
    }

    pub fn add_monitor_dir(&mut self, cx: &mut Context<Self>) {
        let Some(picked) = rfd::FileDialog::new().pick_folder() else {
            return;
        };
        let dir = picked.to_string_lossy().into_owned();
        self.start_monitor_dir(dir, cx);
    }

    pub fn stop_all_monitor_dirs(&mut self, cx: &mut Context<Self>) {
        let n = self.monitor_dirs.len();
        self.monitor_dirs.clear();
        self.monitor_paused = false;
        crate::core::log::info("monitor", &format!("停止全部目录监控（{n} 个目录）"));
        self.set_ok(format!("已停止监控 {n} 个目录"));
        cx.notify();
    }

    pub fn stop_monitor_dir(&mut self, dir: &str, cx: &mut Context<Self>) {
        self.monitor_dirs.retain(|m| m.dir != dir);
        if self.monitor_dirs.is_empty() {
            self.monitor_paused = false;
        }
        crate::core::log::info("monitor", &format!("停止目录监控: {dir}"));
        self.set_ok(format!("已停止监控目录：{dir}"));
        cx.notify();
    }

    pub fn toggle_monitor_pause(&mut self, cx: &mut Context<Self>) {
        if self.monitor_dirs.is_empty() {
            return;
        }
        self.monitor_paused = !self.monitor_paused;
        for m in &mut self.monitor_dirs {
            m.paused = self.monitor_paused;
        }
        let msg = if self.monitor_paused { "已暂停目录监控（恢复后继续检测新增文件）" } else { "已恢复目录监控" };
        crate::core::log::info("monitor", msg);
        self.set_ok(msg);
        cx.notify();
    }

    pub fn start_monitor_dir(&mut self, dir: String, cx: &mut Context<Self>) {
        if self.monitor_dirs.iter().any(|m| m.dir == dir) {
            self.set_warn("该目录已在监控列表中");
            cx.notify();
            return;
        }
        let seen = Self::scan_dir_snapshot(&dir);
        let first = self.monitor_dirs.is_empty();
        self.monitor_dirs.push(super::app::MonDir {
            dir: dir.clone(),
            seen,
            paused: false,
            ignore: vec![".git".into(), "node_modules".into(), "$recycle.bin".into(), "__pycache__".into()],
        });
        crate::core::log::info("monitor", &format!("开始目录监控: {dir}（每 2 秒检查一次）"));
        self.set_ok(format!("正在监控目录：{dir}（共 {} 个目录；每 2 秒检查新增 / 改名的乱码文件名）", self.monitor_dirs.len()));
        self.show_toast(cx, format!("已开始监控目录：{dir}"), StatusKind::Success, None, 3500);
        if first {
            cx.spawn(async move |this, cx| {
                loop {
                    cx.background_executor()
                        .timer(std::time::Duration::from_millis(2000))
                        .await;
                    let more = this
                        .update(cx, |this, cx| {
                            if this.monitor_dirs.is_empty() {
                                return false;
                            }
                            this.monitor_poll(cx);
                            true
                        })
                        .unwrap_or(false);
                    if !more {
                        break;
                    }
                }
            })
            .detach();
        }
        cx.notify();
    }

    fn path_ignored(path: &str, ignore: &[String]) -> bool {
        let low = path.replace('\\', "/").to_lowercase();
        ignore.iter().any(|ig| {
            let ig = ig.to_lowercase();
            low.contains(&format!("/{ig}/")) || low.ends_with(&format!("/{ig}"))
        })
    }

    fn monitor_poll(&mut self, cx: &mut Context<Self>) {
        if self.monitor_dirs.is_empty() || self.monitor_paused {
            return;
        }
        let mut suspects: Vec<String> = Vec::new();
        for m in &mut self.monitor_dirs {
            if m.paused {
                continue;
            }
            let now = Self::scan_dir_snapshot(&m.dir);
            let mut added: Vec<String> = now.difference(&m.seen).cloned().collect();
            added.sort();
            for p in &added {
                let path = std::path::Path::new(p);
                if !path.is_file() || Self::path_ignored(p, &m.ignore) {
                    continue;
                }
                let name = path
                    .file_name()
                    .map(|s| s.to_string_lossy().into_owned())
                    .unwrap_or_default();
                if crate::core::autofix::looks_like_mojibake_name(&name) {
                    suspects.push(p.clone());
                }
            }
            m.seen = now;
        }
        if suspects.is_empty() {
            return;
        }
        if self.is_busy() {
            // 任务繁忙时留到下一轮再处理
            for p in &suspects {
                for m in &mut self.monitor_dirs {
                    m.seen.remove(p);
                }
            }
            return;
        }
        crate::core::log::info("monitor", &format!("监控：发现 {} 个疑似乱码文件", suspects.len()));
        let names: Vec<String> = suspects
            .iter()
            .filter_map(|p| {
                std::path::Path::new(p)
                    .file_name()
                    .map(|s| s.to_string_lossy().into_owned())
            })
            .collect();
        let had_scan = self.wb.scan_result.is_some();
        self.page = Page::Rename;
        self.rename_add_paths(&suspects, cx);
        if had_scan && !self.is_busy() && self.wb.can_scan() {
            self.rename_start_scan(false, cx);
        }
        let msg = format!(
            "监控：检测到 {} 个疑似乱码文件名，已加入任务并自动扫描：{}",
            suspects.len(),
            names.join("、")
        );
        self.set_status(msg.clone(), StatusKind::Warning);
        self.show_toast(cx, msg.clone(), StatusKind::Warning, None, 5000);
        if let Some(tray) = &self.tray {
            tray.balloon("编码转换工具 · 目录监控", &msg);
        }
        cx.notify();
    }

    pub fn rename_toggle_row_selection(&mut self, key: &str, cx: &mut Context<Self>) {
        if self.is_busy() {
            return;
        }
        let Some(row) = self.wb.rows.iter().find(|r| r.key == key) else {
            return;
        };
        if !row.is_ready() {
            return;
        }
        let mut keys = self.wb.selected_keys.clone();
        if !keys.remove(key) {
            keys.insert(key.to_string());
        }
        self.wb.set_selection(keys);
        cx.notify();
    }

    pub fn rename_row_action(&mut self, key: &str, cx: &mut Context<Self>) {
        if self.is_busy() {
            self.set_warn("任务进行中，完成后再操作");
            cx.notify();
            return;
        }
        let Some(row) = self.wb.rows.iter().find(|r| r.key == key).cloned() else {
            return;
        };
        match row.category.as_str() {
            "exec_failed" => self.rename_retry_row(key, cx),
            "conflict" => self.rename_row_detail(key, cx),
            "ready" | "failed" => self.rename_open_row_preview(&row, cx),
            _ => self.rename_row_detail(key, cx),
        }
    }

    pub fn rename_row_double_click(&mut self, key: &str, cx: &mut Context<Self>) {
        if self.is_busy() {
            self.set_warn("任务进行中，完成后再操作");
            cx.notify();
            return;
        }
        let Some(row) = self.wb.rows.iter().find(|r| r.key == key).cloned() else {
            return;
        };
        if row.category == "ready" {
            self.rename_open_row_preview(&row, cx);
        } else {
            self.rename_row_detail(key, cx);
        }
    }

    pub fn rename_open_row_preview(&mut self, row: &Row, cx: &mut Context<Self>) {
        let codec = row.override_codec.clone().unwrap_or_else(|| self.wb.src.clone());
        self.page = Page::Preview;
        self.close_menu();
        self.preview_start_probe(&row.path, Some(&codec), Some("rename"), Some(&codec), cx);
        self.refresh_status_meta();
        cx.notify();
    }

    pub fn rename_row_detail(&mut self, key: &str, cx: &mut Context<Self>) {
        let Some(row) = self.wb.rows.iter().find(|r| r.key == key).cloned() else {
            return;
        };
        let mut details = format!(
            "原始路径：{}\n转换后文件名：{}\n状态：{}\n",
            row.path,
            row.new_name.clone().unwrap_or_else(|| "—".to_string()),
            row.status_text
        );
        if let Some(ov) = &row.override_codec {
            details.push_str(&format!("单文件源编码覆盖：{}\n", display_name(ov)));
        }
        details.push_str(&format!("\n{}", row.detail));
        self.show_message_dialog(cx, "项目详情", row.name.clone(), Some(details), StatusKind::Idle);
    }

    pub fn rename_resolve_conflict(&mut self, key: &str, cx: &mut Context<Self>) {
        if self.is_busy() {
            return;
        }
        let row = self.wb.rows.iter().find(|r| r.key == key).cloned();
        let (ok, candidate) = self.wb.resolve_conflict_auto_rename(key);
        if ok {
            let name = row.map(|r| r.name).unwrap_or_default();
            self.set_ok(format!("已为「{name}」生成避让名称：{candidate}"));
            self.show_toast(cx, format!("已自动编号：{candidate}"), StatusKind::Success, None, 3500);
        } else {
            self.set_warn("无法为该冲突项生成可用的新名称");
            self.show_toast(cx, "无法为该冲突项生成可用的新名称", StatusKind::Warning, None, 3500);
        }
        cx.notify();
    }

    pub fn rename_retry_row(&mut self, key: &str, cx: &mut Context<Self>) {
        if self.is_busy() {
            return;
        }
        let name = self
            .wb
            .rows
            .iter()
            .find(|r| r.key == key)
            .map(|r| r.name.clone())
            .unwrap_or_default();
        if self.wb.retry_exec_failed(key) {
            self.set_ok(format!("已重置「{name}」的失败状态，可重新执行重命名"));
            self.show_toast(cx, format!("已重置：{name}"), StatusKind::Busy, None, 3000);
        }
        cx.notify();
    }

    pub fn rename_clear_override(&mut self, key: &str, cx: &mut Context<Self>) {
        if self.is_busy() {
            return;
        }
        let name = self
            .wb
            .rows
            .iter()
            .find(|r| r.key == key)
            .map(|r| r.name.clone())
            .unwrap_or_default();
        if self.wb.clear_override(&self.wb.rows.iter().find(|r| r.key == key).map(|r| r.path.clone()).unwrap_or_default()) {
            self.set_ok(format!(
                "「{name}」已恢复跟随全局源编码：{}",
                display_name(&self.wb.src)
            ));
        }
        cx.notify();
    }

    pub fn open_scheme_help(&mut self, cx: &mut Context<Self>) {
        self.show_message_dialog(
            cx,
            "编码方案怎么选？",
            "按文件名结构自动识别候选编码方案，并可用预览核对转换结果。",
            Some(SCHEME_HELP.replace("编码方案怎么选？\n\n", "")),
            StatusKind::Idle,
        );
    }

    pub fn open_custom_dialog(&mut self, cx: &mut Context<Self>) {
        if self.is_busy() {
            return;
        }
        self.close_menu();
        self.open_select = None;
        self.dialog = Some(super::dialogs::DialogState::Custom(super::dialogs::CustomDialog {
            src: self.wb.src.clone(),
            dst: self.wb.dst.clone(),
            preset: 0,
        }));
        self.dialog_focused = false;
        cx.notify();
    }

    pub fn rename_open_result_dir(&mut self, cx: &mut Context<Self>) {
        let mut dir: Option<String> = None;
        if let Some(exec) = &self.wb.last_execution {
            if let Some((_old, new_path)) = exec.success_items.last() {
                dir = std::path::Path::new(new_path)
                    .parent()
                    .map(|p| p.to_string_lossy().into_owned());
            }
        }
        if dir.is_none() {
            if let Some(row) = self.wb.rows.iter().find(|r| r.category == "processed") {
                dir = Some(row.directory.clone());
            }
        }
        let Some(dir) = dir else {
            self.set_warn("没有可打开的结果目录");
            cx.notify();
            return;
        };
        if let Err(e) = super::app::open_in_default(&dir) {
            self.show_message_dialog(
                cx,
                "打开失败",
                format!("无法打开目录：\n{dir}\n\n{e}"),
                None,
                StatusKind::Error,
            );
        }
        cx.notify();
    }

    pub fn rename_dismiss_result(&mut self, cx: &mut Context<Self>) {
        self.wb.last_execution = None;
        cx.notify();
    }

    // ------------------------------------------------------------------ 渲染

    fn clickable_link(&self, label: &'static str, cx: &mut Context<Self>, f: impl Fn(&mut AppView, &mut Context<AppView>) + 'static) -> Div {
        div()
            .flex_none()
            .text_size(px(F_SMALL))
            .line_height(px(17.0))
            .font_weight(gpui::FontWeight::BOLD)
            .text_color(PRIMARY_SOFT_FG)
            .cursor_pointer()
            .hover(|s| s.text_color(PRIMARY))
            .on_mouse_down(gpui::MouseButton::Left, cx.listener(move |this, _ev: &gpui::MouseDownEvent, _window, cx| {
                f(this, cx);
            }))
            .child(label)
    }

    pub fn render_rename(&mut self, _window: &mut Window, cx: &mut Context<Self>) -> AnyElement {
        let mut root = div()
            .flex()
            .flex_col()
            .flex_1()
            .min_h_0()
            .w_full()
            .h_full()
            .overflow_hidden();

        // 页头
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
                                .child("工作区 01 · 文件名转换"),
                        ),
                )
                .child(
                    div()
                        .mt(px(4.0))
                        .text_size(px(F_HERO))
                        .line_height(px(30.0))
                        .font_weight(gpui::FontWeight::BOLD)
                        .text_color(TEXT_STRONG)
                        .child("文件名转换"),
                )
                .child(
                    div()
                        .mt(px(4.0))
                        .text_size(px(F_SMALL))
                        .line_height(px(18.0))
                        .text_color(TEXT_SECONDARY)
                        .child("把乱码文件名恢复为原本的文字：挑选编码方案、核对预览，再一键执行，随时可撤销。"),
                ),
        );

        root = root.child(self.render_scheme_card(cx));
        root = root.child(self.render_review_card(cx));

        // 页脚操作栏
        let busy = self.is_busy();
        let (mode, label, can_primary) = self.wb.primary_action();
        let undo_ok = !busy && self.undo_available;
        let selected_count = self.wb.selected_ready_rows().len();
        let footer = div()
            .flex()
            .items_center()
            .flex_none()
            .px(px(28.0))
            .pt(px(4.0))
            .pb(px(12.0))
            .gap(px(10.0))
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
                            .text_color(TEXT_STRONG)
                            .child(self.wb.selection_title()),
                    )
                    .child(
                        div()
                            .mt(px(2.0))
                            .text_size(px(F_SMALL))
                            .line_height(px(17.0))
                            .text_color(if self.wb.stale { WARNING } else { TEXT_SECONDARY })
                            .whitespace_normal()
                            .child(self.wb.selection_detail()),
                    ),
            )
            .child(widgets::btn(
                "撤销上次",
                BtnKind::Secondary,
                14.0,
                6.0,
                undo_ok,
                true,
                cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                    this.rename_undo_last(cx);
                }),
            ));
        let mut footer = footer;
        if mode == "execute" && !busy {
            footer = footer.child(widgets::btn(
                "重新扫描",
                BtnKind::Secondary,
                14.0,
                6.0,
                true,
                true,
                cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                    this.rename_start_scan(true, cx);
                }),
            ));
        }
        let primary_label = label.to_string();
        let primary_click: &'static str = if mode == "execute" { "execute" } else { "scan" };
        footer = footer.child(widgets::btn(
            primary_label,
            BtnKind::Primary,
            20.0,
            7.0,
            can_primary && !busy,
            true,
            cx.listener(move |this, _ev: &gpui::MouseDownEvent, _window, cx| {
                let _ = primary_click;
                this.rename_primary_action(cx);
            }),
        ));
        let _ = selected_count;
        root = root.child(footer);
        root.into_any_element()
    }

    fn render_scheme_card(&mut self, cx: &mut Context<Self>) -> AnyElement {
        let busy = self.is_busy();
        let has_paths = !self.wb.paths.is_empty();
        let caption = if !has_paths {
            "添加文件或文件夹后，按文件名自动识别编码方案".to_string()
        } else if self.schemes.is_empty() {
            "未识别出候选编码方案，可点「自定义编码…」手动指定".to_string()
        } else {
            format!("识别出 {} 个候选方案，点选即可切换下方预览", self.schemes.len())
        };
        let recursive = self.wb.recursive;

        let mut card = widgets::card()
            .flex()
            .flex_col()
            .flex_none()
            .mx(px(28.0))
            .mb(px(14.0))
            .child(
                div()
                    .flex()
                    .items_center()
                    .flex_none()
                    .px(px(20.0))
                    .pt(px(15.0))
                    .pb(px(10.0))
                    .child(widgets::step_badge(1))
                    .child(
                        div()
                            .px(px(10.0))
                            .text_size(px(F_TITLE))
                            .line_height(px(20.0))
                            .font_weight(gpui::FontWeight::BOLD)
                            .text_color(TEXT_STRONG)
                            .child("编码方案"),
                    )
                    .child(
                        div()
                            .flex_1()
                            .min_w_0()
                            .px(px(10.0))
                            .truncate()
                            .text_size(px(F_SMALL))
                            .line_height(px(17.0))
                            .text_color(TEXT_MUTED)
                            .child(caption),
                    )
                    .child(widgets::checkbox(
                        "递归子目录",
                        recursive,
                        !busy,
                        cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                            this.rename_set_recursive(!this.wb.recursive, cx);
                        }),
                    ))
                    .child(div().w(px(12.0)))
                    .child(
                        div()
                            .flex_none()
                            .text_size(px(F_SMALL))
                            .line_height(px(17.0))
                            .font_weight(gpui::FontWeight::BOLD)
                            .text_color(PRIMARY_SOFT_FG)
                            .cursor_pointer()
                            .hover(|s| s.text_color(PRIMARY))
                            .on_mouse_down(gpui::MouseButton::Left, cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                                this.open_rules_dialog(cx);
                            }))
                            .child("方案规则"),
                    )
                    .child(div().w(px(12.0)))
                    .child({
                        let monitoring = !self.monitor_dirs.is_empty();
                        div()
                            .flex_none()
                            .text_size(px(F_SMALL))
                            .line_height(px(17.0))
                            .font_weight(gpui::FontWeight::BOLD)
                            .text_color(if monitoring { DANGER } else { PRIMARY_SOFT_FG })
                            .cursor_pointer()
                            .hover(|s| s.text_color(if monitoring { DANGER } else { PRIMARY }))
                            .on_mouse_down(gpui::MouseButton::Left, cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                                this.toggle_monitor_dir(cx);
                            }))
                            .child(if monitoring { "■ 停止监控" } else { "监控目录" })
                    })
                    .child(div().w(px(12.0)))
                    .child(
                        div()
                            .flex_none()
                            .text_size(px(F_SMALL))
                            .line_height(px(17.0))
                            .font_weight(gpui::FontWeight::BOLD)
                            .text_color(if busy { DISABLED_FG } else { PRIMARY_SOFT_FG })
                            .cursor_pointer()
                            .on_mouse_down(gpui::MouseButton::Left, cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                                if !this.is_busy() {
                                    this.open_scheme_help(cx);
                                }
                            }))
                            .child("不知道选哪个？"),
                    ),
            );

        // 最近使用方案（置顶快捷切换）
        if !self.recent_schemes.is_empty() {
            let recent: Vec<(String, String)> = self.recent_schemes.iter().take(5).cloned().collect();
            let mut chips = div()
                .flex()
                .items_center()
                .flex_none()
                .flex_wrap()
                .gap(px(6.0))
                .px(px(20.0))
                .pb(px(6.0))
                .child(
                    div()
                        .flex_none()
                        .text_size(px(F_SMALL))
                        .line_height(px(17.0))
                        .text_color(TEXT_MUTED)
                        .child("最近方案："),
                );
            for (src, dst) in recent {
                let label = format!("{} → {}", display_name(&src), display_name(&dst));
                let (s2, d2) = (src.clone(), dst.clone());
                chips = chips.child(
                    div()
                        .flex_none()
                        .px(px(8.0))
                        .py(px(3.0))
                        .rounded(px(8.0))
                        .bg(BG_SUBTLE)
                        .border_1()
                        .border_color(BORDER_LIGHT)
                        .cursor_pointer()
                        .hover(|st| st.bg(BG_HOVER))
                        .text_size(px(F_SMALL))
                        .line_height(px(16.0))
                        .text_color(PRIMARY_SOFT_FG)
                        .on_mouse_down(gpui::MouseButton::Left, cx.listener(move |this, _ev: &gpui::MouseDownEvent, _window, cx| {
                            this.rename_apply_scheme(&s2, &d2, cx);
                        }))
                        .child(label),
                );
            }
            card = card.child(chips);
        }

        let same_enc = self.wb.same_encoding();
        let hint_text = if same_enc {
            "源编码与目标编码相同，不会产生任何重命名：请另选候选方案，或点「自定义编码…」设置不同编码。"
        } else {
            "源编码 = 乱码文件名当前被误读时所用的编码，目标编码 = 文件名原本的编码；点选上方方案即可切换，都不合适时点「自定义编码…」手动指定。"
        };
        let hint_el = div()
            .px(px(20.0))
            .pt(px(10.0))
            .pb(px(14.0))
            .text_size(px(F_SMALL))
            .line_height(px(18.0))
            .whitespace_normal()
            .text_color(if same_enc { DANGER } else { TEXT_MUTED })
            .child(hint_text);

        // 自动检测提示条（A5：页面内提示条 + 按钮）
        let autofix_el: AnyElement = if has_paths && !same_enc && !self.schemes.is_empty() {
            use crate::core::autofix::AutoFixLevel as L;
            let decision = crate::core::autofix::decide_name_autofix(&self.schemes);
            let (bg, border, fg) = match decision.level {
                L::Confident => (SUCCESS_BG, SUCCESS_BORDER, SUCCESS),
                L::Suggested => (WARNING_BG, WARNING_BORDER, WARNING),
                _ => (BG_SUBTLE, BORDER_LIGHT, TEXT_SECONDARY),
            };
            let title = match decision.level {
                L::Confident => "自动检测：检测到乱码文件名（高置信度）",
                L::Suggested => "自动检测：建议方案（请人工确认）",
                L::Ambiguous => "自动检测：候选方案置信度不足",
                L::NoIssue => "自动检测：未发现乱码",
            };
            let s = decision.scheme.clone();
            let mut detail = match &s {
                Some(s) => format!(
                    "推荐 {}（评分 {:.1}，领先 {:.1} 分，可转换 {}/{}）",
                    s.label(),
                    s.score,
                    decision.gap,
                    s.convertible,
                    s.total
                ),
                None => String::new(),
            };
            if decision.level != L::Confident && !decision.reasons.is_empty() {
                detail.push_str(&format!(" · {}", decision.reasons.join("；")));
            }
            if !self.monitor_dirs.is_empty() {
                let dirs: Vec<String> = self.monitor_dirs.iter().map(|m| m.dir.clone()).collect();
                let state = if self.monitor_paused { "（已暂停）" } else { "" };
                detail.push_str(&format!(" ｜ 监控中{state}（{} 个）：{}", dirs.len(), dirs.join("；")));
            }
            let already = s
                .as_ref()
                .map(|s| {
                    self.scheme_selected(s)
                        && self.wb.scan_result.is_some()
                        && !self.wb.stale
                        && self.wb.has_ready_selection()
                        && self.wb.selected_ready_rows().len() == self.wb.count("ready")
                })
                .unwrap_or(false);
            let mut row = div()
                .flex()
                .items_center()
                .flex_none()
                .mx(px(20.0))
                .mb(px(6.0))
                .px(px(14.0))
                .py(px(10.0))
                .gap(px(10.0))
                .rounded(px(12.0))
                .bg(bg)
                .border_1()
                .border_color(border)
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
                                .text_color(fg)
                                .child(title),
                        )
                        .child(
                            div()
                                .text_size(px(F_SMALL))
                                .line_height(px(17.0))
                                .text_color(fg)
                                .whitespace_normal()
                                .child(detail),
                        ),
                );
            if !self.monitor_dirs.is_empty() {
                row = row.child(widgets::btn(
                    if self.monitor_paused { "恢复监控" } else { "暂停监控" },
                    BtnKind::Ghost,
                    8.0,
                    4.0,
                    true,
                    false,
                    cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                        this.toggle_monitor_pause(cx);
                    }),
                ));
                row = row.child(widgets::btn(
                    "＋加目录",
                    BtnKind::Ghost,
                    8.0,
                    4.0,
                    true,
                    false,
                    cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                        this.add_monitor_dir(cx);
                    }),
                ));
            }
            if decision.has_action() {
                if already {
                    row = row.child(
                        div()
                            .flex_none()
                            .text_size(px(F_SMALL))
                            .line_height(px(17.0))
                            .font_weight(gpui::FontWeight::BOLD)
                            .text_color(SUCCESS)
                            .child("已就绪：点「执行重命名」"),
                    );
                } else {
                    let kind = if decision.level == L::Confident {
                        BtnKind::Primary
                    } else {
                        BtnKind::Soft
                    };
                    let label = if decision.level == L::Confident {
                        "一键修复"
                    } else {
                        "采用推荐并全选"
                    };
                    row = row.child(widgets::btn(
                        label,
                        kind,
                        12.0,
                        5.0,
                        !busy,
                        true,
                        cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                            this.rename_autofix_apply(cx);
                        }),
                    ));
                }
            }
            row.into_any_element()
        } else {
            div().into_any_element()
        };

        if self.schemes.is_empty() {
            card = card
                .child(
                    div()
                        .px(px(20.0))
                        .pb(px(6.0))
                        .pt(px(4.0))
                        .text_size(px(F_SMALL))
                        .line_height(px(18.0))
                        .text_color(TEXT_MUTED)
                        .child(if has_paths {
                            "未识别出候选编码方案，可点右侧「自定义编码…」手动指定"
                        } else {
                            "添加文件或文件夹后，这里会按文件名识别候选编码方案"
                        }),
                )
                .child(hint_el);
            return card.into_any_element();
        }

        // 左：推荐方案
        let top = self.schemes[0].clone();
        let top_selected = self.scheme_selected(&top);
        let top_meter = (top.score / 100.0).clamp(0.0, 1.0) as f32;
        let mut left = div()
            .flex()
            .flex_col()
            .flex_none()
            .w(px(250.0))
            .px(px(16.0))
            .py(px(14.0))
            .rounded(px(14.0))
            .bg(BG_HEADER)
            .shadow(vec![BoxShadow::new(px(0.0), px(3.0), Rgba { r: 0.0, g: 0.0, b: 0.0, a: 0.18 }.into())])
            .child(
                div()
                    .text_size(px(F_EYEBROW))
                    .line_height(px(13.0))
                    .font_weight(gpui::FontWeight::BOLD)
                    .text_color(GOLD_BRIGHT)
                    .child("推荐方案"),
            )
            .child(
                div()
                    .mt(px(8.0))
                    .flex()
                    .items_center()
                    .gap(px(8.0))
                    .child(
                        div()
                            .text_size(px(F_TITLE))
                            .line_height(px(20.0))
                            .font_weight(gpui::FontWeight::BOLD)
                            .text_color(FG_ON_ACCENT)
                            .child(top.label()),
                    ),
            );
        if top_selected {
            left = left.child(
                div()
                    .mt(px(6.0))
                    .flex()
                    .flex_row()
                    .child(widgets::pill("首选", GOLD_BRIGHT, BG_HEADER, 10.67, true, 8.0, 3.0)),
            );
        }
        left = left
            .child(
                div()
                    .mt(px(8.0))
                    .text_size(px(F_SMALL))
                    .line_height(px(17.0))
                    .text_color(HEADER_TEXT)
                    .child(format!(
                        "置信度 {:.1}%  ·  预计可转换 {} / {} 项",
                        top.score, top.convertible, top.total
                    )),
            )
            .child(
                div()
                    .mt(px(16.0))
                    .child(widgets::meter(top_meter, GOLD_BRIGHT, HEADER_TRACK, 6.0)),
            )
            .child(
                div()
                    .mt(px(12.0))
                .text_size(px(11.0))
                .line_height(px(16.0))
                .whitespace_nowrap()
                .text_color(HEADER_MUTED)
                .child("按文件名结构自动打分，点选右侧方案可切换"),
            );

        // 右：全部候选方案
        let mut list = div()
            .flex()
            .flex_col()
            .flex_none()
            .id("scheme-list")
            .h(px(138.0))
            .overflow_y_scroll()
            .track_scroll(&self.scheme_scroll)
            .gap(px(1.0));
        for (i, s) in self.schemes.iter().enumerate() {
            let sel = self.scheme_selected(s);
            let name_color = if sel { PRIMARY_SOFT_FG } else { TEXT_PRIMARY };
            let sample_color = if sel { TEXT_SECONDARY } else { TEXT_MUTED };
            let score_color = if sel { PRIMARY_SOFT_FG } else { TEXT_MUTED };
            let track = if sel { PRIMARY_SOFT_BORDER } else { BG_SUBTLE };
            let fill = if sel { PRIMARY } else { GOLD };
            let mut row = div()
                .flex()
                .items_center()
                .flex_none()
                .h(px(44.0))
                .w_full()
                .px(px(12.0))
                .rounded(px(11.0))
                .cursor_pointer();
            row = if sel {
                row.bg(PRIMARY_SOFT)
            } else {
                row.hover(|s| s.bg(BG_SUBTLE))
            };
            let radio = if sel {
                div()
                    .flex()
                    .items_center()
                    .justify_center()
                    .flex_none()
                    .size(px(16.0))
                    .rounded_full()
                    .border_2()
                    .border_color(PRIMARY)
                    .child(div().size(px(7.0)).rounded_full().bg(PRIMARY))
            } else {
                div()
                    .flex_none()
                    .size(px(16.0))
                    .rounded_full()
                    .border_1()
                    .border_color(BORDER_STRONG)
            };
            row = row
                .on_mouse_down(gpui::MouseButton::Left, cx.listener(move |this, _ev: &gpui::MouseDownEvent, _window, cx| {
                    this.rename_select_scheme(i, cx);
                }))
                .child(radio)
                .child(
                    div()
                        .flex()
                        .flex_col()
                        .flex_1()
                        .min_w_0()
                        .ml(px(13.0))
                        .mr(px(8.0))
                        .child(
                            div()
                                .text_size(px(F_SMALL))
                                .line_height(px(17.0))
                                .font_weight(gpui::FontWeight::BOLD)
                                .text_color(name_color)
                                .truncate()
                                .child(s.label()),
                        )
                        .child(
                            div()
                                .text_size(px(F_SMALL))
                                .line_height(px(16.0))
                                .text_color(sample_color)
                                .truncate()
                                .child(format!("{}  →  {}", s.sample_old, s.sample_new)),
                        ),
                )
                .child(
                    div()
                        .flex()
                        .flex_col()
                        .items_end()
                        .flex_none()
                        .gap(px(4.0))
                        .child(
                            div()
                                .text_size(px(F_SMALL))
                                .line_height(px(16.0))
                                .text_color(score_color)
                                .child(format!("{:.1}", s.score)),
                        )
                        .child(widgets::meter_fixed(
                            56.0,
                            5.0,
                            (s.score / 100.0) as f32,
                            fill,
                            track,
                        )),
                );
            list = list.child(row);
        }

        let right = div()
            .flex()
            .flex_col()
            .flex_1()
            .min_w_0()
            .pl(px(16.0))
            .child(
                div()
                    .flex()
                    .items_center()
                    .flex_none()
                    .pb(px(4.0))
                    .child(
                        div()
                            .flex_1()
                            .text_size(px(F_SMALL))
                            .line_height(px(17.0))
                            .font_weight(gpui::FontWeight::BOLD)
                            .text_color(TEXT_SECONDARY)
                            .child(format!("全部候选方案（共 {} 项）", self.schemes.len())),
                    )
                    .child(
                        div()
                            .flex_none()
                            .text_size(px(F_SMALL))
                            .line_height(px(17.0))
                            .font_weight(gpui::FontWeight::BOLD)
                            .text_color(if busy { DISABLED_FG } else { PRIMARY_SOFT_FG })
                            .cursor_pointer()
                            .on_mouse_down(gpui::MouseButton::Left, cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                                this.open_custom_dialog(cx);
                            }))
                            .child("自定义编码…  ›"),
                    ),
            )
            .child(list);

        card = card.child(
            div()
                .flex()
                .flex_row()
                .items_start()
                .flex_none()
                .px(px(20.0))
                .pb(px(4.0))
                .child(left)
                .child(right),
        );

        // 底部提示（与原版一致：无论是否已有方案都显示）
        card = card.child(autofix_el).child(hint_el);
        card.into_any_element()
    }

    fn render_review_card(&mut self, cx: &mut Context<Self>) -> AnyElement {
        let busy = self.is_busy();
        let counts = self.wb.counts();
        let all_n = counts.get("all").copied().unwrap_or(0);
        let ready_n = counts.get("ready").copied().unwrap_or(0);
        let conflict_n = counts.get("conflict").copied().unwrap_or(0);
        let failed_n = counts.get("failed_total").copied().unwrap_or(0);
        let selected_filter = self.wb.filter.clone();
        let scan_meta = if busy && self.busy == Some(BusyKind::Scan) {
            "正在扫描…".to_string()
        } else {
            self.wb.scan_meta_text()
        };

        let mut card = widgets::card().flex().flex_col().flex_1().min_h_0().mx(px(28.0)).mb(px(14.0));

        // 头部
        let search_box = div()
            .flex()
            .items_center()
            .flex_none()
            .w(px(190.0))
            .h(px(32.0))
            .px(px(10.0))
            .gap(px(7.0))
            .rounded_full()
            .bg(FIELD_BG)
            .border_1()
            .border_color(BORDER)
            .cursor_text()
            .on_mouse_down(
                MouseButton::Left,
                cx.listener(|this, _ev, window, cx| {
                    let handle = this.search_input.read(cx).focus_handle(cx);
                    window.focus(&handle, cx);
                    cx.stop_propagation();
                }),
            )
            .child(widgets::icon(super::icons::SEARCH, 14.0, TEXT_FAINT))
            .child(div().flex_1().min_w_0().child(self.search_input.clone()));

        card = card.child(
            div()
                .flex()
                .items_center()
                .flex_none()
                .px(px(20.0))
                .pt(px(15.0))
                .pb(px(10.0))
                .child(widgets::step_badge(2))
                .child(
                    div()
                        .px(px(10.0))
                        .text_size(px(F_TITLE))
                        .line_height(px(20.0))
                        .font_weight(gpui::FontWeight::BOLD)
                        .text_color(TEXT_STRONG)
                        .child("预览、审核与执行"),
                )
                .child(
                    div()
                        .flex_1()
                        .min_w_0()
                        .px(px(10.0))
                        .truncate()
                        .text_size(px(F_SMALL))
                        .line_height(px(17.0))
                        .text_color(TEXT_MUTED)
                        .child(scan_meta),
                )
                .child(search_box),
        );

        // 工具栏：分段筛选 + 全选/取消
        let filters: [(&str, &str, usize); 4] = [
            (FILTER_ALL, "全部", all_n),
            ("ready", "可转换", ready_n),
            ("conflict", "需确认", conflict_n),
            ("failed", "失败", failed_n),
        ];
        let mut seg = div()
            .flex()
            .items_center()
            .flex_none()
            .h(px(34.0))
            .p(px(4.0))
            .gap(px(2.0))
            .rounded_full()
            .bg(FIELD_BG);
        for (key, label, n) in filters {
            let sel = selected_filter == key;
            let count_str = thousands(n);
            let key_owned = key.to_string();
            let mut tab = div()
                .flex()
                .items_center()
                .justify_center()
                .flex_none()
                .h(px(26.0))
                .px(px(12.0))
                .gap(px(4.0))
                .rounded_full()
                .cursor_pointer()
                .text_size(px(F_SMALL))
                .line_height(px(17.0));
            tab = if sel {
                tab.bg(BG_CARD)
                    .border_1()
                    .border_color(BORDER)
                    .text_color(TEXT_PRIMARY)
                    .font_weight(gpui::FontWeight::BOLD)
            } else {
                tab.text_color(TEXT_SECONDARY).hover(|s| s.bg(BG_HOVER))
            };
            tab = tab
                .on_mouse_down(gpui::MouseButton::Left, cx.listener(move |this, _ev: &gpui::MouseDownEvent, _window, cx| {
                    this.rename_set_filter(&key_owned, cx);
                }))
                .child(label)
                .child(div().child(count_str));
            seg = seg.child(tab);
        }

        let deselect_enabled = !busy && self.wb.has_selection();
        card = card.child(
            div()
                .flex()
                .items_center()
                .flex_none()
                .px(px(20.0))
                .pb(px(10.0))
                .gap(px(8.0))
                .child(seg)
                .child(div().flex_1())
                .child(widgets::btn(
                    "全选可转换",
                    BtnKind::GhostPrimary,
                    10.0,
                    4.0,
                    !busy && ready_n > 0,
                    true,
                    cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                        this.rename_select_all(cx);
                    }),
                ))
                .child(widgets::btn(
                    "取消选中",
                    BtnKind::Ghost,
                    10.0,
                    4.0,
                    deselect_enabled,
                    false,
                    cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                        this.rename_deselect_all(cx);
                    }),
                )),
        );

        // 警告条
        if let Some(result) = &self.wb.scan_result {
            if !self.wb.stale && !result.warnings.is_empty() {
                let warnings = result.warnings.clone();
                let open = self.warnings_open;
                let mut warn_box = div()
                    .flex()
                    .flex_col()
                    .flex_none()
                    .mx(px(18.0))
                    .mb(px(6.0))
                    .rounded(px(8.0))
                    .bg(WARNING_BG)
                    .child(
                        div()
                            .flex()
                            .items_center()
                            .flex_none()
                            .px(px(10.0))
                            .py(px(6.0))
                            .cursor_pointer()
                            .text_size(px(F_SMALL))
                            .line_height(px(17.0))
                            .text_color(WARNING)
                            .on_mouse_down(gpui::MouseButton::Left, cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                                this.warnings_open = !this.warnings_open;
                                cx.notify();
                            }))
                            .child(format!(
                                "扫描警告 {} 条 {}（点击展开 / 收起）",
                                warnings.len(),
                                if open { "▴" } else { "▾" }
                            )),
                    );
                if open {
                    for w in warnings {
                        warn_box = warn_box.child(
                            div()
                                .px(px(14.0))
                                .py(px(4.0))
                                .text_size(px(F_SMALL))
                                .line_height(px(17.0))
                                .text_color(TEXT_SECONDARY)
                                .whitespace_normal()
                                .child(format!("· {w}")),
                        );
                    }
                }
                card = card.child(warn_box);
            }
        }
        if self.wb.stale && self.wb.scan_result.is_some() {
            card = card.child(
                div()
                    .flex_none()
                    .mx(px(18.0))
                    .mb(px(6.0))
                    .px(px(10.0))
                    .py(px(6.0))
                    .rounded(px(8.0))
                    .bg(WARNING_BG)
                    .text_size(px(F_SMALL))
                    .line_height(px(17.0))
                    .text_color(WARNING)
                    .child("配置已变更，当前扫描结果已过期 —— 请点击右下角「重新扫描」后再执行"),
            );
        }

        // 表格
        let visible = self.wb.visible_rows();
        let head = div()
            .flex()
            .items_center()
            .flex_none()
            .h(px(30.0))
            .px(px(10.0))
            .bg(BG_CARD)
            .border_b_1()
            .border_color(BORDER_LIGHT)
            .text_size(px(F_SMALL))
            .line_height(px(17.0))
            .font_weight(gpui::FontWeight::BOLD)
            .text_color(TEXT_MUTED)
            .child(div().flex_none().w(px(38.0)).child(""))
            .child(div().flex_1().min_w_0().pr(px(10.0)).child("原文件名（按源编码解析）"))
            .child(div().flex_1().min_w_0().pr(px(10.0)).child("转换后的文件名"))
            .child(div().flex_none().w(px(62.0)).child("预览"))
            .child(div().flex_none().w(px(96.0)).child("状态"));

        let head = head.mx(px(0.0));
        let mut table = div()
            .flex()
            .flex_col()
            .flex_1()
            .min_h_0()
            .mx(px(18.0))
            .mb(px(6.0))
            .rounded(px(10.0))
            .border_1()
            .border_color(BORDER_LIGHT)
            .overflow_hidden()
            .child(head);

        if visible.is_empty() {
            let msg = self.empty_table_message();
            table = table.child(
                div()
                    .flex()
                    .flex_col()
                    .items_center()
                    .justify_center()
                    .flex_1()
                    .min_h_0()
                    .px(px(20.0))
                    .gap(px(4.0))
                    .children(msg.lines().map(|l| {
                        div()
                            .text_size(px(F_SMALL))
                            .line_height(px(19.0))
                            .text_color(TEXT_MUTED)
                            .child(SharedString::from(l.to_string()))
                    })),
            );
        } else {
            let mut body = div()
                .flex()
                .flex_col()
                .flex_1()
                .min_h_0()
                .id("rename-rows")
                .overflow_y_scroll()
                .track_scroll(&self.rename_scroll);
            // 虚拟化：固定行高 38px，只渲染视口内的行，其余用上下占位块撑开滚动高度
            const ROW_H: f32 = 38.0;
            let total = visible.len();
            let scroll_y = self.rename_scroll.offset().y.as_f32().max(0.0);
            let view_h = (self.window_height - 470.0).max(180.0);
            let first = ((scroll_y / ROW_H).floor() as usize).saturating_sub(1).min(total);
            let count = ((view_h / ROW_H).ceil() as usize + 3).min(total.saturating_sub(first));
            let last = first + count;
            if first > 0 {
                body = body.child(div().flex_none().h(px(first as f32 * ROW_H)));
            }
            for row in visible.iter().take(last).skip(first) {
                body = body.child(self.render_row(row, cx));
            }
            if last < total {
                body = body.child(div().flex_none().h(px((total - last) as f32 * ROW_H)));
            }
            table = table.child(body);
        }
        card = card.child(table);

        // 结果摘要条
        if let Some(exec) = self.wb.last_execution.clone() {
            let success_n = exec.success;
            let skipped_n = exec.skipped;
            let failed_n = exec.failed;
            let cancelled = exec.cancelled;
            let issue = failed_n > 0 || skipped_n > 0 || cancelled || success_n == 0;
            let mut msg = format!("本次执行：成功 {success_n} 项");
            if skipped_n > 0 {
                msg.push_str(&format!(" · 跳过 {skipped_n} 项"));
            }
            if failed_n > 0 {
                msg.push_str(&format!(" · 失败 {failed_n} 项（可右键重试）"));
            }
            if cancelled {
                msg.push_str(" · 已取消剩余项目");
            }
            let (bg, fg) = if issue { (WARNING_BG, WARNING) } else { (SUCCESS_BG, SUCCESS) };
            card = card.child(
                div()
                    .flex()
                    .items_center()
                    .flex_none()
                    .mx(px(18.0))
                    .mt(px(6.0))
                    .mb(px(6.0))
                    .px(px(14.0))
                    .h(px(36.0))
                    .gap(px(8.0))
                    .rounded(px(10.0))
                    .bg(bg)
                    .child(
                        div()
                            .flex_1()
                            .min_w_0()
                            .truncate()
                            .text_size(px(F_SMALL))
                            .line_height(px(17.0))
                            .font_weight(gpui::FontWeight::BOLD)
                            .text_color(fg)
                            .child(msg),
                    )
                    .child(widgets::btn(
                        "撤销本次",
                        BtnKind::Ghost,
                        8.0,
                        3.0,
                        !busy && self.undo_available,
                        true,
                        cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                            this.rename_undo_last(cx);
                        }),
                    ))
                    .child(widgets::btn(
                        "打开所在目录",
                        BtnKind::Ghost,
                        8.0,
                        3.0,
                        true,
                        true,
                        cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                            this.rename_open_result_dir(cx);
                        }),
                    ))
                    .child(
                        div()
                            .flex_none()
                            .flex()
                            .items_center()
                            .justify_center()
                            .size(px(22.0))
                            .rounded(px(6.0))
                            .cursor_pointer()
                            .text_size(px(F_SMALL))
                            .text_color(TEXT_FAINT)
                            .hover(|s| s.bg(BG_HOVER).text_color(TEXT_PRIMARY))
                            .on_mouse_down(gpui::MouseButton::Left, cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                                this.rename_dismiss_result(cx);
                            }))
                            .child("✕"),
                    ),
            );
        } else {
            card = card.child(
                div()
                    .flex_none()
                    .px(px(32.0))
                    .pt(px(8.0))
                    .pb(px(12.0))
                    .text_size(px(F_SMALL))
                    .line_height(px(17.0))
                    .text_color(TEXT_FAINT)
                    .child("执行完成后，这里会显示结果摘要，可一键撤销或打开所在目录"),
            );
        }

        card.into_any_element()
    }

    fn empty_table_message(&self) -> String {
        let has_result = self.wb.scan_result.is_some();
        if self.wb.stale && has_result {
            return "配置已变更，扫描结果已过期\n请点击右下角「重新扫描」".to_string();
        }
        if self.wb.same_encoding() && !self.wb.paths.is_empty() {
            return "源编码与目标编码相同，不会产生重命名\n请另选候选方案或点「自定义编码…」".to_string();
        }
        if has_result {
            let filtered = !self.wb.query.trim().is_empty() || self.wb.filter != FILTER_ALL;
            if filtered && !self.wb.rows.is_empty() {
                return "当前筛选 / 搜索条件下没有匹配的项目".to_string();
            }
            return "没有需要转换的项目\n文件名已符合目标编码，或源 / 目标编码设置可能相反".to_string();
        }
        if !self.wb.paths.is_empty() {
            return "点击右下角「扫描预览」开始扫描".to_string();
        }
        "点击左侧「+」添加文件或文件夹，然后选择编码方案开始扫描".to_string()
    }

    fn render_row(&self, row: &Row, cx: &mut Context<super::app::AppView>) -> Div {
        let key = row.key.clone();
        let selected = self.wb.selected_keys.contains(&row.key);
        let is_ready = row.is_ready();
        let text_color = match row.category.as_str() {
            "ready" => TEXT_PRIMARY,
            "conflict" => WARNING,
            "failed" | "exec_failed" => DANGER,
            "processed" => TEXT_FAINT,
            _ => TEXT_MUTED,
        };
        let key2 = key.clone();
        let key3 = key.clone();
        let key4 = key.clone();

        let mut r = div()
            .flex()
            .items_center()
            .flex_none()
            .h(px(38.0))
            .w_full()
            .px(px(10.0))
            .text_size(px(F_SMALL))
            .line_height(px(17.0))
            .text_color(text_color);
        r = if selected { r.bg(TREE_SELECT) } else { r.hover(|s| s.bg(BG_SUBTLE)) };
        r = r
            .on_mouse_down(
                MouseButton::Left,
                cx.listener(move |this: &mut AppView, ev: &gpui::MouseDownEvent, _window, cx| {
                    if ev.click_count >= 2 {
                        this.rename_row_double_click(&key2, cx);
                    } else {
                        this.close_menu();
                    }
                }),
            )
            .on_mouse_down(
                MouseButton::Right,
                cx.listener(move |this: &mut AppView, ev: &gpui::MouseDownEvent, _window, cx| {
                    cx.stop_propagation();
                    let x = ev.position.x.as_f32();
                    let y = ev.position.y.as_f32();
                    this.open_row_menu(key3.clone(), x, y, cx);
                }),
            );

        // 选择列
        let sel_cell = if is_ready {
            let box_el = if selected {
                div()
                    .flex()
                    .items_center()
                    .justify_center()
                    .size(px(16.0))
                    .rounded(px(4.0))
                    .bg(PRIMARY)
                    .child(widgets::icon(super::icons::CHECK, 10.0, FG_ON_ACCENT))
            } else {
                div()
                    .size(px(16.0))
                    .rounded(px(4.0))
                    .bg(BG_CARD)
                    .border_1()
                    .border_color(BORDER_STRONG)
            };
            div()
                .flex()
                .items_center()
                .flex_none()
                .w(px(38.0))
                .cursor_pointer()
                .on_mouse_down(
                    MouseButton::Left,
                    cx.listener(move |this, _ev, _window, cx| {
                        cx.stop_propagation();
                        this.rename_toggle_row_selection(&key, cx);
                    }),
                )
                .child(box_el)
        } else {
            div()
                .flex()
                .items_center()
                .flex_none()
                .w(px(38.0))
                .child(
                    div()
                        .size(px(16.0))
                        .rounded(px(4.0))
                        .bg(FIELD_BG)
                        .border_1()
                        .border_color(BORDER_LIGHT),
                )
        };
        r = r.child(sel_cell);

        // 原文件名 / 新文件名
        r = r
            .child(
                div()
                    .flex_1()
                    .min_w_0()
                    .pr(px(10.0))
                    .truncate()
                    .child(row.name.clone()),
            )
            .child(
                div()
                    .flex_1()
                    .min_w_0()
                    .pr(px(10.0))
                    .truncate()
                    .child(row.new_name.clone().unwrap_or_else(|| "—".to_string())),
            );

        // 预览列
        let link = match row.category.as_str() {
            "ready" | "failed" => Some("预览"),
            "exec_failed" => Some("重试"),
            "conflict" => Some("详情"),
            _ => None,
        };
        let preview_cell = match link {
            Some(label) => div()
                .flex()
                .items_center()
                .flex_none()
                .w(px(62.0))
                .h_full()
                .cursor_pointer()
                .text_color(PRIMARY)
                .hover(|s| s.text_color(PRIMARY_HOVER))
                .on_mouse_down(
                    MouseButton::Left,
                    cx.listener(move |this, _ev, _window, cx| {
                        cx.stop_propagation();
                        this.rename_row_action(&key4, cx);
                    }),
                )
                .child(label),
            None => div()
                .flex()
                .items_center()
                .flex_none()
                .w(px(62.0))
                .h_full()
                .text_color(TEXT_FAINT)
                .child("—"),
        };
        r = r.child(preview_cell);
        r = r.child(
            div()
                .flex_none()
                .w(px(96.0))
                .truncate()
                .child(row.status_text.clone()),
        );

        // 右键菜单高亮
        if self.menu_row.as_deref() == Some(row.key.as_str()) && !selected {
            r = r.bg(BG_HOVER);
        }
        let _ = key3_unused();
        r
    }
}

fn key3_unused() {}

fn thousands(n: usize) -> String {
    let s = n.to_string();
    let mut out = String::new();
    let len = s.len();
    for (i, ch) in s.chars().enumerate() {
        if i > 0 && (len - i) % 3 == 0 {
            out.push(',');
        }
        out.push(ch);
    }
    out
}

#[allow(dead_code)]
fn _unused(_: &ScrollHandle, _: &WorkbenchState, _: fn(&mut Context<AppView>)) {}
