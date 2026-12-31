//! 用户目录、数据文件路径与常量（对齐 encoding_tool/config.py）。

use std::path::{Path, PathBuf};
use std::sync::{Mutex, OnceLock};

pub const APP_NAME: &str = "EncodingTool";
pub const APP_DISPLAY_NAME: &str = "编码转换工具";
pub const APP_TITLE: &str = "编码转换工具";
pub const VERSION: &str = "4.4.0";

pub const DEFAULT_READ_LIMIT: usize = 1024 * 1024;
pub const PREVIEW_MAX_LINES: usize = 2000;
pub const MAX_NAME_LENGTH: usize = 255;
pub const MAX_JOURNAL_BATCHES: usize = 50;
pub const JOURNAL_FLUSH_INTERVAL: usize = 50;
pub const PROBE_TEXT_LIMIT: usize = 200_000;
pub const RECENT_MAX: usize = 10;
pub const RECENT_SIDEBAR_MAX: usize = 3;
pub const LOG_MAX_BYTES: u64 = 1024 * 1024;
pub const LOG_BACKUP_COUNT: usize = 3;

pub const PORTABLE_MARKER: &str = "portable.ini";
pub const PORTABLE_DATA_DIRNAME: &str = "data";

fn dir_is_writable(path: &Path) -> bool {
    if std::fs::create_dir_all(path).is_err() {
        return false;
    }
    let probe = path.join(".write_probe");
    if std::fs::write(&probe, "ok").is_err() {
        return false;
    }
    let _ = std::fs::remove_file(&probe);
    true
}

pub fn get_app_dir() -> Option<PathBuf> {
    std::env::current_exe().ok().and_then(|p| p.parent().map(|p| p.to_path_buf()))
}

fn portable_cache() -> &'static Mutex<Option<(PathBuf, Option<PathBuf>)>> {
    static CACHE: OnceLock<Mutex<Option<(PathBuf, Option<PathBuf>)>>> = OnceLock::new();
    CACHE.get_or_init(|| Mutex::new(None))
}

pub fn get_portable_dir() -> Option<PathBuf> {
    let app_dir = get_app_dir()?;
    let mut guard = portable_cache().lock().unwrap();
    if let Some((cached_dir, result)) = guard.as_ref() {
        if cached_dir == &app_dir {
            return result.clone();
        }
    }
    let result = if app_dir.join(PORTABLE_MARKER).is_file() {
        let data_dir = app_dir.join(PORTABLE_DATA_DIRNAME);
        if dir_is_writable(&data_dir) { Some(data_dir) } else { None }
    } else {
        None
    };
    *guard = Some((app_dir, result.clone()));
    result
}

pub fn get_local_user_dir() -> PathBuf {
    let base = std::env::var_os("LOCALAPPDATA")
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from(std::env::var_os("USERPROFILE").unwrap_or_default()).join("AppData").join("Local"));
    base.join(APP_NAME)
}

pub fn get_user_dir() -> PathBuf {
    if let Some(override_dir) = std::env::var_os("ENCODING_TOOL_DATA_DIR") {
        if !override_dir.is_empty() {
            return PathBuf::from(override_dir);
        }
    }
    if let Some(portable) = get_portable_dir() {
        return portable;
    }
    get_local_user_dir()
}

pub fn get_log_dir() -> PathBuf {
    get_user_dir().join("logs")
}
pub fn get_log_file_path() -> PathBuf {
    get_log_dir().join("app.log")
}
pub fn get_journal_path() -> PathBuf {
    get_user_dir().join("journal.jsonl")
}
pub fn get_recent_path() -> PathBuf {
    get_user_dir().join("recent.json")
}
