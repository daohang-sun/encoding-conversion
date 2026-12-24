# -*- coding: utf-8 -*-
"""一键构建绿色版 exe。

用法：
    python packaging/build.py            # 构建
    python packaging/build.py --clean    # 先清理再构建
    python packaging/build.py --sign-pfx cert.pfx --sign-password-stdin < password.txt
                                         # 签名（密码从标准输入读取，不进命令行）

产物：
  dist/EncodingTool/                     绿色版文件夹（免安装，整个拷走即可运行）
  dist/EncodingTool-portable-<版本>.zip  便携压缩包（解压即用，可直接放 U 盘）
"""

from __future__ import annotations

import argparse
import getpass
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DIST = ROOT / "dist"
BUILD = ROOT / "build"
OUT = DIST / "EncodingTool"

GREEN_README = """编码转换工具 · 绿色版
======================

【怎么用】
  双击 EncodingTool.exe 即可运行。不需要安装，不需要装 Python，
  不需要联网。绿色版默认是便携模式（见下方「数据与日志」）：整个
  EncodingTool 文件夹拷到 U 盘或其他电脑，双击就能用，使用记录也跟着走。

【重要】不要只拷 exe
  exe 依赖同目录下的 _internal 文件夹，必须整个文件夹一起拷贝。

【功能】
  1. 文件名转换：批量修复 GBK ↔ Shift_JIS 等编码不一致造成的文件名乱码。
     左侧「+」添加文件 / 文件夹后，按文件名自动识别候选编码方案，点选
     即预览；支持递归、冲突预检（右键自动编号避让）、执行失败重试与
     持久化撤销（重启后仍可撤销）。审核表每行可点「预览」跳转文本诊断，
     从审核表进入时「带回编码并返回」只覆盖该文件的源编码。
  2. 文本诊断与预览：一次性按 20 多种编码探测文本，候选点选即预览、标注
     可疑字符并可定位，支持显示全文、转码另存（自动备份 + 原子写）、
     复制全文、外部程序打开，或导出诊断报告。

【界面】
  左侧栏为工作区导航（文件名转换 / 文本诊断）、「当前任务」路径列表与
  最近处理；右侧上下文栏显示当前页的任务进展与快捷操作；底部状态栏显示
  进度条与当前页元信息，可展开运行日志。
  菜单：文件（添加文件 / 打开文本文件 / 最近打开 / 退出）、工具、帮助。
  菜单栏支持键盘操作：Alt+F / Alt+T / Alt+H 直接打开，Tab 聚焦后
  Enter 或空格打开，← → 在菜单项之间移动。

【操作要点】
  · 审核表的「行高亮」和「☑ 勾选」是两回事：高亮只表示当前焦点行，
    只有点第 1 列的 ☑ / ☐ 才会加入或移出待执行清单。
  · 执行结果摘要条常驻在表格下方，高度固定，不会挤压表格或遮挡数据；
    可一键撤销本次、打开所在目录，或点 ✕ 收起。
  · 没有可撤销记录时「撤销上次」按钮为灰色。
  · Ctrl+O 跟随当前页面：在文件名转换页是添加文件，在文本诊断页是打开文本。

【拖拽与最近文件】
  把单个文本文件拖进窗口会直接进入文本诊断；拖入多个文件或文件夹会加入
  文件名转换列表。侧栏「最近处理」显示前 3 条，「查看全部」与菜单
  「文件 → 最近打开」保留最近 10 个文件。

【命令行】
  EncodingTool.exe --probe 文件.txt
  会以 JSON 格式输出编码探测结果，方便脚本调用。
  （也可用 python -m encoding_tool --probe 文件.txt）

【数据与日志】
  绿色版默认是「便携模式」：exe 同目录有 portable.ini，日志、撤销记录、
  最近文件清单都写进同目录的 data\\ 文件夹。把整个文件夹拷到 U 盘，
  换一台电脑打开，之前处理过的记录也会跟着走
  （菜单「工具 → 打开用户数据目录」可直接查看）。
  · U 盘写保护 / 只读介质无法写入 data\\ 时，程序自动改用本机
    %LOCALAPPDATA%\\EncodingTool，不影响使用。
  · 想固定用本机数据（不随文件夹走）：删除同目录的 portable.ini。
  · 也可以用环境变量 ENCODING_TOOL_DATA_DIR 强制指定数据目录（优先级最高）。

【U 盘便携用法】
  1. 解压 EncodingTool-portable-*.zip（或直接拷贝 EncodingTool 文件夹）
     到 U 盘，保持 portable.ini、_internal 与 exe 在同一层。
  2. 在任意电脑双击 U 盘里的 EncodingTool.exe 即可，无需安装。
  3. 使用记录保存在 U 盘 EncodingTool\\data\\，拔掉 U 盘不留本机痕迹；
     拷贝整个文件夹到别处，记录一并带走。

【卸载】
  直接删除本文件夹即可（便携模式下日志、撤销记录都在文件夹内的 data\\），
  不留注册表残留；若删除过 portable.ini 用本机模式，再删除
  %LOCALAPPDATA%\\EncodingTool。
"""


# 便携模式标记文件：位于 exe 同目录，存在即让程序把数据写进同目录 data\
PORTABLE_INI = """; 便携模式标记：保留本文件时，日志 / 撤销记录 / 最近文件写入同目录的 data 文件夹，
; 整个文件夹拷到 U 盘即可随身携带使用记录。
; 删除本文件后改用本机 %LOCALAPPDATA%\\EncodingTool 存放数据。
[portable]
data_dir = data
"""


def read_version(root: Path = ROOT) -> str:
    """从 encoding_tool/__init__.py 读取版本号（不 import 包，避免构建脚本受运行环境影响）。"""
    init = root / "encoding_tool" / "__init__.py"
    try:
        text = init.read_text(encoding="utf-8")
    except OSError:
        return "0.0.0"
    m = re.search(r'__version__\s*=\s*["\']([^"\']+)["\']', text)
    return m.group(1) if m else "0.0.0"


def write_portable_marker(out_dir: Path) -> Path:
    """在绿色版目录写入 portable.ini，使其默认启用便携数据目录。"""
    marker = out_dir / "portable.ini"
    marker.write_text(PORTABLE_INI, encoding="utf-8-sig")
    return marker


def build_portable_zip(out_dir: Path, zip_path: Path,
                       exclude_top: tuple[str, ...] = ("data",)) -> Path:
    """把整个绿色版文件夹压成 zip（顶层保留 out_dir 名字，解压即得文件夹）。

    跳过顶层运行时数据目录（如 data/），避免把本机使用记录打进分发包。
    """
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    base = out_dir.parent
    folder = out_dir.name
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED,
                         compresslevel=6) as zf:
        for path in sorted(out_dir.rglob("*")):
            rel = path.relative_to(out_dir)
            if rel.parts and rel.parts[0] in exclude_top:
                continue
            if not path.is_file():
                continue
            zf.write(path, arcname=f"{folder}/{rel.as_posix()}")
    return zip_path


def _run(cmd: list[str]) -> int:
    print("$", " ".join(str(c) for c in cmd), flush=True)
    return subprocess.call(cmd, cwd=str(ROOT))


def find_signtool(explicit: str | None = None) -> str | None:
    """查找 Windows SDK 的 signtool.exe（供可选代码签名使用，T-I）。"""
    if explicit:
        return explicit if Path(explicit).is_file() else None
    found = shutil.which("signtool")
    if found:
        return found
    roots = []
    for env_name in ("ProgramFiles(x86)", "ProgramFiles"):
        base = os.environ.get(env_name)
        if base:
            roots.append(Path(base) / "Windows Kits" / "10" / "bin")
    for root in roots:
        if not root.is_dir():
            continue
        candidates = sorted(root.glob("*/x64/signtool.exe"), reverse=True)
        if not candidates:
            candidates = sorted(root.glob("*/x86/signtool.exe"), reverse=True)
        if candidates:
            return str(candidates[0])
    return None


def _response_arg(arg: str) -> str:
    """signtool 响应文件参数：含空白 / 引号时加双引号，避免路径含空格被拆成多个参数。"""
    text = str(arg)
    if text and not any(ch.isspace() or ch == '"' for ch in text):
        return text
    return '"' + text.replace('"', '\\"') + '"'


def sign_executable(
    exe: Path,
    pfx_path: str,
    password: str = "",
    *,
    signtool: str | None = None,
    timestamp_url: str = "http://timestamp.digicert.com",
) -> bool:
    """用 signtool 对 exe 做 SHA-256 代码签名（可选，需提供 PFX 证书）。

    密码不进入 signtool 的命令行：有密码时写入临时响应文件（SignTool 官方
    支持 ``@file``，每行一个参数），调用后立即删除。命令行只显示响应文件
    路径，避免同机进程列表泄露证书密码。
    """
    tool = find_signtool(signtool)
    if not tool:
        print("签名失败：未找到 signtool.exe，请安装 Windows SDK 或通过 --signtool 指定")
        return False
    if not Path(pfx_path).is_file():
        print(f"签名失败：证书文件不存在：{pfx_path}")
        return False
    args = ["sign", "/fd", "SHA256", "/f", str(pfx_path)]
    if password:
        args += ["/p", password]
    if timestamp_url:
        args += ["/tr", timestamp_url, "/td", "SHA256"]
    args.append(str(exe))

    response_file: str | None = None
    if password:
        try:
            fd, response_file = tempfile.mkstemp(
                prefix=".signtool_", suffix=".rsp", dir=tempfile.gettempdir(),
            )
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                for arg in args:
                    fh.write(_response_arg(arg) + "\n")
            try:
                os.chmod(response_file, 0o600)
            except OSError:
                pass
            cmd = [tool, f"@{response_file}"]
            print("$", tool, f"@{response_file}（密码已写入临时响应文件，结束后删除）", flush=True)
            return subprocess.call(cmd, cwd=str(ROOT)) == 0
        except OSError as exc:
            print(f"签名失败：{exc}")
            return False
        finally:
            if response_file:
                try:
                    os.unlink(response_file)
                except OSError:
                    pass

    cmd = [tool, *args]
    print("$", " ".join(str(c) for c in cmd), flush=True)
    try:
        return subprocess.call(cmd, cwd=str(ROOT)) == 0
    except OSError as exc:
        print(f"签名失败：{exc}")
        return False


def _read_sign_password(from_stdin: bool) -> str:
    """读取证书密码：标准输入 > 环境变量 > 交互式安全输入。"""
    if from_stdin:
        return sys.stdin.readline().rstrip("\r\n")
    env_password = os.environ.get("ENCODING_TOOL_SIGN_PASSWORD", "")
    if env_password:
        print("使用环境变量 ENCODING_TOOL_SIGN_PASSWORD 中的证书密码")
        return env_password
    if sys.stdin.isatty():
        return getpass.getpass("PFX 证书密码（无密码直接回车）：")
    print("签名需要证书密码：请用 --sign-password-stdin 从标准输入传入，"
          "或设置 ENCODING_TOOL_SIGN_PASSWORD；无密码 PFX 可用 --sign-password-stdin 输入空行")
    raise SystemExit(1)


def main() -> int:
    parser = argparse.ArgumentParser(description="构建绿色版 exe")
    parser.add_argument("--clean", action="store_true", help="构建前清理 dist/build")
    parser.add_argument("--python", default=sys.executable, help="用于构建的 Python 解释器")
    parser.add_argument("--sign-pfx", default=os.environ.get("ENCODING_TOOL_SIGN_PFX", ""),
                        help="代码签名证书 .pfx 路径（也可用环境变量 ENCODING_TOOL_SIGN_PFX）")
    parser.add_argument("--sign-password-stdin", action="store_true",
                        help="从标准输入读取证书密码（不进入命令行；空行表示无密码 PFX）")
    parser.add_argument("--sign-timestamp", default="http://timestamp.digicert.com",
                        help="时间戳服务器（默认 DigiCert）")
    parser.add_argument("--signtool", default="", help="signtool.exe 路径（默认自动查找）")
    args = parser.parse_args()

    py = args.python
    print(f"构建解释器: {py}")

    # 先确认这个解释器带 tkinter —— 缺 tkinter 的 Python 打包出来的 exe 起不来
    check = subprocess.run(
        [py, "-c", "import tkinter, PyInstaller; print('tkinter', tkinter.TkVersion, '| PyInstaller', PyInstaller.__version__)"],
        capture_output=True, text=True,
    )
    if check.returncode != 0:
        print("构建失败：解释器缺少 tkinter 或 PyInstaller")
        print(check.stderr.strip())
        return 1
    print(check.stdout.strip())

    if args.clean:
        for target in (DIST, BUILD):
            if target.exists():
                print(f"清理 {target}")
                shutil.rmtree(target, ignore_errors=True)

    icon_path = HERE / "app.ico"
    icon_src = HERE / "make_icon.py"
    need_icon = not icon_path.exists()
    if not need_icon and icon_src.exists():
        try:
            need_icon = icon_src.stat().st_mtime > icon_path.stat().st_mtime
        except OSError:
            need_icon = False
    if need_icon:
        print("图标缺失或 make_icon.py 已更新，重新生成…")
        if _run([py, str(icon_src)]) != 0:
            if icon_path.exists():
                print("警告：图标生成失败，继续使用现有 app.ico")
            else:
                return 1

    t0 = time.perf_counter()
    code = _run([
        py, "-m", "PyInstaller",
        str(HERE / "encoding_tool.spec"),
        "--noconfirm",
        "--distpath", str(DIST),
        "--workpath", str(BUILD),
    ])
    if code != 0:
        print("PyInstaller 构建失败")
        return code

    exe = OUT / "EncodingTool.exe"
    if not exe.exists():
        print(f"未找到产物: {exe}")
        return 1

    (OUT / "使用说明.txt").write_text(GREEN_README, encoding="utf-8-sig")
    write_portable_marker(OUT)

    # 可选代码签名（T-I）：提供 PFX 时调用 signtool，未提供则明确提示
    if args.sign_pfx:
        sign_password = _read_sign_password(args.sign_password_stdin)
        if not sign_executable(
            exe, args.sign_pfx, sign_password,
            signtool=args.signtool, timestamp_url=args.sign_timestamp,
        ):
            print("代码签名失败，构建产物未签名")
            return 1
        print(f"代码签名完成: {exe}")
    else:
        print("未提供代码签名证书，跳过签名（exe 未签名，SmartScreen 可能提示未知发布者）")

    # 便携压缩包（签名之后再打包，保证 exe 是最终版本）
    version = read_version()
    zip_path = build_portable_zip(OUT, DIST / f"EncodingTool-portable-{version}.zip")

    size = sum(f.stat().st_size for f in OUT.rglob("*")
               if f.is_file() and f.relative_to(OUT).parts[:1] != ("data",))
    print(f"\n构建完成，用时 {time.perf_counter() - t0:.1f}s")
    print(f"产物目录: {OUT}")
    print(f"可执行文件: {exe}  ({exe.stat().st_size / 1024 / 1024:.1f} MB)")
    print(f"目录总大小: {size / 1024 / 1024:.1f} MB")
    print(f"便携压缩包: {zip_path}  ({zip_path.stat().st_size / 1024 / 1024:.1f} MB)")
    print(f"（便携模式已启用：portable.ini + data\\ 随文件夹/U 盘一起走）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
