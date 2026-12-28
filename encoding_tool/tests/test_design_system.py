# -*- coding: utf-8 -*-
"""设计系统与组件包结构回归：禁止 UI 散落硬编码色值、组件公开导出完整。"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

_UI_DIR = Path(__file__).resolve().parents[1] / "ui"
# 仅允许「透明色键」这类技术色值；主题色一律走 Colors / Components 令牌。
_ALLOWED_HEX = {"#FE00FE"}
_HEX_RE = re.compile(r"#[0-9A-Fa-f]{6}\b")


class TestDesignTokens(unittest.TestCase):
    def test_ui_modules_have_no_stray_hex_colors(self):
        offenders: list[str] = []
        for path in sorted(_UI_DIR.rglob("*.py")):
            text = path.read_text(encoding="utf-8")
            for lineno, line in enumerate(text.splitlines(), start=1):
                for match in _HEX_RE.finditer(line):
                    if match.group(0).upper() not in _ALLOWED_HEX:
                        offenders.append(f"{path.name}:{lineno} {match.group(0)}")
        self.assertEqual(offenders, [], "UI 颜色应统一使用 config.Colors 令牌")

    def test_semantic_tokens_exist(self):
        from encoding_tool.config import Colors

        for name in ("FG_ON_ACCENT", "HEADER_TEXT", "HEADER_MUTED", "HEADER_TRACK"):
            self.assertTrue(getattr(Colors, name), f"缺少颜色令牌 {name}")


class TestWidgetsPackage(unittest.TestCase):
    def test_public_api_reexports_from_submodules(self):
        from encoding_tool.ui import widgets

        expected_modules = {
            "RoundedBox": "surface",
            "Card": "surface",
            "HoverRow": "surface",
            "Pill": "controls",
            "CheckBox": "controls",
            "FlatButton": "controls",
            "SegmentedControl": "controls",
            "ScrollFrame": "scroll",
            "SearchEntry": "scroll",
            "ScrollableTable": "scroll",
            "make_step_badge": "controls",
            "make_pill": "controls",
            "make_kbd": "controls",
            "StyledMenu": "menu",
            "DropDown": "menu",
            "draw_icon": "_base",
            "draw_round_rect": "_base",
            "parent_bg": "_base",
        }
        for name in widgets.__all__:
            self.assertTrue(hasattr(widgets, name), f"__all__ 声明了不存在的导出 {name}")
        for name, sub in expected_modules.items():
            obj = getattr(widgets, name)
            self.assertEqual(
                obj.__module__, f"encoding_tool.ui.widgets.{sub}",
                f"{name} 应来自 widgets.{sub}",
            )


if __name__ == "__main__":
    unittest.main()
