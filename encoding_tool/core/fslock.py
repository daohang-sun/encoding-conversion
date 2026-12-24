# -*- coding: utf-8 -*-
"""跨进程文件锁：保护撤销日志、最近记录等「读-改-写」型小文件。

Windows 使用 ``msvcrt.locking``（对锁文件首字节加独占锁），
POSIX 使用 ``fcntl.flock``。锁文件与目标文件同目录（``<target>.lock``），
不随目标文件原子替换而失效。

语义（超时即拒绝执行）：

* 获取成功：``yield True``（保留 ``locked`` 值向后兼容）。
* 超时仍未拿到锁：抛出 :class:`LockTimeout`，调用方必须捕获后按失败路径
  处理——绝不允许临界区「裸跑」。
* 轮询只对锁竞争类瞬时错误重试（``EACCES/EAGAIN/EDEADLOCK/EBUSY``，
  Windows 下 ``PermissionError`` → errno 13）；其余 ``OSError`` 立即抛出，
  避免把真实 I/O 错误吞掉空转到超时。
* 锁文件路径被同名目录占用时，抛出带清晰消息的 ``IsADirectoryError``。
"""

from __future__ import annotations

import errno
import os
import time
from contextlib import contextmanager

# 仅这些 errno 表示「锁被占用」类瞬时错误，可轮询重试；
# 其余 OSError（EIO/ENOENT/...）说明环境真的坏了，立即抛出。
# EDEADLOCK/EDEADLK 在部分平台（如 Windows）不存在，按存在性收集。
_RETRYABLE_ERRNOS = frozenset(
    code for code in (
        getattr(errno, "EACCES", None),
        getattr(errno, "EAGAIN", None),
        getattr(errno, "EDEADLOCK", None),
        getattr(errno, "EDEADLK", None),
        getattr(errno, "EBUSY", None),
    ) if code is not None
)


class LockTimeout(Exception):
    """在超时时间内未能获取文件锁（另一实例/线程正在操作同一文件）。"""


def _lock_busy_message(timeout: float, lock_path: str) -> str:
    return (
        f"获取文件锁超时（{timeout:g}s）: {lock_path}，"
        "另一实例正在操作同一文件"
    )


def _lock_dir_message(lock_path: str) -> str:
    return f"锁文件路径被同名目录占用，无法加锁: {lock_path}（请删除该目录后重试）"


def _acquire_lock(fh) -> None:
    """非阻塞地尝试锁定 fh 首字节；被占用时抛 OSError（如 errno 13）。"""
    fh.seek(0)
    if os.name == "nt":
        import msvcrt

        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


def _release_lock(fh) -> None:
    fh.seek(0)
    if os.name == "nt":
        import msvcrt

        msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


@contextmanager
def file_lock(target, *, timeout: float = 5.0, poll: float = 0.02):
    """独占锁上下文：获取成功 ``yield True``；超时抛 :class:`LockTimeout`。

    同一文件的读、写路径必须使用本锁；锁不可跨文件重入嵌套
    （Windows 下对同一锁文件重复加锁会失败/死锁），需要「读-改-写」
    的调用方应在最外层加锁一次，内部调用无锁的私有读写函数。
    """
    path = os.fspath(target)
    parent = os.path.dirname(os.path.abspath(path))
    try:
        os.makedirs(parent, exist_ok=True)
    except OSError:
        pass
    lock_path = path + ".lock"
    # 数据目录里若被放进一个 <target>.lock 目录，open() 会失败且撤销将
    # 永久不可用——提前给出带路径的清晰错误（Windows 下 open 目录报
    # PermissionError，故先用 isdir 预检，再兜底捕获 IsADirectoryError）。
    if os.path.isdir(lock_path):
        raise IsADirectoryError(_lock_dir_message(lock_path))
    try:
        fh = open(lock_path, "a+b")
    except IsADirectoryError as exc:
        raise IsADirectoryError(_lock_dir_message(lock_path)) from exc
    locked = False
    try:
        try:
            fh.seek(0, os.SEEK_END)
            if fh.tell() == 0:
                fh.write(b"\0")
                fh.flush()
        except OSError:
            pass
        deadline = time.monotonic() + max(0.0, float(timeout))
        while True:
            try:
                _acquire_lock(fh)
                locked = True
                break
            except OSError as exc:
                if getattr(exc, "errno", None) not in _RETRYABLE_ERRNOS:
                    raise
                if time.monotonic() >= deadline:
                    raise LockTimeout(
                        _lock_busy_message(timeout, lock_path)
                    ) from exc
                time.sleep(poll)
        yield True
    finally:
        if fh is not None:
            if locked:
                try:
                    _release_lock(fh)
                except OSError:
                    pass
            try:
                fh.close()
            except OSError:
                pass
