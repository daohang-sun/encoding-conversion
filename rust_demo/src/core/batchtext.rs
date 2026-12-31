//! 批量文本内容修复：探测每个文件的编码 → 检测双重编码乱码 → 应用修复并落盘（覆盖带 .bak / 另存到目录）。

use std::path::{Path, PathBuf};

use super::autofix::{self, TextFix};
use super::{probe, textio};

pub const BATCH_MAX_FILE_SIZE: u64 = 16 * 1024 * 1024;

pub const TEXT_EXTS: &[&str] = &[
    "txt", "log", "csv", "tsv", "md", "json", "xml", "ini", "yaml", "yml", "html", "htm", "js",
    "ts", "py", "rs", "c", "h", "cpp", "java", "sh", "bat", "ps1", "srt", "ass", "vtt", "lrc",
    "toml", "cfg", "conf", "sql", "css", "properties", "nfo",
];

pub fn is_text_ext(path: &str) -> bool {
    Path::new(path)
        .extension()
        .map(|e| {
            let e = e.to_string_lossy().to_lowercase();
            TEXT_EXTS.contains(&e.as_str())
        })
        .unwrap_or(false)
}

#[derive(Clone, Debug)]
pub struct FileFixDetection {
    pub path: String,
    pub file_size: u64,
    /// 探测得到的主编码
    pub codec: Option<String>,
    pub fix: Option<TextFix>,
    /// 处理失败 / 跳过原因（可展示）
    pub skip_reason: Option<String>,
    pub before_preview: String,
    pub after_preview: String,
}

impl FileFixDetection {
    pub fn fixable(&self) -> bool {
        self.fix.is_some()
    }
}

fn preview_of(text: &str, max_lines: usize) -> String {
    let mut out = String::new();
    for (i, line) in text.split('\n').take(max_lines).enumerate() {
        if i > 0 {
            out.push('\n');
        }
        let line = line.strip_suffix('\r').unwrap_or(line);
        let truncated: String = line.chars().take(120).collect();
        out.push_str(&truncated);
    }
    out
}

/// 探测并检测单个文件是否可自动修复（只读，不改动文件）。
pub fn detect_file_fix(path: &str) -> FileFixDetection {
    let mut d = FileFixDetection {
        path: path.to_string(),
        file_size: 0,
        codec: None,
        fix: None,
        skip_reason: None,
        before_preview: String::new(),
        after_preview: String::new(),
    };
    let p = Path::new(path);
    if !p.is_file() {
        d.skip_reason = Some("文件不存在".into());
        return d;
    }
    let size = std::fs::metadata(p).map(|m| m.len()).unwrap_or(0);
    d.file_size = size;
    if size == 0 {
        d.skip_reason = Some("空文件".into());
        return d;
    }
    if size > BATCH_MAX_FILE_SIZE {
        d.skip_reason = Some(format!("超过批量上限 {}", textio::human_size(BATCH_MAX_FILE_SIZE)));
        return d;
    }
    if !is_text_ext(path) {
        d.skip_reason = Some("非文本扩展名（已跳过）".into());
        return d;
    }
    let data = match textio::read_all(path) {
        Ok(d) => d,
        Err(e) => {
            d.skip_reason = Some(format!("读取失败：{e}"));
            return d;
        }
    };
    if probe::binary_check(&data) {
        d.skip_reason = Some("疑似二进制内容（已跳过）".into());
        return d;
    }
    // 优先尝试「文件本身是合法 UTF-8，但文本内容是双重编码乱码」这一常见情况
    if let Ok(utf8_text) = std::str::from_utf8(&data) {
        if let Some(fix) = autofix::detect_text_fix(utf8_text, "utf-8") {
            d.codec = Some("utf-8".into());
            d.before_preview = preview_of(utf8_text, 8);
            d.after_preview = preview_of(&fix.text, 8);
            d.fix = Some(fix);
            return d;
        }
    }
    let cands: Vec<String> = super::encodings::candidate_encodings()
        .iter()
        .map(|s| s.to_string())
        .collect();
    let results = probe::probe_all(&data, Some(&cands), path, Some(probe::PROBE_TEXT_LIMIT));
    let Some(top) = results.first() else {
        d.skip_reason = Some("没有可用候选编码".into());
        return d;
    };
    let codec = top.codec.clone();
    d.codec = Some(codec.clone());
    let text = match textio::decode_text(&data, &codec, "replace") {
        Ok(t) => t,
        Err(e) => {
            d.skip_reason = Some(format!("解码失败：{}", e.reason));
            return d;
        }
    };
    match autofix::detect_text_fix(&text, &codec) {
        Some(fix) => {
            d.before_preview = preview_of(&text, 8);
            d.after_preview = preview_of(&fix.text, 8);
            d.fix = Some(fix);
        }
        None => {
            d.skip_reason = Some("未检测到可自动修复的乱码".into());
            d.before_preview = preview_of(&text, 4);
        }
    }
    d
}

/// 应用修复并落盘。`out_dir=None` 表示覆盖原文件（save_text 自动生成 .bak）；
/// 返回 (目标路径, 备份路径)。
pub fn apply_file_fix(det: &FileFixDetection, out_dir: Option<&str>) -> Result<(String, Option<String>), String> {
    let fix = det.fix.as_ref().ok_or_else(|| "该文件没有可用的修复方案".to_string())?;
    let codec = det.codec.as_ref().ok_or_else(|| "缺少探测编码".to_string())?;
    let data = textio::read_all(&det.path).map_err(|e| e.to_string())?;
    let text = textio::decode_text(&data, codec, "replace").map_err(|e| e.reason)?;
    let fixed = autofix::apply_text_fix(&text, &fix.mid_codec, &fix.target_codec)?;
    let write_codec = if fix.target_codec.is_empty() { "utf-8".to_string() } else { fix.target_codec.clone() };
    let write_codec = super::encodings::normalize(&write_codec);
    let dest = match out_dir {
        Some(dir) => {
            std::fs::create_dir_all(dir).map_err(|e| e.to_string())?;
            let name = Path::new(&det.path)
                .file_name()
                .map(|s| s.to_string_lossy().into_owned())
                .unwrap_or_else(|| "fixed.txt".to_string());
            Path::new(dir).join(name).to_string_lossy().into_owned()
        }
        None => det.path.clone(),
    };
    let backup = out_dir.is_none();
    let saved = textio::save_text(&fixed, &dest, &write_codec, false, "keep", backup)?;
    Ok((saved.saved_path, saved.backup_path))
}

// ------------------------------------------------------------------ 批量回滚（.bak 清单）

#[derive(Clone, Debug, serde::Serialize, serde::Deserialize)]
pub struct BatchEntry {
    pub target: String,
    pub backup: Option<String>,
}

fn journal_path() -> PathBuf {
    super::config::get_user_dir().join("batch_text_journal.jsonl")
}

pub fn append_batch(entries: &[BatchEntry]) {
    if entries.is_empty() {
        return;
    }
    let p = journal_path();
    if let Some(parent) = p.parent() {
        let _ = std::fs::create_dir_all(parent);
    }
    if let Ok(mut f) = std::fs::OpenOptions::new().create(true).append(true).open(&p) {
        use std::io::Write;
        if let Ok(line) = serde_json::to_string(&entries) {
            let _ = writeln!(f, "{line}");
        }
    }
}

/// 回滚最近一次批量修复（用 .bak 覆盖回原文件）。返回 (恢复数, 失败数)。
pub fn rollback_last_batch() -> Result<(usize, usize), String> {
    let p = journal_path();
    let content = std::fs::read_to_string(&p).unwrap_or_default();
    let mut lines: Vec<&str> = content.lines().filter(|l| !l.trim().is_empty()).collect();
    let Some(last) = lines.pop() else {
        return Err("没有可回滚的批量修复记录".into());
    };
    let entries: Vec<BatchEntry> = serde_json::from_str(last).map_err(|e| e.to_string())?;
    let mut restored = 0usize;
    let mut failed = 0usize;
    for e in &entries {
        if let Some(bak) = &e.backup {
            match (std::fs::copy(bak, &e.target), ) {
                (Ok(_),) => restored += 1,
                _ => failed += 1,
            }
        }
    }
    let remain = lines.join("\n");
    let new_content = if remain.is_empty() { String::new() } else { format!("{remain}\n") };
    let _ = std::fs::write(&p, new_content);
    Ok((restored, failed))
}
