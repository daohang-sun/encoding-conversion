# -*- coding: utf-8 -*-
"""最近打开的文件记录（T-G）：最多保留 10 条，持久化到用户目录 recent.json。

纯逻辑，不依赖 tkinter；写盘使用临时文件 + 原子替换（短退避重试），
损坏记录按空列表容错。读、写共用同一把 file_lock——锁不可重入嵌套，
因此 _read / _write 是无锁私有原语，公开入口在最外层加锁一次。
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from .. import config
from .fslock import LockTimeout, file_lock
from .log import get_logger
from .textio import replace_with_retry, to_long_path

_log = get_logger("recent")

# 文件锁超时（秒）：写路径竞争时先等这么久，超时按失败路径处理
_LOCK_TIMEOUT = 5.0
# 读路径锁超时：比写短，避免界面线程被并发写长时间阻塞
_READ_LOCK_TIMEOUT = 1.0
# 文件大小上限：超过视为损坏，按空列表处理，避免读入超大文件
_MAX_RECENT_BYTES = 64 * 1024


def _recent_file(recent_path: str | os.PathLike | None) -> Path:
    return Path(recent_path) if recent_path is not None else config.get_recent_path()


def _norm(path: str) -> str:
    return os.path.normcase(os.path.abspath(path))


def _read(path: Path) -> list[str]:
    """解析最近记录（调用方需持 file_lock）。超过 ``_MAX_RECENT_BYTES``
    视为损坏返回空，避免恶意/异常大文件撑爆内存。"""
    if not path.exists():
        return []
    try:
        if path.stat().st_size > _MAX_RECENT_BYTES:
            return []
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
    """原子写最近记录（调用方需持 file_lock）。

    ``os.replace`` 在 Windows 上遇目标被读者占用会报 PermissionError
    （WinError 5），由 ``replace_with_retry`` 短退避重试；仍失败返回 False。
    """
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
            replace_with_retry(tmp_path, str(path))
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
    """读取最近文件列表（最新在前；持同一把文件锁，绝不无锁裸读）。

    锁竞争超时按空列表处理并记 warning，避免把 LockTimeout 抛给界面线程。
    """
    target = _recent_file(recent_path)
    try:
        with file_lock(target, timeout=_READ_LOCK_TIMEOUT):
            return _read(target)
    except LockTimeout:
        _log.warning("读取最近记录超时（另一实例正在操作），按空列表处理: %s", target)
        return []


def add_recent(path: str, recent_path: str | os.PathLike | None = None) -> list[str] | bool:
    """加入最近文件列表顶部并持久化，返回最新列表。

    写盘失败（os.replace 重试后仍失败）或锁竞争重试后仍超时返回 False；
    文件不存在/路径无效时按既有行为返回当前列表。
    """
    if not isinstance(path, str) or not path.strip():
        return load_recent(recent_path)
    try:
        if not os.path.exists(to_long_path(path)):
            # 不记录已不存在的文件，避免「最近处理」点开必失败
            return load_recent(recent_path)
    except OSError:
        return load_recent(recent_path)
    target = _recent_file(recent_path)
    key = _norm(path)

    def _run() -> list[str] | bool:
        with file_lock(target, timeout=_LOCK_TIMEOUT):
            items = [path] + [p for p in _read(target) if _norm(p) != key]
            items = items[: max(1, int(config.RECENT_MAX))]
            if not _write(target, items):
                return False
            return items

    try:
        return _run()
    except LockTimeout:
        pass
    try:
        return _run()  # 写路径竞争重试一次
    except LockTimeout:
        _log.warning("写入最近记录超时（另一实例正在操作）: %s", target)
        return False


def remove_recent(path: str, recent_path: str | os.PathLike | None = None) -> list[str]:
    """从最近列表中移除指定路径并持久化。

    锁竞争（LockTimeout）重试一次后仍失败则向上抛出（拒绝执行），
    调用方（ui 层）已有 try/except 包裹。
    """
    target = _recent_file(recent_path)
    key = _norm(path)

    def _run() -> list[str]:
        with file_lock(target, timeout=_LOCK_TIMEOUT):
            items = [p for p in _read(target) if _norm(p) != key]
            _write(target, items)
            return items

    try:
        return _run()
    except LockTimeout:
        return _run()  # 重试一次；仍超时则抛出 LockTimeout


def clear_recent(recent_path: str | os.PathLike | None = None) -> list[str]:
    """清空最近记录（锁竞争重试一次后仍失败则抛出 LockTimeout）。"""
    target = _recent_file(recent_path)

    def _run() -> list[str]:
        with file_lock(target, timeout=_LOCK_TIMEOUT):
            _write(target, [])
            return []

    try:
        return _run()
    except LockTimeout:
        return _run()


def format_recent_label(path: str, max_chars: int = 70) -> str:
    """菜单显示的路径标签：过长时保留尾部。"""
    if len(path) <= max_chars:
        return path
    return "…" + path[-(max_chars - 1):]
