# -*- coding: utf-8 -*-
"""PyInstaller 规格文件：生成绿色版（one-dir）目录。

为什么用 one-dir 而不是 one-file：
  - one-file 每次启动都要把全部内容解压到 %TEMP%，启动慢且会留下临时目录；
  - one-dir 就是一个普通文件夹，拷到 U 盘或别的电脑即可直接运行，符合"绿色版"。

构建：python packaging/build.py
"""

from __future__ import annotations

from pathlib import Path

# PyInstaller exec 这个文件时不会注入 __file__，但会提供 SPECPATH（spec 所在目录）
HERE = Path(SPECPATH).resolve()
ROOT = HERE.parent

block_cipher = None

# 明确列出运行时才导入的模块，避免 PyInstaller 静态分析漏掉
hiddenimports = [
    "encoding_tool",
    "encoding_tool.config",
    "encoding_tool.core",
    "encoding_tool.core.cli",
    "encoding_tool.core.encodings",
    "encoding_tool.core.fslock",
    "encoding_tool.core.log",
    "encoding_tool.core.probe",
    "encoding_tool.core.recent",
    "encoding_tool.core.renamer",
    "encoding_tool.core.report",
    "encoding_tool.core.schemes",
    "encoding_tool.core.textio",
    "encoding_tool.core.workbench",
    "encoding_tool.ui",
    "encoding_tool.ui.dialogs",
    "encoding_tool.ui.dnd",
    "encoding_tool.ui.main_window",
    "encoding_tool.ui.preview_page",
    "encoding_tool.ui.rename_page",
    "encoding_tool.ui.toast",
    "encoding_tool.ui.theme",
    "encoding_tool.ui.widgets",
]

# 构建机装了科学计算/绘图库，本程序一个都用不到；显式排除以免被钩子误拉进来
excludes = [
    "matplotlib", "numpy", "pandas", "scipy", "PIL", "PyQt5", "PyQt6",
    "PySide2", "PySide6", "wx", "IPython", "jupyter", "notebook",
    "pytest", "setuptools", "pip", "wheel", "tkinter.test",
    "test", "unittest.test",
]

# 说明：Windows 代码签名不由 PyInstaller 完成（EXE() 的 codesign_identity 仅用于
# macOS）。需要签名时给 packaging/build.py 传 --sign-pfx / --sign-password-stdin（或设置
# 环境变量 ENCODING_TOOL_SIGN_PFX / ENCODING_TOOL_SIGN_PASSWORD），构建后会自动调用
# signtool.exe 做 SHA-256 签名 + 时间戳；密码通过临时响应文件传递，不进入命令行。
# 未提供证书则跳过并在构建日志中提示。

a = Analysis(
    [str(HERE / "entry.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=[(str(HERE / "app.ico"), ".")],
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="EncodingTool",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,                      # 图形程序，不弹控制台
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(HERE / "app.ico"),
    version=str(HERE / "version_info.txt"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="EncodingTool",
)
