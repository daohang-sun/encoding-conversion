# -*- coding: utf-8 -*-
"""便携绿色版测试：数据目录判定（exe 同目录 portable.ini + 可写 data\\）。"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from encoding_tool import config


class TestResolvePortableDir(unittest.TestCase):
    def test_no_marker_returns_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(config.resolve_portable_dir(Path(tmp)))
            self.assertFalse((Path(tmp) / config.PORTABLE_DATA_DIRNAME).exists())

    def test_none_app_dir_returns_none(self):
        self.assertIsNone(config.resolve_portable_dir(None))

    def test_marker_returns_data_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp)
            (app / config.PORTABLE_MARKER).write_text("[portable]\n", encoding="utf-8")
            self.assertEqual(config.resolve_portable_dir(app), app / "data")
            self.assertTrue((app / "data").is_dir())

    def test_dir_marker_only_is_not_portable(self):
        """仅存在 data 目录不算便携模式，必须有 portable.ini 标记。"""
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp)
            (app / "data").mkdir()
            self.assertIsNone(config.resolve_portable_dir(app))

    def test_unwritable_falls_back(self):
        """写保护 U 盘等不可写场景：判定失败，回退本机目录。"""
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp)
            (app / config.PORTABLE_MARKER).write_text("[portable]\n", encoding="utf-8")
            self.assertIsNone(config.resolve_portable_dir(app, probe=lambda p: False))


class TestGetUserDir(unittest.TestCase):
    def setUp(self):
        config.reset_portable_cache()

    def tearDown(self):
        config.reset_portable_cache()

    def test_env_override_wins(self):
        with tempfile.TemporaryDirectory() as tmp:
            override = Path(tmp) / "custom"
            with mock.patch.dict(os.environ, {"ENCODING_TOOL_DATA_DIR": str(override)}), \
                 mock.patch.object(config, "get_portable_dir",
                                   return_value=Path(tmp) / "data"):
                self.assertEqual(config.get_user_dir(), override)

    def test_portable_used_when_available(self):
        with tempfile.TemporaryDirectory() as tmp:
            portable = Path(tmp) / "data"
            with mock.patch.dict(os.environ, {"ENCODING_TOOL_DATA_DIR": ""}), \
                 mock.patch.object(config, "get_portable_dir", return_value=portable):
                self.assertEqual(config.get_user_dir(), portable)
                self.assertEqual(config.get_log_dir(), portable / "logs")
                self.assertEqual(config.get_journal_path(), portable / "journal.jsonl")
                self.assertEqual(config.get_recent_path(), portable / "recent.json")

    def test_local_fallback_when_not_portable(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"ENCODING_TOOL_DATA_DIR": ""}), \
                 mock.patch.object(config, "get_portable_dir", return_value=None):
                local = config.get_local_user_dir()
                self.assertEqual(config.get_user_dir(), local)
                if os.name == "nt":
                    with mock.patch.dict(os.environ, {"LOCALAPPDATA": tmp}):
                        self.assertEqual(config.get_local_user_dir(), Path(tmp) / config.APP_NAME)

    def test_source_run_never_portable(self):
        """源码运行不读仓库里的 portable.ini，避免把数据写进源码目录。"""
        with mock.patch.object(config.sys, "frozen", False, create=True):
            self.assertIsNone(config.get_app_dir())
            self.assertIsNone(config.get_portable_dir())

    def test_frozen_app_dir_is_exe_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp)
            (app / config.PORTABLE_MARKER).write_text("[portable]\n", encoding="utf-8")
            fake_exe = app / "EncodingTool.exe"
            fake_exe.write_bytes(b"")
            with mock.patch.object(config.sys, "frozen", True, create=True), \
                 mock.patch.object(config.sys, "executable", str(fake_exe)), \
                 mock.patch.dict(os.environ, {"ENCODING_TOOL_DATA_DIR": ""}):
                self.assertEqual(config.get_user_dir(), app.resolve() / "data")

    def test_portable_probe_runs_once_per_app_dir(self):
        """判定结果进进程缓存：反复取路径只探测一次（U 盘不重复写探针文件）。"""
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp)
            (app / config.PORTABLE_MARKER).write_text("[portable]\n", encoding="utf-8")
            calls = []
            real_resolve = config.resolve_portable_dir

            def counting_resolve(app_dir, probe=config._dir_is_writable):
                calls.append(app_dir)
                return real_resolve(app_dir, probe=probe)

            with mock.patch.object(config, "get_app_dir", return_value=app), \
                 mock.patch.object(config, "resolve_portable_dir", side_effect=counting_resolve), \
                 mock.patch.dict(os.environ, {"ENCODING_TOOL_DATA_DIR": ""}):
                first = config.get_portable_dir()
                second = config.get_portable_dir()
                third = config.get_user_dir()
            self.assertEqual(first, app / "data")
            self.assertEqual(second, first)
            self.assertEqual(third, first)
            self.assertEqual(len(calls), 1, "同一 app_dir 只应探测一次")


if __name__ == "__main__":
    unittest.main()
