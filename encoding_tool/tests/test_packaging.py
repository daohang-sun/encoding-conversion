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

    def test_response_file_quotes_paths_with_spaces(self):
        with tempfile.TemporaryDirectory() as tmp:
            pfx = Path(tmp) / "my cert.pfx"
            pfx.write_bytes(b"pfx")
            exe = Path(tmp) / "dir with space" / "EncodingTool.exe"
            captured: dict = {}

            def fake_call(cmd, cwd=None):
                captured["content"] = Path(str(cmd[1]).lstrip("@")).read_text(encoding="utf-8")
                return 0

            with mock.patch.object(build, "find_signtool", return_value="signtool.exe"), \
                 mock.patch.object(build.subprocess, "call", side_effect=fake_call):
                ok = build.sign_executable(exe, str(pfx), "p w", signtool="signtool.exe")

            self.assertTrue(ok)
            lines = captured["content"].splitlines()
            self.assertIn(f'"{pfx}"', lines)
            self.assertIn(f'"{exe}"', lines)
            self.assertIn('"p w"', lines)

    def test_response_arg_quoting(self):
        self.assertEqual(build._response_arg("sign"), "sign")
        self.assertEqual(build._response_arg("a b"), '"a b"')
        self.assertEqual(build._response_arg('a"b'), '"a\\"b"')


class TestPortablePackaging(unittest.TestCase):
    def test_read_version_matches_package(self):
        from encoding_tool import __version__
        self.assertEqual(build.read_version(), __version__)

    def test_write_portable_marker(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "EncodingTool"
            out.mkdir()
            marker = build.write_portable_marker(out)
            self.assertEqual(marker.name, "portable.ini")
            self.assertIn("[portable]", marker.read_text(encoding="utf-8-sig"))

    def test_build_portable_zip_contains_folder_and_skips_data(self):
        import zipfile
        with tempfile.TemporaryDirectory() as tmp:
            dist = Path(tmp) / "dist"
            out = dist / "EncodingTool"
            (out / "_internal").mkdir(parents=True)
            (out / "EncodingTool.exe").write_bytes(b"MZ")
            (out / "_internal" / "base.zip").write_bytes(b"lib")
            (out / "portable.ini").write_text("[portable]\n", encoding="utf-8")
            (out / "data" / "logs").mkdir(parents=True)
            (out / "data" / "logs" / "app.log").write_text("local run", encoding="utf-8")

            zip_path = build.build_portable_zip(out, dist / "EncodingTool-portable-9.9.9.zip")
            self.assertTrue(zip_path.is_file())
            with zipfile.ZipFile(zip_path) as zf:
                names = set(zf.namelist())
            self.assertIn("EncodingTool/EncodingTool.exe", names)
            self.assertIn("EncodingTool/_internal/base.zip", names)
            self.assertIn("EncodingTool/portable.ini", names)
            self.assertFalse(any(n.startswith("EncodingTool/data/") for n in names))

    def test_green_readme_documents_portable_mode(self):
        text = build.GREEN_README
        self.assertIn("portable.ini", text)
        self.assertIn("U 盘", text)
        self.assertIn("data\\", text)
        self.assertIn("ENCODING_TOOL_DATA_DIR", text)


if __name__ == "__main__":
    unittest.main()
