"""便携版打包脚本：把 release 版 EncodingTool.exe、原版图标与说明打成 zip。

用法（在 rust_demo 目录下）：
    py package_portable.py            # 先确保已 cargo build --release
输出：
    ../dist/EncodingTool-Rust-portable-4.4.0/EncodingTool.exe
    ../dist/EncodingTool-Rust-portable-4.4.0/README.txt
    ../dist/EncodingTool-Rust-portable-4.4.0.zip
"""

import os
import shutil
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIST = ROOT.parent / "dist"
NAME = "EncodingTool-Rust-portable-4.4.0"
OUT = DIST / NAME
EXE = ROOT / "target" / "release" / "EncodingTool.exe"

README_TEXT = """编码转换工具 v4.4.0（Rust + GPUI 便携版）
================================================

单文件绿色版：直接运行 EncodingTool.exe，无需安装，不写注册表。

主要功能
- 文件名乱码修复：自动检测编码方案（编码方案卡内提示条）→「一键修复」/执行重命名，支持撤销。
- 文本诊断：编码探测、候选预览、可疑字符定位、另存为（严格预检/备份/原子写/复验）。
- 文本内容自动修复：双重编码乱码（如 UTF-8 被按 Latin-1/GBK 解读）可预览并另存或覆盖（自动 .bak）。
- 目录监控：监控目录新增/改名的乱码文件名，自动加入任务并扫描。
- 批量文本修复、方案规则记忆、运行日志、诊断报告导出。
- 快捷键：Ctrl+O 打开、Ctrl+1/2/3 切换工作区、Ctrl+L 日志、Ctrl+Z 撤销、Ctrl+A 全选、
  Ctrl+D 取消选中、Ctrl+S 另存为、Ctrl+F 搜索、Enter 执行主按钮、F1 关于、F5 刷新、Esc 取消/关闭。

用户数据目录：%LOCALAPPDATA%\\EncodingTool（日志、最近记录、撤销日志、规则）。
"""


def main() -> int:
    if not EXE.is_file():
        print(f"未找到 {EXE}，请先在 rust_demo 下执行 cargo build --release")
        return 1
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    shutil.copy2(EXE, OUT / "EncodingTool.exe")
    (OUT / "README.txt").write_text(README_TEXT, encoding="utf-8")
    zip_path = DIST / f"{NAME}.zip"
    if zip_path.exists():
        zip_path.unlink()
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(OUT.iterdir()):
            z.write(p, arcname=f"{NAME}/{p.name}")
    size = zip_path.stat().st_size
    print(f"已生成：{OUT}（{EXE.stat().st_size / 1024 / 1024:.2f} MB exe）")
    print(f"压缩包：{zip_path}（{size / 1024 / 1024:.2f} MB）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
