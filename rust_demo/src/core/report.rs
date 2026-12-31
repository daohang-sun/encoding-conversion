//! 文本编码诊断报告：生成 JSON、Markdown 并原子写出（对齐 core/report.py）。

use serde_json::{json, Value};

use super::config::VERSION;
use super::encodings::detect_bom;
use super::probe::{binary_check, ProbeResult};
use super::textio::{atomic_write_bytes, detect_newline_bytes, now_unix};

fn now_iso() -> String {
    let secs = now_unix() as i64 + 8 * 3600;
    let (y, mo, d, h, mi, s) = super::textio::civil_from_unix(secs);
    format!("{y:04}-{mo:02}-{d:02}T{h:02}:{mi:02}:{s:02}+08:00")
}

pub fn build_report(path: &str, data: &[u8], results: &[ProbeResult]) -> Value {
    let bom = detect_bom(data);
    let newline = detect_newline_bytes(data);
    let binary = binary_check(data);
    let size_bytes = std::fs::metadata(path).map(|m| m.len()).unwrap_or(data.len() as u64);
    let name = std::path::Path::new(path).file_name().map(|s| s.to_string_lossy().into_owned()).unwrap_or_default();
    let abs = std::path::Path::new(path);
    let abs = if abs.is_absolute() { abs.to_path_buf() } else { std::env::current_dir().unwrap_or_default().join(abs) };

    let report_results: Vec<Value> = results.iter().map(|res| {
        let anomalies: Vec<Value> = res.anomalies.iter().take(5).map(|a| json!({
            "start": a.start, "end": a.end, "line": a.line, "kind": a.kind,
            "severity": a.severity, "sample": a.sample,
        })).collect();
        json!({
            "codec": res.codec,
            "display_name": res.display_name,
            "score": (res.score * 100.0).round() / 100.0,
            "plausibility": (res.plausibility * 10000.0).round() / 10000.0,
            "strict_ok": res.strict_ok,
            "error_offset": res.error_offset,
            "error_reason": res.error_reason,
            "decoded_ratio": (res.decoded_ratio * 10000.0).round() / 10000.0,
            "counts": res.counts,
            "anomaly_total": res.anomalies.len(),
            "script_ratio": res.script_ratio,
            "mojibake_hits": res.mojibake_hits,
            "head_preview": res.head_preview,
            "top_anomalies": anomalies,
        })
    }).collect();

    json!({
        "tool": {"name": "编码转换工具", "version": VERSION},
        "generated_at": now_iso(),
        "file": {
            "path": abs.to_string_lossy(),
            "name": name,
            "size_bytes": size_bytes,
            "preview_bytes": data.len(),
        },
        "bom": bom.map(|b| json!({
            "codec": b.codec, "label": b.label, "length": b.length(), "hex": b.hex_string(),
        })),
        "newline": newline,
        "binary": binary,
        "results": report_results,
    })
}

pub fn render_markdown(report: &Value) -> String {
    let info = &report["file"];
    let bom = &report["bom"];
    let bom_text = if bom.is_null() {
        "无".to_string()
    } else {
        format!("{} ({})", bom["label"].as_str().unwrap_or(""), bom["hex"].as_str().unwrap_or(""))
    };
    let mut lines: Vec<String> = vec![
        "# 文本编码诊断报告".into(),
        String::new(),
        format!("- 生成时间：{}", report["generated_at"].as_str().unwrap_or("")),
        format!("- 工具版本：{} {}", report["tool"]["name"].as_str().unwrap_or(""), report["tool"]["version"].as_str().unwrap_or("")),
        format!("- 文件路径：`{}`", info["path"].as_str().unwrap_or("")),
        format!("- 文件大小：{} 字节（预览读取 {} 字节）", info["size_bytes"], info["preview_bytes"]),
        format!("- BOM：{bom_text}"),
        format!("- 换行风格：{}", report["newline"].as_str().unwrap_or("NONE")),
        format!("- 二进制判定：{}", if report["binary"].as_bool().unwrap_or(false) { "是" } else { "否" }),
        String::new(),
        "## 编码候选评分".into(),
        String::new(),
        "| 编码 | 名称 | 评分 | 严格解码 | 替换符 | 控制符 | 私用区 | 异常总数 | 首行预览 |".into(),
        "|---|---|---:|---|---:|---:|---:|---:|---|".into(),
    ];
    if let Some(results) = report["results"].as_array() {
        for res in results {
            let preview = res["head_preview"].as_str().unwrap_or("").replace('|', "\\|").replace('\n', " ");
            let counts = &res["counts"];
            lines.push(format!(
                "| {} | {} | {:.2} | {} | {} | {} | {} | {} | {} |",
                res["codec"].as_str().unwrap_or(""),
                res["display_name"].as_str().unwrap_or(""),
                res["score"].as_f64().unwrap_or(0.0),
                if res["strict_ok"].as_bool().unwrap_or(false) { "是" } else { "否" },
                counts["replacement"], counts["control"], counts["pua"],
                res["anomaly_total"], preview
            ));
        }
    }
    lines.push(String::new());
    lines.push("## 各编码前 5 条可疑片段".into());
    if let Some(results) = report["results"].as_array() {
        for res in results.iter().take(5) {
            lines.push(String::new());
            lines.push(format!(
                "### {}（评分 {:.2}）",
                res["display_name"].as_str().or(res["codec"].as_str()).unwrap_or(""),
                res["score"].as_f64().unwrap_or(0.0)
            ));
            let anomalies = res["top_anomalies"].as_array().cloned().unwrap_or_default();
            if anomalies.is_empty() {
                lines.push("- 无明显异常".into());
            }
            for a in anomalies {
                let sample = a["sample"].as_str().unwrap_or("").replace('\n', "\\n").replace('\r', "\\r");
                lines.push(format!(
                    "- 第 {} 行 [{}] (严重度 {}): `{}`",
                    a["line"], a["kind"].as_str().unwrap_or(""), a["severity"], sample
                ));
            }
        }
    }
    lines.push(String::new());
    lines.join("\n")
}

pub fn export_report(report_path: &str, report: &Value) -> Result<String, String> {
    let lower = report_path.to_lowercase();
    let content = if lower.ends_with(".json") {
        serde_json::to_string_pretty(report).map_err(|e| e.to_string())?
    } else {
        render_markdown(report)
    };
    atomic_write_bytes(report_path, content.as_bytes(), false)?;
    Ok(report_path.to_string())
}
