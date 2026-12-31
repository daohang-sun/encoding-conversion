use super::*;

#[test]
fn normalize_and_display() {
    assert_eq!(encodings::normalize("CP932"), "cp932");
    assert_eq!(encodings::normalize("utf8"), "utf-8");
    assert_eq!(encodings::normalize("shift-jis"), "shift_jis");
    assert_eq!(encodings::display_name("shift_jis"), "Shift_JIS");
    assert_eq!(encodings::display_name("gbk"), "GBK");
}

#[test]
fn convert_name_roundtrip() {
    let bad = "僥僗僩帒椏.txt";
    let ok = renamer::convert_name(bad, "gbk", "shift_jis").unwrap();
    assert_eq!(ok, "テスト資料.txt");
    let back = renamer::convert_name(&ok, "shift_jis", "gbk").unwrap();
    assert_eq!(back, bad);
    assert!(renamer::convert_name("abc", "utf-8", "ascii").is_ok());
    assert!(renamer::validate_new_name("a<b").is_err());
    assert!(renamer::validate_new_name("CON.txt").is_err());
}

#[test]
fn probe_parity_with_python() {
    let data = hex("b5dad2bbd0d0a3bab1e0c2ebd7aabbbbb9a4bedfb2e2cad4cec4b1bea1a30d0ab5dab6fed0d0a3bad6d0cec4c4dac8ddc2d2c2ebd5efb6cfa3acb0fcbaacb1eab5e3a1a2cafdd7d62031323320bacd20456e676c69736820776f726473a1a30d0ab5dac8fdd0d0a3bab2e2cad4b3c9b9a6a1a30d0a0001022062616420627974657320fffe0d0ab5dacbc4d0d0a3babde1caf8a1a3");
    let res = probe::probe_all(&data, None, "diag_gbk.txt", Some(probe::PROBE_TEXT_LIMIT));
    let gbk = res.iter().find(|r| r.codec == "gbk").unwrap();
    eprintln!("top: {} {:.2}", res[0].codec, res[0].score);
    for r in res.iter().take(5) {
        eprintln!("  {} {:.2} plaus={:.4} strict={}", r.codec, r.score, r.plausibility, r.strict_ok);
    }
    eprintln!("gbk counts={:?}", gbk.counts);
    assert_eq!(gbk.strict_ok, false);
    assert_eq!(gbk.counts["replacement"], 2);
    assert_eq!(gbk.counts["control"], 3);
    assert!((res[0].score - 82.8).abs() < 1.5, "top score {} 应接近 Python 的 82.8", res[0].score);
}

fn hex(s: &str) -> Vec<u8> {
    (0..s.len()).step_by(2).map(|i| u8::from_str_radix(&s[i..i + 2], 16).unwrap()).collect()
}

#[test]
fn schemes_rank() {
    let names = vec!["僥僗僩帒椏.txt".to_string()];
    let ranked = schemes::rank_schemes(&names, schemes::SRC_CODECS, schemes::DST_CODECS, 5);
    assert!(!ranked.is_empty());
    eprintln!("scheme top: {} -> {} score {}", ranked[0].src, ranked[0].dst, ranked[0].score);
    assert!(ranked.iter().all(|s| s.src != s.dst));
    assert!(ranked[0].score > 60.0);
}

#[test]
fn name_autofix_decision() {
    let none = autofix::decide_name_autofix(&[]);
    assert_eq!(none.level, autofix::AutoFixLevel::NoIssue);
    let names: Vec<String> = vec![
        "僥僗僩帒椏.txt", "儗億乕僩_2024.docx", "夛媍儊儌.txt",
        "幨恀僨乕僞.csv", "惪媮彂.pdf",
    ]
    .into_iter()
    .map(String::from)
    .collect();
    let ranked = schemes::rank_schemes(&names, schemes::SRC_CODECS, schemes::DST_CODECS, 5);
    for s in &ranked { eprintln!("  cand {} -> {} score {:.1} conv {}/{} plaus {:.3}", s.src, s.dst, s.score, s.convertible, s.total, s.plausibility); }
    for n in &names { eprintln!("  name_quality {} = {:.3}", n, schemes::name_quality(n)); }
    let d = autofix::decide_name_autofix(&ranked);
    eprintln!("autofix name: {:?} top={} gap={:.1} reasons={:?}", d.level, d.scheme.as_ref().map(|s| s.label()).unwrap_or_default(), d.gap, d.reasons);
    assert!(d.has_action());
    assert_eq!(d.level, autofix::AutoFixLevel::Confident, "reasons={:?}", d.reasons);
    assert!(d.gap > 0.0);
    let top = d.scheme.unwrap();
    assert_eq!(encodings::normalize(&top.src), "gb18030");
    assert_eq!(encodings::normalize(&top.dst), "shift_jis");
    // 普通文件名不应提示乱码
    assert!(!autofix::looks_like_mojibake_name("正常中文文件.txt"));
    assert!(!autofix::looks_like_mojibake_name("report_2024.pdf"));
    assert!(autofix::looks_like_mojibake_name("僥僗僩帒椏.txt"));
}

#[test]
fn text_autofix_detects_utf8_mojibake() {
    let original = "编码测试：你好，世界！\n第二行内容 abc 123\n这是一个用于验证自动修复的示例文件。\n";
    // 场景 1：UTF-8 字节被按 Latin-1 解读
    let utf8_bytes = original.as_bytes();
    let moji_latin1: String = utf8_bytes.iter().map(|&b| b as char).collect();
    eprintln!("q_before(latin-1)={:.3} q_after(utf-8)={:.3} common_before={:.3} common_after={:.3} plaus_after={:.3} moj_hits_before={:?} moj_hits_after={:?}",
        autofix::text_quality(&moji_latin1, "latin-1"),
        autofix::text_quality(original, "utf-8"),
        probe::common_char_ratio(&moji_latin1, Some("latin-1")),
        probe::common_char_ratio(original, Some("utf-8")),
        probe::non_ascii_plausibility(original, Some("utf-8")),
        probe::find_mojibake(&moji_latin1),
        probe::find_mojibake(original));
    let fix = autofix::detect_text_fix(&moji_latin1, "latin-1").expect("应检测到 UTF-8 被按 Latin-1 解读");
    assert_eq!(fix.target_codec, "utf-8");
    assert_eq!(fix.text, original);
    eprintln!("text fix latin1: {} ({:.2} -> {:.2})", fix.description, fix.quality_before, fix.quality_after);

    // 场景 2：GBK 字节被按 Latin-1 解读
    let gbk_bytes = codec::encode("gbk", original).unwrap();
    let moji_gbk_latin1: String = gbk_bytes.iter().map(|&b| b as char).collect();
    let fix2 = autofix::detect_text_fix(&moji_gbk_latin1, "latin-1").expect("应检测到 GBK 被按 Latin-1 解读");
    assert_eq!(fix2.text, original);
    eprintln!("text fix gbk/latin1: {}", fix2.description);

    // 场景 3：正常文本不应误报
    assert!(autofix::detect_text_fix(original, "utf-8").is_none());
    let jp = "これは日本語のテキストです。\n二行目の内容です。\n";
    assert!(autofix::detect_text_fix(jp, "utf-8").is_none());
    let jp_bytes = codec::encode("shift_jis", jp).unwrap();
    let (jp_decoded, _, _) = encoding_rs::SHIFT_JIS.decode(&jp_bytes);
    assert!(autofix::detect_text_fix(&jp_decoded, "shift_jis").is_none());
}
