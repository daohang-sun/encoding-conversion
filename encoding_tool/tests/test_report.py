# -*- coding: utf-8 -*-
"""诊断报告导出测试（T-18）。"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from encoding_tool.core import probe
from encoding_tool.core.report import build_report, export_report, render_markdown
from encoding_tool.tests import fixtures


class TestReport(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def _report(self):
        data = fixtures.mojibake_kunjinkao()
        results = probe.probe_all(data, filename="moji.txt")
        report = build_report(str(self.root / "moji.txt"), data, results, size_bytes=len(data))
        return report

    def test_build_report_fields(self):
        report = self._report()
        self.assertIn("file", report)
        self.assertIn("generated_at", report)
        self.assertGreaterEqual(len(report["results"]), 15)
        first = report["results"][0]
        for key in ("codec", "score", "plausibility", "counts", "top_anomalies"):
            self.assertIn(key, first)
        self.assertLessEqual(len(first["top_anomalies"]), 5)

    def test_markdown_contains_key_info(self):
        report = self._report()
        md = render_markdown(report)
        self.assertIn("文本编码诊断报告", md)
        self.assertIn("moji.txt", md)
        self.assertIn("换行风格", md)
        self.assertIn("utf-8", md)

    def test_export_json_and_md(self):
        report = self._report()
        json_path = self.root / "report.json"
        export_report(json_path, report)
        loaded = json.loads(json_path.read_text(encoding="utf-8"))
        self.assertEqual(loaded["file"]["name"], "moji.txt")
        self.assertGreaterEqual(len(loaded["results"]), 15)

        md_path = self.root / "report.md"
        export_report(md_path, report)
        self.assertIn("编码候选评分", md_path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
