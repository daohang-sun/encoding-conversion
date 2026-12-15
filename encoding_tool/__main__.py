# -*- coding: utf-8 -*-
"""入口：python -m encoding_tool（GUI）或 --probe <文件>（CLI JSON 输出）。

DPI 设置与日志配置仅在启动 GUI 时执行；CLI 模式不导入 tkinter。
"""

from __future__ import annotations

import json
import sys

USAGE = """编码转换工具

用法：
  python -m encoding_tool                 启动图形界面
  python -m encoding_tool --probe <文件>  探测文本编码并输出 JSON 诊断结果
  python -m encoding_tool --version       显示版本
  python -m encoding_tool --help          显示本帮助
"""


def _install_excepthook(logger) -> None:
    """把未捕获异常写进日志并弹窗。

    打包成无控制台的 exe 后，tkinter 回调里的异常默认只会打印到已不存在的
    stderr，用户看到的是"点了没反应"。这里统一接管，保证问题可追溯。
    """
    import tkinter as tk
    from tkinter import messagebox

    def hook(exc_type, exc_value, exc_tb):
        if issubclass(exc_type, KeyboardInterrupt):
            return
        logger.error("未捕获异常", exc_info=(exc_type, exc_value, exc_tb))
        try:
            root = tk._default_root
            if root is not None and root.winfo_exists():
                messagebox.showerror(
                    "程序错误",
                    f"发生未预期的错误：\n{exc_type.__name__}: {exc_value}\n\n"
                    "详细信息已写入日志（工具 → 显示/隐藏日志面板）。",
                    parent=root,
                )
        except Exception:
            pass

    sys.excepthook = hook


def _emit_json(obj) -> None:
    """向 stdout 输出 UTF-8 JSON；终端编码不支持时退回 ASCII 转义。"""
    text = json.dumps(obj, ensure_ascii=False, indent=2)
    stream = sys.stdout
    try:
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8")
            except Exception:
                pass
        stream.write(text + "\n")
        stream.flush()
    except UnicodeEncodeError:
        stream.write(json.dumps(obj, ensure_ascii=True, indent=2) + "\n")
        stream.flush()


def _run_cli(argv: list[str]) -> int | None:
    """处理命令行参数；返回退出码，返回 None 表示启动 GUI。"""
    from . import __version__

    if not argv:
        return None
    if argv[0] in ("-h", "--help", "/?"):
        sys.stdout.write(USAGE)
        return 0
    if argv[0] == "--version":
        sys.stdout.write(f"{__version__}\n")
        return 0
    if argv[0] == "--probe":
        if len(argv) < 2 or not argv[1]:
            sys.stderr.write("错误：--probe 需要一个文件路径\n" + USAGE)
            return 2
        path = argv[1]
        from .core import cli

        try:
            rep = cli.probe_to_report(path)
        except FileNotFoundError:
            sys.stderr.write(f"错误：文件不存在：{path}\n")
            return 2
        except OSError as exc:
            sys.stderr.write(f"错误：读取文件失败：{exc}\n")
            return 1
        _emit_json(rep)
        return 0
    sys.stderr.write(f"错误：未知参数：{argv[0]}\n" + USAGE)
    return 2


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    cli_code = _run_cli(args)
    if cli_code is not None:
        return cli_code

    from .ui import theme as ui_theme

    dpi_level = ui_theme.setup_dpi()

    from .core.log import configure_logging
    logger = configure_logging()
    logger.info("启动 编码转换工具（DPI 感知: %s）", dpi_level)

    import tkinter as tk

    try:
        root = tk.Tk()
    except Exception as exc:
        logger.exception("创建 Tk 窗口失败")
        print(f"无法创建图形界面: {exc}", file=sys.stderr)
        return 1

    _install_excepthook(logger)

    from .ui.main_window import MainWindow
    try:
        MainWindow(root)
    except Exception:
        logger.exception("初始化主窗口失败")
        try:
            root.destroy()
        except Exception:
            pass
        raise
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
