//! 文件名扫描、校验、冲突预检、执行、持久化撤销日志（对齐 core/renamer.py）。

use std::cmp::Reverse;
use std::collections::{BinaryHeap, HashMap, HashSet};
use std::fs;
use std::io::{BufRead, BufReader, Read};
use std::path::{Path, PathBuf};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use serde_json::{json, Value};

use super::config::{self, MAX_JOURNAL_BATCHES, MAX_NAME_LENGTH};
use super::encodings::normalize;
use super::fslock::acquire_lock;
use super::textio::{now_unix, to_long_path};

const LOCK_TIMEOUT: f64 = 5.0;
const READ_LOCK_TIMEOUT: f64 = 1.0;
const _PROBE_LOCK_TIMEOUT: f64 = 0.5;
const JOURNAL_MAX_BYTES: usize = 32 * 1024 * 1024;
const JOURNAL_MAX_LINE_BYTES: usize = 4 * 1024 * 1024;

#[derive(Clone, Debug)]
pub struct ScanItem {
    pub path: String,
    pub name: String,
    pub new_name: Option<String>,
    pub ok: bool,
    pub reason: String,
    pub is_dir: bool,
}

impl ScanItem {
    pub fn new(path: impl Into<String>, name: impl Into<String>, new_name: Option<String>, ok: bool, reason: impl Into<String>, is_dir: bool) -> Self {
        Self { path: path.into(), name: name.into(), new_name, ok, reason: reason.into(), is_dir }
    }
}

#[derive(Default, Clone, Debug)]
pub struct ScanResult {
    pub items: Vec<ScanItem>,
    pub failed: Vec<ScanItem>,
    pub warnings: Vec<String>,
    pub skipped_dirs: usize,
    pub scanned: usize,
    pub unchanged: usize,
    pub unchanged_items: Vec<ScanItem>,
    pub cancelled: bool,
}

#[derive(Clone, Debug)]
pub struct PlannedItem {
    pub item: ScanItem,
    pub old_path: String,
    pub new_path: String,
    pub conflict_reason: String,
    pub exec_order: usize,
}

#[derive(Default, Clone, Debug)]
pub struct Plan {
    pub ready: Vec<PlannedItem>,
    pub conflicts: Vec<PlannedItem>,
}

#[derive(Default, Clone, Debug)]
pub struct ExecutionResult {
    pub success: Vec<(String, String)>,
    pub failed: Vec<(String, String, String)>,
    pub cancelled: bool,
    pub journal_write_failed: bool,
}

#[derive(Default, Clone, Debug)]
pub struct UndoResult {
    pub restored: Vec<(String, String)>,
    pub failed: Vec<(String, String, String)>,
    pub batches_remaining: usize,
    pub had_batch: bool,
    pub error: String,
}

/// 规范化路径 key（对齐 Python _norm_key：normcase(realpath(abspath))）。
pub fn norm_key(path: &str) -> String {
    let abs = if Path::new(path).is_absolute() {
        PathBuf::from(path)
    } else {
        std::env::current_dir().unwrap_or_default().join(path)
    };
    let canon = fs::canonicalize(&abs).unwrap_or(abs);
    let s = canon.to_string_lossy().into_owned();
    let s = s.strip_prefix("\\\\?\\").unwrap_or(&s).to_string();
    s.to_lowercase()
}

fn path_depth(path: &str) -> usize {
    Path::new(path).components().count()
}

fn dirname(path: &str) -> String {
    Path::new(path).parent().map(|p| p.to_string_lossy().into_owned()).unwrap_or_default()
}

fn basename(path: &str) -> String {
    Path::new(path).file_name().map(|s| s.to_string_lossy().into_owned()).unwrap_or_default()
}

fn join(dir: &str, name: &str) -> String {
    let p = Path::new(dir).join(name);
    p.to_string_lossy().into_owned()
}

fn is_reparse_point(path: &Path) -> bool {
    match fs::symlink_metadata(path) {
        Ok(meta) => {
            if meta.file_type().is_symlink() {
                return true;
            }
            #[cfg(windows)]
            {
                use std::os::windows::fs::MetadataExt;
                const FILE_ATTRIBUTE_REPARSE_POINT: u32 = 0x400;
                if meta.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT != 0 {
                    return true;
                }
            }
            false
        }
        Err(_) => false,
    }
}

/// 按源/目标编码转换单个名称，包含往返校验。
pub fn convert_name(name: &str, src_encoding: &str, dst_encoding: &str) -> Result<String, String> {
    let src = normalize(src_encoding);
    let dst = normalize(dst_encoding);
    if src.is_empty() || dst.is_empty() {
        return Err("编码名称无效".into());
    }
    let raw = super::codec::encode(&src, name).map_err(|e| format!("源编码 {src} 无法编码该名称: {}", e.reason))?;
    let new_name = super::codec::decode_strict(&dst, &raw)
        .map_err(|e| format!("目标编码 {dst} 无法解码转换结果: {}", e.reason))?;
    let back_bytes = super::codec::encode(&dst, &new_name).map_err(|e| format!("往返校验失败: {}", e.reason))?;
    let back = super::codec::decode_strict(&src, &back_bytes).map_err(|e| format!("往返校验失败: {}", e.reason))?;
    if back != name {
        return Err(format!(
            "往返校验失败: 源编码 {src} 对该名称不可逆（{name:?} 还原为 {back:?}），转换结果不可靠"
        ));
    }
    Ok(new_name)
}

fn is_reserved_base(base: &str) -> bool {
    let upper = base.trim().to_uppercase();
    if ["CON", "PRN", "AUX", "NUL"].contains(&upper.as_str()) {
        return true;
    }
    if let Some(rest) = upper.strip_prefix("COM").or_else(|| upper.strip_prefix("LPT")) {
        if rest.len() == 1 && ('1'..='9').contains(&rest.chars().next().unwrap()) {
            return true;
        }
    }
    false
}

/// 校验新文件名合法性。返回 Ok(()) 或 Err(reason)。
pub fn validate_new_name(new_name: &str) -> Result<(), String> {
    if new_name.is_empty() {
        return Err("新名称为空".into());
    }
    if new_name == "." || new_name == ".." {
        return Err("非法名称".into());
    }
    if new_name.chars().count() > MAX_NAME_LENGTH {
        return Err(format!("名称超过 {MAX_NAME_LENGTH} 个字符"));
    }
    if new_name.contains('/') || new_name.contains('\\') {
        return Err("名称包含路径分隔符".into());
    }
    let bytes = new_name.as_bytes();
    if bytes.len() >= 2 && bytes[1] == b':' && (bytes[0] as char).is_ascii_alphabetic() {
        return Err("名称包含盘符或绝对路径".into());
    }
    if Path::new(new_name).is_absolute() {
        return Err("名称包含盘符或绝对路径".into());
    }
    if new_name.chars().any(|c| (c as u32) < 32) {
        return Err("名称包含控制字符".into());
    }
    let mut bad: Vec<char> = new_name.chars().filter(|c| "<>:\"|?*".contains(*c)).collect();
    bad.sort();
    bad.dedup();
    if !bad.is_empty() {
        let s: String = bad.into_iter().collect();
        return Err(format!("名称包含非法字符: {s}"));
    }
    if new_name.ends_with(' ') || new_name.ends_with('.') {
        return Err("名称结尾不能是空格或点".into());
    }
    let base = new_name.split('.').next().unwrap_or("").trim();
    if is_reserved_base(base) {
        return Err(format!("使用了 Windows 保留设备名: {}", base.to_uppercase()));
    }
    Ok(())
}

fn process_name(
    full_path: &str,
    name: &str,
    is_dir: bool,
    src: &str,
    dst: &str,
    result: &mut ScanResult,
    seen: &mut HashSet<String>,
    overrides: &HashMap<String, String>,
) {
    let key = norm_key(full_path);
    if !seen.insert(key.clone()) {
        return;
    }
    result.scanned += 1;
    if name.is_empty() {
        return;
    }
    let item_src = overrides.get(&key).map(|s| s.as_str()).unwrap_or(src);
    match convert_name(name, item_src, dst) {
        Err(reason) => {
            result.failed.push(ScanItem::new(full_path, name, None, false, reason, is_dir));
        }
        Ok(new_name) if new_name == name => {
            result.unchanged += 1;
            result.unchanged_items.push(ScanItem::new(full_path, name, Some(new_name), true, "", is_dir));
        }
        Ok(new_name) => match validate_new_name(&new_name) {
            Err(why) => {
                result.failed.push(ScanItem::new(full_path, name, None, false, format!("新名字非法: {why}"), is_dir));
            }
            Ok(()) => {
                result.items.push(ScanItem::new(full_path, name, Some(new_name), true, "", is_dir));
            }
        },
    }
}

fn walk_dir(
    dir: &Path,
    recursive: bool,
    src: &str,
    dst: &str,
    result: &mut ScanResult,
    seen: &mut HashSet<String>,
    overrides: &HashMap<String, String>,
) {
    let entries = match fs::read_dir(dir) {
        Ok(e) => e,
        Err(e) => {
            result.skipped_dirs += 1;
            result.warnings.push(format!("无法访问目录: {} ({e})", dir.display()));
            return;
        }
    };
    let mut dirs: Vec<PathBuf> = Vec::new();
    let mut files: Vec<PathBuf> = Vec::new();
    for entry in entries.flatten() {
        let path = entry.path();
        if is_reparse_point(&path) {
            continue;
        }
        if path.is_dir() { dirs.push(path); } else { files.push(path); }
    }
    for d in &dirs {
        let full = d.to_string_lossy().into_owned();
        let name = basename(&full);
        process_name(&full, &name, true, src, dst, result, seen, overrides);
    }
    for f in &files {
        let full = f.to_string_lossy().into_owned();
        let name = basename(&full);
        process_name(&full, &name, false, src, dst, result, seen, overrides);
    }
    if recursive {
        for d in &dirs {
            walk_dir(d, true, src, dst, result, seen, overrides);
        }
    }
}

pub fn scan(
    paths: &[String],
    recursive: bool,
    src_encoding: &str,
    dst_encoding: &str,
    overrides: &HashMap<String, String>,
) -> ScanResult {
    let src = normalize(src_encoding);
    let dst = normalize(dst_encoding);
    let mut result = ScanResult::default();
    let mut seen: HashSet<String> = HashSet::new();
    let mut seen_input: HashSet<String> = HashSet::new();
    let mut input_paths: Vec<&String> = Vec::new();
    for raw in paths {
        if raw.is_empty() {
            continue;
        }
        let key = norm_key(raw);
        if seen_input.insert(key) {
            input_paths.push(raw);
        }
    }
    for raw in input_paths {
        let p = Path::new(raw);
        if !p.exists() {
            result.warnings.push(format!("路径不存在: {raw}"));
            continue;
        }
        if p.is_file() {
            process_name(raw, &basename(raw), false, &src, &dst, &mut result, &mut seen, overrides);
            continue;
        }
        if !p.is_dir() {
            result.warnings.push(format!("不支持的路径类型: {raw}"));
            continue;
        }
        if is_reparse_point(p) {
            continue;
        }
        let norm = raw.trim_end_matches(['/', '\\']);
        let root_name = basename(norm);
        if !root_name.is_empty() && root_name != "." && root_name != ".." {
            process_name(norm, &root_name, true, &src, &dst, &mut result, &mut seen, overrides);
        }
        if recursive {
            walk_dir(p, true, &src, &dst, &mut result, &mut seen, overrides);
        }
    }
    let depth_key = |it: &ScanItem| (Reverse(path_depth(&it.path)), it.path.clone());
    result.items.sort_by_key(depth_key);
    result.failed.sort_by_key(depth_key);
    result.unchanged_items.sort_by_key(depth_key);
    result
}

/// 校验与冲突预检。
pub fn plan(items: &[ScanItem]) -> Plan {
    let mut result = Plan::default();
    let mut candidates: Vec<PlannedItem> = Vec::new();

    for item in items {
        if !item.ok || item.new_name.is_none() {
            result.conflicts.push(PlannedItem {
                item: item.clone(),
                old_path: item.path.clone(),
                new_path: item.path.clone(),
                conflict_reason: if item.reason.is_empty() { "无效项目".into() } else { item.reason.clone() },
                exec_order: 0,
            });
            continue;
        }
        let new_name = item.new_name.clone().unwrap();
        if let Err(why) = validate_new_name(&new_name) {
            result.conflicts.push(PlannedItem {
                item: item.clone(),
                old_path: item.path.clone(),
                new_path: join(&dirname(&item.path), &new_name),
                conflict_reason: why,
                exec_order: 0,
            });
            continue;
        }
        let old_path = item.path.clone();
        let new_path = join(&dirname(&old_path), &new_name);
        if item.name != new_name && item.name.to_lowercase() == new_name.to_lowercase() {
            result.conflicts.push(PlannedItem {
                item: item.clone(),
                old_path,
                new_path,
                conflict_reason: "仅大小写不同（Windows 大小写不敏感）".into(),
                exec_order: 0,
            });
            continue;
        }
        candidates.push(PlannedItem { item: item.clone(), old_path, new_path, conflict_reason: String::new(), exec_order: 0 });
    }

    // 批内目标重名
    let mut target_map: HashMap<String, Vec<usize>> = HashMap::new();
    for (i, p) in candidates.iter().enumerate() {
        target_map.entry(norm_key(&p.new_path)).or_default().push(i);
    }
    let mut duplicated: HashSet<usize> = HashSet::new();
    for group in target_map.values() {
        if group.len() > 1 {
            for &i in group {
                candidates[i].conflict_reason = "批内多个源转换为同一目标".into();
                duplicated.insert(i);
                result.conflicts.push(candidates[i].clone());
            }
        }
    }
    let active: Vec<usize> = (0..candidates.len()).filter(|i| !duplicated.contains(i)).collect();

    let mut by_old: HashMap<String, usize> = HashMap::new();
    let mut duplicate_old: HashSet<usize> = HashSet::new();
    for &i in &active {
        let key = norm_key(&candidates[i].old_path);
        if let Some(&prev) = by_old.get(&key) {
            duplicate_old.insert(i);
            duplicate_old.insert(prev);
        } else {
            by_old.insert(key, i);
        }
    }
    for &i in &active {
        if duplicate_old.contains(&i) {
            candidates[i].conflict_reason = "同一源文件在批次中重复出现".into();
            result.conflicts.push(candidates[i].clone());
        }
    }
    let active: Vec<usize> = active.into_iter().filter(|i| !duplicate_old.contains(i)).collect();

    // 依赖图
    let mut deps: HashMap<usize, Vec<usize>> = HashMap::new();
    let mut dependents: HashMap<usize, Vec<usize>> = HashMap::new();
    for &i in &active {
        if let Some(&pred) = by_old.get(&norm_key(&candidates[i].new_path)) {
            if pred != i {
                deps.entry(i).or_default().push(pred);
                dependents.entry(pred).or_default().push(i);
            }
        }
    }

    // 迭代式 DFS 检测循环
    let mut colors: HashMap<usize, u8> = HashMap::new();
    let mut cycle_ids: HashSet<usize> = HashSet::new();
    for &start in &active {
        if colors.get(&start).copied().unwrap_or(0) != 0 {
            continue;
        }
        colors.insert(start, 1);
        let mut path: Vec<usize> = vec![start];
        let mut stack: Vec<(usize, usize)> = vec![(start, 0)];
        while let Some(&mut (oid, ref mut ci)) = stack.last_mut() {
            let children = deps.get(&oid).cloned().unwrap_or_default();
            if *ci >= children.len() {
                colors.insert(oid, 2);
                stack.pop();
                path.pop();
                continue;
            }
            let nxt = children[*ci];
            *ci += 1;
            let state = colors.get(&nxt).copied().unwrap_or(0);
            if state == 0 {
                colors.insert(nxt, 1);
                path.push(nxt);
                stack.push((nxt, 0));
            } else if state == 1 {
                if let Some(pos) = path.iter().position(|&x| x == nxt) {
                    for &x in &path[pos..] {
                        cycle_ids.insert(x);
                    }
                }
            }
        }
    }
    for &i in &active {
        if cycle_ids.contains(&i) {
            candidates[i].conflict_reason = "检测到循环重命名（需要临时中转文件）".into();
            result.conflicts.push(candidates[i].clone());
        }
    }

    // 外部占用 + 冲突传播
    let mut changed = true;
    while changed {
        changed = false;
        for &i in &active {
            if cycle_ids.contains(&i) {
                continue;
            }
            let pred = by_old.get(&norm_key(&candidates[i].new_path)).copied();
            match pred {
                None => {
                    if to_long_path(&candidates[i].new_path).symlink_metadata().is_ok() {
                        candidates[i].conflict_reason = "目标文件已存在".into();
                        cycle_ids.insert(i);
                        result.conflicts.push(candidates[i].clone());
                        changed = true;
                    }
                }
                Some(p) if cycle_ids.contains(&p) => {
                    candidates[i].conflict_reason = "目标文件被本批次中的冲突项占用".into();
                    cycle_ids.insert(i);
                    result.conflicts.push(candidates[i].clone());
                    changed = true;
                }
                _ => {}
            }
        }
    }

    // 拓扑排序：同层子目录优先、路径升序
    let ready_ids: HashSet<usize> = active.iter().copied().filter(|i| !cycle_ids.contains(i)).collect();
    let mut indegree: HashMap<usize, usize> = HashMap::new();
    for &i in &ready_ids {
        let n = deps.get(&i).map(|d| d.iter().filter(|x| ready_ids.contains(x)).count()).unwrap_or(0);
        indegree.insert(i, n);
    }
    fn heap_key(candidates: &[PlannedItem], i: usize) -> (usize, Reverse<String>, Reverse<usize>) {
        (path_depth(&candidates[i].old_path), Reverse(candidates[i].old_path.clone()), Reverse(i))
    }
    let mut heap: BinaryHeap<(usize, Reverse<String>, Reverse<usize>)> = BinaryHeap::new();
    for (&i, &deg) in &indegree {
        if deg == 0 {
            heap.push(heap_key(&candidates, i));
        }
    }
    let mut ordered: Vec<usize> = Vec::new();
    while let Some((_d, _p, Reverse(i))) = heap.pop() {
        candidates[i].exec_order = ordered.len() + 1;
        ordered.push(i);
        if let Some(children) = dependents.get(&i) {
            for &child in children {
                if let Some(deg) = indegree.get_mut(&child) {
                    *deg -= 1;
                    if *deg == 0 {
                        heap.push(heap_key(&candidates, child));
                    }
                }
            }
        }
    }
    let ordered_set: HashSet<usize> = ordered.iter().copied().collect();
    for &i in &ready_ids {
        if !ordered_set.contains(&i) {
            candidates[i].conflict_reason = "无法确定重命名依赖顺序".into();
            result.conflicts.push(candidates[i].clone());
        }
    }
    result.ready = ordered.iter().map(|&i| candidates[i].clone()).collect();
    result.conflicts.sort_by_key(|p| (Reverse(path_depth(&p.old_path)), p.old_path.clone()));
    result
}

// ── 撤销日志 ────────────────────────────────────────────────

fn journal_path_of(arg: Option<&PathBuf>) -> PathBuf {
    arg.cloned().unwrap_or_else(config::get_journal_path)
}

fn read_journal(path: &Path) -> Vec<Value> {
    if !path.exists() {
        return Vec::new();
    }
    let file = match fs::File::open(path) {
        Ok(f) => f,
        Err(_) => return Vec::new(),
    };
    let mut reader = BufReader::new(file);
    let mut entries: Vec<Value> = Vec::new();
    let mut total = 0usize;
    let mut line = Vec::new();
    loop {
        line.clear();
        let mut limited = (&mut reader).take((JOURNAL_MAX_LINE_BYTES + 1) as u64);
        match limited.read_until(b'\n', &mut line) {
            Ok(0) => break,
            Ok(_) => {}
            Err(_) => break,
        }
        total += line.len();
        if total > JOURNAL_MAX_BYTES {
            break;
        }
        if line.len() > JOURNAL_MAX_LINE_BYTES {
            continue;
        }
        let text = String::from_utf8_lossy(&line);
        let text = text.trim();
        if text.is_empty() {
            continue;
        }
        if let Ok(obj) = serde_json::from_str::<Value>(text) {
            if obj.get("batch").map(|b| b.is_array()).unwrap_or(false) {
                entries.push(obj);
                if entries.len() > MAX_JOURNAL_BATCHES {
                    let excess = entries.len() - MAX_JOURNAL_BATCHES;
                    entries.drain(0..excess);
                }
            }
        }
    }
    entries
}

fn write_journal(path: &Path, entries: &[Value]) -> Result<(), String> {
    if let Some(parent) = path.parent() {
        let _ = fs::create_dir_all(parent);
    }
    let mut data = String::new();
    for e in entries {
        data.push_str(&serde_json::to_string(e).map_err(|e| e.to_string())?);
        data.push('\n');
    }
    super::textio::atomic_write_bytes(&path.to_string_lossy(), data.as_bytes(), false)?;
    Ok(())
}

fn now_iso() -> String {
    let secs = now_unix() as i64 + 8 * 3600;
    let (y, mo, d, h, mi, s) = super::textio::civil_from_unix(secs);
    format!("{y:04}-{mo:02}-{d:02}T{h:02}:{mi:02}:{s:02}+08:00")
}

fn lock_timeout() -> Duration {
    Duration::from_secs_f64(LOCK_TIMEOUT)
}

fn upsert_execution_entry(path: &Path, token: &str, batch: &[(String, String)], finished: bool) -> Result<(), String> {
    let run = || -> Result<(), String> {
        let _guard = acquire_lock(path, lock_timeout()).map_err(|e| e.message)?;
        let mut entries = read_journal(path);
        let pairs: Vec<Value> = batch.iter().map(|(o, n)| json!([o, n])).collect();
        let mut entry = json!({"ts": now_iso(), "batch": pairs});
        if !finished {
            entry["token"] = json!(token);
            entry["partial"] = json!(true);
        }
        let idx = entries.iter().rposition(|e| e.get("token").and_then(|v| v.as_str()) == Some(token));
        match idx {
            Some(i) => entries[i] = entry,
            None => entries.push(entry),
        }
        if entries.len() > MAX_JOURNAL_BATCHES {
            let excess = entries.len() - MAX_JOURNAL_BATCHES;
            entries.drain(0..excess);
        }
        write_journal(path, &entries)
    };
    match run() {
        Err(e) if e.contains("超时") => run(),
        other => other,
    }
}

pub fn append_journal(batch: &[(String, String)], journal_path: Option<&PathBuf>) -> Result<(), String> {
    if batch.is_empty() {
        return Ok(());
    }
    let path = journal_path_of(journal_path);
    let run = || -> Result<(), String> {
        let _guard = acquire_lock(&path, lock_timeout()).map_err(|e| e.message)?;
        let mut entries = read_journal(&path);
        let pairs: Vec<Value> = batch.iter().map(|(o, n)| json!([o, n])).collect();
        entries.push(json!({"ts": now_iso(), "batch": pairs}));
        if entries.len() > MAX_JOURNAL_BATCHES {
            let excess = entries.len() - MAX_JOURNAL_BATCHES;
            entries.drain(0..excess);
        }
        write_journal(&path, &entries)
    };
    match run() {
        Err(e) if e.contains("超时") => run(),
        other => other,
    }
}

pub fn load_journal(journal_path: Option<&PathBuf>) -> Vec<Value> {
    let path = journal_path_of(journal_path);
    match acquire_lock(&path, Duration::from_secs_f64(READ_LOCK_TIMEOUT)) {
        Ok(_guard) => read_journal(&path),
        Err(_) => Vec::new(),
    }
}

pub fn has_undoable_batch(journal_path: Option<&PathBuf>) -> bool {
    let entries = load_journal(journal_path);
    entries.iter().any(|e| e.get("batch").and_then(|b| b.as_array()).map(|a| !a.is_empty()).unwrap_or(false))
}

pub fn execute(plan_obj: &Plan, journal_path: Option<&PathBuf>) -> ExecutionResult {
    let mut result = ExecutionResult::default();
    let mut ready = plan_obj.ready.clone();
    if ready.iter().any(|p| p.exec_order > 0) {
        ready.sort_by_key(|p| (p.exec_order, Reverse(path_depth(&p.old_path)), p.old_path.clone()));
    } else {
        ready.sort_by_key(|p| (Reverse(path_depth(&p.old_path)), p.old_path.clone()));
    }
    let batch_total = ready.len();
    let mut batch: Vec<(String, String)> = Vec::new();
    let journal = journal_path_of(journal_path);
    let token = format!("{}-{}", std::process::id(), now_unix() as i128 * 1_000_000_000.0 as i128);
    let interval = config::JOURNAL_FLUSH_INTERVAL.max(1);
    for (idx, planned) in ready.iter().enumerate() {
        if idx >= batch_total {
            break;
        }
        let old_path = planned.old_path.clone();
        let new_path = planned.new_path.clone();
        match fs::rename(to_long_path(&old_path), to_long_path(&new_path)) {
            Ok(()) => {
                batch.push((old_path.clone(), new_path.clone()));
                result.success.push((old_path, new_path));
                if batch.len() % interval == 0 {
                    let _ = upsert_execution_entry(&journal, &token, &batch, false);
                }
            }
            Err(e) => {
                result.failed.push((old_path, new_path, e.to_string()));
            }
        }
    }
    if !batch.is_empty() && upsert_execution_entry(&journal, &token, &batch, true).is_err() {
        result.journal_write_failed = true;
    }
    result
}

fn last_batch(entries: &[Value]) -> Option<Vec<(String, String)>> {
    let last = entries.last()?;
    let arr = last.get("batch")?.as_array()?;
    let mut batch = Vec::new();
    for pair in arr {
        if let Some(p) = pair.as_array() {
            if p.len() == 2 {
                if let (Some(old), Some(new)) = (p[0].as_str(), p[1].as_str()) {
                    batch.push((old.to_string(), new.to_string()));
                }
            }
        }
    }
    Some(batch)
}

fn validate_undo_pair(old_path: &str, new_path: &str) -> Option<String> {
    if !Path::new(old_path).is_absolute() || !Path::new(new_path).is_absolute() {
        return Some("日志路径不是绝对路径，已拒绝执行".into());
    }
    let d1 = dirname(old_path).to_lowercase();
    let d2 = dirname(new_path).to_lowercase();
    if d1 != d2 {
        return Some("日志记录的两个路径不在同一目录，已拒绝执行".into());
    }
    if let Err(why) = validate_new_name(&basename(old_path)) {
        return Some(format!("日志记录的原文件名非法（{why}），已拒绝执行"));
    }
    None
}

pub fn undo_last(journal_path: Option<&PathBuf>) -> UndoResult {
    let path = journal_path_of(journal_path);
    let guard = match acquire_lock(&path, lock_timeout()) {
        Ok(g) => g,
        Err(e) => {
            let reason = if e.is_timeout {
                "另一实例正在操作，未能获取撤销日志锁，请稍后重试".to_string()
            } else {
                e.message
            };
            return UndoResult { had_batch: false, batches_remaining: 0, error: reason, ..Default::default() };
        }
    };
    let entries = read_journal(&path);
    let batch = match last_batch(&entries) {
        Some(b) if batch_is_empty(&entries) => b,
        Some(_) => return UndoResult { had_batch: true, batches_remaining: entries.len(), ..Default::default() },
        None => return UndoResult { had_batch: false, batches_remaining: 0, ..Default::default() },
    };
    let mut result = UndoResult { had_batch: true, ..Default::default() };
    for (old_path, new_path) in batch.iter().rev() {
        if let Some(invalid) = validate_undo_pair(old_path, new_path) {
            result.failed.push((old_path.clone(), new_path.clone(), invalid));
        } else if !to_long_path(new_path).exists() {
            result.failed.push((old_path.clone(), new_path.clone(), "目标不存在（可能已被外部移动或修改）".into()));
        } else if to_long_path(old_path).exists() && old_path.to_lowercase() != new_path.to_lowercase() {
            result.failed.push((old_path.clone(), new_path.clone(), "原名已存在，无法恢复".into()));
        } else {
            match fs::rename(to_long_path(new_path), to_long_path(old_path)) {
                Ok(()) => result.restored.push((new_path.clone(), old_path.clone())),
                Err(e) => result.failed.push((old_path.clone(), new_path.clone(), e.to_string())),
            }
        }
    }
    let remaining: Vec<Value> = if result.failed.is_empty() {
        entries[..entries.len() - 1].to_vec()
    } else if result.failed.len() >= batch.len() {
        entries.clone()
    } else {
        let failed_keys: HashSet<(String, String)> = result.failed.iter().map(|(o, n, _)| (o.clone(), n.clone())).collect();
        let failed_pairs: Vec<Value> = batch.iter()
            .filter(|p| failed_keys.contains(*p))
            .map(|(o, n)| json!([o, n]))
            .collect();
        let mut kept = entries[entries.len() - 1].clone();
        kept["batch"] = json!(failed_pairs);
        if let Some(obj) = kept.as_object_mut() {
            obj.remove("token");
            obj.remove("partial");
        }
        let mut rest = entries[..entries.len() - 1].to_vec();
        rest.push(kept);
        rest
    };
    if remaining.len() != entries.len() {
        let _ = write_journal(&path, &remaining);
    }
    result.batches_remaining = remaining.len();
    drop(guard);
    result
}

fn batch_is_empty(entries: &[Value]) -> bool {
    entries.last().and_then(|e| e.get("batch")).and_then(|b| b.as_array()).map(|a| !a.is_empty()).unwrap_or(false)
}

pub fn journal_batch_count(journal_path: Option<&PathBuf>) -> usize {
    load_journal(journal_path).len()
}

pub fn timestamp_secs() -> u64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0)
}

/// 追加写日志（RotatingFileHandler 简化版：超过 1 MiB 轮转）。
pub fn append_log_line(line: &str) {
    super::log::info("renamer", line);
}
