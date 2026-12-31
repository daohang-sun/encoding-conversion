//! 编码方案识别：从文件名采样，给「源编码 → 目标编码」组合打分（对齐 core/schemes.py）。

use std::collections::{HashMap, HashSet};
use std::fs;
use std::path::Path;

use super::encodings::{display_name, normalize};
use super::renamer;

pub const SAMPLE_LIMIT: usize = 120;
pub const RANK_LIMIT: usize = 5;

pub const SRC_CODECS: &[&str] = &[
    "shift_jis", "cp932", "gbk", "gb18030", "big5", "euc-jp", "euc-kr", "cp949",
    "latin-1", "cp1252", "utf-8",
];
pub const DST_CODECS: &[&str] = &[
    "gbk", "gb18030", "utf-8", "shift_jis", "cp932", "big5", "euc-jp", "euc-kr", "cp949",
];

#[derive(Clone, Debug)]
pub struct Scheme {
    pub src: String,
    pub dst: String,
    pub score: f64,
    pub plausibility: f64,
    pub convertible: usize,
    pub total: usize,
    pub sample_old: String,
    pub sample_new: String,
}

impl Scheme {
    pub fn label(&self) -> String {
        format!("{} → {}", display_name(&self.src), display_name(&self.dst))
    }
    pub fn ratio(&self) -> f64 {
        if self.total > 0 { self.convertible as f64 / self.total as f64 } else { 0.0 }
    }
}

fn add_name(names: &mut Vec<String>, seen: &mut HashSet<String>, name: &str, cap: usize) {
    if name.is_empty() || names.len() >= cap || seen.contains(name) {
        return;
    }
    seen.insert(name.to_string());
    names.push(name.to_string());
}

pub fn collect_names(paths: &[String], recursive: bool, limit: usize) -> Vec<String> {
    let cap = limit.max(1);
    let mut names = Vec::new();
    let mut seen = HashSet::new();
    for raw in paths {
        if names.len() >= cap {
            break;
        }
        let path = Path::new(raw);
        if !path.exists() {
            continue;
        }
        if path.is_file() {
            if let Some(n) = path.file_name() {
                add_name(&mut names, &mut seen, &n.to_string_lossy(), cap);
            }
            continue;
        }
        if !path.is_dir() {
            continue;
        }
        let norm = raw.trim_end_matches(['/', '\\']);
        if let Some(n) = Path::new(norm).file_name() {
            add_name(&mut names, &mut seen, &n.to_string_lossy(), cap);
        }
        let max_dirs = if recursive { 40 } else { 1 };
        let mut stack = vec![path.to_path_buf()];
        let mut visited = 0usize;
        while let Some(current) = stack.pop() {
            if names.len() >= cap || visited >= max_dirs {
                break;
            }
            visited += 1;
            let entries = match fs::read_dir(&current) {
                Ok(e) => e,
                Err(_) => continue,
            };
            for entry in entries.flatten() {
                add_name(&mut names, &mut seen, &entry.file_name().to_string_lossy(), cap);
                if names.len() >= cap {
                    break;
                }
                if recursive {
                    let p = entry.path();
                    if let Ok(ft) = entry.file_type() {
                        if ft.is_dir() && !ft.is_symlink() {
                            stack.push(p);
                        }
                    }
                }
            }
        }
    }
    names
}

fn char_weight(ch: char) -> f64 {
    let code = ch as u32;
    let cat = unicode_general_category::get_general_category(ch);
    use unicode_general_category::GeneralCategory as G;
    if (0xFF61..=0xFF9F).contains(&code) || (0x3130..=0x318F).contains(&code) || ch == '\u{FFFD}'
        || matches!(cat, G::Control | G::Format | G::PrivateUse | G::Unassigned | G::Surrogate | G::NonspacingMark | G::SpacingMark | G::EnclosingMark)
    {
        return 0.0;
    }
    if code < 128 {
        if ch.is_alphanumeric() {
            return 1.0;
        }
        return if " ._-()[]{}".contains(ch) { 1.0 } else { 0.55 };
    }
    if "（）【】".contains(ch) {
        return 0.9;
    }
    if (0x3040..=0x30FF).contains(&code) {
        return 1.0;
    }
    if (0xAC00..=0xD7A3).contains(&code) {
        return 0.92;
    }
    if (0x4E00..=0x9FFF).contains(&code) {
        if let Ok(b) = super::codec::encode("gb2312", &ch.to_string()) {
            if b.len() == 2 {
                return if (0xB0..=0xD7).contains(&b[0]) { 1.0 } else { 0.58 };
            }
        }
        if let Ok(b) = super::codec::encode("big5", &ch.to_string()) {
            if b.len() == 2 {
                return if (0xA4..=0xC6).contains(&b[0]) { 1.0 } else { 0.58 };
            }
        }
        if let Ok(b) = super::codec::encode("shift_jis", &ch.to_string()) {
            if b.len() == 2 {
                return if (0x88..=0x93).contains(&b[0]) { 0.95 } else { 0.55 };
            }
        }
        return 0.15;
    }
    if matches!(cat, G::UppercaseLetter | G::LowercaseLetter | G::TitlecaseLetter | G::ModifierLetter | G::OtherLetter) {
        return if code < 0x250 { 1.0 } else { 0.65 };
    }
    if matches!(cat, G::DecimalNumber | G::LetterNumber | G::OtherNumber) {
        return 1.0;
    }
    if matches!(cat, G::ConnectorPunctuation | G::DashPunctuation | G::OpenPunctuation | G::ClosePunctuation | G::InitialPunctuation | G::FinalPunctuation | G::OtherPunctuation) {
        return 0.8;
    }
    0.35
}

pub fn name_quality(name: &str) -> f64 {
    if name.is_empty() {
        return 0.0;
    }
    let total: f64 = name.chars().map(char_weight).sum();
    let len = name.chars().count() as f64;
    let score = (total / len).clamp(0.0, 1.0);
    if name.contains('\u{FFFD}') { score.min(0.5) } else { score }
}

pub fn rank_schemes(names: &[String], src_codecs: &[&str], dst_codecs: &[&str], limit: usize) -> Vec<Scheme> {
    let sample: Vec<&String> = names.iter().filter(|n| !n.is_empty()).collect();
    if sample.is_empty() {
        return Vec::new();
    }
    let total = sample.len();
    let mut results: Vec<Scheme> = Vec::new();
    let base_quality: HashMap<&str, f64> = sample.iter().map(|n| (n.as_str(), name_quality(n))).collect();
    for &src in src_codecs {
        for &dst in dst_codecs {
            if normalize(src) == normalize(dst) {
                continue;
            }
            let mut converted = 0usize;
            let mut quality_sum = 0.0f64;
            let mut delta_sum = 0.0f64;
            let mut best_pair: Option<(String, String)> = None;
            let mut best_quality = -1.0f64;
            for name in &sample {
                let new_name = match renamer::convert_name(name, src, dst) {
                    Ok(n) if !n.is_empty() && n != **name => n,
                    _ => continue,
                };
                if renamer::validate_new_name(&new_name).is_err() {
                    continue;
                }
                let quality = name_quality(&new_name);
                converted += 1;
                quality_sum += quality;
                delta_sum += quality - base_quality.get(name.as_str()).copied().unwrap_or(0.0);
                if quality > best_quality {
                    best_quality = quality;
                    best_pair = Some(((*name).clone(), new_name));
                }
            }
            if converted == 0 {
                continue;
            }
            let Some(best_pair) = best_pair else { continue };
            let avg_delta = delta_sum / converted as f64;
            if avg_delta < 0.04 {
                continue;
            }
            let plausibility = quality_sum / converted as f64;
            let coverage = converted as f64 / total as f64;
            let improvement = (avg_delta / 0.35).clamp(0.0, 1.0);
            let score = 100.0 * (0.5 * plausibility + 0.2 * coverage + 0.3 * improvement);
            results.push(Scheme {
                src: src.to_string(),
                dst: dst.to_string(),
                score: (score.clamp(0.0, 100.0) * 10.0).round() / 10.0,
                plausibility: (plausibility * 10000.0).round() / 10000.0,
                convertible: converted,
                total,
                sample_old: best_pair.0,
                sample_new: best_pair.1,
            });
        }
    }
    let prio = |dst: &str| -> i32 {
        match dst {
            "utf-8" => 0, "gbk" => 1, "gb18030" => 2, "shift_jis" => 3, "cp932" => 4,
            "big5" => 5, "euc-jp" => 6, "euc-kr" => 7, "cp949" => 8, _ => 99,
        }
    };
    results.sort_by(|a, b| {
        b.score.partial_cmp(&a.score).unwrap_or(std::cmp::Ordering::Equal)
            .then(b.convertible.cmp(&a.convertible))
            .then(prio(&a.dst).cmp(&prio(&b.dst)))
            .then(a.src.cmp(&b.src))
            .then(a.dst.cmp(&b.dst))
    });
    results.truncate(limit.max(1));
    results
}
