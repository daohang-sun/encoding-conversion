"""中文 IME 验证脚本（配合 RUST_DEMO_TRACE=1 的 rust_demo）。

流程：
  1. 启动切片，窗口显示后点击搜索框聚焦，强制切到前台；
  2. 用真实 Win+Space 切到中文输入法（微软拼音），先按一个 n 热身心跳探测：
     若进入组合态会看到 `INPUT mark ...`；输入法服务 ChsIME 偶发冷启动慢，
     未进入组合态时退格清掉并重试几次；
  3. 补敲 i h a o，让微软拼音走真实的 WM_IME_STARTCOMPOSITION /
     WM_IME_COMPOSITION(GCS_COMPSTR) 路径，断言 marked=Some；截屏 ime_1_compose.png
     （含候选窗）；
  4. 发空格上屏，断言 `INPUT commit content="你好" marked=None selected=6..6`
     （UTF-8 光标 6 字节 / UTF-16 为 2 个码元）；截屏 ime_2_commit.png；
  5. 退格两次清空（验证按字符删而不是按字节删）；
  6. 再 Win+Space 切回英文布局，输入 ASCII "txt"（WM_CHAR 直输路径），断言列表
     实时过滤到 34 个 .txt 文件；截屏 ime_3_filter.png。

用法：py -3 ime_check.py [exe 路径]
退出码 0 表示全部通过。
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
user32.SetProcessDPIAware()

TITLE = "Rust Demo — GPUI 切片"
HERE = Path(__file__).parent
ZH = 0x0804  # 中文（简体）键盘布局语言 ID
EN = 0x0409  # 英文（美国）

# ---- Win32 签名 ----
user32.FindWindowW.argtypes = [wt.LPCWSTR, wt.LPCWSTR]
user32.FindWindowW.restype = wt.HWND
user32.GetForegroundWindow.restype = wt.HWND
user32.SetForegroundWindow.argtypes = [wt.HWND]
user32.SetForegroundWindow.restype = wt.BOOL
user32.BringWindowToTop.argtypes = [wt.HWND]
user32.BringWindowToTop.restype = wt.BOOL
user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
user32.ShowWindow.restype = wt.BOOL
user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
user32.GetWindowThreadProcessId.restype = wt.DWORD
user32.AttachThreadInput.argtypes = [wt.DWORD, wt.DWORD, wt.BOOL]
user32.AttachThreadInput.restype = wt.BOOL
user32.GetKeyboardLayout.argtypes = [wt.DWORD]
user32.GetKeyboardLayout.restype = wt.HKL
user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.PostMessageW.restype = wt.BOOL
user32.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
user32.GetWindowRect.restype = wt.BOOL
user32.MapVirtualKeyW.argtypes = [wt.UINT, wt.UINT]
user32.MapVirtualKeyW.restype = wt.UINT
user32.SetFocus.argtypes = [wt.HWND]
user32.SetFocus.restype = wt.HWND
user32.SwitchToThisWindow.argtypes = [wt.HWND, wt.BOOL]
user32.SwitchToThisWindow.restype = None
user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
user32.SetCursorPos.restype = wt.BOOL
user32.mouse_event.argtypes = [wt.DWORD, wt.DWORD, wt.DWORD, wt.DWORD, ctypes.c_void_p]
user32.mouse_event.restype = None
kernel32.GetCurrentThreadId.restype = wt.DWORD


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wt.WORD),
        ("wScan", wt.WORD),
        ("dwFlags", wt.DWORD),
        ("time", wt.DWORD),
        ("dwExtraInfo", ctypes.c_void_p),
    ]


class INPUT_U(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("_pad", ctypes.c_byte * 32)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("u", INPUT_U)]


user32.SendInput.argtypes = [wt.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.SendInput.restype = wt.UINT


def send_key(vk: int, hold: float = 0.012) -> None:
    scan = user32.MapVirtualKeyW(vk, 0)
    for flags in (0, 0x0002):  # 按下 / KEYEVENTF_KEYUP
        ev = INPUT()
        ev.type = 1  # INPUT_KEYBOARD
        ev.u.ki = KEYBDINPUT(vk, scan, flags, 0, None)
        user32.SendInput(1, ctypes.byref(ev), ctypes.sizeof(INPUT))
        time.sleep(hold)


def send_chord(mod_vk: int, key_vk: int) -> None:
    """按住修饰键再敲一下 key，例如 Win+Space 切换输入法。"""
    for vk, up in ((mod_vk, False), (key_vk, False), (key_vk, True), (mod_vk, True)):
        ev = INPUT()
        ev.type = 1
        ev.u.ki = KEYBDINPUT(vk, user32.MapVirtualKeyW(vk, 0), 0x0002 if up else 0, 0, None)
        user32.SendInput(1, ctypes.byref(ev), ctypes.sizeof(INPUT))
        time.sleep(0.03)


def click_at(x: float, y: float) -> None:
    user32.SetCursorPos(int(x), int(y))
    time.sleep(0.08)
    user32.mouse_event(0x0002, 0, 0, 0, None)  # LEFTDOWN
    time.sleep(0.05)
    user32.mouse_event(0x0004, 0, 0, 0, None)  # LEFTUP


def force_foreground(hwnd: int) -> bool:
    user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    cur = kernel32.GetCurrentThreadId()
    target = user32.GetWindowThreadProcessId(hwnd, None)
    user32.SwitchToThisWindow(hwnd, True)
    time.sleep(0.05)
    fg = user32.GetForegroundWindow()
    if fg == hwnd:
        return True
    fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
    attached = []
    for tid in {target, fg_tid} - {0, cur}:
        if user32.AttachThreadInput(cur, tid, True):
            attached.append(tid)
    user32.BringWindowToTop(hwnd)
    user32.SetForegroundWindow(hwnd)
    user32.SetFocus(hwnd)
    for tid in attached:
        user32.AttachThreadInput(cur, tid, False)
    time.sleep(0.2)
    return user32.GetForegroundWindow() == hwnd


def ensure_foreground(hwnd: int, tries: int = 10) -> bool:
    for _ in range(tries):
        if force_foreground(hwnd):
            return True
        time.sleep(0.25)
    return False


def grab_screen(rect: tuple[int, int, int, int], pad_bottom: int, path: Path) -> None:
    from PIL import ImageGrab

    l, t, r, b = rect
    img = ImageGrab.grab(bbox=(l - 8, t - 8, r + 8, min(b + pad_bottom, 1790)), all_screens=True)
    img.save(path)


def main() -> int:
    exe = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "target" / "release" / "rust_demo.exe"
    env = dict(os.environ, RUST_DEMO_TRACE="1")
    proc = subprocess.Popen(
        [str(exe)],
        env=env,
        stderr=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )
    trace: list[str] = []
    lock = threading.Lock()

    def pump() -> None:
        assert proc.stderr is not None
        for line in proc.stderr:
            with lock:
                trace.append(line.rstrip("\n"))

    threading.Thread(target=pump, daemon=True).start()

    def snapshot() -> list[str]:
        with lock:
            return list(trace)

    def wait_inputs(start: int, pred, timeout: float) -> list[str]:
        """等从 start 之后产生的 INPUT 行里出现满足 pred 的行，返回新增的 INPUT 行。"""
        end = time.time() + timeout
        while True:
            lines = [l for l in snapshot()[start:] if l.startswith("INPUT ")]
            if any(pred(l) for l in lines) or time.time() >= end:
                return lines
            time.sleep(0.04)

    hwnd = 0
    for _ in range(400):
        hwnd = user32.FindWindowW(None, TITLE)
        if hwnd:
            break
        time.sleep(0.02)
    if not hwnd:
        print("FAIL: 窗口未出现")
        proc.kill()
        return 1
    print(f"窗口出现 hwnd={hwnd:#x}，pid={proc.pid}")
    time.sleep(1.2)  # 等首帧绘制完成

    # 模拟真实用户：点一下搜索框，让输入框拿到焦点并触发一次重绘
    if not ensure_foreground(hwnd):
        print("FAIL: 未能把切片窗口切到前台（点击前）")
        proc.kill()
        return 1
    rect = wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    w, h = rect.right - rect.left, rect.bottom - rect.top
    click_at(rect.left + w * 0.667, rect.top + h * 0.0675)
    time.sleep(0.45)
    ok_fg = user32.GetForegroundWindow() == hwnd
    if not ok_fg:
        ok_fg = ensure_foreground(hwnd, 6)
    tid = user32.GetWindowThreadProcessId(hwnd, None)
    print(f"前台切换={ok_fg}  该窗口线程键盘布局={user32.GetKeyboardLayout(tid) & 0xFFFF:#06x}")
    if not ok_fg:
        print("FAIL: 未能把切片窗口切到前台，无法可靠注入输入")
        proc.kill()
        return 1

    checks: list[tuple[str, bool, str]] = []

    # ---- 1. 切到中文输入法并热身：按 n 探测是否进入组合态 ----
    composed = False
    attempts = 0
    for attempt in range(8):
        attempts = attempt + 1
        layout = user32.GetKeyboardLayout(tid) & 0xFFFF
        if layout != ZH:
            send_chord(0x5B, 0x20)  # Win+Space
            time.sleep(0.45)
            continue
        base = len(snapshot())
        send_key(0x4E)  # N
        new = wait_inputs(base, lambda l: l.startswith("INPUT mark "), 0.9)
        if any(l.startswith("INPUT mark ") for l in new):
            composed = True
            break
        # 没进组合态：若被当成普通字符上屏了，退格清掉；再给输入法服务一点启动时间
        if any(l.startswith("INPUT commit ") and 'content="n"' in l for l in new):
            send_key(0x08)
            time.sleep(0.15)
        time.sleep(0.5)
    layout = user32.GetKeyboardLayout(tid) & 0xFFFF
    print(f"中文布局={layout:#06x}  组合态探测={'成功' if composed else '失败'}（第 {attempts} 次）")
    checks.append(("切换中文输入法后进入 IME 组合态", composed, ""))

    if composed:
        # 已输入 n 处于组合态，继续补 i h a o
        for vk in (0x49, 0x48, 0x41, 0x4F):  # I H A O
            send_key(vk)
            time.sleep(0.12)
        time.sleep(0.9)
        mark_lines = [l for l in snapshot() if l.startswith("INPUT mark ")]
        last_mark = mark_lines[-1] if mark_lines else ""
        print("组合态追踪：", last_mark or "(无)")
        compose_ok = "marked=Some(" in last_mark and "ni'hao" in last_mark
        checks.append(("组合串 ni'hao 经 WM_IME_COMPOSITION 到达输入框（marked=Some）", compose_ok, last_mark))
    else:
        checks.append(("组合串 ni'hao 经 WM_IME_COMPOSITION 到达输入框（marked=Some）", False, "未进入组合态"))

    grab_screen((rect.left, rect.top, rect.right, rect.bottom), 110, HERE / "ime_1_compose.png")
    print("已截屏 ime_1_compose.png（含候选窗区域）")

    # ---- 2. 空格上屏 ----
    # 注意：组合进行中 GetForegroundWindow() 可能返回输入法的候选窗，不要再强行抢焦点，
    # 否则会打断组合；此时按键仍经由焦点线程交给输入法。
    base = len(snapshot())
    if composed:
        send_key(0x20)
    time.sleep(0.8)
    commit_lines = [l for l in snapshot()[base:] if l.startswith("INPUT commit ")]
    last_commit = commit_lines[-1] if commit_lines else ""
    print("上屏追踪：", last_commit or "(无)")
    commit_ok = (
        composed
        and 'content="你好"' in last_commit
        and "marked=None" in last_commit
        and "selected=6..6" in last_commit
    )
    checks.append(("空格上屏为「你好」，marked 清除，UTF-8 光标 6", commit_ok, last_commit))
    time.sleep(0.35)
    grab_screen((rect.left, rect.top, rect.right, rect.bottom), 40, HERE / "ime_2_commit.png")
    print("已截屏 ime_2_commit.png")

    # ---- 3. 退格两次清空（按字符删，不是按字节删）----
    base = len(snapshot())
    send_key(0x08)
    time.sleep(0.2)
    send_key(0x08)
    time.sleep(0.45)
    ins = [l for l in snapshot()[base:] if l.startswith("INPUT ")]
    cleared = bool(ins) and 'content=""' in ins[-1] and 'content="你"' in " ".join(ins)
    checks.append(("退格按字符删除：你好→你→空", cleared, " | ".join(ins[-2:])))

    # ---- 4. Win+Space 切回英文布局，ASCII 直输 + 过滤联动 ----
    for attempt in range(8):
        if user32.GetKeyboardLayout(tid) & 0xFFFF == EN:
            break
        send_chord(0x5B, 0x20)
        time.sleep(0.45)
    en_layout = user32.GetKeyboardLayout(tid) & 0xFFFF
    time.sleep(0.25)
    print(f"Win+Space 切回英文布局后 layout={en_layout:#06x}")
    base = len(snapshot())
    for vk in (0x54, 0x58, 0x54):  # T X T
        send_key(vk)
        time.sleep(0.1)
    time.sleep(0.6)
    new = snapshot()[base:]
    last_input = [l for l in new if l.startswith("INPUT ")]
    filter_lines = [l for l in snapshot() if l.startswith("FILTER ")]
    ascii_ok = (
        en_layout == EN
        and bool(last_input)
        and 'content="txt"' in last_input[-1]
        and "marked=None" in last_input[-1]
    )
    # 200 个文件里 i % 6 == 0 的都是 .txt，共 34 个
    filter_ok = bool(filter_lines) and filter_lines[-1] == 'FILTER count=34 query="txt" segment=0'
    checks.append(("英文布局下 ASCII 直输得到 txt（WM_CHAR 路径）", ascii_ok, last_input[-1] if last_input else ""))
    checks.append(("输入框内容实时过滤列表：txt → 34 项", filter_ok, filter_lines[-1] if filter_lines else ""))
    time.sleep(0.3)
    grab_screen((rect.left, rect.top, rect.right, rect.bottom), 40, HERE / "ime_3_filter.png")

    user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
    try:
        proc.wait(timeout=6)
    except subprocess.TimeoutExpired:
        proc.kill()

    print("-" * 60)
    failed = 0
    for name, ok, detail in checks:
        print(f"[{'PASS' if ok else 'FAIL'}] {name}")
        if not ok:
            failed += 1
            if detail:
                print(f"       实际：{detail}")
    print("-" * 60)
    if failed:
        print(f"共 {len(checks)} 项，失败 {failed} 项。完整追踪：")
        for l in snapshot():
            print("  ", l)
        return 1
    print(f"共 {len(checks)} 项全部通过。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
