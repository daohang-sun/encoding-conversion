# -*- coding: utf-8 -*-
"""命令行支持（T-G）：--probe <文件> 输出 JSON 诊断结果，不依赖 tkinter。"""

from __future__ import annotations

import os
from typing import Any

from .. import config


def probe_to_report(
    path: str,
    *,
    limit: int = config.DEFAULT_READ_LIMIT,
    codecs: list[str] | None = None,
) -> dict[str, Any]:
    """读取文件头部并探测编码，返回与诊断报告相同结构的字典。"""
    from . import probe, report, textio

    if not os.path.isfile(path):
        raise FileNotFoundError(path)
    data = textio.read_head(path, limit)
    try:
        size_bytes = os.path.getsize(path)
    except OSError:
        size_bytes = len(data)
    results = probe.probe_all(data, codecs, filename=path)
    return report.build_report(
        path,
        data,
        results,
        newline=textio.detect_newline(data),
        size_bytes=size_bytes,
    )
