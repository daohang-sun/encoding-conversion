# -*- coding: utf-8 -*-
"""通用界面组件：圆角卡片、扁平按钮、胶囊、分段控件、滚动容器、弹出菜单与下拉。

对外统一从 ``encoding_tool.ui.widgets`` 导入。内部按职责拆分为子模块：
``_base``（绘制基础）、``surface``（圆角表面）、``controls``（交互控件）、
``scroll``（滚动容器 / 表格）、``menu``（弹出菜单 / 下拉）。
"""

from __future__ import annotations

from ._base import (
    bind_click_recursive,
    draw_icon,
    draw_round_rect,
    parent_bg,
    rounded_points,
)
from .controls import (
    CheckBox,
    FlatButton,
    Pill,
    SegmentedControl,
    make_kbd,
    make_pill,
    make_step_badge,
)
from .menu import DropDown, StyledMenu
from .scroll import ScrollFrame, ScrollableTable, SearchEntry
from .surface import Card, HoverRow, RoundedBox

__all__ = [
    "bind_click_recursive",
    "draw_icon",
    "draw_round_rect",
    "parent_bg",
    "rounded_points",
    "RoundedBox",
    "Card",
    "HoverRow",
    "Pill",
    "CheckBox",
    "FlatButton",
    "SegmentedControl",
    "make_step_badge",
    "make_pill",
    "make_kbd",
    "ScrollFrame",
    "SearchEntry",
    "ScrollableTable",
    "StyledMenu",
    "DropDown",
]
