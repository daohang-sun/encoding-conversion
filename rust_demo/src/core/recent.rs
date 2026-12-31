//! 最近打开的文件记录（对齐 core/recent.py）。

use std::fs;
use std::path::{Path, PathBuf};
use std::time::Duration;

use super::config::{self, RECENT_MAX};
use super::fslock::acquire_lock;

const LOCK_TIMEOUT: f64 = 5.0;
const READ_LOCK_TIMEOUT: f64 = 1.0;
const MAX_RECENT_BYTES: u64 = 64 * 1024;

fn recent_file(arg: Option<&PathBuf>) -> PathBuf {
    arg.cloned().unwrap_or_else(config::get_recent_path)
}

fn norm(path: &str) -> String {
    let p = Path::new(path);
    let abs = if p.is_absolute() { p.to_path_buf() } else { std::env::current_dir().unwrap_or_default().join(p) };
    abs.to_string_lossy().to_lowercase()
}

fn read(path: &Path) -> Vec<String> {
    if !path.exists() {
        return Vec::new();
    }
    if fs::metadata(path).map(|m| m.len() > MAX_RECENT_BYTES).unwrap_or(false) {
        return Vec::new();
    }
    let text = match fs::read_to_string(path) {
        Ok(t) => t,
        Err(_) => return Vec::new(),
    };
    let val: serde_json::Value = match serde_json::from_str(&text) {
        Ok(v) => v,
        Err(_) => return Vec::new(),
    };
    let Some(arr) = val.as_array() else { return Vec::new() };
    let mut items = Vec::new();
    let mut seen = std::collections::HashSet::new();
    for item in arr {
        let Some(s) = item.as_str() else { continue };
        if s.trim().is_empty() {
            continue;
        }
        if seen.insert(norm(s)) {
            items.push(s.to_string());
        }
    }
    items.truncate(RECENT_MAX.max(1));
    items
}

fn write(path: &Path, items: &[String]) -> bool {
    if let Some(parent) = path.parent() {
        if fs::create_dir_all(parent).is_err() {
            return false;
        }
    }
    let data = match serde_json::to_string_pretty(items) {
        Ok(s) => s,
        Err(_) => return false,
    };
    super::textio::atomic_write_bytes(&path.to_string_lossy(), data.as_bytes(), false).is_ok()
}

pub fn load_recent(recent_path: Option<&PathBuf>) -> Vec<String> {
    let target = recent_file(recent_path);
    match acquire_lock(&target, Duration::from_secs_f64(READ_LOCK_TIMEOUT)) {
        Ok(_g) => read(&target),
        Err(_) => Vec::new(),
    }
}

pub fn add_recent(path: &str, recent_path: Option<&PathBuf>) -> Vec<String> {
    if path.trim().is_empty() || !super::textio::to_long_path(path).exists() {
        return load_recent(recent_path);
    }
    let target = recent_file(recent_path);
    let key = norm(path);
    for _ in 0..2 {
        let Ok(_g) = acquire_lock(&target, Duration::from_secs_f64(LOCK_TIMEOUT)) else { continue };
        let mut items = vec![path.to_string()];
        items.extend(read(&target).into_iter().filter(|p| norm(p) != key));
        items.truncate(RECENT_MAX.max(1));
        if write(&target, &items) {
            return items;
        }
        return Vec::new();
    }
    Vec::new()
}

pub fn remove_recent(path: &str, recent_path: Option<&PathBuf>) -> Vec<String> {
    let target = recent_file(recent_path);
    let key = norm(path);
    let mut last = Vec::new();
    for _ in 0..2 {
        let Ok(_g) = acquire_lock(&target, Duration::from_secs_f64(LOCK_TIMEOUT)) else { continue };
        let items: Vec<String> = read(&target).into_iter().filter(|p| norm(p) != key).collect();
        write(&target, &items);
        last = items;
        return last;
    }
    last
}

pub fn clear_recent(recent_path: Option<&PathBuf>) -> Vec<String> {
    let target = recent_file(recent_path);
    for _ in 0..2 {
        let Ok(_g) = acquire_lock(&target, Duration::from_secs_f64(LOCK_TIMEOUT)) else { continue };
        write(&target, &[]);
        return Vec::new();
    }
    Vec::new()
}

pub fn format_recent_label(path: &str, max_chars: usize) -> String {
    let len = path.chars().count();
    if len <= max_chars {
        return path.to_string();
    }
    let tail: String = path.chars().skip(len - (max_chars - 1)).collect();
    format!("…{tail}")
}
