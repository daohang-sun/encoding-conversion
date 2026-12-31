//! 多编码解码探测、异常扫描、评分排序（对齐 encoding_tool/core/probe.py）。

use unicode_general_category::{get_general_category, GeneralCategory};

use super::codec;
use super::encodings::{
    detect_bom, display_name, expected_scripts, guess_utf16_endian, normalize,
};
use super::textio::decode_text;

pub const ANALYSIS_SAMPLE_CHARS: usize = 32768;
pub const PROBE_TEXT_LIMIT: usize = 200_000;

#[derive(Clone, Debug)]
pub struct Anomaly {
    pub start: usize,
    pub end: usize,
    pub line: usize,
    pub kind: String,
    pub severity: u8,
    pub sample: String,
}

#[derive(Clone, Debug)]
pub struct ProbeResult {
    pub codec: String,
    pub display_name: String,
    pub strict_ok: bool,
    pub error_offset: Option<usize>,
    pub error_reason: Option<String>,
    pub text: String,
    pub decoded_ratio: f64,
    pub anomalies: Vec<Anomaly>,
    pub counts: std::collections::BTreeMap<String, i64>,
    pub script_ratio: std::collections::BTreeMap<String, f64>,
    pub mojibake_hits: Vec<String>,
    pub score: f64,
    pub plausibility: f64,
    pub head_preview: String,
    pub text_truncated: bool,
}

pub const MOJIBAKE_PATTERNS: &[&str] = &[
    "锟斤拷", "锘", "烫烫烫", "屯屯屯", "Ã©", "Ã¨", "Ã¢", "â€™", "â€œ", "â€",
    "ï¿½", "???", "Â ",
];

const INVISIBLE_CODEPOINTS: &[u32] = &[
    0x00AD, 0x200B, 0x200C, 0x200D, 0x200E, 0x200F, 0x202A, 0x202B, 0x202C,
    0x202D, 0x202E, 0x2060, 0x2061, 0x2062, 0x2063, 0x2064, 0xFEFF,
];

pub const COUNT_KEYS: &[&str] = &[
    "replacement", "surrogate", "control", "c1", "pua", "unassigned", "invisible", "mojibake",
];

pub const SCRIPT_KEYS: &[&str] = &["han", "kana", "hangul", "cyrillic", "latin", "ascii", "other"];

const COMMON_HAN: &str = "的一是不了在人有我他这中大来上国个到说们为子和你地出道也时年得就那要下以生会\
自着去之过家学对可她里后小么心多天而能好都然没日于起还发成事只作当想看文无开\
手十用主行方又如前所本见经头面公同三已老从动两长知民样现分将外但身些与高意进\
把法此实回二理美点月明其种声全工己话儿者向情部正名定女问力机给等几很业最间新\
什打便位因重被走电四第门相次东政海口使教西再平真听世气信北少关并内加化由却代\
军产入先山五太水万市眼体别处总才场师书比住员九笑性通目华报立马命张活难神数件\
安表原车白应路期叫死常提感金何更反合放做系计或司利受光王果亲界及今京务制解各\
任至清物台象记边共风战干接它许八特觉望直服毛林题建南度统色字请交爱让认算论百\
吃义科怎元社术结六功指思非流每青管夫连远资队跟带花快条院变联言权往展该领传近\
留红治决周保达办运武半候七必城父强步完革深区即求品士转量空甚众技轻程告江语英\
基派满式李息写呢识极令黄德收脸钱党倒未持取设始版双历越史商千片容研像找友孩站\
广改议形委早房音火际则首单据导影失拿网香似斯专石若兵弟谁校读志飞观争究包组造\
落视济喜离虽坏兴切团繁體測試日本語漢字";

const COMMON_HANGUL: &str = "한국어테스트가나다라마바사아자차카타파하고너도로모보소오조초코토포호\
구누두루무부수우주추쿠투푸후그느드르므브스으즈츠크트프흐기니디리미비시이지치키티피히\
안녕하세요감사합니다사람시간일년오늘내일어디누구무엇왜어떻게좋다많다작다크다";

const COMMON_CYRILLIC: &str = "абвгдеёжзийклмнопрстуфхцчшщъыьэюяАБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ";

fn is_common_han(ch: char) -> bool {
    COMMON_HAN.contains(ch)
}
fn is_common_hangul(ch: char) -> bool {
    COMMON_HANGUL.contains(ch)
}
fn is_common_cyrillic(ch: char) -> bool {
    COMMON_CYRILLIC.contains(ch)
}

fn is_common_ascii(ch: char) -> bool {
    if ch.is_ascii() {
        return ch.is_ascii_alphanumeric() || "_{}[]();=<>+-*/.,:'\"#!".contains(ch);
    }
    false
}

fn is_kana(ch: char) -> bool {
    let c = ch as u32;
    (0x3040..=0x309F).contains(&c) || (0x30A0..=0x30FF).contains(&c)
}

fn is_common_char(ch: char, with_cyr: bool) -> bool {
    if is_common_ascii(ch) || is_kana(ch) {
        return true;
    }
    if ch.is_ascii() {
        return false;
    }
    is_common_han(ch) || is_common_hangul(ch) || (with_cyr && is_common_cyrillic(ch))
}

pub fn find_mojibake(text: &str) -> Vec<String> {
    let mut hits = Vec::new();
    for &pattern in MOJIBAKE_PATTERNS {
        if pattern == "???" {
            let bytes = text.as_bytes();
            let mut run = 0;
            let mut found = false;
            for &b in bytes {
                if b == b'?' {
                    run += 1;
                    if run >= 3 {
                        found = true;
                        break;
                    }
                } else {
                    run = 0;
                }
            }
            if found {
                hits.push(pattern.to_string());
            }
        } else if text.contains(pattern) {
            hits.push(pattern.to_string());
        }
    }
    if has_utf8_as_latin1(text) {
        hits.push("utf8-as-latin1".to_string());
    }
    hits
}

fn has_utf8_as_latin1(text: &str) -> bool {
    let chars: Vec<char> = text.chars().collect();
    for w in chars.windows(2) {
        let a = w[0] as u32;
        let b = w[1] as u32;
        if (0xC2..=0xF4).contains(&a) && (0x80..=0xBF).contains(&b) {
            return true;
        }
    }
    false
}

fn char_kind(ch: char) -> Option<&'static str> {
    let o = ch as u32;
    if o == 0xFFFD {
        return Some("replacement");
    }
    if (0xD800..=0xDFFF).contains(&o) {
        return Some("surrogate");
    }
    if (o < 0x20 && ch != '\t' && ch != '\n' && ch != '\r') || o == 0x7F {
        return Some("control");
    }
    if (0x80..=0x9F).contains(&o) {
        return Some("c1");
    }
    if (0xE000..=0xF8FF).contains(&o) {
        return Some("pua");
    }
    if INVISIBLE_CODEPOINTS.contains(&o) {
        return Some("invisible");
    }
    if get_general_category(ch) == GeneralCategory::Unassigned {
        return Some("unassigned");
    }
    None
}

fn severity(kind: &str) -> u8 {
    match kind {
        "replacement" | "surrogate" | "control" | "mojibake" => 3,
        "c1" | "pua" | "unassigned" => 2,
        _ => 1,
    }
}

fn slice_chars(text: &str, start: usize, end: usize) -> String {
    text.chars().skip(start).take(end.saturating_sub(start)).collect()
}

fn line_of(text: &str, char_pos: usize) -> usize {
    text.chars().take(char_pos).filter(|&c| c == '\n').count() + 1
}

/// 扫描文本中的异常字符与乱码特征串，按位置排序返回。
pub fn scan(text: &str) -> Vec<Anomaly> {
    if text.is_empty() {
        return Vec::new();
    }
    let mut raw: Vec<(usize, usize, &'static str)> = Vec::new();
    for (idx, ch) in text.chars().enumerate() {
        if let Some(k) = char_kind(ch) {
            raw.push((idx, idx + 1, k));
        }
    }
    // 合并相邻同类
    let mut merged: Vec<(usize, usize, &'static str)> = Vec::new();
    for (start, end, kind) in raw {
        if let Some(last) = merged.last_mut() {
            if last.1 == start && last.2 == kind {
                last.1 = end;
                continue;
            }
        }
        merged.push((start, end, kind));
    }
    let mut anomalies = Vec::new();
    for (start, end, kind) in merged {
        anomalies.push(Anomaly {
            start,
            end,
            line: line_of(text, start),
            kind: kind.to_string(),
            severity: severity(kind),
            sample: slice_chars(text, start, (start + 40).min(end)),
        });
    }
    // 乱码特征串
    let chars: Vec<char> = text.chars().collect();
    let mut spans: Vec<(usize, usize, &'static str)> = Vec::new();
    for &pattern in MOJIBAKE_PATTERNS {
        let pc: Vec<char> = pattern.chars().collect();
        if pattern == "???" {
            let mut i = 0;
            while i < chars.len() {
                if chars[i] == '?' {
                    let s = i;
                    while i < chars.len() && chars[i] == '?' {
                        i += 1;
                    }
                    if i - s >= 3 {
                        spans.push((s, i, pattern));
                    }
                } else {
                    i += 1;
                }
            }
        } else if pc.is_empty() {
            continue;
        } else {
            let mut i = 0;
            while i + pc.len() <= chars.len() {
                if chars[i..i + pc.len()] == pc[..] {
                    spans.push((i, i + pc.len(), pattern));
                    i += pc.len();
                } else {
                    i += 1;
                }
            }
        }
    }
    spans.sort_by_key(|s| (s.0, s.1));
    for (start, end, _p) in spans {
        anomalies.push(Anomaly {
            start,
            end,
            line: line_of(text, start),
            kind: "mojibake".to_string(),
            severity: 3,
            sample: slice_chars(text, start, (start + 40).min(end)),
        });
    }
    anomalies.sort_by_key(|a| (a.start, a.end));
    anomalies
}

pub fn anomaly_counts(anomalies: &[Anomaly]) -> std::collections::BTreeMap<String, i64> {
    let mut counts = std::collections::BTreeMap::new();
    for k in COUNT_KEYS {
        counts.insert((*k).to_string(), 0i64);
    }
    for a in anomalies {
        let add = if a.kind == "mojibake" { 1 } else { (a.end - a.start) as i64 };
        *counts.entry(a.kind.clone()).or_insert(0) += add;
    }
    counts
}

pub fn compute_script_ratio(text: &str) -> std::collections::BTreeMap<String, f64> {
    let mut out = std::collections::BTreeMap::new();
    for k in SCRIPT_KEYS {
        out.insert((*k).to_string(), 0.0);
    }
    if text.is_empty() {
        return out;
    }
    let non_ws = text.chars().filter(|c| !c.is_whitespace()).count();
    if non_ws == 0 {
        return out;
    }
    let (mut han, mut kana, mut hangul, mut cyr, mut latin, mut ascii) = (0usize, 0, 0, 0, 0, 0);
    for ch in text.chars() {
        let c = ch as u32;
        if (0x3400..=0x4DBF).contains(&c) || (0x4E00..=0x9FFF).contains(&c)
            || (0xF900..=0xFAFF).contains(&c) || (0x20000..=0x2EBEF).contains(&c)
        {
            han += 1;
        }
        if (0x3040..=0x30FF).contains(&c) || (0x31F0..=0x31FF).contains(&c) || (0xFF66..=0xFF9F).contains(&c) {
            kana += 1;
        }
        if (0x1100..=0x11FF).contains(&c) || (0x3130..=0x318F).contains(&c) || (0xAC00..=0xD7AF).contains(&c) {
            hangul += 1;
        }
        if (0x0400..=0x04FF).contains(&c) || (0x0500..=0x052F).contains(&c) || (0x2DE0..=0x2DFF).contains(&c) {
            cyr += 1;
        }
        if ch.is_ascii_alphabetic() || (0x00C0..=0x024F).contains(&c) || (0x1E00..=0x1EFF).contains(&c) {
            latin += 1;
        }
        if ch.is_ascii() {
            ascii += 1;
        }
    }
    let denom = non_ws.max(1) as f64;
    let other = non_ws.saturating_sub(han + kana + hangul + cyr + latin);
    out.insert("han".into(), han as f64 / denom);
    out.insert("kana".into(), kana as f64 / denom);
    out.insert("hangul".into(), hangul as f64 / denom);
    out.insert("cyrillic".into(), cyr as f64 / denom);
    out.insert("latin".into(), latin as f64 / denom);
    out.insert("ascii".into(), (ascii as f64 / denom).min(1.0));
    out.insert("other".into(), other as f64 / denom);
    out
}

pub fn common_char_ratio(text: &str, codec: Option<&str>) -> f64 {
    if text.is_empty() {
        return 0.0;
    }
    let total = text.chars().filter(|c| !c.is_whitespace()).count();
    if total == 0 {
        return 0.0;
    }
    let with_cyr = codec.map(|c| expected_scripts(c).contains(&"cyrillic")).unwrap_or(false);
    let common = text.chars().filter(|&c| !c.is_whitespace() && is_common_char(c, with_cyr)).count();
    (common as f64 / total as f64).min(1.0)
}

fn broader_latin(ch: char) -> bool {
    let c = ch as u32;
    ch.is_ascii_alphabetic() || (0x00C0..=0x024F).contains(&c) || (0x1E00..=0x1EFF).contains(&c)
}

pub fn non_ascii_plausibility(text: &str, codec: Option<&str>) -> f64 {
    if text.is_empty() {
        return 1.0;
    }
    let non_ascii: Vec<char> = text.chars().filter(|&c| !c.is_ascii()).collect();
    if non_ascii.is_empty() {
        return 1.0;
    }
    let scripts = codec.map(expected_scripts).unwrap_or_default();
    let hit = if scripts.contains(&"cyrillic") {
        non_ascii.iter().filter(|&&c| is_common_char(c, true)).count()
    } else if scripts.contains(&"latin") {
        non_ascii.iter().filter(|&&c| broader_latin(c)).count()
    } else {
        non_ascii.iter().filter(|&&c| is_common_char(c, false)).count()
    };
    (hit as f64 / non_ascii.len() as f64).min(1.0)
}

pub fn cyrillic_purity(text: &str) -> f64 {
    if text.is_empty() {
        return 1.0;
    }
    let non_ascii: Vec<char> = text.chars().filter(|&c| !c.is_ascii()).collect();
    if non_ascii.is_empty() {
        return 1.0;
    }
    let hit = non_ascii.iter().filter(|&&c| is_common_char(c, true)).count();
    (hit as f64 / non_ascii.len() as f64).min(1.0)
}

pub fn binary_check(data: &[u8]) -> bool {
    if data.is_empty() {
        return false;
    }
    if detect_bom(data).is_some() || guess_utf16_endian(data).is_some() {
        return false;
    }
    let sample = &data[..data.len().min(65536)];
    let len = sample.len() as f64;
    let nul_ratio = sample.iter().filter(|&&b| b == 0).count() as f64 / len;
    if nul_ratio > 0.01 {
        return true;
    }
    let controls = sample.iter().filter(|&&b| b < 32 && b != 9 && b != 10 && b != 13).count();
    if controls as f64 / len > 0.30 {
        return true;
    }
    if let Ok(text) = std::str::from_utf8(data) {
        let head: String = text.chars().take(4096).collect();
        if head.chars().any(|c| (c as u32) < 32 && c != '\t' && c != '\n' && c != '\r') {
            return true;
        }
        return false;
    }
    controls as f64 / len > 0.05
}

const SOURCE_EXTENSIONS: &[&str] = &[
    ".py", ".pyw", ".c", ".h", ".cpp", ".hpp", ".cc", ".js", ".ts", ".jsx", ".tsx", ".java",
    ".go", ".rs", ".cs", ".php", ".rb", ".sh", ".bash", ".bat", ".cmd", ".ps1", ".json", ".xml",
    ".html", ".htm", ".css", ".scss", ".ini", ".cfg", ".toml", ".yaml", ".yml", ".sql", ".md",
    ".mk", ".cmake", ".lua",
];

pub fn is_source_file(filename: &str, text_head: &str) -> bool {
    let lower = filename.to_lowercase();
    if let Some(ext) = std::path::Path::new(&lower).extension().and_then(|e| e.to_str()) {
        if SOURCE_EXTENSIONS.contains(&format!(".{ext}").as_str()) {
            return true;
        }
    }
    let head: String = text_head.trim_start_matches('\u{FEFF}').trim_start_matches([' ', '\t', '\r', '\n']).chars().take(200).collect();
    const MARKERS: &[&str] = &[
        "#!", "def ", "import ", "from ", "class ", "#include", "<?php", "function ", "package ",
        "using ", "public ",
    ];
    MARKERS.iter().any(|m| head.starts_with(m))
}

pub fn ascii_struct_ratio(text: &str) -> f64 {
    if text.is_empty() {
        return 0.0;
    }
    let non_ascii = text.chars().filter(|c| !c.is_ascii()).count();
    let total = text.chars().count();
    (1.0 - non_ascii as f64 / total as f64).max(0.0)
}

pub fn word_struct_ratio(text: &str) -> f64 {
    if text.is_empty() {
        return 0.0;
    }
    let total = text.chars().count();
    let hits = text.chars().filter(|c| " ,.-!?;:()".contains(*c)).count();
    hits as f64 / total as f64
}

pub struct ScoreInput<'a> {
    pub codec: &'a str,
    pub strict_ok: bool,
    pub counts: &'a std::collections::BTreeMap<String, i64>,
    pub text_len: usize,
    pub script_ratio: &'a std::collections::BTreeMap<String, f64>,
    pub mojibake_hits: &'a [String],
    pub is_source: bool,
    pub ascii_ratio: f64,
    pub has_bom: bool,
    pub decoded_ratio: f64,
    pub error_at_tail: bool,
    pub word_struct_ratio: f64,
    pub plausibility: f64,
    pub non_ascii_plausibility: f64,
    pub cyrillic_purity: f64,
}

pub fn compute_score(i: &ScoreInput) -> f64 {
    let codec = normalize(i.codec);
    let denom = i.text_len.max(1) as f64;
    let mut score = 100.0f64;
    let count = |k: &str| *i.counts.get(k).unwrap_or(&0) as f64;
    if !i.strict_ok {
        score -= 40.0;
        if codec == "utf-8" || codec == "utf-8-sig" {
            let ratio = i.decoded_ratio.clamp(0.0, 1.0);
            if i.error_at_tail {
                score += (70.0 * ratio).min(55.0);
            } else {
                score += (25.0 * ratio).min(15.0);
            }
        }
    }
    score -= (100.0 * count("replacement") / denom).min(40.0);
    score -= (100.0 * count("control") / denom).min(30.0);
    score -= (100.0 * count("c1") / denom).min(20.0);
    score -= (100.0 * count("pua") / denom).min(30.0);
    score -= (100.0 * count("unassigned") / denom).min(20.0);
    score -= (15.0 * i.mojibake_hits.len() as f64).min(25.0);
    score -= (10.0 * count("invisible")).min(15.0);
    let exp = expected_scripts(&codec);
    if !exp.is_empty() {
        let hit: f64 = exp.iter().map(|s| i.script_ratio.get(*s).copied().unwrap_or(0.0)).sum();
        score += if hit >= 0.05 { 10.0 } else { -15.0 };
        if exp.contains(&"cyrillic") {
            if i.word_struct_ratio < 0.01 {
                score -= 35.0;
            } else if i.word_struct_ratio < 0.05 {
                score -= 15.0;
            }
            if i.cyrillic_purity < 0.75 {
                score -= (100.0 * (0.75 - i.cyrillic_purity)).min(35.0);
            }
        }
    }
    if codec == "latin-1" || codec == "cp437" {
        score -= 20.0;
    }
    if i.plausibility < 0.5 {
        score -= (60.0 * (0.5 - i.plausibility)).min(20.0);
    }
    if i.non_ascii_plausibility < 0.2 {
        score -= (100.0 * (0.2 - i.non_ascii_plausibility)).min(20.0);
    }
    if i.is_source && i.ascii_ratio >= 0.3 {
        score += 10.0;
    }
    if codec == "utf-8-sig" && !i.has_bom {
        score -= 15.0;
    }
    if codec == "utf-16" && !i.has_bom {
        score -= 2.0;
    }
    if i.mojibake_hits.iter().any(|h| h == "utf8-as-latin1") {
        score -= 30.0;
    }
    score.clamp(0.0, 100.0)
}

fn decode_strict_auto(data: &[u8], codec: &str, bom_codec: Option<&str>) -> Result<String, (usize, String)> {
    if data.is_empty() {
        return Ok(String::new());
    }
    match codec {
        "utf-16" => {
            if bom_codec == Some("utf-16") {
                codec::decode_strict("utf-16", data).map_err(|e| (e.offset, e.reason))
            } else {
                match guess_utf16_endian(data) {
                    Some(endian) => codec::decode_strict(endian, data).map_err(|e| (e.offset, e.reason)),
                    None => Err((0, "缺少 BOM 或无法判定 UTF-16 字节序".into())),
                }
            }
        }
        "utf-32" => {
            if bom_codec == Some("utf-32") {
                codec::decode_strict("utf-32", data).map_err(|e| (e.offset, e.reason))
            } else {
                let sample = &data[..data.len().min(8192)];
                if sample.len() >= 8 {
                    let zeros = |off: usize| {
                        let vals: Vec<u8> = sample.iter().skip(off).step_by(4).copied().collect();
                        !vals.is_empty() && vals.iter().filter(|&&b| b == 0).count() as f64 / vals.len() as f64 > 0.6
                    };
                    if zeros(1) && zeros(2) && zeros(3) {
                        return codec::decode_strict("utf-32-le", data).map_err(|e| (e.offset, e.reason));
                    }
                    if zeros(0) && zeros(1) && zeros(2) {
                        return codec::decode_strict("utf-32-be", data).map_err(|e| (e.offset, e.reason));
                    }
                }
                Err((0, "缺少 BOM 或无法判定 UTF-32 字节序".into()))
            }
        }
        _ => codec::decode_strict(codec, data).map_err(|e| (e.offset, e.reason)),
    }
}

pub fn decode_one(
    data: &[u8],
    codec_in: &str,
    filename: &str,
    analysis_limit: usize,
    text_limit: Option<usize>,
) -> ProbeResult {
    let codec = normalize(codec_in);
    let bom = detect_bom(data);
    let bom_codec: Option<&str> = bom.as_ref().map(|b| b.codec);
    let has_bom = bom.is_some();

    let (strict_res, strict_ok, error_offset, error_reason) = match decode_strict_auto(data, &codec, bom_codec) {
        Ok(s) => (s, true, None, None),
        Err((off, reason)) => (String::new(), false, Some(off), Some(reason)),
    };
    let text = if strict_ok {
        strict_res
    } else {
        decode_text(data, &codec, "replace").unwrap_or_default()
    };

    let decoded_ratio = if strict_ok {
        1.0
    } else if data.is_empty() {
        1.0
    } else if let Some(off) = error_offset {
        (off as f64 / data.len() as f64).clamp(0.0, 1.0)
    } else {
        0.0
    };
    let error_at_tail = if !strict_ok {
        match error_offset {
            Some(off) if !data.is_empty() => data.len().saturating_sub(off) <= 8,
            _ => true,
        }
    } else {
        true
    };

    let analysis_text: String = if analysis_limit > 0 && text.chars().count() > analysis_limit {
        text.chars().take(analysis_limit).collect()
    } else {
        text.clone()
    };
    let anomalies = scan(&analysis_text);
    let counts = anomaly_counts(&anomalies);
    let mojibake_hits = find_mojibake(&analysis_text);
    let script_ratio = compute_script_ratio(&analysis_text);
    let head_text: String = text.chars().take(2048).collect();
    let source = is_source_file(filename, &head_text);
    let ascii_ratio = ascii_struct_ratio(&analysis_text);
    let word_struct = word_struct_ratio(&analysis_text);
    let plausibility = common_char_ratio(&analysis_text, Some(&codec));
    let na_plaus = non_ascii_plausibility(&analysis_text, Some(&codec));
    let cyr_purity = cyrillic_purity(&analysis_text);
    let text_len = analysis_text.chars().count();
    let score = compute_score(&ScoreInput {
        codec: &codec,
        strict_ok,
        counts: &counts,
        text_len,
        script_ratio: &script_ratio,
        mojibake_hits: &mojibake_hits,
        is_source: source,
        ascii_ratio,
        has_bom,
        decoded_ratio,
        error_at_tail,
        word_struct_ratio: word_struct,
        plausibility,
        non_ascii_plausibility: na_plaus,
        cyrillic_purity: cyr_purity,
    });

    let first_line: String = text.split('\n').next().unwrap_or("").trim_end_matches('\r').to_string();
    let head_preview: String = first_line.chars().take(80).collect();

    let (stored_text, text_truncated) = match text_limit {
        Some(limit) if limit > 0 && text.chars().count() > limit => {
            (text.chars().take(limit).collect::<String>(), true)
        }
        _ => (text, false),
    };

    ProbeResult {
        codec: codec.clone(),
        display_name: display_name(&codec),
        strict_ok,
        error_offset,
        error_reason,
        text: stored_text,
        decoded_ratio,
        anomalies,
        counts,
        script_ratio,
        mojibake_hits,
        score,
        plausibility,
        head_preview,
        text_truncated,
    }
}

pub fn probe_all(
    data: &[u8],
    codecs: Option<&[String]>,
    filename: &str,
    text_limit: Option<usize>,
) -> Vec<ProbeResult> {
    let candidates: Vec<String> = codecs
        .map(|c| c.iter().map(|s| normalize(s)).collect())
        .unwrap_or_else(|| super::encodings::candidate_encodings().iter().map(|s| s.to_string()).collect());
    let pref_list: Vec<String> = super::encodings::candidate_encodings().iter().map(|s| s.to_string()).collect();
    let sample_limit = if binary_check(data) { 4096 } else { ANALYSIS_SAMPLE_CHARS };
    let mut scored: Vec<ProbeResult> = Vec::new();
    for (idx, codec) in candidates.iter().enumerate() {
        let mut r = decode_one(data, codec, filename, sample_limit, text_limit);
        // 排序优先级放到独立数组更简单：见下
        let _ = idx;
        r.text_truncated = r.text_truncated;
        scored.push(r);
    }
    scored.sort_by(|a, b| {
        let pa = pref_list.iter().position(|c| c == &a.codec).unwrap_or(1000);
        let pb = pref_list.iter().position(|c| c == &b.codec).unwrap_or(1000);
        b.score
            .partial_cmp(&a.score)
            .unwrap_or(std::cmp::Ordering::Equal)
            .then(b.plausibility.partial_cmp(&a.plausibility).unwrap_or(std::cmp::Ordering::Equal))
            .then(a.anomalies.len().cmp(&b.anomalies.len()))
            .then(pa.cmp(&pb))
            .then(b.codec.cmp(&a.codec))
    });
    scored
}

pub fn cyrillic_ambiguity(results: &[ProbeResult]) -> Option<String> {
    let koi = results.iter().find(|r| r.codec == "koi8-r")?;
    let cp = results.iter().find(|r| r.codec == "cp1251")?;
    let top = results.first()?.score;
    if koi.score.min(cp.score) < top - 5.0 {
        return None;
    }
    if (koi.score - cp.score).abs() > 5.0 {
        return None;
    }
    Some("提示：KOI8-R 与 CP1251 同为西里尔单字节编码，字符集与词结构特征一致，无法自动区分（当前评分接近）；请对照首行预览人工判别。".to_string())
}
