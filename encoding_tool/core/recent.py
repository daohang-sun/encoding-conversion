# -*- coding: utf-8 -*-
"""最近打开的文件记录（T-G）：最多保留 10 条，持久化到用户目录 recent.json。

纯逻辑，不依赖 tkinter；写盘使用临时文件 + 原子替换，损坏记录按空列表容错。
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from .. import config


def _recent_file(recent_path: str | os.PathLike | None) -> Path:
    return Path(recent_path) if recent_path is not None else config.get_recent_path()


def _norm(path: str) -> str:
    return os.path.normcase(os.path.abspath(path))


def _read(path: Path) -> list[str]:
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return []
    if not isinstance(data, list):
        return []
    items: list[str] = []
    seen: set[str] = set()
    for item in data:
        if not isinstance(item, str) or not item.strip():
            continue
        key = _norm(item)
        if key in seen:
            continue
        seen.add(key)
        items.append(item)
    return items[: max(1, int(config.RECENT_MAX))]


def _write(path: Path, items: list[str]) -> bool:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        data = json.dumps(items, ensure_ascii=False, indent=2).encode("utf-8")
        fd, tmp_path = tempfile.mkstemp(
            prefix=".recent_", suffix=".tmp", dir=str(path.parent)
        )
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_path, str(path))
        except Exception:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise
        return True
    except OSError:
        return False


def load_recent(recent_path: str | os.PathLike | None = None) -> list[str]:
    """读取最近文件列表（最新在前）。"""
    return _read(_recent_file(recent_path))


def add_recent(path: str, recent_path: str | os.PathLike | None = None) -> list[str]:
    """加入最近文件列表顶部并持久化，返回最新列表。"""
    if not isinstance(path, str) or not path.strip():
        return load_recent(recent_path)
    target = _recent_file(recent_path)
    key = _norm(path)
    items = [path] + [p for p in _read(target) if _norm(p) != key]
    items = items[: max(1, int(config.RECENT_MAX))]
    _write(target, items)
    return items


def remove_recent(path: str, recent_path: str | os.PathLike | None = None) -> list[str]:
    """从最近列表中移除指定路径并持久化。"""
    target = _recent_file(recent_path)
    key = _norm(path)
    items = [p for p in _read(target) if _norm(p) != key]
    _write(target, items)
    return items


def clear_recent(recent_path: str | os.PathLike | None = None) -> list[str]:
    target = _recent_file(recent_path)
    _write(target, [])
    return []


def format_recent_label(path: str, max_chars: int = 70) -> str:
    """菜单显示的路径标签：过长时保留尾部。"""
    if len(path) <= max_chars:
        return path
    return "…" + path[-(max_chars - 1):]
