//! 与 Python codecs 行为对齐的编解码：覆盖原版 23 个候选编码。
//! 多字节编码走 encoding_rs，单字节编码用自带的严格表（与 Python 一致）。

use encoding_rs::{BIG5, EUC_JP, EUC_KR, GB18030, GBK, ISO_2022_JP, SHIFT_JIS, WINDOWS_1251, KOI8_R};

use super::encodings::normalize;

#[derive(Clone, Debug)]
pub struct DecodeErr {
    pub offset: usize,
    pub reason: String,
}

#[derive(Clone, Debug)]
pub struct EncodeErr {
    pub reason: String,
}

const CP1252_HIGH: [Option<char>; 32] = [
    Some('\u{20AC}'), None, Some('\u{201A}'), Some('\u{0192}'),
    Some('\u{201E}'), Some('\u{2026}'), Some('\u{2020}'), Some('\u{2021}'),
    Some('\u{02C6}'), Some('\u{2030}'), Some('\u{0160}'), Some('\u{2039}'),
    Some('\u{0152}'), None, Some('\u{017D}'), None,
    None, Some('\u{2018}'), Some('\u{2019}'), Some('\u{201C}'),
    Some('\u{201D}'), Some('\u{2022}'), Some('\u{2013}'), Some('\u{2014}'),
    Some('\u{02DC}'), Some('\u{2122}'), Some('\u{0161}'), Some('\u{203A}'),
    Some('\u{0153}'), None, Some('\u{017E}'), Some('\u{0178}'),
];

const CP437_HIGH: &str = concat!(
    "ÇüéâäàåçêëèïîìÄÅ",
    "ÉæÆôöòûùÿÖÜ¢£¥₧ƒ",
    "áíóúñÑªº¿⌐¬½¼¡«»",
    "░▒▓│┤╡╢╖╕╣║╗╝╜╛┐",
    "└┴┬├─┼╞╟╚╔╩╦╠═╬╧",
    "╨╤╥╙╘╒╓╫╪┘┌█▄▌▐▀",
    "αßΓπΣσµτΦΘΩδ∞φε∩",
    "≡±≥≤⌠⌡÷≈°∙·√ⁿ²■\u{00A0}"
);

fn cp437_char(b: u8) -> char {
    if b < 0x80 {
        b as char
    } else {
        CP437_HIGH.chars().nth((b - 0x80) as usize).unwrap_or('\u{FFFD}')
    }
}

fn cp1252_char(b: u8) -> Option<char> {
    if b < 0x80 {
        Some(b as char)
    } else if b < 0xA0 {
        CP1252_HIGH[(b - 0x80) as usize]
    } else {
        Some(char::from_u32(b as u32).unwrap())
    }
}

fn single_byte_table(codec: &str) -> Option<fn(u8) -> Option<char>> {
    match codec {
        "latin-1" => Some(|b| Some(b as char)),
        "ascii" => Some(|b| (b < 0x80).then_some(b as char)),
        "cp1252" => Some(cp1252_char),
        "cp437" => Some(|b| Some(cp437_char(b))),
        _ => None,
    }
}

fn encoding_for(codec: &str) -> Option<&'static encoding_rs::Encoding> {
    Some(match codec {
        "gb18030" => GB18030,
        "gbk" | "gb2312" => GBK,
        "big5" | "big5hkscs" => BIG5,
        "shift_jis" | "cp932" => SHIFT_JIS,
        "euc-jp" => EUC_JP,
        "iso2022_jp" => ISO_2022_JP,
        "euc-kr" | "cp949" => EUC_KR,
        "cp1251" => WINDOWS_1251,
        "koi8-r" => KOI8_R,
        _ => return None,
    })
}

/// 把字符串按指定编码严格编码。失败时返回 Python 风格原因。
pub fn encode(codec: &str, text: &str) -> Result<Vec<u8>, EncodeErr> {
    let codec = normalize(codec);
    match codec.as_str() {
        "utf-8" => Ok(text.as_bytes().to_vec()),
        "utf-8-sig" => {
            let mut out = vec![0xEF, 0xBB, 0xBF];
            out.extend_from_slice(text.as_bytes());
            Ok(out)
        }
        "utf-16" => {
            let mut out = vec![0xFF, 0xFE];
            for u in text.encode_utf16() {
                out.extend_from_slice(&u.to_le_bytes());
            }
            Ok(out)
        }
        "utf-16-le" | "utf-16-be" => {
            let le = codec == "utf-16-le";
            let mut out = Vec::with_capacity(text.len() * 2);
            for u in text.encode_utf16() {
                out.extend_from_slice(&if le { u.to_le_bytes() } else { u.to_be_bytes() });
            }
            Ok(out)
        }
        "utf-32" | "utf-32-le" | "utf-32-be" => {
            let le = codec != "utf-32-be";
            let mut out = Vec::with_capacity(text.len() * 4);
            if codec == "utf-32" {
                out.extend_from_slice(&[0xFF, 0xFE, 0x00, 0x00]);
            }
            for ch in text.chars() {
                let u = ch as u32;
                out.extend_from_slice(&if le { u.to_le_bytes() } else { u.to_be_bytes() });
            }
            Ok(out)
        }
        "ascii" | "latin-1" | "cp1252" | "cp437" => {
            let mut out = Vec::with_capacity(text.len());
            for ch in text.chars() {
                let u = ch as u32;
                match codec.as_str() {
                    "ascii" => {
                        if u < 0x80 {
                            out.push(u as u8);
                        } else {
                            return Err(EncodeErr {
                                reason: format!("'{ch}' codec can't encode character '\\u{:04x}' in position", u),
                            });
                        }
                    }
                    "latin-1" => {
                        if u <= 0xFF {
                            out.push(u as u8);
                        } else {
                            return Err(EncodeErr { reason: format!("'latin-1' codec can't encode character '\\u{:04x}'", u) });
                        }
                    }
                    "cp1252" => {
                        if u < 0x80 || (0xA0..=0xFF).contains(&u) {
                            out.push(u as u8);
                        } else if let Some(idx) = CP1252_HIGH.iter().position(|&c| c == Some(ch)) {
                            out.push(0x80 + idx as u8);
                        } else {
                            return Err(EncodeErr { reason: format!("'charmap' codec can't encode character '\\u{:04x}'", u) });
                        }
                    }
                    _ => {
                        if u < 0x80 {
                            out.push(u as u8);
                        } else if let Some(idx) = CP437_HIGH.chars().position(|c| c == ch) {
                            out.push(0x80 + idx as u8);
                        } else {
                            return Err(EncodeErr { reason: format!("'charmap' codec can't encode character '\\u{:04x}'", u) });
                        }
                    }
                }
            }
            Ok(out)
        }
        _ => {
            if let Some(enc) = encoding_for(&codec) {
                let (cow, _enc, had_unmappable) = enc.encode(text);
                if had_unmappable {
                    return Err(EncodeErr { reason: format!("'{codec}' codec can't encode some characters") });
                }
                Ok(cow.into_owned())
            } else {
                Err(EncodeErr { reason: format!("unknown encoding: {codec}") })
            }
        }
    }
}

fn decode_single_strict(codec: &str, data: &[u8]) -> Result<String, DecodeErr> {
    let f = single_byte_table(codec).unwrap();
    let mut out = String::with_capacity(data.len());
    for (i, &b) in data.iter().enumerate() {
        match f(b) {
            Some(c) => out.push(c),
            None => {
                return Err(DecodeErr {
                    offset: i,
                    reason: format!("'{codec}' codec can't decode byte 0x{b:02x} in position {i}: invalid byte"),
                })
            }
        }
    }
    Ok(out)
}

fn decode_single_replace(codec: &str, data: &[u8]) -> String {
    let f = single_byte_table(codec).unwrap();
    data.iter().map(|&b| f(b).unwrap_or('\u{FFFD}')).collect()
}

fn decode_utf16_units(data: &[u8], le: bool, strict: bool) -> Result<(String, Option<DecodeErr>), DecodeErr> {
    let mut out = String::new();
    let mut units = Vec::with_capacity(data.len() / 2);
    let full = data.len() / 2 * 2;
    for chunk in data[..full].chunks_exact(2) {
        units.push(if le { u16::from_le_bytes([chunk[0], chunk[1]]) } else { u16::from_be_bytes([chunk[0], chunk[1]]) });
    }
    let mut i = 0usize;
    while i < units.len() {
        let u = units[i];
        if (0xD800..=0xDBFF).contains(&u) {
            if i + 1 < units.len() && (0xDC00..=0xDFFF).contains(&units[i + 1]) {
                let cp = 0x10000 + (((u as u32 - 0xD800) << 10) | (units[i + 1] as u32 - 0xDC00));
                out.push(char::from_u32(cp).unwrap());
                i += 2;
                continue;
            }
            if strict {
                return Err(DecodeErr { offset: i * 2, reason: "unexpected end of data / illegal encoding".into() });
            }
            out.push('\u{FFFD}');
            i += 1;
        } else if (0xDC00..=0xDFFF).contains(&u) {
            if strict {
                return Err(DecodeErr { offset: i * 2, reason: "illegal encoding".into() });
            }
            out.push('\u{FFFD}');
            i += 1;
        } else {
            out.push(char::from_u32(u as u32).unwrap());
            i += 1;
        }
    }
    if full < data.len() {
        if strict {
            return Err(DecodeErr { offset: full, reason: "truncated data".into() });
        }
        out.push('\u{FFFD}');
    }
    Ok((out, None))
}

fn decode_utf32(data: &[u8], le: bool, strict: bool) -> Result<String, DecodeErr> {
    let mut out = String::new();
    let full = data.len() / 4 * 4;
    for (i, chunk) in data[..full].chunks_exact(4).enumerate() {
        let u = if le {
            u32::from_le_bytes([chunk[0], chunk[1], chunk[2], chunk[3]])
        } else {
            u32::from_be_bytes([chunk[0], chunk[1], chunk[2], chunk[3]])
        };
        match char::from_u32(u) {
            Some(c) => out.push(c),
            None => {
                if strict {
                    return Err(DecodeErr { offset: i * 4, reason: "code point not in range".into() });
                }
                out.push('\u{FFFD}');
            }
        }
    }
    if full < data.len() {
        if strict {
            return Err(DecodeErr { offset: full, reason: "truncated data".into() });
        }
        out.push('\u{FFFD}');
    }
    Ok(out)
}

fn decode_enc_strict(enc: &'static encoding_rs::Encoding, data: &[u8]) -> Result<String, DecodeErr> {
    if let Some(cow) = enc.decode_without_bom_handling_and_without_replacement(data) {
        return Ok(cow.into_owned());
    }
    // 定位第一个非法序列：前缀可严格解码的最大长度
    let mut lo = 0usize;
    let mut hi = data.len();
    while lo < hi {
        let mid = (lo + hi + 1) / 2;
        if enc.decode_without_bom_handling_and_without_replacement(&data[..mid]).is_some() {
            lo = mid;
        } else {
            hi = mid - 1;
        }
    }
    Err(DecodeErr { offset: lo, reason: "illegal multibyte sequence".into() })
}

fn decode_enc_replace(enc: &'static encoding_rs::Encoding, data: &[u8]) -> String {
    enc.decode_without_bom_handling(data).0.into_owned()
}

/// 严格解码（不剥离 BOM；UTF-16/32 自动字节序由调用方结合 BOM 处理）。
pub fn decode_strict(codec: &str, data: &[u8]) -> Result<String, DecodeErr> {
    let codec = normalize(codec);
    match codec.as_str() {
        "utf-8" => match std::str::from_utf8(data) {
            Ok(s) => Ok(s.to_string()),
            Err(e) => Err(DecodeErr { offset: e.valid_up_to(), reason: "invalid continuation byte".into() }),
        },
        "utf-8-sig" => {
            let body = data.strip_prefix(&[0xEF, 0xBB, 0xBF]).unwrap_or(data);
            let skipped = data.len() - body.len();
            match std::str::from_utf8(body) {
                Ok(s) => Ok(s.to_string()),
                Err(e) => Err(DecodeErr { offset: e.valid_up_to() + skipped, reason: "invalid continuation byte".into() }),
            }
        }
        "utf-16-le" => decode_utf16_units(data, true, true).map(|(s, _)| s),
        "utf-16-be" => decode_utf16_units(data, false, true).map(|(s, _)| s),
        "utf-16" => {
            if data.starts_with(&[0xFF, 0xFE]) {
                decode_utf16_units(&data[2..], true, true).map(|(s, _)| s)
            } else if data.starts_with(&[0xFE, 0xFF]) {
                decode_utf16_units(&data[2..], false, true).map(|(s, _)| s)
            } else {
                command_utf16(data, true)
            }
        }
        "utf-32-le" => decode_utf32(data, true, true),
        "utf-32-be" => decode_utf32(data, false, true),
        "utf-32" => {
            if data.starts_with(&[0xFF, 0xFE, 0, 0]) {
                decode_utf32(&data[4..], true, true)
            } else if data.starts_with(&[0, 0, 0xFE, 0xFF]) {
                decode_utf32(&data[4..], false, true)
            } else {
                decode_utf32(data, true, true)
            }
        }
        "ascii" | "latin-1" | "cp1252" | "cp437" => decode_single_strict(&codec, data),
        _ => {
            if let Some(enc) = encoding_for(&codec) {
                decode_enc_strict(enc, data)
            } else {
                Err(DecodeErr { offset: 0, reason: format!("unknown encoding: {codec}") })
            }
        }
    }
}

fn command_utf16(data: &[u8], _auto: bool) -> Result<String, DecodeErr> {
    match super::encodings::guess_utf16_endian(data) {
        Some("utf-16-le") => decode_utf16_units(data, true, true).map(|(s, _)| s),
        Some("utf-16-be") => decode_utf16_units(data, false, true).map(|(s, _)| s),
        _ => Err(DecodeErr { offset: 0, reason: "缺少 BOM 或无法判定 UTF-16 字节序".into() }),
    }
}

/// 宽松解码：非法序列替换为 U+FFFD（等价 Python errors="replace"）。
pub fn decode_replace(codec: &str, data: &[u8]) -> String {
    let codec = normalize(codec);
    match codec.as_str() {
        "utf-8" => String::from_utf8_lossy(data).into_owned(),
        "utf-8-sig" => {
            let body = data.strip_prefix(&[0xEF, 0xBB, 0xBF]).unwrap_or(data);
            String::from_utf8_lossy(body).into_owned()
        }
        "utf-16-le" => decode_utf16_units(data, true, false).map(|x| x.0).unwrap_or_default(),
        "utf-16-be" => decode_utf16_units(data, false, false).map(|x| x.0).unwrap_or_default(),
        "utf-16" => {
            if data.starts_with(&[0xFF, 0xFE]) {
                decode_utf16_units(&data[2..], true, false).map(|x| x.0).unwrap_or_default()
            } else if data.starts_with(&[0xFE, 0xFF]) {
                decode_utf16_units(&data[2..], false, false).map(|x| x.0).unwrap_or_default()
            } else {
                let le = super::encodings::guess_utf16_endian(data) != Some("utf-16-be");
                decode_utf16_units(data, le, false).map(|x| x.0).unwrap_or_default()
            }
        }
        "utf-32-le" => decode_utf32(data, true, false).unwrap_or_default(),
        "utf-32-be" => decode_utf32(data, false, false).unwrap_or_default(),
        "utf-32" => {
            if data.starts_with(&[0xFF, 0xFE, 0, 0]) {
                decode_utf32(&data[4..], true, false).unwrap_or_default()
            } else if data.starts_with(&[0, 0, 0xFE, 0xFF]) {
                decode_utf32(&data[4..], false, false).unwrap_or_default()
            } else {
                decode_utf32(data, true, false).unwrap_or_default()
            }
        }
        "ascii" | "latin-1" | "cp1252" | "cp437" => decode_single_replace(&codec, data),
        _ => {
            if let Some(enc) = encoding_for(&codec) {
                decode_enc_replace(enc, data)
            } else {
                String::from_utf8_lossy(data).into_owned()
            }
        }
    }
}
