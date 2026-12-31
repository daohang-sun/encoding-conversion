#!/usr/bin/env python
"""rust_demo 拖边缩放基准脚本（Windows）。

做法：启动 rust_demo（RUST_DEMO_BENCH=1），用 Win32 MoveWindow 以 ~60Hz（每 16ms 一步）
连续改变窗口大小（放大 80 步 + 缩小 80 步），同时收集程序每次 render 打到 stderr 的
`BENCH <ms>` 时间戳，统计拖边期间的实际帧间隔；顺带量冷启动、exe 体积、常驻内存。

用法：
    py -3 rust_demo/bench_resize.py [exe路径]
"""
import ctypes
import ctypes.wintypes as wt
import os
import subprocess
import sys
import time
from pathlib import Path

TITLE = "Rust Demo — GPUI 切片"
WM_CLOSE = 0x0010
TIMER_INTERVAL = 0.016
GROW_STEPS = 70
BASE_W, BASE_H = 1000, 640
DW, DH = 6, 2

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
psapi = ctypes.windll.psapi

user32.FindWindowW.argtypes = [wt.LPCWSTR, wt.LPCWSTR]
user32.FindWindowW.restype = wt.HWND
user32.MoveWindow.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.BOOL]
user32.MoveWindow.restype = wt.BOOL
user32.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
user32.GetWindowRect.restype = wt.BOOL
user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.PostMessageW.restype = wt.BOOL
kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
kernel32.OpenProcess.restype = wt.HANDLE
kernel32.CloseHandle.argtypes = [wt.HANDLE]
kernel32.CloseHandle.restype = wt.BOOL


class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("cb", wt.DWORD),
        ("PageFaultCount", wt.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


psapi.GetProcessMemoryInfo.argtypes = [wt.HANDLE, ctypes.POINTER(PROCESS_MEMORY_COUNTERS), wt.DWORD]
psapi.GetProcessMemoryInfo.restype = wt.BOOL


def read_mem_mb(pid):
    h = kernel32.OpenProcess(0x1000 | 0x0010, False, pid)  # QUERY_LIMITED_INFORMATION | VM_READ
    if not h:
        return None
    try:
        pmc = PROCESS_MEMORY_COUNTERS()
        pmc.cb = ctypes.sizeof(pmc)
        if not psapi.GetProcessMemoryInfo(h, ctypes.byref(pmc), pmc.cb):
            return None
        return pmc.WorkingSetSize / 1048576.0, pmc.PagefileUsage / 1048576.0
    finally:
        kernel32.CloseHandle(h)


def pct(sorted_vals, p):
    if not sorted_vals:
        return float("nan")
    idx = min(len(sorted_vals) - 1, max(0, int(round(p * (len(sorted_vals) - 1)))))
    return sorted_vals[idx]


def main():
    pos = [a for a in sys.argv[1:] if not a.startswith("--")]
    exe = Path(pos[0]) if pos else Path(__file__).parent / "target" / "release" / "rust_demo.exe"
    exe = exe.resolve()
    if not exe.exists():
        print(f"找不到 exe：{exe}")
        return 1
    size_mb = exe.stat().st_size / 1048576.0
    print(f"exe 体积：{size_mb:.2f} MB（{exe}）")

    env = dict(os.environ, RUST_DEMO_BENCH="1")
    t0 = time.perf_counter()
    proc = subprocess.Popen(
        [str(exe)], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace",
    )

    hwnd = 0
    deadline = t0 + 60
    while time.perf_counter() < deadline:
        hwnd = user32.FindWindowW(None, TITLE)
        if hwnd:
            break
        if proc.poll() is not None:
            break
        time.sleep(0.005)
    t_win = time.perf_counter()
    if not hwnd:
        err = ""
        if proc.poll() is not None:
            err = proc.stderr.read()[:2000]
        print("窗口未出现。stderr：", err)
        proc.kill()
        return 1
    print(f"冷启动到窗口出现：{(t_win - t0) * 1000:.0f} ms")

    time.sleep(1.2)
    mem1 = read_mem_mb(proc.pid)
    if mem1:
        print(f"空闲内存：WorkingSet {mem1[0]:.1f} MB / 私有提交 {mem1[1]:.1f} MB")

    # 先把窗口收进屏幕内（初始窗口在 200% DPI 下几乎占满 1440x900 的逻辑工作区，
    # 放大后会越出屏幕；贴边/越界时 GPUI 会停帧，见 README 的说明）
    user32.MoveWindow(hwnd, 10, 10, BASE_W, BASE_H, True)
    time.sleep(0.3)
    rect = wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    x, y = rect.left, rect.top
    w0, h0 = rect.right - rect.left, rect.bottom - rect.top
    print(f"起始窗口外框：{w0}x{h0}，步进 +{DW}/+{DH} px × {GROW_STEPS} 步往返，节拍 {TIMER_INTERVAL * 1000:.0f} ms")

    next_t = time.perf_counter()
    t_move_start = next_t
    for i in range(GROW_STEPS):
        user32.MoveWindow(hwnd, x, y, w0 + DW * i, h0 + DH * i, True)
        next_t += TIMER_INTERVAL
        time.sleep(max(0.0, next_t - time.perf_counter()))
    for i in range(GROW_STEPS, 0, -1):
        user32.MoveWindow(hwnd, x, y, w0 + DW * i, h0 + DH * i, True)
        next_t += TIMER_INTERVAL
        time.sleep(max(0.0, next_t - time.perf_counter()))
    t_move_end = time.perf_counter()
    total_steps = GROW_STEPS * 2
    move_span_ms = (t_move_end - t_move_start) * 1000.0

    time.sleep(0.8)
    mem2 = read_mem_mb(proc.pid)
    if mem2:
        print(f"缩放后内存：WorkingSet {mem2[0]:.1f} MB / 私有提交 {mem2[1]:.1f} MB")

    user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
    try:
        out, err = proc.communicate(timeout=15)
    except subprocess.TimeoutExpired:
        proc.kill()
        out, err = proc.communicate()

    stamps = []
    for line in (err or "").splitlines():
        if line.startswith("BENCH "):
            try:
                stamps.append(float(line.split()[1]))
            except ValueError:
                pass
    if len(stamps) < 3:
        print("render 时间戳太少：", (err or "")[:800])
        return 1
    first = stamps[0]

    # 把脚本时钟映射到 app 的 BENCH 时钟：以窗口出现时刻 ≈ 首帧时刻对齐，前端放宽 150ms
    lo = first + (t_move_start - t_win) * 1000.0 - 150.0
    hi = first + (t_move_end - t_win) * 1000.0 + 400.0
    frames = [t for t in stamps if lo <= t <= hi]
    deltas = sorted(b - a for a, b in zip(frames, frames[1:]))
    if not deltas:
        print("拖边期间没有采到帧")
        return 1
    avg = sum(deltas) / len(deltas)
    print("—" * 56)
    print(f"拖边窗口：{total_steps} 步 / {move_span_ms:.0f} ms（脚本按 {TIMER_INTERVAL * 1000:.0f} ms 节拍发出 {total_steps} 次 MoveWindow）")
    print(f"期间渲染帧数：{len(frames)}  →  等效帧率 {len(frames) / (move_span_ms / 1000.0):.1f} fps（相对 60Hz 每步一帧应约 {total_steps} 帧）")
    print(f"帧间隔 ms：avg {avg:.1f} / p50 {pct(deltas, 0.50):.1f} / p95 {pct(deltas, 0.95):.1f} / max {deltas[-1]:.1f}")
    inner = sum(1 for d in deltas if d <= 20.0)
    print(f"间隔 ≤20ms 的帧占比：{inner}/{len(deltas)} = {inner / len(deltas) * 100:.0f}%")
    if "--dump" in sys.argv:
        print("帧时间戳(相对窗口出现)与间隔：")
        prev = None
        for t in frames:
            d = "" if prev is None else f"  +{t - prev:.1f}"
            print(f"  {t - first:9.1f}{d}")
            prev = t
        print(f"  [lo={lo - first:.1f} hi={hi - first:.1f}; t_move_start_rel={(t_move_start - t_win) * 1000:.1f} t_move_end_rel={(t_move_end - t_win) * 1000:.1f}]")
    print("—" * 56)
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    sys.exit(main())
