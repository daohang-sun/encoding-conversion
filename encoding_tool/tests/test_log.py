# -*- coding: utf-8 -*-
"""日志模块测试（T-03）。"""

from __future__ import annotations

import logging
import tempfile
import unittest
from pathlib import Path

from encoding_tool.core import log as core_log


class TestLogging(unittest.TestCase):
    def test_configure_creates_expected_layout_and_rotates(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            log_dir = base / "logs"
            logger = core_log.configure_logging(log_dir)
            logger.info("hello log")
            log_file = log_dir / "app.log"
            self.assertTrue(log_file.exists())
            content = log_file.read_text(encoding="utf-8")
            self.assertIn("hello log", content)
            self.assertIn("INFO", content)
            self.assertIn("encoding_tool", content)

            # 写入超过 1 MiB 触发轮转
            big = "x" * 20000
            for _ in range(70):
                logger.info(big)
            for handler in logger.handlers:
                handler.flush()
            self.assertTrue((log_dir / "app.log.1").exists())
            # 只创建 logs 目录与日志文件，不创建其他非预期目录
            self.assertEqual([p.name for p in base.iterdir()], ["logs"])
            for handler in list(logger.handlers):
                handler.close()
                logger.removeHandler(handler)


if __name__ == "__main__":
    unittest.main()
