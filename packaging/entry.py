# -*- coding: utf-8 -*-
"""PyInstaller 打包入口。

PyInstaller 需要一个可直接执行的脚本作为入口，而 encoding_tool/__main__.py
使用的是包内相对导入，不能直接作为脚本运行。这里做一层薄转发。

单独运行时等价于 ``python -m encoding_tool``。
"""

from __future__ import annotations

import os
import sys

# 打包后 __file__ 指向 exe 内部路径，把项目根目录加入 sys.path 以便开发期直接运行
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from encoding_tool.__main__ import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
