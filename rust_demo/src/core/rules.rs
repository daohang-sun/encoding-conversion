//! 方案规则记忆：按扩展名 / 目录保存「源编码 → 目标编码」偏好，以及最近使用方案。

use std::path::PathBuf;

use serde::{Deserialize, Serialize};

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct SchemeRule {
    /// `*.srt` / `.srt` / `srt`（扩展名）或目录路径前缀（如 `D:\Anime`）
    pub pattern: String,
    pub src: String,
    pub dst: String,
}

#[derive(Clone, Debug, Default, Serialize, Deserialize)]
pub struct RulesFile {
    #[serde(default)]
    pub rules: Vec<SchemeRule>,
    /// 最近使用方案 [src, dst]，最新在前
    #[serde(default)]
    pub recent: Vec<(String, String)>,
}

pub const RECENT_MAX: usize = 8;

fn path() -> PathBuf {
    super::config::get_user_dir().join("scheme_rules.json")
}

pub fn load() -> RulesFile {
    let p = path();
    match std::fs::read_to_string(&p) {
        Ok(s) => serde_json::from_str::<RulesFile>(&s).unwrap_or_default(),
        Err(_) => RulesFile::default(),
    }
}

pub fn save(data: &RulesFile) -> Result<(), String> {
    let p = path();
    if let Some(parent) = p.parent() {
        let _ = std::fs::create_dir_all(parent);
    }
    let s = serde_json::to_string_pretty(data).map_err(|e| e.to_string())?;
    std::fs::write(&p, s).map_err(|e| e.to_string())
}

/// 判断规则是否是「扩展名规则」（否则按目录路径前缀匹配）。
pub fn is_extension_pattern(pattern: &str) -> bool {
    let p = pattern.trim();
    if p.is_empty() {
        return false;
    }
    if p.contains('/') || p.contains('\\') || p.contains(':') {
        return false;
    }
    let p = p.strip_prefix("*.").unwrap_or(p);
    let p = p.strip_prefix('.').unwrap_or(p);
    !p.is_empty() && p.chars().all(|c| c.is_ascii_alphanumeric() || c == '_' || c == '-')
}

pub fn rule_matches(pattern: &str, target: &str) -> bool {
    let p = pattern.trim().to_lowercase();
    if p.is_empty() {
        return false;
    }
    let t = target.replace('\\', "/").to_lowercase();
    if is_extension_pattern(&p) {
        let ext = p.strip_prefix("*.").unwrap_or(&p);
        let ext = ext.strip_prefix('.').unwrap_or(ext);
        return t.ends_with(&format!(".{ext}"));
    }
    let pref = p.replace('\\', "/");
    let pref = pref.trim_end_matches('/');
    t == pref || t.starts_with(&format!("{pref}/"))
}

/// 对当前任务路径匹配规则。扩展名规则用文件名匹配；目录规则用路径前缀匹配。
pub fn match_rule_for_paths(paths: &[String]) -> Option<(SchemeRule, String)> {
    let data = load();
    if data.rules.is_empty() || paths.is_empty() {
        return None;
    }
    let names = super::schemes::collect_names(paths, true, 600);
    for rule in &data.rules {
        if is_extension_pattern(&rule.pattern) {
            if let Some(n) = names.iter().find(|n| rule_matches(&rule.pattern, n)) {
                return Some((rule.clone(), n.clone()));
            }
        } else if let Some(p) = paths.iter().find(|p| rule_matches(&rule.pattern, p)) {
            return Some((rule.clone(), p.clone()));
        }
    }
    None
}

pub fn add_rule(pattern: &str, src: &str, dst: &str) -> Result<RulesFile, String> {
    let pattern = pattern.trim();
    if pattern.is_empty() {
        return Err("规则匹配不能为空（扩展名如 .srt / *.srt，或目录路径）".into());
    }
    let mut data = load();
    data.rules
        .retain(|r| !(r.pattern.eq_ignore_ascii_case(pattern) && r.src == src && r.dst == dst));
    data.rules.insert(
        0,
        SchemeRule {
            pattern: pattern.to_string(),
            src: src.to_string(),
            dst: dst.to_string(),
        },
    );
    save(&data)?;
    Ok(data)
}

pub fn remove_rule(idx: usize) -> Result<RulesFile, String> {
    let mut data = load();
    if idx < data.rules.len() {
        data.rules.remove(idx);
        save(&data)?;
    }
    Ok(data)
}

pub fn push_recent(src: &str, dst: &str) -> RulesFile {
    let mut data = load();
    data.recent
        .retain(|(s, d)| !(s == src && d == dst));
    data.recent.insert(0, (src.to_string(), dst.to_string()));
    data.recent.truncate(RECENT_MAX);
    let _ = save(&data);
    data
}
