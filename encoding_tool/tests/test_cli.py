# -*- coding: utf-8 -*-
"""命令行模式测试（T-G）：--probe 输出 JSON，且不依赖 tkinter。"""

from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from encoding_tool import __version__, __main__ as entry
from encoding_tool.core import cli
from encoding_tool.tests import fixtures


class TestCli(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_probe_to_report(self):
        f = self.root / "utf8.txt"
        f.write_bytes(fixtures.utf8_cn())
        rep = cli.probe_to_report(str(f))
        self.assertEqual(rep["file"]["name"], "utf8.txt")
        self.assertEqual(rep["results"][0]["codec"], "utf-8")
        self.assertIn("plausibility", rep["results"][0])

    def test_probe_missing_file_raises(self):
        with self.assertRaises(FileNotFoundError):
            cli.probe_to_report(str(self.root / "missing.txt"))

    def test_main_probe_outputs_json(self):
        f = self.root / "gbk.txt"
        f.write_bytes(fixtures.gbk_cn())
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = entry.main(["--probe", str(f)])
        self.assertEqual(code, 0)
        rep = json.loads(buf.getvalue())
        self.assertIn(rep["results"][0]["codec"], ("gbk", "gb18030", "gb2312"))

    def test_main_version_and_usage_errors(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(entry.main(["--version"]), 0)
        self.assertEqual(buf.getvalue().strip(), __version__)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(entry.main(["--probe"]), 2)
            self.assertEqual(entry.main(["--nope"]), 2)
            self.assertEqual(entry.main(["--probe", str(self.root / "missing")]), 2)
        self.assertIn("--probe", err.getvalue())

    def test_subprocess_cli_does_not_need_tkinter(self):
        f = self.root / "sample.txt"
        f.write_bytes(fixtures.utf8_cn())
        proc = subprocess.run(
            [sys.executable, "-m", "encoding_tool", "--probe", str(f)],
            capture_output=True, cwd=str(Path(__file__).resolve().parents[2]),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
        rep = json.loads(proc.stdout.decode("utf-8"))
        self.assertEqual(rep["results"][0]["codec"], "utf-8")


if __name__ == "__main__":
    unittest.main()
