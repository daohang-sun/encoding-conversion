//! 自动检测与自动修复：
//! - 文件名乱码：基于 `schemes::rank_schemes` 的候选方案给出置信度判定（Confident / Suggested / Ambiguous / NoIssue）；
//! - 文本内容乱码：检测"双重编码"（文件内容被错误转码过一次）并给出可还原的修复文本；
//! - 目录监控时判断单个文件名是否疑似乱码。

use super::codec;
use super::encodings::{display_name, normalize};
use super::probe;
use super::renamer;
use super::schemes::{self, Scheme};

pub const NAME_SCORE_CONFIDENT: f64 = 70.0;
/// 领跑分差阈值（与不同编码家族的方案比较；实测样例领先约 9 分，取 8）
pub const NAME_GAP_CONFIDENT: f64 = 8.0;
/// 与第二名分差低于该值时视为「候选接近」，不给自动操作入口
pub const NAME_GAP_MIN_ACTION: f64 = 3.0;
pub const NAME_COVERAGE_CONFIDENT: f64 = 0.45;
pub const NAME_PLAUSIBILITY_CONFIDENT: f64 = 0.6;
pub const NAME_SCORE_MIN: f64 = 55.0;

/// 文本质量采样上限（字符数）。
const QUALITY_SAMPLE_CHARS: usize = 24_000;

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum AutoFixLevel {
    /// 高置信度：可直接采用推荐方案
    Confident,
    /// 中等置信度：建议人工确认
    Suggested,
    /// 候选接近 / 评分偏低：需人工选择
    Ambiguous,
    /// 未发现乱码
    NoIssue,
}

impl AutoFixLevel {
    pub fn label(self) -> &'static str {
        match self {
            AutoFixLevel::Confident => "高置信度",
            AutoFixLevel::Suggested => "建议确认",
            AutoFixLevel::Ambiguous => "需人工选择",
            AutoFixLevel::NoIssue => "未检测到乱码",
        }
    }
}

#[derive(Clone, Debug)]
pub struct NameAutoFix {
    pub level: AutoFixLevel,
    pub scheme: Option<Scheme>,
    pub gap: f64,
    pub convertible_ratio: f64,
    pub reasons: Vec<String>,
}

impl NameAutoFix {
    pub fn has_action(&self) -> bool {
        matches!(self.level, AutoFixLevel::Confident | AutoFixLevel::Suggested) && self.scheme.is_some()
    }
}

/// 编码家族：用于合并等价编码（gbk/gb18030、shift_jis/cp932 等），避免它们互相拉低领跑分差。
fn codec_family(codec: &str) -> &'static str {
    match normalize(codec).as_str() {
        "gbk" | "gb18030" | "gb2312" => "gb",
        "shift_jis" | "cp932" => "sjis",
        "big5" | "big5hkscs" => "big5",
        "euc-kr" | "cp949" => "kr",
        "euc-jp" | "iso2022_jp" => "jp",
        "latin-1" | "cp1252" | "cp437" => "single",
        _ => "other",
    }
}

/// 由文件名方案打分结果给出自动检测结论。
pub fn decide_name_autofix(schemes: &[Scheme]) -> NameAutoFix {
    let Some(top) = schemes.first() else {
        return NameAutoFix {
            level: AutoFixLevel::NoIssue,
            scheme: None,
            gap: 0.0,
            convertible_ratio: 0.0,
            reasons: vec!["未识别出候选编码方案".into()],
        };
    };
    // 领跑分差只与「不同家族」的方案比较（gbk 与 gb18030、shift_jis 与 cp932 视为同一方案）
    let top_src = codec_family(&top.src);
    let top_dst = codec_family(&top.dst);
    let second = schemes
        .iter()
        .skip(1)
        .find(|s| codec_family(&s.src) != top_src || codec_family(&s.dst) != top_dst)
        .map(|s| s.score)
        .unwrap_or(0.0);
    let gap = (top.score - second).max(0.0);
    let ratio = if top.total > 0 {
        top.convertible as f64 / top.total as f64
    } else {
        0.0
    };
    if top.score < NAME_SCORE_MIN {
        return NameAutoFix {
            level: AutoFixLevel::Ambiguous,
            scheme: Some(top.clone()),
            gap,
            convertible_ratio: ratio,
            reasons: vec![format!("最高评分仅 {:.1}，不足以判定存在乱码", top.score)],
        };
    }
    // 与第二名几乎打平（如单个文件名同时可被转成韩文/日文假名等）：视为歧义，不提供「一键修复」
    if schemes.len() > 1 && gap < NAME_GAP_MIN_ACTION {
        return NameAutoFix {
            level: AutoFixLevel::Ambiguous,
            scheme: Some(top.clone()),
            gap,
            convertible_ratio: ratio,
            reasons: vec![format!(
                "前两名评分接近（分差仅 {:.1}），无法确定正确方案，请人工选择",
                gap
            )],
        };
    }
    let mut confident = true;
    let mut reasons: Vec<String> = Vec::new();
    if top.score < NAME_SCORE_CONFIDENT {
        confident = false;
        reasons.push(format!("评分 {:.1} 低于 {:.0}", top.score, NAME_SCORE_CONFIDENT));
    }
    if schemes.len() > 1 && gap < NAME_GAP_CONFIDENT {
        confident = false;
        reasons.push(format!("领先第二名仅 {:.1} 分（需 ≥ {:.0}）", gap, NAME_GAP_CONFIDENT));
    }
    if ratio < NAME_COVERAGE_CONFIDENT {
        confident = false;
        reasons.push(format!(
            "可转换覆盖 {}/{}（需 ≥ {:.0}%）",
            top.convertible,
            top.total,
            NAME_COVERAGE_CONFIDENT * 100.0
        ));
    }
    if top.plausibility < NAME_PLAUSIBILITY_CONFIDENT {
        confident = false;
        reasons.push(format!("转换后可读性 {:.0}% 偏低", top.plausibility * 100.0));
    }
    if confident {
        reasons.push("各项指标达到高置信度阈值".into());
        NameAutoFix {
            level: AutoFixLevel::Confident,
            scheme: Some(top.clone()),
            gap,
            convertible_ratio: ratio,
            reasons,
        }
    } else {
        NameAutoFix {
            level: AutoFixLevel::Suggested,
            scheme: Some(top.clone()),
            gap,
            convertible_ratio: ratio,
            reasons,
        }
    }
}

/// 目录监控用：单个文件名是否疑似乱码。
/// 判定：含非 ASCII 字符，且存在某个编码方案能把名字转得明显更可读（可读性提升 ≥ 0.06）。
pub fn looks_like_mojibake_name(name: &str) -> bool {
    let trimmed = name.trim();
    if trimmed.is_empty() || !trimmed.chars().any(|c| !c.is_ascii()) {
        return false;
    }
    let bad = trimmed.chars().any(|c| {
        let o = c as u32;
        o == 0xFFFD || (0xE000..=0xF8FF).contains(&o) || o < 0x20 || (0x80..=0x9F).contains(&o)
    });
    if bad {
        return true;
    }
    let base = schemes::name_quality(trimmed);
    if base >= 0.98 {
        return false;
    }
    for src in schemes::SRC_CODECS {
        for dst in schemes::DST_CODECS {
            if normalize(src) == normalize(dst) {
                continue;
            }
            if let Ok(new_name) = renamer::convert_name(trimmed, src, dst) {
                if new_name != trimmed
                    && renamer::validate_new_name(&new_name).is_ok()
                    && schemes::name_quality(&new_name) >= base + 0.06
                {
                    return true;
                }
            }
        }
    }
    false
}

// ------------------------------------------------------------------ 文本乱码修复

/// 文本"双重编码"修复建议。
#[derive(Clone, Debug)]
pub struct TextFix {
    /// 把当前解码文本重新取字节时使用的编码（中间编码）
    pub mid_codec: String,
    /// 重新解码字节时使用的目标编码
    pub target_codec: String,
    pub description: String,
    /// 修复后的文本（与传入文本等长范围：传入全文则得到修复后的全文）
    pub text: String,
    pub quality_before: f64,
    pub quality_after: f64,
}

impl TextFix {
    pub fn target_display(&self) -> String {
        display_name(&self.target_codec)
    }
}

/// 可尝试的中间编码：把当前文本按这些编码重新编码回字节。
const TEXT_MID_CODECS: &[&str] = &[
    "gbk", "gb18030", "latin-1", "cp1252", "shift_jis", "cp932", "big5", "euc-kr", "euc-jp",
];

/// 可尝试的目标编码：把还原出的字节按这些编码严格解码。
const TEXT_TARGET_CODECS: &[&str] = &[
    "utf-8", "gbk", "gb18030", "shift_jis", "cp932", "big5", "euc-kr", "euc-jp", "latin-1",
];

/// 文本质量分（0–1）：常用字符占比 + 可打印字符占比 - 乱码模式 / 替换符 / 异常字符惩罚。
pub fn text_quality(text: &str, codec_name: &str) -> f64 {
    if text.is_empty() {
        return 0.0;
    }
    use unicode_general_category::GeneralCategory as G;
    let chars: Vec<char> = text.chars().filter(|c| !c.is_whitespace()).collect();
    let total = chars.len().max(1);
    let common = probe::common_char_ratio(text, Some(codec_name));
    let printable = chars
        .iter()
        .filter(|&&c| {
            if c == '\u{FFFD}' {
                return false;
            }
            let cat = unicode_general_category::get_general_category(c);
            !matches!(
                cat,
                G::Control | G::Format | G::PrivateUse | G::Unassigned | G::Surrogate
            )
        })
        .count();
    let mut q = 0.7 * common + 0.3 * (printable as f64 / total as f64);
    let hits = probe::find_mojibake(text);
    if !hits.is_empty() {
        q -= (0.25 + 0.04 * hits.len().saturating_sub(1).min(3) as f64).min(0.4);
    }
    let repl = text.chars().filter(|&c| c == '\u{FFFD}').count();
    if repl > 0 {
        q -= (0.18 + repl as f64 / total as f64).min(0.45);
    }
    let anomalies = probe::scan(text);
    if !anomalies.is_empty() {
        let ratio = anomalies.len() as f64 / total as f64;
        q -= (ratio * 3.0).min(0.25);
    }
    q.clamp(0.0, 1.0)
}

/// 对整段文本应用一次「按 mid 编码回字节 → 按 target 严格解码」的修复。
pub fn apply_text_fix(text: &str, mid_codec: &str, target_codec: &str) -> Result<String, String> {
    let bytes = codec::encode(mid_codec, text).map_err(|e| e.reason)?;
    codec::decode_strict(target_codec, &bytes)
        .map_err(|e| format!("解码失败（字节 {}）：{}", e.offset, e.reason))
}

/// 检测文本是否可被自动修复（双重编码还原）。返回最佳修复方案；没有把握时返回 None。
pub fn detect_text_fix(text: &str, current_codec: &str) -> Option<TextFix> {
    if text.is_empty() || !text.chars().any(|c| !c.is_ascii()) {
        return None;
    }
    let sample: String = text.chars().take(QUALITY_SAMPLE_CHARS).collect();
    if sample.is_empty() {
        return None;
    }
    let q_before = text_quality(&sample, current_codec);
    // 已经足够干净就不再尝试，避免对正常文本误判
    if q_before >= 0.9 {
        return None;
    }
    let cur_norm = normalize(current_codec);
    let mut best: Option<(f64, f64, String, String)> = None;
    for &mid in TEXT_MID_CODECS {
        let Ok(bytes) = codec::encode(mid, &sample) else {
            continue;
        };
        if bytes.is_empty() {
            continue;
        }
        for &target in TEXT_TARGET_CODECS {
            if normalize(target) == normalize(mid) {
                continue;
            }
            let Ok(fixed_sample) = codec::decode_strict(target, &bytes) else {
                continue;
            };
            if fixed_sample == sample {
                continue;
            }
            let q_after = text_quality(&fixed_sample, target);
            if q_after < q_before + 0.25 || q_after < 0.6 {
                continue;
            }
            if !probe::find_mojibake(&fixed_sample).is_empty() {
                continue;
            }
            // 额外保险：修复后常用字符占比必须明显高于修复前
            if probe::common_char_ratio(&fixed_sample, Some(target)) < 0.45 {
                continue;
            }
            let score = q_after
                + if normalize(target) == "utf-8" { 0.02 } else { 0.0 }
                + if normalize(mid) == cur_norm { 0.01 } else { 0.0 };
            let better = match &best {
                None => true,
                Some((bs, _, _, _)) => score > *bs + 1e-9,
            };
            if better {
                best = Some((score, q_after, mid.to_string(), target.to_string()));
            }
        }
    }
    let (_, q_after, mid, target) = best?;
    let fixed_full = apply_text_fix(text, &mid, &target).ok()?;
    if fixed_full == text {
        return None;
    }
    let cur_disp = display_name(current_codec);
    let tgt_disp = display_name(&target);
    let mid_disp = display_name(&mid);
    let description = if normalize(&mid) == cur_norm {
        format!("文本像是 {tgt_disp} 被按 {cur_disp} 解读后保存的乱码，可无损还原为 {tgt_disp}")
    } else if normalize(&target) == cur_norm {
        format!("文本像是 {tgt_disp} 被按 {mid_disp} 解读后又以 {cur_disp} 保存的乱码，可还原为 {tgt_disp}")
    } else {
        format!("文本可按 {cur_disp} → {tgt_disp} 还原（中间编码 {mid_disp}）")
    };
    Some(TextFix {
        mid_codec: mid,
        target_codec: target,
        description,
        text: fixed_full,
        quality_before: q_before,
        quality_after: q_after,
    })
}
