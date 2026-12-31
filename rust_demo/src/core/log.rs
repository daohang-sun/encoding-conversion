//! 日志：1 MiB × 3 轮转，尾部读取与清空（对齐 core/log.py）。

use std::fs;
use std::io::{Read, Seek, SeekFrom, Write};
use std::path::{Path, PathBuf};

use super::config;
use super::textio::now_unix;

pub fn log_path() -> PathBuf {
    config::get_log_file_path()
}

pub fn append(level: &str, module: &str, message: &str) {
    let path = log_path();
    if let Some(parent) = path.parent() {
        let _ = fs::create_dir_all(parent);
    }
    if let Ok(meta) = fs::metadata(&path) {
        if meta.len() > config::LOG_MAX_BYTES {
            for i in (1..=config::LOG_BACKUP_COUNT).rev() {
                let src = if i == 1 { path.clone() } else { PathBuf::from(format!("{}.{}", path.display(), i - 1)) };
                let dst = PathBuf::from(format!("{}.{}", path.display(), i));
                if src.exists() {
                    let _ = fs::rename(&src, &dst);
                }
            }
        }
    }
    if let Ok(mut f) = fs::OpenOptions::new().create(true).append(true).open(&path) {
        let secs = now_unix() as i64 + 8 * 3600;
        let (y, mo, d, h, mi, s) = super::textio::civil_from_unix(secs);
        let ms = ((now_unix().fract() * 1000.0).abs() as u32) % 1000;
        let _ = writeln!(f, "{y:04}-{mo:02}-{d:02} {h:02}:{mi:02}:{s:02},{ms:03} | {level} | encoding_tool.{module} | {message}");
    }
}

pub fn info(module: &str, message: &str) {
    append("INFO", module, message);
}

pub fn warning(module: &str, message: &str) {
    append("WARNING", module, message);
}

pub fn error(module: &str, message: &str) {
    append("ERROR", module, message);
}

pub fn read_tail(max_lines: usize, log_path_arg: Option<&Path>) -> String {
    let path = log_path_arg.map(|p| p.to_path_buf()).unwrap_or_else(log_path);
    let text = match fs::read_to_string(&path) {
        Ok(t) => t,
        Err(_) => return String::new(),
    };
    let lines: Vec<&str> = text.lines().collect();
    let start = lines.len().saturating_sub(max_lines);
    let mut out = lines[start..].join("\n");
    if !out.is_empty() {
        out.push('\n');
    }
    out
}

pub fn clear_log(log_path_arg: Option<&Path>) -> bool {
    let path = log_path_arg.map(|p| p.to_path_buf()).unwrap_or_else(log_path);
    if !path.exists() {
        return false;
    }
    match fs::OpenOptions::new().write(true).open(&path) {
        Ok(mut f) => {
            let _ = f.set_len(0);
            let _ = f.seek(SeekFrom::Start(0));
            let _ = f.flush();
            true
        }
        Err(_) => false,
    }
}

/// 读取整个日志（用于日志面板首屏，最多 300 行）。
pub fn read_panel() -> String {
    read_tail(300, None)
}

pub fn read_all_for_panel() -> String {
    let path = log_path();
    let mut f = match fs::File::open(&path) {
        Ok(f) => f,
        Err(_) => return String::new(),
    };
    let mut s = String::new();
    let _ = f.read_to_string(&mut s);
    s
}
