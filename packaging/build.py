# -*- coding: utf-8 -*-
"""一键构建绿色版 exe。

用法：
    python packaging/build.py            # 构建
    python packaging/build.py --clean    # 先清理再构建
    python packaging/build.py --sign-pfx cert.pfx --sign-password-stdin < password.txt
                                         # 签名（密码从标准输入读取，不进命令行）

产物：dist/EncodingTool/  （整个文件夹拷走即可运行，无需安装、无需 Python）
"""

from __future__ import annotations

import argparse
import getpass
import os
import shutil
import subprocess
import sys
import tempfile
import time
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
  不需要联网。整个 EncodingTool 文件夹可以随便拷贝到别的电脑或 U 盘。

【重要】不要只拷 exe
  exe 依赖同目录下的 _internal 文件夹，必须整个文件夹一起拷贝。

【功能】
  1. 文件名转换：批量修复 GBK ↔ Shift_JIS 等编码不一致造成的文件名乱码，
     支持递归、冲突预检、持久化撤销（重启后仍可撤销）。审核表每行可点
     「预览」跳转文本诊断，确认编码后「带回编码并返回」再执行。
  2. 文本诊断与预览：一次性按 20 多种编码探测文本，候选点选即预览、标注
     可疑字符并可定位，支持显示全文、转码另存（自动备份 + 原子写）、
     复制全文、外部程序打开，或导出诊断报告。

【界面】
  左侧栏为工作区导航（文件名转换 / 文本诊断）与最近处理；底部状态栏显示
  进度条与当前页元信息，可展开运行日志。

【拖拽与最近文件】
  把单个文本文件拖进窗口会直接进入文本诊断；拖入多个文件或文件夹会加入
  文件名转换列表。侧栏「最近处理」显示前 3 条，「查看全部」与菜单
  「文件 → 最近打开」保留最近 10 个文件。

【命令行】
  EncodingTool.exe --probe 文件.txt
  会以 JSON 格式输出编码探测结果，方便脚本调用。
  （也可用 python -m encoding_tool --probe 文件.txt）

【数据与日志】
  日志、撤销记录、最近文件清单放在 %LOCALAPPDATA%\\EncodingTool
  （菜单「工具 → 打开用户数据目录」可直接查看）。
  想让程序把数据放在别处，可以设置环境变量 ENCODING_TOOL_DATA_DIR。

【卸载】
  直接删除本文件夹，再删除 %LOCALAPPDATA%\\EncodingTool 即可，不留注册表残留。
"""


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
                    fh.write(arg + "\n")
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

    if not (HERE / "app.ico").exists():
        print("图标不存在，先生成…")
        if _run([py, str(HERE / "make_icon.py")]) != 0:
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

    size = sum(f.stat().st_size for f in OUT.rglob("*") if f.is_file())
    print(f"\n构建完成，用时 {time.perf_counter() - t0:.1f}s")
    print(f"产物目录: {OUT}")
    print(f"可执行文件: {exe}  ({exe.stat().st_size / 1024 / 1024:.1f} MB)")
    print(f"目录总大小: {size / 1024 / 1024:.1f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
