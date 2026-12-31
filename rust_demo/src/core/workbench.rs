//! 文件名转换工作台状态机（对齐 core/workbench.py）。

use std::collections::{HashMap, HashSet};
use std::path::Path;

use super::encodings::normalize;
use super::renamer::{self, ExecutionResult, Plan, PlannedItem, ScanItem, ScanResult, UndoResult};
use super::textio::now_unix;

pub const FILTER_ALL: &str = "all";
pub const FILTER_READY: &str = "ready";
pub const FILTER_CONFLICT: &str = "conflict";
pub const FILTER_FAILED: &str = "failed";
pub const FILTER_ORDER: &[&str] = &[FILTER_ALL, FILTER_READY, FILTER_CONFLICT, FILTER_FAILED];

#[derive(Clone, Debug)]
pub struct Row {
    pub key: String,
    pub path: String,
    pub name: String,
    pub new_name: Option<String>,
    pub directory: String,
    pub category: String,
    pub status_text: String,
    pub detail: String,
    pub item: ScanItem,
    pub is_dir: bool,
    pub override_codec: Option<String>,
}

impl Row {
    pub fn is_ready(&self) -> bool {
        self.category == "ready"
    }
}

fn norm_key(path: &str) -> String {
    renamer::norm_key(path)
}

fn target_key(item: &ScanItem) -> String {
    if let Some(new_name) = &item.new_name {
        if let Some(parent) = Path::new(&item.path).parent() {
            return norm_key(&parent.join(new_name).to_string_lossy());
        }
    }
    norm_key(&item.path)
}

fn dirname(path: &str) -> String {
    Path::new(path).parent().map(|p| p.to_string_lossy().into_owned()).unwrap_or_default()
}

pub fn build_rows(
    scan_result: Option<&ScanResult>,
    plan: Option<&Plan>,
    processed: &HashSet<String>,
    exec_failures: &HashMap<String, String>,
    exec_skips: &HashMap<String, String>,
    overrides: &HashMap<String, String>,
) -> Vec<Row> {
    let Some(scan_result) = scan_result else {
        return Vec::new();
    };
    let mut conflict_map: HashMap<String, PlannedItem> = HashMap::new();
    if let Some(plan) = plan {
        for planned in &plan.conflicts {
            conflict_map.insert(norm_key(&planned.old_path), planned.clone());
        }
    }
    let mut rows = Vec::new();
    for item in &scan_result.items {
        let key = norm_key(&item.path);
        let override_codec = overrides.get(&key).cloned();
        let common = |category: &str, status: &str, detail: String| Row {
            key: key.clone(),
            path: item.path.clone(),
            name: item.name.clone(),
            new_name: item.new_name.clone(),
            directory: dirname(&item.path),
            category: category.to_string(),
            status_text: status.to_string(),
            detail,
            item: item.clone(),
            is_dir: item.is_dir,
            override_codec: override_codec.clone(),
        };
        if let Some(reason) = exec_failures.get(&key) {
            rows.push(common("exec_failed", "执行失败", format!("执行失败：{reason}")));
        } else if processed.contains(&target_key(item)) {
            rows.push(common("processed", "已处理", "已重命名（本次会话）".into()));
        } else if let Some(reason) = exec_skips.get(&key) {
            let target = Path::new(&item.path).parent().map(|p| p.join(item.new_name.clone().unwrap_or_default()).to_string_lossy().into_owned()).unwrap_or_default();
            rows.push(common("conflict", "需确认", format!("执行时重新校验发现冲突，已跳过：{reason}\n目标路径：{target}")));
        } else if let Some(planned) = conflict_map.get(&key) {
            rows.push(common("conflict", "需确认", format!("冲突原因：{}\n目标路径：{}", planned.conflict_reason, planned.new_path)));
        } else {
            let mut detail = "校验通过，等待执行".to_string();
            if let Some(ov) = &override_codec {
                detail.push_str(&format!("\n源编码已单独指定为 {ov}（来自文本诊断，右键可恢复跟随全局）"));
            }
            rows.push(common("ready", "可转换", detail));
        }
    }
    for item in &scan_result.failed {
        let key = norm_key(&item.path);
        rows.push(Row {
            key: key.clone(),
            path: item.path.clone(),
            name: item.name.clone(),
            new_name: item.new_name.clone(),
            directory: dirname(&item.path),
            category: "failed".into(),
            status_text: "失败".into(),
            detail: format!("无法转换：{}", if item.reason.is_empty() { "未知原因".to_string() } else { item.reason.clone() }),
            item: item.clone(),
            is_dir: item.is_dir,
            override_codec: overrides.get(&key).cloned(),
        });
    }
    rows
}

#[derive(Clone, Debug)]
pub struct LastExecution {
    pub success: usize,
    pub failed: usize,
    pub skipped: usize,
    pub cancelled: bool,
    pub at: f64,
    pub success_items: Vec<(String, String)>,
    pub failed_items: Vec<(String, String, String)>,
    pub skipped_items: Vec<(String, String, String)>,
}

#[derive(Clone, Debug)]
pub struct WorkbenchState {
    pub paths: Vec<String>,
    pub src: String,
    pub dst: String,
    pub recursive: bool,
    pub filter: String,
    pub query: String,
    pub scan_result: Option<ScanResult>,
    pub plan: Option<Plan>,
    pub rows: Vec<Row>,
    pub selected_keys: HashSet<String>,
    pub processed: HashSet<String>,
    pub overrides: HashMap<String, String>,
    pub stale: bool,
    pub last_scan_at: Option<f64>,
    pub last_scan_ms: Option<u64>,
    pub last_execution: Option<LastExecution>,
    pub exec_failures: HashMap<String, String>,
    pub exec_skips: HashMap<String, String>,
}

impl Default for WorkbenchState {
    fn default() -> Self {
        Self::new()
    }
}

impl WorkbenchState {
    pub fn new() -> Self {
        Self {
            paths: Vec::new(),
            src: "shift_jis".into(),
            dst: "gbk".into(),
            recursive: true,
            filter: FILTER_ALL.into(),
            query: String::new(),
            scan_result: None,
            plan: None,
            rows: Vec::new(),
            selected_keys: HashSet::new(),
            processed: HashSet::new(),
            overrides: HashMap::new(),
            stale: false,
            last_scan_at: None,
            last_scan_ms: None,
            last_execution: None,
            exec_failures: HashMap::new(),
            exec_skips: HashMap::new(),
        }
    }

    fn mark_stale_if_scanned(&mut self) {
        if self.scan_result.is_some() {
            self.stale = true;
        }
        if self.scan_result.is_some() || !self.paths.is_empty() {
            self.last_execution = None;
        }
        self.exec_failures.clear();
        self.exec_skips.clear();
    }

    fn rebuild_rows(&mut self, preserve_selection: bool) {
        self.rows = build_rows(
            self.scan_result.as_ref(), self.plan.as_ref(), &self.processed,
            &self.exec_failures, &self.exec_skips, &self.overrides,
        );
        if preserve_selection {
            let ready: HashSet<String> = self.rows.iter().filter(|r| r.is_ready()).map(|r| r.key.clone()).collect();
            self.selected_keys.retain(|k| ready.contains(k));
        }
    }

    pub fn add_paths(&mut self, paths: &[String]) -> Vec<String> {
        let mut existing: HashSet<String> = self.paths.iter().map(|p| norm_key(p)).collect();
        let mut added = Vec::new();
        for raw in paths {
            if raw.trim().is_empty() {
                continue;
            }
            let key = norm_key(raw);
            if existing.insert(key) {
                self.paths.push(raw.clone());
                added.push(raw.clone());
            }
        }
        if !added.is_empty() {
            self.mark_stale_if_scanned();
        }
        added
    }

    pub fn remove_path(&mut self, path: &str) -> bool {
        self.remove_paths(&[path.to_string()])
    }

    pub fn remove_paths(&mut self, paths: &[String]) -> bool {
        let keys: HashSet<String> = paths.iter().filter(|p| !p.is_empty()).map(|p| norm_key(p)).collect();
        let before = self.paths.len();
        self.paths.retain(|p| !keys.contains(&norm_key(p)));
        if self.paths.len() == before {
            return false;
        }
        self.prune_overrides(&keys);
        if self.paths.is_empty() {
            self.reset_scan();
        } else {
            self.mark_stale_if_scanned();
        }
        true
    }

    fn prune_overrides(&mut self, removed_keys: &HashSet<String>) {
        let sep = std::path::MAIN_SEPARATOR;
        self.overrides.retain(|key, _| {
            if removed_keys.contains(key) {
                return false;
            }
            for removed in removed_keys {
                let prefix = format!("{}{}", removed.trim_end_matches(['\\', '/']), sep);
                if key.starts_with(&prefix) {
                    return false;
                }
            }
            true
        });
    }

    pub fn clear_paths(&mut self) -> bool {
        if self.paths.is_empty() && self.scan_result.is_none() {
            return false;
        }
        self.paths.clear();
        self.overrides.clear();
        self.reset_scan();
        true
    }

    pub fn reset_scan(&mut self) {
        self.scan_result = None;
        self.plan = None;
        self.rows.clear();
        self.selected_keys.clear();
        self.stale = false;
        self.exec_failures.clear();
        self.exec_skips.clear();
        self.last_execution = None;
        self.last_scan_at = None;
        self.last_scan_ms = None;
    }

    pub fn set_encoding(&mut self, src: Option<&str>, dst: Option<&str>) -> bool {
        let mut changed = false;
        if let Some(src) = src {
            if normalize(src) != normalize(&self.src) {
                self.src = src.to_string();
                changed = true;
            }
        }
        if let Some(dst) = dst {
            if normalize(dst) != normalize(&self.dst) {
                self.dst = dst.to_string();
                changed = true;
            }
        }
        if changed {
            self.mark_stale_if_scanned();
        }
        changed
    }

    pub fn swap_encodings(&mut self) -> bool {
        if normalize(&self.src) == normalize(&self.dst) {
            return false;
        }
        std::mem::swap(&mut self.src, &mut self.dst);
        self.mark_stale_if_scanned();
        true
    }

    pub fn set_recursive(&mut self, recursive: bool) -> bool {
        if recursive == self.recursive {
            return false;
        }
        self.recursive = recursive;
        self.mark_stale_if_scanned();
        true
    }

    pub fn set_filter(&mut self, value: &str) {
        if FILTER_ORDER.contains(&value) {
            self.filter = value.to_string();
        }
    }

    pub fn set_query(&mut self, text: &str) {
        self.query = text.to_string();
    }

    pub fn same_encoding(&self) -> bool {
        normalize(&self.src) == normalize(&self.dst)
    }

    pub fn can_scan(&self) -> bool {
        !self.paths.is_empty() && !self.same_encoding()
    }

    pub fn visible_rows(&self) -> Vec<Row> {
        let query = self.query.trim().to_lowercase();
        let mut result = Vec::new();
        for row in &self.rows {
            if self.filter == FILTER_READY && row.category != "ready" {
                continue;
            }
            if self.filter == FILTER_CONFLICT && row.category != "conflict" {
                continue;
            }
            if self.filter == FILTER_FAILED && row.category != "failed" && row.category != "exec_failed" {
                continue;
            }
            if !query.is_empty() {
                let haystack = format!("{}\n{}", row.name, row.new_name.clone().unwrap_or_default()).to_lowercase();
                if !haystack.contains(&query) {
                    continue;
                }
            }
            result.push(row.clone());
        }
        result
    }

    pub fn counts(&self) -> HashMap<String, usize> {
        let mut counts: HashMap<String, usize> = HashMap::new();
        counts.insert("all".into(), self.rows.len());
        for k in ["ready", "conflict", "failed", "exec_failed", "processed"] {
            counts.insert(k.into(), 0);
        }
        for row in &self.rows {
            if let Some(v) = counts.get_mut(&row.category) {
                *v += 1;
            }
        }
        let failed_total = counts["failed"] + counts["exec_failed"];
        counts.insert("failed_total".into(), failed_total);
        counts
    }

    pub fn count(&self, key: &str) -> usize {
        self.counts().get(key).copied().unwrap_or(0)
    }

    pub fn has_selection(&self) -> bool {
        !self.selected_keys.is_empty()
    }

    pub fn selected_ready_rows(&self) -> Vec<Row> {
        self.rows.iter().filter(|r| r.is_ready() && self.selected_keys.contains(&r.key)).cloned().collect()
    }

    pub fn has_ready_selection(&self) -> bool {
        !self.selected_ready_rows().is_empty()
    }

    pub fn select_all_ready(&mut self) -> usize {
        let ready: Vec<String> = self.rows.iter().filter(|r| r.is_ready()).map(|r| r.key.clone()).collect();
        if ready.is_empty() {
            return 0;
        }
        let n = ready.len();
        self.selected_keys.extend(ready);
        n
    }

    pub fn select_ready_visible(&mut self) -> usize {
        let ready: Vec<String> = self.visible_rows().into_iter().filter(|r| r.is_ready()).map(|r| r.key).collect();
        if ready.is_empty() {
            return 0;
        }
        let n = ready.len();
        self.selected_keys.extend(ready);
        n
    }

    pub fn deselect_all(&mut self) {
        self.selected_keys.clear();
    }

    pub fn set_selection(&mut self, keys: impl IntoIterator<Item = String>) {
        self.selected_keys = keys.into_iter().collect();
    }

    pub fn has_visible_ready(&self) -> bool {
        self.visible_rows().iter().any(|r| r.is_ready())
    }

    pub fn override_for(&self, file_path: &str) -> Option<String> {
        if file_path.is_empty() { None } else { self.overrides.get(&norm_key(file_path)).cloned() }
    }

    pub fn state_name(&self) -> &'static str {
        if self.paths.is_empty() {
            return "empty";
        }
        if self.same_encoding() {
            return "blocked";
        }
        if self.scan_result.is_none() {
            return "unscanned";
        }
        if self.stale {
            return "stale";
        }
        if !self.rows.iter().any(|r| r.is_ready()) {
            return "nothing";
        }
        "ready"
    }

    pub fn primary_action(&self) -> (&'static str, &'static str, bool) {
        if self.same_encoding() {
            return ("blocked", if self.scan_result.is_some() { "重新扫描" } else { "扫描预览" }, false);
        }
        if self.paths.is_empty() {
            return ("scan", "扫描预览", false);
        }
        if self.stale {
            return ("scan", "重新扫描", true);
        }
        if self.scan_result.is_none() {
            return ("scan", "扫描预览", true);
        }
        if self.rows.iter().any(|r| r.is_ready()) {
            return ("execute", "执行重命名", self.has_ready_selection());
        }
        ("scan", "重新扫描", true)
    }

    pub fn scan_meta_text(&self) -> String {
        let Some(result) = &self.scan_result else {
            return "尚未扫描".into();
        };
        if self.stale {
            return format!("共 {} 项 · 结果已过期（配置已变更）", self.rows.len());
        }
        let secs = self.last_scan_at.unwrap_or_else(now_unix) as i64 + 8 * 3600;
        let (_y, _mo, _d, h, mi, _s) = super::textio::civil_from_unix(secs);
        let mut text = format!("共 {} 项", self.rows.len());
        if result.unchanged > 0 {
            text.push_str(&format!("（另有 {} 项无需处理）", result.unchanged));
        }
        text.push_str(&format!(" · 扫描于 {h:02}:{mi:02}"));
        if let Some(ms) = self.last_scan_ms {
            text.push_str(&format!(" · 耗时 {:.1} 秒", ms as f64 / 1000.0));
        }
        text
    }

    pub fn selection_title(&self) -> String {
        if self.stale {
            return "扫描结果已过期".into();
        }
        if self.scan_result.is_none() {
            return "尚未扫描".into();
        }
        let selected = self.selected_ready_rows().len();
        if selected > 0 { format!("已选择 {selected} 项") } else { "未选中可转换项".into() }
    }

    pub fn selection_detail(&self) -> String {
        if self.stale {
            return "配置已变更，旧结果已过期；请点击「重新扫描」后再执行".into();
        }
        if self.scan_result.is_none() {
            if !self.paths.is_empty() {
                return "点击「扫描预览」开始".into();
            }
            return "点击左侧「+」添加文件或文件夹后开始".into();
        }
        let counts = self.counts();
        let mut parts = Vec::new();
        let selected = self.selected_ready_rows().len();
        if selected > 0 {
            parts.push(format!("将重命名 {selected} 项"));
        }
        if counts["conflict"] > 0 {
            parts.push(format!("跳过冲突 {} 项（右键可自动编号避让）", counts["conflict"]));
        }
        if counts["failed"] > 0 {
            parts.push(format!("编码失败 {} 项可点「预览」诊断", counts["failed"]));
        }
        if counts["exec_failed"] > 0 {
            parts.push(format!("执行失败 {} 项可右键「重试」", counts["exec_failed"]));
        }
        if counts["processed"] > 0 {
            parts.push(format!("已处理 {} 项", counts["processed"]));
        }
        if !self.overrides.is_empty() {
            parts.push(format!("单文件编码覆盖 {} 项", self.overrides.len()));
        }
        if parts.is_empty() {
            parts.push("没有需要转换的项目".into());
        }
        parts.join(" · ")
    }

    pub fn on_scan_result(&mut self, result: ScanResult, plan: Plan, elapsed_ms: Option<u64>, preserve_selection: Option<HashSet<String>>) {
        self.scan_result = Some(result);
        self.plan = Some(plan);
        self.exec_failures.clear();
        self.exec_skips.clear();
        self.rows = build_rows(
            self.scan_result.as_ref(), self.plan.as_ref(), &self.processed,
            &self.exec_failures, &self.exec_skips, &self.overrides,
        );
        match preserve_selection {
            None => self.selected_keys = self.rows.iter().filter(|r| r.is_ready()).map(|r| r.key.clone()).collect(),
            Some(prev) => {
                let valid: HashSet<String> = self.rows.iter().map(|r| r.key.clone()).collect();
                self.selected_keys = prev.into_iter().filter(|k| valid.contains(k)).collect();
            }
        }
        self.stale = false;
        self.last_execution = None;
        self.last_scan_at = Some(now_unix());
        self.last_scan_ms = elapsed_ms;
    }

    pub fn on_execute_done(&mut self, result: &ExecutionResult, skipped_count: usize, skipped: &[(String, String, String)]) {
        for (old, new) in &result.success {
            self.processed.insert(norm_key(new));
            let old_key = norm_key(old);
            self.exec_failures.remove(&old_key);
            self.exec_skips.remove(&old_key);
        }
        for (old, _new, reason) in &result.failed {
            let old_key = norm_key(old);
            self.exec_skips.remove(&old_key);
            self.exec_failures.insert(old_key, if reason.is_empty() { "未知原因".into() } else { reason.clone() });
        }
        for (old, _new, reason) in skipped {
            let old_key = norm_key(old);
            self.exec_failures.remove(&old_key);
            self.exec_skips.insert(old_key, if reason.is_empty() { "未知原因".into() } else { reason.clone() });
        }
        self.last_execution = Some(LastExecution {
            success: result.success.len(),
            failed: result.failed.len(),
            skipped: skipped.len().max(skipped_count),
            cancelled: result.cancelled,
            at: now_unix(),
            success_items: result.success.clone(),
            failed_items: result.failed.clone(),
            skipped_items: skipped.to_vec(),
        });
        self.rows = build_rows(
            self.scan_result.as_ref(), self.plan.as_ref(), &self.processed,
            &self.exec_failures, &self.exec_skips, &self.overrides,
        );
        let ready: HashSet<String> = self.rows.iter().filter(|r| r.is_ready()).map(|r| r.key.clone()).collect();
        self.selected_keys.retain(|k| ready.contains(k));
    }

    pub fn on_undo_done(&mut self, result: &UndoResult) -> HashSet<String> {
        let mut restored_keys = HashSet::new();
        for (new_path, old_path) in &result.restored {
            let new_key = norm_key(new_path);
            let old_key = norm_key(old_path);
            self.processed.remove(&new_key);
            self.processed.remove(&old_key);
            self.exec_failures.remove(&old_key);
            self.exec_failures.remove(&new_key);
            self.exec_skips.remove(&old_key);
            self.exec_skips.remove(&new_key);
            restored_keys.insert(old_key);
        }
        if !result.restored.is_empty() {
            self.last_execution = None;
        }
        self.rows = build_rows(
            self.scan_result.as_ref(), self.plan.as_ref(), &self.processed,
            &self.exec_failures, &self.exec_skips, &self.overrides,
        );
        let valid: HashSet<String> = self.rows.iter().filter(|r| r.is_ready()).map(|r| r.key.clone()).collect();
        for k in restored_keys.iter() {
            if valid.contains(k) {
                self.selected_keys.insert(k.clone());
            }
        }
        restored_keys
    }

    fn key_in_task(&self, key: &str) -> bool {
        let sep = std::path::MAIN_SEPARATOR;
        for raw in &self.paths {
            let pk = norm_key(raw);
            if key == pk {
                return true;
            }
            let prefix = format!("{}{}", pk.trim_end_matches(['\\', '/']), sep);
            if key.starts_with(&prefix) {
                return true;
            }
        }
        false
    }

    pub fn apply_returned_encoding(&mut self, codec: &str, file_path: &str) -> &'static str {
        if self.paths.is_empty() {
            if !file_path.is_empty() {
                self.paths = vec![file_path.to_string()];
            }
            self.src = codec.to_string();
            self.overrides.clear();
            self.reset_scan();
            return "seeded";
        }
        if file_path.is_empty() {
            if normalize(codec) == normalize(&self.src) {
                return "unchanged";
            }
            self.src = codec.to_string();
            self.mark_stale_if_scanned();
            return "changed";
        }
        let key = norm_key(file_path);
        if !self.key_in_task(&key) {
            return "out_of_scope";
        }
        let effective = self.overrides.get(&key).cloned().unwrap_or_else(|| self.src.clone());
        if normalize(codec) == normalize(&effective) {
            return "unchanged";
        }
        if normalize(codec) == normalize(&self.src) {
            self.overrides.remove(&key);
            if self.scan_result.is_some() && !self.apply_override_effect(&key, None) {
                return "unchanged";
            }
            return "override_cleared";
        }
        self.overrides.insert(key.clone(), codec.to_string());
        if self.scan_result.is_some() {
            self.apply_override_effect(&key, Some(codec));
        }
        "override_set"
    }

    pub fn clear_override(&mut self, file_path: &str) -> bool {
        let key = norm_key(file_path);
        if self.overrides.remove(&key).is_none() {
            return false;
        }
        if self.scan_result.is_some() {
            self.apply_override_effect(&key, None);
        }
        true
    }

    pub fn retry_exec_failed(&mut self, key: &str) -> bool {
        if self.exec_failures.remove(key).is_none() {
            return false;
        }
        self.rows = build_rows(
            self.scan_result.as_ref(), self.plan.as_ref(), &self.processed,
            &self.exec_failures, &self.exec_skips, &self.overrides,
        );
        if self.rows.iter().any(|r| r.key == key && r.is_ready()) {
            self.selected_keys.insert(key.to_string());
        }
        true
    }

    fn apply_override_effect(&mut self, key: &str, codec: Option<&str>) -> bool {
        let Some(result) = self.scan_result.as_mut() else {
            return false;
        };
        let src_eff = codec.map(|c| c.to_string()).unwrap_or_else(|| self.src.clone());
        let mut target: Option<(ScanItem, bool)> = None;
        for (bucket_idx, bucket_name) in ["items", "failed", "unchanged_items"].iter().enumerate() {
            let bucket = match bucket_idx {
                0 => &mut result.items,
                1 => &mut result.failed,
                _ => &mut result.unchanged_items,
            };
            if let Some(idx) = bucket.iter().position(|it| norm_key(&it.path) == key) {
                let item = bucket.remove(idx);
                target = Some((item, bucket_name == &"unchanged_items"));
                break;
            }
        }
        let Some((mut item, from_unchanged)) = target else {
            return false;
        };
        if from_unchanged {
            result.unchanged = result.unchanged.saturating_sub(1);
        }
        let dst = self.dst.clone();
        match renamer::convert_name(&item.name, &src_eff, &dst) {
            Err(reason) => {
                item.new_name = None;
                item.ok = false;
                item.reason = reason;
                result.failed.push(item);
            }
            Ok(new_name) if new_name == item.name => {
                item.new_name = Some(new_name);
                item.ok = true;
                item.reason.clear();
                result.unchanged += 1;
                result.unchanged_items.push(item);
            }
            Ok(new_name) => match renamer::validate_new_name(&new_name) {
                Err(why) => {
                    item.new_name = None;
                    item.ok = false;
                    item.reason = format!("新名字非法: {why}");
                    result.failed.push(item);
                }
                Ok(()) => {
                    item.new_name = Some(new_name);
                    item.ok = true;
                    item.reason.clear();
                    result.items.push(item);
                }
            },
        }
        let depth_key = |it: &ScanItem| (std::cmp::Reverse(Path::new(&it.path).components().count()), it.path.clone());
        result.items.sort_by_key(depth_key);
        result.failed.sort_by_key(depth_key);
        result.unchanged_items.sort_by_key(depth_key);
        self.plan = Some(renamer::plan(&result.items));
        self.rows = build_rows(
            self.scan_result.as_ref(), self.plan.as_ref(), &self.processed,
            &self.exec_failures, &self.exec_skips, &self.overrides,
        );
        let valid: HashSet<String> = self.rows.iter().filter(|r| r.is_ready()).map(|r| r.key.clone()).collect();
        self.selected_keys.retain(|k| valid.contains(k));
        if self.rows.iter().any(|r| r.key == key && r.is_ready()) {
            self.selected_keys.insert(key.to_string());
        }
        true
    }

    pub fn resolve_conflict_auto_rename(&mut self, key: &str) -> (bool, String) {
        let Some(scan_result) = self.scan_result.as_ref() else {
            return (false, String::new());
        };
        let Some(row) = self.rows.iter().find(|r| r.key == key).cloned() else {
            return (false, String::new());
        };
        if row.category != "conflict" {
            return (false, String::new());
        }
        let base = row.new_name.clone().unwrap_or_else(|| row.name.clone());
        if base.is_empty() {
            return (false, String::new());
        }
        let directory = row.directory.clone();
        let (stem, ext) = match base.rfind('.') {
            Some(pos) if pos > 0 => (base[..pos].to_string(), base[pos..].to_string()),
            _ => (base.clone(), String::new()),
        };
        let mut used: HashSet<String> = HashSet::new();
        for bucket in [&scan_result.items, &scan_result.failed, &scan_result.unchanged_items] {
            for item in bucket {
                if norm_key(&item.path) == key {
                    continue;
                }
                if let Some(new_name) = &item.new_name {
                    let p = Path::new(&item.path).parent().map(|d| d.join(new_name).to_string_lossy().into_owned()).unwrap_or_default();
                    used.insert(norm_key(&p));
                }
            }
        }
        for index in 2..1000 {
            let candidate = format!("{stem} ({index}){ext}");
            if renamer::validate_new_name(&candidate).is_err() {
                continue;
            }
            let p = Path::new(&directory).join(&candidate).to_string_lossy().into_owned();
            if used.contains(&norm_key(&p)) {
                continue;
            }
            if Path::new(&p).exists() {
                continue;
            }
            if let Some(scan_result) = self.scan_result.as_mut() {
                if let Some(item) = scan_result.items.iter_mut().find(|it| norm_key(&it.path) == key) {
                    item.new_name = Some(candidate.clone());
                    item.ok = true;
                    item.reason.clear();
                }
                self.plan = Some(renamer::plan(&scan_result.items));
            }
            self.rows = build_rows(
                self.scan_result.as_ref(), self.plan.as_ref(), &self.processed,
                &self.exec_failures, &self.exec_skips, &self.overrides,
            );
            if self.rows.iter().any(|r| r.key == key && r.is_ready()) {
                self.selected_keys.insert(key.to_string());
            }
            return (true, candidate);
        }
        (false, String::new())
    }
}
