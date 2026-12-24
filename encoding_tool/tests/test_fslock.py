# -*- coding: utf-8 -*-
"""跨进程文件锁测试：锁可重入释放、锁文件位于目标同目录、超时语义（M2）。"""

from __future__ import annotations

import errno
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from encoding_tool.core.fslock import LockTimeout, file_lock


class _LockHolder:
    """在后台线程持有 target 的文件锁，供主线程测试竞争/超时。"""

    def __init__(self, target, timeout: float = 5.0):
        self.target = target
        self.held = threading.Event()
        self.release = threading.Event()
        self._thread = threading.Thread(
            target=self._run, args=(timeout,), daemon=True
        )

    def _run(self, timeout: float) -> None:
        try:
            with file_lock(self.target, timeout=timeout):
                self.held.set()
                self.release.wait(5.0)
        except Exception:
            self.held.set()  # 让主线程不再干等；失败会在断言处暴露

    def __enter__(self):
        self._thread.start()
        if not self.held.wait(3.0):
            raise AssertionError("后台线程未能获取锁")
        return self

    def __exit__(self, *exc):
        self.release.set()
        self._thread.join(5.0)
        return False


class TestFileLock(unittest.TestCase):
    def test_lock_file_created_next_to_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "journal.jsonl"
            with file_lock(target) as locked:
                self.assertTrue(locked)
                self.assertTrue(Path(str(target) + ".lock").exists())
            # 释放后可再次获取
            with file_lock(target) as locked2:
                self.assertTrue(locked2)

    def test_lock_available_after_exit(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "recent.json"
            for _ in range(3):
                with file_lock(target, timeout=0.5) as locked:
                    self.assertTrue(locked)

    def test_timeout_raises_lock_timeout(self):
        """超时必须抛 LockTimeout，而不是 yield False 让临界区裸跑（M2）。"""
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "journal.jsonl"
            with _LockHolder(target):
                t0 = time.monotonic()
                with self.assertRaises(LockTimeout) as ctx:
                    with file_lock(target, timeout=0.15, poll=0.02):
                        pass
                elapsed = time.monotonic() - t0
                self.assertLess(elapsed, 2.0)
                self.assertIn(str(target) + ".lock", str(ctx.exception))
                self.assertIn("超时", str(ctx.exception))
            # 持有者释放后可正常获取
            with file_lock(target, timeout=1.0) as locked:
                self.assertTrue(locked)

    def test_timeout_zero_attempts_once_then_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "x.json"
            with _LockHolder(target):
                with self.assertRaises(LockTimeout):
                    with file_lock(target, timeout=0):
                        pass

    def test_lock_file_is_directory_raises_clear_error(self):
        """数据目录里被放进 <target>.lock 目录时，必须给出带路径的清晰错误。"""
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "journal.jsonl"
            lock_dir = Path(str(target) + ".lock")
            lock_dir.mkdir()
            with self.assertRaises(IsADirectoryError) as ctx:
                with file_lock(target, timeout=0.1):
                    pass
            self.assertIn(str(lock_dir), str(ctx.exception))
            self.assertIn("目录", str(ctx.exception))

    def test_transient_error_retried_until_success(self):
        """锁竞争类瞬时错误（errno 13 等）应轮询重试，而非立即失败。"""
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "y.json"
            busy = PermissionError(errno.EACCES, "资源被占用", str(target))
            with mock.patch(
                "encoding_tool.core.fslock._acquire_lock",
                side_effect=[busy, busy, None],
            ) as acquire:
                with file_lock(target, timeout=2.0, poll=0.01) as locked:
                    self.assertTrue(locked)
            self.assertEqual(acquire.call_count, 3)

    def test_non_transient_error_raises_immediately(self):
        """非白名单 OSError（如 EIO）必须立即抛出，不允许空转到超时。"""
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "z.json"
            io_err = OSError(errno.EIO, "输入输出错误", str(target))
            t0 = time.monotonic()
            with mock.patch(
                "encoding_tool.core.fslock._acquire_lock", side_effect=io_err
            ) as acquire:
                with self.assertRaises(OSError) as ctx:
                    with file_lock(target, timeout=5.0, poll=0.01):
                        pass
            elapsed = time.monotonic() - t0
            self.assertEqual(ctx.exception.errno, errno.EIO)
            self.assertEqual(acquire.call_count, 1)  # 没有重试
            self.assertLess(elapsed, 1.0)  # 没有空转 5 秒

    def test_contention_with_real_lock_in_other_thread(self):
        """真实跨线程竞争（各自独立句柄加锁）也必须超时抛 LockTimeout。"""
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "real.json"
            with _LockHolder(target):
                with self.assertRaises(LockTimeout):
                    with file_lock(target, timeout=0.2, poll=0.02):
                        pass


if __name__ == "__main__":
    unittest.main()
