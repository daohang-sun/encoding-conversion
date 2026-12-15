# -*- coding: utf-8 -*-
"""打包脚本单元测试：签名密码不得进入进程命令行。"""

from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_BUILD_PATH = Path(__file__).resolve().parents[2] / "packaging" / "build.py"
_spec = importlib.util.spec_from_file_location("encoding_tool_build_script", _BUILD_PATH)
build = importlib.util.module_from_spec(_spec)
assert _spec.loader is not None
_spec.loader.exec_module(build)


class TestSignExecutable(unittest.TestCase):
    def test_password_not_in_command_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            pfx = Path(tmp) / "cert.pfx"
            pfx.write_bytes(b"pfx")
            captured: dict = {}

            def fake_call(cmd, cwd=None):
                captured["cmd"] = cmd
                captured["response"] = Path(str(cmd[1]).lstrip("@"))
                captured["content"] = captured["response"].read_text(encoding="utf-8")
                return 0

            with mock.patch.object(build, "find_signtool", return_value="signtool.exe"), \
                 mock.patch.object(build.subprocess, "call", side_effect=fake_call):
                ok = build.sign_executable(
                    Path(tmp) / "EncodingTool.exe", str(pfx), "s3cret",
                    signtool="signtool.exe",
                )

            self.assertTrue(ok)
            self.assertNotIn("s3cret", captured["cmd"])
            self.assertTrue(str(captured["cmd"][1]).startswith("@"))
            self.assertIn("s3cret", captured["content"])
            self.assertFalse(captured["response"].exists())

    def test_passwordless_pfx_uses_plain_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            pfx = Path(tmp) / "cert.pfx"
            pfx.write_bytes(b"pfx")
            captured: dict = {}

            def fake_call(cmd, cwd=None):
                captured["cmd"] = cmd
                return 0

            with mock.patch.object(build, "find_signtool", return_value="signtool.exe"), \
                 mock.patch.object(build.subprocess, "call", side_effect=fake_call):
                ok = build.sign_executable(Path(tmp) / "EncodingTool.exe", str(pfx), "")

            self.assertTrue(ok)
            self.assertNotIn("/p", captured["cmd"])


if __name__ == "__main__":
    unittest.main()
