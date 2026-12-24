# -*- coding: utf-8 -*-
"""编码方案识别：从当前来源的文件名里采样，给「源编码 → 目标编码」组合打分。

纯逻辑，不依赖 tkinter，也不修改磁盘。供文件名转换页在「编码方案」卡片里展示
「推荐方案 + 全部候选方案」，替代原先需要用户先猜源编码 / 目标编码的交互。
"""

from __future__ import annotations

import os
import unicodedata
from dataclasses import dataclass

from . import renamer
from .encodings import display_name, normalize

# 采样名称上限：足够覆盖常见乱码比例，又保证枚举几十种组合时仍然毫秒级。
SAMPLE_LIMIT = 120
RANK_LIMIT = 5

# 候选来源 / 目标编码（只保留常见、有辨识度的组合，避免几十个冷门编码互相干扰）
_SRC_CODECS: tuple[str, ...] = (
    "shift_jis", "cp932", "gbk", "gb18030", "big5",
    "euc-jp", "euc-kr", "cp949", "latin-1", "cp1252", "utf-8",
)
_DST_CODECS: tuple[str, ...] = (
    "gbk", "gb18030", "utf-8", "shift_jis", "cp932", "big5",
    "euc-jp", "euc-kr", "cp949",
)


@dataclass
class Scheme:
    """一个「源编码 → 目标编码」候选方案及其识别结果。"""

    src: str
    dst: str
    score: float              # 0~100，同时作为界面上的置信度
    plausibility: float       # 转换结果“像正常文件名”的程度 0~1
    convertible: int          # 采样名称中预计可转换的数量
    total: int                # 采样名称总数
    sample_old: str           # 一条示例：转换前
    sample_new: str           # 一条示例：转换后

    @property
    def label(self) -> str:
        return f"{display_name(self.src)} → {display_name(self.dst)}"

    @property
    def ratio(self) -> float:
        return (self.convertible / self.total) if self.total else 0.0


def collect_names(paths, *, recursive: bool = True, limit: int = SAMPLE_LIMIT) -> list[str]:
    """从来源路径收集用于评估的文件 / 文件夹名称（去重、限量）。"""
    names: list[str] = []
    seen: set[str] = set()
    cap = max(1, int(limit))

    def add(name: str) -> None:
        if not name or name in seen or len(names) >= cap:
            return
        seen.add(name)
        names.append(name)

    for raw in paths or []:
        if len(names) >= cap:
            break
        try:
            path = os.fspath(raw)
        except TypeError:
            continue
        if not path or not os.path.exists(path):
            continue
        if os.path.isfile(path):
            add(os.path.basename(path))
            continue
        if not os.path.isdir(path):
            continue
        base = os.path.basename(os.path.normpath(path))
        if base not in (".", "..", ""):
            add(base)
        stack = [path]
        visited = 0
        max_dirs = 40 if recursive else 1
        while stack and len(names) < cap and visited < max_dirs:
            current = stack.pop()
            visited += 1
            try:
                with os.scandir(current) as it:
                    for entry in it:
                        try:
                            add(entry.name)
                        except Exception:
                            continue
                        if len(names) >= cap:
                            break
                        if recursive:
                            try:
                                if entry.is_dir(follow_symlinks=False):
                                    stack.append(entry.path)
                            except OSError:
                                pass
            except OSError:
                continue
    return names


_BAD_CATEGORIES = ("Cc", "Cf", "Co", "Cn", "Cs", "Mn", "Mc", "Me")


def _char_weight(ch: str) -> float:
    """单个字符看起来「像正常文件名」的权重（0~1）。

    除半角片假名 / 兼容谚文 / 控制字符等典型乱码特征外，常用汉字（GB2312
    一级、Big5 一级、JIS 一级）权重高，生僻扩展区汉字权重低，用来区分
    「正确还原」与「碰巧也能解码成生僻字」的候选。
    """
    code = ord(ch)
    cat = unicodedata.category(ch)
    if (0xFF61 <= code <= 0xFF9F or 0x3130 <= code <= 0x318F
            or ch == "\ufffd" or cat in _BAD_CATEGORIES):
        return 0.0
    if code < 128:
        if ch.isalnum():
            return 1.0
        return 1.0 if ch in " ._-()[]{}" else 0.55
    if ch in "（）【】":
        return 0.9
    if 0x3040 <= code <= 0x30FF:        # 平假名 / 片假名
        return 1.0
    if 0xAC00 <= code <= 0xD7A3:        # 现代谚文音节
        return 0.92
    if 0x4E00 <= code <= 0x9FFF:        # CJK 统一表意文字
        try:
            b = ch.encode("gb2312")
            if len(b) == 2:
                return 1.0 if 0xB0 <= b[0] <= 0xD7 else 0.58
        except UnicodeEncodeError:
            pass
        try:
            b = ch.encode("big5")
            if len(b) == 2:
                return 1.0 if 0xA4 <= b[0] <= 0xC6 else 0.58
        except UnicodeEncodeError:
            pass
        try:
            b = ch.encode("shift_jis")
            if len(b) == 2:
                return 0.95 if 0x88 <= b[0] <= 0x93 else 0.55
        except UnicodeEncodeError:
            pass
        return 0.15
    if cat.startswith("L"):
        return 1.0 if code < 0x250 else 0.65
    if cat[0] == "N":
        return 1.0
    if cat[0] == "P":
        return 0.8
    return 0.35


def name_quality(name: str) -> float:
    """评估一个文件名是否「像正常名称」（0~1）。

    含 U+FFFD 替换符说明解码已经丢失信息，属于强乱码信号，额外压低得分。
    """
    if not name:
        return 0.0
    total = sum(_char_weight(ch) for ch in name)
    score = max(0.0, min(1.0, total / len(name)))
    if "\ufffd" in name:
        return min(0.5, score)
    return score


def _same_codec(a: str, b: str) -> bool:
    try:
        return normalize(a) == normalize(b)
    except Exception:
        return a == b


def rank_schemes(
    names,
    *,
    src_codecs: tuple[str, ...] = _SRC_CODECS,
    dst_codecs: tuple[str, ...] = _DST_CODECS,
    limit: int = RANK_LIMIT,
) -> list[Scheme]:
    """为采样名称枚举候选编码组合并按得分从高到低返回。"""
    sample = [n for n in (names or []) if isinstance(n, str) and n]
    if not sample:
        return []
    total = len(sample)
    results: list[Scheme] = []
    base_quality = {name: name_quality(name) for name in sample}
    for src in src_codecs:
        for dst in dst_codecs:
            if _same_codec(src, dst):
                continue
            converted = 0
            quality_sum = 0.0
            delta_sum = 0.0
            best_pair: tuple[str, str] | None = None
            best_quality = -1.0
            for name in sample:
                new_name, _reason = renamer.convert_name(name, src, dst)
                if not new_name or new_name == name:
                    continue
                valid, _why = renamer.validate_new_name(new_name)
                if not valid:
                    continue
                quality = name_quality(new_name)
                converted += 1
                quality_sum += quality
                delta_sum += quality - base_quality[name]
                if quality > best_quality:
                    best_quality = quality
                    best_pair = (name, new_name)
            if not converted or best_pair is None:
                continue
            # 只有转换后明显比原名更「像正常文件名」才作为候选推荐：
            # 本来就很正常的中文 / 日文文件名不会被强行推荐成乱码结果。
            avg_delta = delta_sum / converted
            if avg_delta < 0.04:
                continue
            plausibility = quality_sum / converted
            coverage = converted / total
            improvement = max(0.0, min(1.0, avg_delta / 0.35))
            score = 100.0 * (0.5 * plausibility + 0.2 * coverage + 0.3 * improvement)
            results.append(Scheme(
                src=src,
                dst=dst,
                score=round(max(0.0, min(100.0, score)), 1),
                plausibility=round(plausibility, 4),
                convertible=converted,
                total=total,
                sample_old=best_pair[0],
                sample_new=best_pair[1],
            ))
    dst_priority = {"utf-8": 0, "gbk": 1, "gb18030": 2, "shift_jis": 3, "cp932": 4,
                    "big5": 5, "euc-jp": 6, "euc-kr": 7, "cp949": 8}
    results.sort(key=lambda s: (-s.score, -s.convertible,
                                dst_priority.get(s.dst, 99), s.src, s.dst))
    # 同一转换方向只保留最佳 dst？（不合并，保持真实候选，仅截断）
    return results[: max(1, int(limit))]
