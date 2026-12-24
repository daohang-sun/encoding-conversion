# -*- coding: utf-8 -*-
"""文本编码诊断报告：生成 dict、Markdown、JSON，并原子写出。"""

from __future__ import annotations

import json
import os
from dataclasses import asdict
from datetime import datetime, timezone

from .. import __version__
from .encodings import detect_bom
from .probe import ProbeResult, binary_check
from .textio import atomic_write_bytes, detect_newline


def build_report(
    path: str,
    data: bytes,
    results: list[ProbeResult],
    *,
    bom=None,
    newline: str | None = None,
    binary: bool | None = None,
    size_bytes: int | None = None,
) -> dict:
    """根据探测数据与结果构建诊断报告字典。"""
    if bom is None:
        bom = detect_bom(data)
    if newline is None:
        newline = detect_newline(data)
    if binary is None:
        binary = binary_check(data)
    if size_bytes is None:
        try:
            size_bytes = os.path.getsize(path)
        except OSError:
            size_bytes = len(data)

    report_results = []
    for res in results:
        report_results.append({
            "codec": res.codec,
            "display_name": res.display_name,
            "score": round(float(res.score), 2),
            "plausibility": round(float(res.plausibility), 4),
            "strict_ok": res.strict_ok,
            "error_offset": res.error_offset,
            "error_reason": res.error_reason,
            "decoded_ratio": round(float(res.decoded_ratio), 4),
            "counts": dict(res.counts),
            "anomaly_total": len(res.anomalies),
            "script_ratio": {k: round(float(v), 4) for k, v in res.script_ratio.items()},
            "mojibake_hits": list(res.mojibake_hits),
            "head_preview": res.head_preview,
            "top_anomalies": [asdict(a) for a in res.anomalies[:5]],
        })

    return {
        "tool": {"name": "编码转换工具", "version": __version__},
        "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "file": {
            "path": os.path.abspath(path),
            "name": os.path.basename(path),
            "size_bytes": size_bytes,
            "preview_bytes": len(data),
        },
        "bom": None if bom is None else {
            "codec": bom.codec,
            "label": bom.label,
            "length": bom.length,
            "hex": bom.hex_string(),
        },
        "newline": newline,
        "binary": bool(binary),
        "results": report_results,
    }


def render_markdown(report: dict) -> str:
    """将报告字典渲染为 Markdown 文本。"""
    info = report.get("file", {})
    bom = report.get("bom")
    bom_text = "无" if not bom else f"{bom.get('label')} ({bom.get('hex')})"
    lines = [
        "# 文本编码诊断报告",
        "",
        f"- 生成时间：{report.get('generated_at', '')}",
        f"- 工具版本：{report.get('tool', {}).get('name', '')} {report.get('tool', {}).get('version', '')}",
        f"- 文件路径：`{info.get('path', '')}`",
        f"- 文件大小：{info.get('size_bytes', 0)} 字节（预览读取 {info.get('preview_bytes', 0)} 字节）",
        f"- BOM：{bom_text}",
        f"- 换行风格：{report.get('newline', 'NONE')}",
        f"- 二进制判定：{'是' if report.get('binary') else '否'}",
        "",
        "## 编码候选评分",
        "",
        "| 编码 | 名称 | 评分 | 严格解码 | 替换符 | 控制符 | 私用区 | 异常总数 | 首行预览 |",
        "|---|---|---:|---|---:|---:|---:|---:|---|",
    ]
    for res in report.get("results", []):
        counts = res.get("counts", {})
        preview = str(res.get("head_preview", "")).replace("|", "\\|").replace("\n", " ")
        lines.append(
            f"| {res.get('codec', '')} | {res.get('display_name', '')} | "
            f"{res.get('score', 0):.2f} | {'是' if res.get('strict_ok') else '否'} | "
            f"{counts.get('replacement', 0)} | {counts.get('control', 0)} | "
            f"{counts.get('pua', 0)} | {res.get('anomaly_total', 0)} | {preview} |"
        )
    lines.append("")
    lines.append("## 各编码前 5 条可疑片段")
    for res in report.get("results", [])[:5]:
        lines.append("")
        lines.append(f"### {res.get('display_name', res.get('codec', ''))}（评分 {res.get('score', 0):.2f}）")
        anomalies = res.get("top_anomalies", [])
        if not anomalies:
            lines.append("- 无明显异常")
        for a in anomalies:
            sample = str(a.get("sample", "")).replace("\n", "\\n").replace("\r", "\\r")
            lines.append(
                f"- 第 {a.get('line')} 行 [{a.get('kind')}] (严重度 {a.get('severity')}): `{sample}`"
            )
    lines.append("")
    return "\n".join(lines)


def export_report(path: str | os.PathLike, report: dict) -> str:
    """按扩展名导出报告（原子写）：``.json`` 写 JSON，其余写 Markdown 文本。"""
    dest = os.fspath(path)
    suffix = os.path.splitext(dest)[1].lower()
    if suffix == ".json":
        content = json.dumps(report, ensure_ascii=False, indent=2)
    else:
        content = render_markdown(report)
    atomic_write_bytes(dest, content.encode("utf-8"), backup=False)
    return dest
