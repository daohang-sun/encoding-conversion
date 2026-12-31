//! 文本文件 I/O：分块读取、换行/BOM 处理、备份 + 原子写、长路径支持。

use std::fs::{self, OpenOptions};
use std::io::Write;
use std::path::{Path, PathBuf};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use super::codec::{self, DecodeErr};
use super::encodings::{detect_bom, guess_utf16_endian, normalize};
use super::probe::binary_check;

pub const DEFAULT_READ_LIMIT: usize = 1024 * 1024;

/// 把 SystemTime 转成 (YYYY, MM, DD, hh, mm, ss) 本地近似（UTC+8 固定偏移？
/// 为与运行环境一致，这里读 Windows 本地时间由 UI 侧负责；核心仅用 UTC 民用历）。
pub fn civil_from_unix(secs: i64) -> (i64, u32, u32, u32, u32, u32) {
    let days = secs.div_euclid(86400);
    let rem = secs.rem_euclid(86400);
    let z = days + 719468;
    let era = if z >= 0 { z } else { z - 146096 } / 146097;
    let doe = z - era * 146097;
    let yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    let y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = mp + if mp < 10 { 3 } else { -9 };
    let y = y + if m <= 2 { 1 } else { 0 };
    (y, m as u32, d as u32, (rem / 3600) as u32, ((rem % 3600) / 60) as u32, (rem % 60) as u32)
}

pub fn now_unix() -> f64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs_f64()).unwrap_or(0.0)
}

pub fn to_long_path(path: &str) -> PathBuf {
    let p = Path::new(path);
    let abs = if p.is_absolute() {
        p.to_path_buf()
    } else {
        std::env::current_dir().unwrap_or_default().join(p)
    };
    let text = if cfg!(windows) { abs.to_string_lossy().into_owned() } else { path.to_string() };
    if !cfg!(windows) {
        return PathBuf::from(path);
    }
    if text.starts_with("\\\\?\\") {
        return PathBuf::from(text);
    }
    if abs.to_string_lossy().chars().count() < 240 {
        return PathBuf::from(path);
    }
    if text.starts_with("\\\\") {
        return PathBuf::from(format!("\\\\?\\UNC\\{}", &text[2..]));
    }
    PathBuf::from(format!("\\\\?\\{}", text))
}

pub fn replace_with_retry(src: &Path, dst: &Path) -> std::io::Result<()> {
    let delays = [50u64, 100, 200];
    for attempt in 0..=3 {
        match fs::rename(src, dst) {
            Ok(()) => return Ok(()),
            Err(e) => {
                if attempt >= 3 {
                    return Err(e);
                }
                std::thread::sleep(Duration::from_millis(delays[attempt.min(2)]));
            }
        }
    }
    unreachable!()
}

pub fn read_head(path: &str, limit: usize) -> std::io::Result<Vec<u8>> {
    use std::io::Read;
    let mut f = fs::File::open(to_long_path(path))?;
    let mut buf = vec![0u8; limit];
    let mut total = 0usize;
    while total < limit {
        let n = f.read(&mut buf[total..])?;
        if n == 0 {
            break;
        }
        total += n;
    }
    buf.truncate(total);
    Ok(buf)
}

pub fn read_all(path: &str) -> std::io::Result<Vec<u8>> {
    fs::read(to_long_path(path))
}

pub fn is_binary(data: &[u8]) -> bool {
    binary_check(data)
}

pub fn detect_newline_bytes(data: &[u8]) -> &'static str {
    let crlf = data.windows(2).filter(|w| w == b"\r\n").count() as i64;
    let lf = data.iter().filter(|&&b| b == b'\n').count() as i64 - crlf;
    let cr = data.iter().filter(|&&b| b == b'\r').count() as i64 - crlf;
    if crlf == 0 && lf == 0 && cr == 0 {
        return "NONE";
    }
    if crlf >= lf && crlf >= cr {
        return "CRLF";
    }
    if cr > lf {
        return "CR";
    }
    "LF"
}

pub fn detect_newline_str(text: &str) -> &'static str {
    detect_newline_bytes(text.as_bytes())
}

pub fn normalize_newlines(text: &str, mode: &str) -> String {
    let lower = mode.trim().to_lowercase();
    if mode.is_empty() || mode == "keep" || mode == "保持" || mode == "保持原样" {
        return text.to_string();
    }
    match lower.as_str() {
        "lf" | "\n" => text.replace("\r\n", "\n").replace('\r', "\n"),
        "crlf" | "\r\n" => text.replace("\r\n", "\n").replace('\r', "\n").replace('\n', "\r\n"),
        _ => text.to_string(),
    }
}

pub fn encode_text(text: &str, encoding: &str, write_bom: bool) -> Result<Vec<u8>, String> {
    let codec = normalize(encoding);
    match codec.as_str() {
        "utf-8-sig" => {
            if write_bom {
                let mut out = vec![0xEF, 0xBB, 0xBF];
                out.extend_from_slice(text.as_bytes());
                Ok(out)
            } else {
                Ok(text.as_bytes().to_vec())
            }
        }
        "utf-8" => {
            let mut out = Vec::new();
            if write_bom {
                out.extend_from_slice(&[0xEF, 0xBB, 0xBF]);
            }
            out.extend_from_slice(text.as_bytes());
            Ok(out)
        }
        "utf-16" => {
            let mut out = Vec::new();
            if write_bom {
                out.extend_from_slice(&[0xFF, 0xFE]);
            }
            for u in text.encode_utf16() {
                out.extend_from_slice(&u.to_le_bytes());
            }
            Ok(out)
        }
        "utf-16-le" => {
            let mut out = Vec::new();
            if write_bom {
                out.extend_from_slice(&[0xFF, 0xFE]);
            }
            for u in text.encode_utf16() {
                out.extend_from_slice(&u.to_le_bytes());
            }
            Ok(out)
        }
        "utf-16-be" => {
            let mut out = Vec::new();
            if write_bom {
                out.extend_from_slice(&[0xFE, 0xFF]);
            }
            for u in text.encode_utf16() {
                out.extend_from_slice(&u.to_be_bytes());
            }
            Ok(out)
        }
        "utf-32" => {
            let mut out = Vec::new();
            if write_bom {
                out.extend_from_slice(&[0xFF, 0xFE, 0x00, 0x00]);
            }
            for ch in text.chars() {
                out.extend_from_slice(&(ch as u32).to_le_bytes());
            }
            Ok(out)
        }
        _ => codec::encode(&codec, text).map_err(|e| e.reason),
    }
}

pub fn decode_text(data: &[u8], encoding: &str, errors: &str) -> Result<String, DecodeErr> {
    let codec = normalize(encoding);
    let strict = errors == "strict";
    match codec.as_str() {
        "utf-16" => {
            if data.starts_with(&[0xFF, 0xFE]) {
                return codec::decode_strict("utf-16-le", &data[2..]);
            }
            if data.starts_with(&[0xFE, 0xFF]) {
                return codec::decode_strict("utf-16-be", &data[2..]);
            }
            let endian = guess_utf16_endian(data).unwrap_or("utf-16-le");
            if strict {
                codec::decode_strict(endian, data)
            } else {
                Ok(codec::decode_replace(endian, data))
            }
        }
        "utf-32" => {
            if data.starts_with(&[0xFF, 0xFE, 0, 0]) {
                return codec::decode_strict("utf-32-le", &data[4..]);
            }
            if data.starts_with(&[0, 0, 0xFE, 0xFF]) {
                return codec::decode_strict("utf-32-be", &data[4..]);
            }
            if strict {
                codec::decode_strict("utf-32-le", data)
            } else {
                Ok(codec::decode_replace("utf-32-le", data))
            }
        }
        _ => {
            if strict {
                codec::decode_strict(&codec, data)
            } else {
                Ok(codec::decode_replace(&codec, data))
            }
        }
    }
}

pub fn backup_path_for(path: &str) -> String {
    let base = format!("{path}.bak");
    if !Path::new(&base).exists() {
        return base;
    }
    let secs = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs() as i64).unwrap_or(0);
    // 加 8 小时近似本地时间（Windows 中国时区常见），与 Python strftime 的本地时间一致
    let (y, mo, d, h, mi, s) = civil_from_unix(secs + 8 * 3600);
    let stamp = format!("{y:04}{mo:02}{d:02}-{h:02}{mi:02}{s:02}");
    let mut candidate = format!("{path}.bak.{stamp}");
    let mut counter = 1;
    while Path::new(&candidate).exists() {
        candidate = format!("{path}.bak.{stamp}-{counter}");
        counter += 1;
    }
    candidate
}

#[derive(Clone, Debug)]
pub struct SaveResult {
    pub saved_path: String,
    pub backup_path: Option<String>,
    pub bytes_written: usize,
    pub encoding: String,
    pub newline: String,
}

pub fn atomic_write_bytes(dest_path: &str, data: &[u8], backup: bool) -> Result<Option<String>, String> {
    let mut backup_path = None;
    if backup && Path::new(dest_path).exists() {
        let bp = backup_path_for(dest_path);
        fs::copy(to_long_path(dest_path), to_long_path(&bp)).map_err(|e| e.to_string())?;
        backup_path = Some(bp);
    }
    let dest_abs = Path::new(dest_path);
    let parent = dest_abs.parent().filter(|p| !p.as_os_str().is_empty()).map(|p| p.to_path_buf()).unwrap_or_else(|| PathBuf::from("."));
    if !parent.is_dir() {
        return Err(format!("目标目录不存在: {}", parent.display()));
    }
    let stamp = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0);
    let tmp = parent.join(format!(".encoding_tool_{}_{}.tmp", std::process::id(), stamp));
    let res = (|| -> Result<(), String> {
        let mut f = OpenOptions::new().write(true).create_new(true).open(&tmp).map_err(|e| e.to_string())?;
        f.write_all(data).map_err(|e| e.to_string())?;
        f.flush().map_err(|e| e.to_string())?;
        f.sync_all().map_err(|e| e.to_string())?;
        drop(f);
        replace_with_retry(&tmp, &to_long_path(dest_path)).map_err(|e| e.to_string())?;
        Ok(())
    })();
    if let Err(e) = res {
        let _ = fs::remove_file(&tmp);
        return Err(e);
    }
    Ok(backup_path)
}

pub fn save_text(
    text: &str,
    dest_path: &str,
    encoding: &str,
    write_bom: bool,
    newline: &str,
    backup: bool,
) -> Result<SaveResult, String> {
    let codec = normalize(encoding);
    let normalized = normalize_newlines(text, newline);
    let data = encode_text(&normalized, &codec, write_bom)?;
    let backup_path = atomic_write_bytes(dest_path, &data, backup)?;
    Ok(SaveResult {
        saved_path: dest_path.to_string(),
        backup_path,
        bytes_written: data.len(),
        encoding: codec,
        newline: newline.to_string(),
    })
}

pub fn transcode_file(
    src_path: &str,
    dest_path: &str,
    source_encoding: &str,
    target_encoding: &str,
    write_bom: bool,
    newline: &str,
    backup: bool,
    strict: bool,
) -> Result<SaveResult, String> {
    let data = read_all(src_path).map_err(|e| e.to_string())?;
    let text = if strict {
        decode_text(&data, source_encoding, "strict").map_err(|e| format!("{} (offset {})", e.reason, e.offset))?
    } else {
        decode_text(&data, source_encoding, "replace").unwrap_or_default()
    };
    save_text(&text, dest_path, target_encoding, write_bom, newline, backup)
}

pub fn read_full_text(path: &str, encoding: &str) -> Result<String, String> {
    let data = read_all(path).map_err(|e| e.to_string())?;
    decode_text(&data, encoding, "replace").map_err(|e| e.reason)
}

pub fn human_size(size: u64) -> String {
    if size < 1024 {
        format!("{size} B")
    } else if size < 1024 * 1024 {
        format!("{:.1} KB", size as f64 / 1024.0)
    } else if size < 1024 * 1024 * 1024 {
        format!("{:.1} MB", size as f64 / (1024.0 * 1024.0))
    } else {
        format!("{:.2} GB", size as f64 / (1024.0 * 1024.0 * 1024.0))
    }
}

pub fn detect_bom_for(data: &[u8]) -> bool {
    detect_bom(data).is_some()
}
