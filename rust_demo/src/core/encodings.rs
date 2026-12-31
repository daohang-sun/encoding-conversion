//! 编码注册表、别名规范化、BOM 探测、语种预期、UTF-16 无 BOM 启发式。

pub const ENCODING_GROUPS: &[(&str, &[&str])] = &[
    ("Unicode", &["utf-8", "utf-8-sig", "utf-16", "utf-16-le", "utf-16-be", "utf-32"]),
    ("简体中文", &["gb18030", "gbk", "gb2312"]),
    ("繁体中文", &["big5", "big5hkscs"]),
    ("日文", &["shift_jis", "cp932", "euc-jp", "iso2022_jp"]),
    ("韩文", &["euc-kr", "cp949"]),
    ("西文", &["cp1252", "latin-1", "cp437", "cp1251", "koi8-r"]),
    ("其他", &["ascii"]),
];

pub const DIALOG_ENCODINGS: &[&str] = &[
    "gbk", "shift_jis", "utf-8", "gb2312", "cp932", "euc-jp",
    "gb18030", "big5", "euc-kr", "latin-1", "cp1252",
];

pub fn candidate_encodings() -> Vec<&'static str> {
    let mut out = Vec::new();
    for (_g, list) in ENCODING_GROUPS {
        out.extend_from_slice(list);
    }
    out
}

fn compact(name: &str) -> String {
    name.trim()
        .to_lowercase()
        .chars()
        .filter(|c| c.is_ascii_lowercase() || c.is_ascii_digit())
        .collect()
}

const ALIAS_GROUPS: &[(&str, &[&str])] = &[
    ("utf-8", &["utf-8", "utf8", "u8", "utf"]),
    ("utf-8-sig", &["utf-8-sig", "utf8sig", "utf-8sig", "utf8bom"]),
    ("utf-16", &["utf-16", "utf16", "utf16auto"]),
    ("utf-16-le", &["utf-16-le", "utf16le", "utf-16le"]),
    ("utf-16-be", &["utf-16-be", "utf16be", "utf-16be"]),
    ("utf-32", &["utf-32", "utf32"]),
    ("utf-32-le", &["utf-32-le", "utf32le"]),
    ("utf-32-be", &["utf-32-be", "utf32be"]),
    ("gb18030", &["gb18030", "gb-18030", "cp54936"]),
    ("gbk", &["gbk", "cp936", "ms936", "windows-936", "936"]),
    ("gb2312", &["gb2312", "gb-2312", "csgb2312", "iso-ir-58", "chinese", "euc-cn"]),
    ("big5", &["big5", "big5-tw", "csbig5", "cp950", "ms950"]),
    ("big5hkscs", &["big5hkscs", "big5-hkscs", "big5_hkscs"]),
    ("shift_jis", &["shift_jis", "shift-jis", "sjis", "csshiftjis", "ms_kanji", "mskanji"]),
    ("cp932", &["cp932", "ms932", "windows-31j", "windows31j"]),
    ("euc-jp", &["euc-jp", "eucjp", "euc_jp", "ujis"]),
    ("iso2022_jp", &["iso2022_jp", "iso2022jp", "iso-2022-jp"]),
    ("euc-kr", &["euc-kr", "euckr", "euc_kr", "korean", "ksc5601", "ks_c_5601-1987"]),
    ("cp949", &["cp949", "ms949", "uhc", "windows-949"]),
    ("cp1252", &["cp1252", "windows-1252", "windows1252"]),
    ("latin-1", &["latin-1", "latin1", "iso-8859-1", "iso8859-1", "l1", "cp819"]),
    ("cp437", &["cp437", "ibm437", "437"]),
    ("cp1251", &["cp1251", "windows-1251", "windows1251"]),
    ("koi8-r", &["koi8-r", "koi8r", "koi8_r"]),
    ("ascii", &["ascii", "us-ascii", "646"]),
];

pub fn normalize(name: &str) -> String {
    if name.is_empty() {
        return String::new();
    }
    let key = compact(name);
    for (canon, aliases) in ALIAS_GROUPS {
        if compact(canon) == key {
            return (*canon).to_string();
        }
        for alias in *aliases {
            if compact(alias) == key {
                return (*canon).to_string();
            }
        }
    }
    name.trim().to_lowercase()
}

fn display_table(codec: &str) -> Option<&'static str> {
    Some(match codec {
        "utf-8" => "UTF-8",
        "utf-8-sig" => "UTF-8 (BOM)",
        "utf-16" => "UTF-16",
        "utf-16-le" => "UTF-16 LE",
        "utf-16-be" => "UTF-16 BE",
        "utf-32" => "UTF-32",
        "utf-32-le" => "UTF-32 LE",
        "utf-32-be" => "UTF-32 BE",
        "gb18030" => "GB18030",
        "gbk" => "GBK",
        "gb2312" => "GB2312",
        "big5" => "Big5",
        "big5hkscs" => "Big5-HKSCS",
        "shift_jis" => "Shift_JIS",
        "cp932" => "CP932",
        "euc-jp" => "EUC-JP",
        "iso2022_jp" => "ISO-2022-JP",
        "euc-kr" => "EUC-KR",
        "cp949" => "CP949",
        "cp1252" => "Windows-1252",
        "latin-1" => "Latin-1",
        "cp437" => "CP437",
        "cp1251" => "Windows-1251",
        "koi8-r" => "KOI8-R",
        "ascii" => "ASCII",
        _ => return None,
    })
}

pub fn display_name(codec: &str) -> String {
    let codec = normalize(codec);
    display_table(&codec)
        .map(|s| s.to_string())
        .unwrap_or_else(|| codec.to_uppercase())
}

#[derive(Clone, Debug)]
pub struct BomInfo {
    pub codec: &'static str,
    pub label: &'static str,
    pub raw: &'static [u8],
    pub endian: &'static str,
}

impl BomInfo {
    pub fn length(&self) -> usize {
        self.raw.len()
    }
    pub fn hex_string(&self) -> String {
        self.raw
            .iter()
            .map(|b| format!("{:02X}", b))
            .collect::<Vec<_>>()
            .join(" ")
    }
}

const BOMS: &[(&[u8], &str, &str, &str)] = &[
    (&[0xFF, 0xFE, 0x00, 0x00], "utf-32", "UTF-32 LE", "le"),
    (&[0x00, 0x00, 0xFE, 0xFF], "utf-32", "UTF-32 BE", "be"),
    (&[0xEF, 0xBB, 0xBF], "utf-8-sig", "UTF-8", ""),
    (&[0xFF, 0xFE], "utf-16", "UTF-16 LE", "le"),
    (&[0xFE, 0xFF], "utf-16", "UTF-16 BE", "be"),
];

pub fn detect_bom(data: &[u8]) -> Option<BomInfo> {
    if data.is_empty() {
        return None;
    }
    for (raw, codec, label, endian) in BOMS {
        if data.starts_with(raw) {
            return Some(BomInfo { codec, label, raw, endian });
        }
    }
    None
}

pub fn expected_scripts(codec: &str) -> Vec<&'static str> {
    match normalize(codec).as_str() {
        "gb18030" | "gbk" | "gb2312" | "big5" | "big5hkscs" => vec!["han"],
        "shift_jis" | "cp932" | "euc-jp" | "iso2022_jp" => vec!["kana", "han"],
        "euc-kr" | "cp949" => vec!["hangul"],
        "cp1252" | "latin-1" | "cp437" | "ascii" => vec!["latin"],
        "cp1251" | "koi8-r" => vec!["cyrillic"],
        _ => vec![],
    }
}

pub fn guess_utf16_endian(data: &[u8]) -> Option<&'static str> {
    if data.len() < 4 {
        return None;
    }
    let mut sample = &data[..data.len().min(8192)];
    if sample.len() % 2 == 1 {
        sample = &sample[..sample.len() - 1];
    }
    if sample.is_empty() {
        return None;
    }
    let even: Vec<u8> = sample.iter().step_by(2).copied().collect();
    let odd: Vec<u8> = sample.iter().skip(1).step_by(2).copied().collect();
    let even_zero = even.iter().filter(|&&b| b == 0).count() as f64 / even.len() as f64;
    let odd_zero = odd.iter().filter(|&&b| b == 0).count() as f64 / odd.len() as f64;
    if odd_zero >= 0.6 && even_zero < 0.05 && (odd_zero - even_zero) >= 0.4 {
        return Some("utf-16-le");
    }
    if even_zero >= 0.6 && odd_zero < 0.05 && (even_zero - odd_zero) >= 0.4 {
        return Some("utf-16-be");
    }
    None
}

pub fn is_candidate(codec: &str) -> bool {
    let n = normalize(codec);
    candidate_encodings().contains(&n.as_str())
}
