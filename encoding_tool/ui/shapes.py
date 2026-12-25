# -*- coding: utf-8 -*-
"""抗锯齿形状渲染：超采样到 PhotoImage（零第三方依赖）。

Tk canvas 的 ``create_oval`` / 圆角矩形是硬边光栅化，高 DPI 下圆形边缘有
明显毛边。这里把形状按 ``ss×`` 超采样、逐像素求覆盖率并与**已知底色**混合
（本项目表面均为纯色，边缘直接与底色插值），输出原尺寸 PhotoImage。

用法::

    shapes.aa_clear(canvas)                    # 替代 delete("all")（释放引用）
    shapes.draw_circle(canvas, cx, cy, d, fill=..., bg=...)   # 圆心定位
    shapes.draw_ring(canvas, cx, cy, d, thickness=2, fill=..., bg=...)
    shapes.draw_rrect(canvas, x, y, w, h, r, fill=..., bg=...)  # 左上角定位
    shapes.draw_pill(canvas, x, y, w, h, fill=..., bg=...)      # 胶囊（r=h/2）

图片引用由本模块挂在 canvas 上（``_aa_imgs``），随 canvas 销毁自动释放；
缓存按 (尺寸, 形状, 颜色) 键控并限量，滚动条等动态尺寸不会撑爆内存。
"""

from __future__ import annotations

import tkinter as tk
from collections import OrderedDict

from .animation import mix_color

# LRU 缓存：命中 move_to_end，满额逐出最旧一条（绝不整表 clear —— 缩放期
# 不能把导航药丸 / 圆点等无关缓存一起打冷）。
_AA_CACHE: OrderedDict[tuple, tk.PhotoImage] = OrderedDict()
_AA_CACHE_MAX = 256
_AA_CACHE_MAX_BYTES = 64 << 20     # 64MB：卡片照片单张可达数 MB，按字节封顶
_AA_CACHE_BYTES = 0                # 近似字节数（w*h*4），逐出时同步增减
_SS = 4  # 超采样倍数（4× 足够消除 2x DPI 下的可见毛边）


# ── 形状描述（可哈希，作为缓存键的一部分）─────────────────────
def circle_spec(diameter: float) -> tuple:
    return ("circle", int(round(diameter)))


def ring_spec(diameter: float, thickness: float) -> tuple:
    return ("ring", int(round(diameter)), max(1, int(round(thickness))))


def rrect_spec(w: float, h: float, r: float) -> tuple:
    return ("rrect", int(round(w)), int(round(h)), max(0, int(round(r))))


def pill_spec(w: float, h: float) -> tuple:
    return ("pill", int(round(w)), int(round(h)))


def rring_spec(w: float, h: float, r: float, thickness: float) -> tuple:
    """圆角矩形描边（外框减内框）。"""
    return ("rring", int(round(w)), int(round(h)),
            max(0, int(round(r))), max(1, int(round(thickness))))


def _rrect_inside(bx: float, by: float, W: float, H: float, r: float) -> bool:
    if bx < 0 or by < 0 or bx > W or by > H:
        return False
    rx = min(bx, W - bx)
    ry = min(by, H - by)
    if rx >= r or ry >= r:
        return True
    dx, dy = r - rx, r - ry
    return dx * dx + dy * dy <= r * r


def _contains(spec: tuple, bx: float, by: float, W: float, H: float) -> bool:
    """大图坐标系 (bx, by) 是否在形状内（W/H 为大图尺寸）。"""
    kind = spec[0]
    if kind == "circle":
        r = W / 2.0
        dx, dy = bx - r, by - r
        return dx * dx + dy * dy <= r * r
    if kind == "ring":
        r = W / 2.0
        inner = r - spec[2] * _SS
        dx, dy = bx - r, by - r
        d2 = dx * dx + dy * dy
        return d2 <= r * r and d2 >= inner * inner
    if kind == "rring":
        _w, _h, r, t = spec[1], spec[2], spec[3], spec[4]
        r_big = r * _SS          # spec 存逻辑像素，坐标系是超采样大图
        if not _rrect_inside(bx, by, W, H, r_big):
            return False
        t_big = t * _SS
        # 内框：把点平移到以 t_big 为边距的内矩形坐标系
        return _rrect_inside(bx - t_big, by - t_big,
                             W - 2 * t_big, H - 2 * t_big,
                             max(0, r_big - t_big))
    # rrect / pill
    if kind == "rrect":
        r = spec[3] * _SS        # 同上：逻辑半径 → 大图半径（与 ring/rring 单位一致）
    else:
        r = min(W, H) / 2.0
    return _rrect_inside(bx, by, W, H, r)


def _corner_pixel(spec: tuple, x: int, y0: int, y1: int, W: int, H: int,
                  ss: int, total: int, fill: str, bg: str) -> str:
    """单像素最终颜色：四角全内 → fill；全外 → bg；否则超采样混合。"""
    x0 = x * ss
    x1 = x0 + ss
    c1 = _contains(spec, x0, y0, W, H)
    c2 = _contains(spec, x1, y0, W, H)
    c3 = _contains(spec, x0, y1, W, H)
    c4 = _contains(spec, x1, y1, W, H)
    if c1 and c2 and c3 and c4:
        return fill
    if not (c1 or c2 or c3 or c4):
        return bg
    n = 0
    for sy in range(ss):
        cy = y0 + sy + 0.5
        for sx in range(ss):
            if _contains(spec, x0 + sx + 0.5, cy, W, H):
                n += 1
    return fill if n == total else mix_color(bg, fill, n / total)


def aa_photo(w: int, h: int, spec: tuple, fill: str, bg: str,
             *, master=None) -> tk.PhotoImage:
    """超采样渲染形状 → ``w×h`` 的 PhotoImage（带 LRU 缓存）。

    ``master`` 指定归属的 Tk 根（画布即可）：缓存键包含解释器对象，
    测试多 root / 窗口重建时旧条目自然失效，不会把已销毁解释器里的
    图片复用到新窗口。

    渲染走**扫描线同色游程**：逐行累积连续同色像素，每游程只发一次
    ``img.put(color, (x0, y, x1, y+1))`` 矩形填充（photo put 的 -to 是
    半开区间 [x0,x1)×[y,y+1)，行尾取 x1=w、y+1 不越界）。相比逐像素
    put，Tcl 往返从 O(w×h) 降到 O(h+角部细节)，这是缩放卡顿的根因修复。
    另有两处零风险提速，输出仍与逐像素实现严格一致：

    * rrect / pill 中段整列跳过角点测试（见 ``col_fill``）；
    * 通用路径相邻行共享角点列表（上一行 bot 即本行 top）。
    """
    w, h = int(w), int(h)
    owner = getattr(master, "tk", None) or getattr(tk, "_default_root", None)
    key = (owner, w, h, spec, fill, bg)
    cached = _AA_CACHE.get(key)
    if cached is not None:
        _AA_CACHE.move_to_end(key)      # LRU：最近命中移到队尾
        return cached
    ss = _SS
    W, H = w * ss, h * ss
    if master is not None:
        img = tk.PhotoImage(master=master, width=w, height=h)
    else:
        img = tk.PhotoImage(width=w, height=h)
    total = ss * ss

    # rrect / pill 快速通道：_rrect_inside 判定是「rx≥r 或 ry≥r」，
    # 满足 x·ss≥r 且 (x+1)·ss≤W−r 的整列与 y 无关恒在形状内（该列四角
    # 必全在内 → 必为 fill），因此中段列免测，只有两侧弧区列需要角点 /
    # 采样判定——AA 的全部工作量本来就只在四角弧区。
    col_fill = None
    mid_lo = mid_hi = -1
    if spec[0] in ("rrect", "pill"):
        # 单位必须与坐标系一致：坐标是超采样大图，rrect 半径存的是逻辑像素
        r_fast = spec[3] * ss if spec[0] == "rrect" else min(W, H) / 2.0
        col_fill = [(x * ss >= r_fast) and ((x + 1) * ss <= W - r_fast)
                    for x in range(w)]
        # 两条件一增一减，True 必是连续中段
        try:
            mid_lo = col_fill.index(True)
            mid_hi = w - 1 - col_fill[::-1].index(True)
        except ValueError:
            mid_lo = mid_hi = -1       # 无中段：全部走角点判定

    prev_bot = None                     # 相邻行共享：上一行 bot 即本行 top
    for y in range(h):
        y0 = y * ss
        y1 = y0 + ss
        if col_fill is None:
            top_in = prev_bot
            if top_in is None:
                top_in = [_contains(spec, x * ss, y0, W, H)
                          for x in range(w + 1)]
            bot_in = [_contains(spec, x * ss, y1, W, H) for x in range(w + 1)]
            prev_bot = bot_in
        run_color = None
        run_x0 = 0
        for x in range(w + 1):          # x == w 为收尾哨兵：落盘最后一段
            color = None
            if x < w:
                if col_fill is not None:
                    color = fill if mid_lo <= x <= mid_hi \
                        else _corner_pixel(spec, x, y0, y1, W, H,
                                           ss, total, fill, bg)
                else:
                    c1, c2 = top_in[x], top_in[x + 1]
                    c3, c4 = bot_in[x], bot_in[x + 1]
                    # 凸形状：四角全内 → fill；全外 → bg；否则采样
                    if c1 and c2 and c3 and c4:
                        color = fill
                    elif not (c1 or c2 or c3 or c4):
                        color = bg
                    else:
                        x0 = x * ss
                        n = 0
                        for sy in range(ss):
                            cy = y0 + sy + 0.5
                            for sx in range(ss):
                                if _contains(spec, x0 + sx + 0.5, cy, W, H):
                                    n += 1
                        color = fill if n == total \
                            else mix_color(bg, fill, n / total)
            if color == run_color:
                continue
            if run_color is not None:
                img.put(run_color, (run_x0, y, x, y + 1))
            run_color = color
            run_x0 = x
    _cache_put(key, img, w, h)
    return img


def _cache_put(key, img, w: int, h: int) -> None:
    """LRU 插入：按条数 + 近似字节数双上限逐出（绝不整表 clear）。"""
    global _AA_CACHE_BYTES
    while _AA_CACHE and (
            len(_AA_CACHE) >= _AA_CACHE_MAX
            or _AA_CACHE_BYTES + w * h * 4 > _AA_CACHE_MAX_BYTES):
        _old_key, _old = _AA_CACHE.popitem(last=False)
        ow, oh = _old_key[1], _old_key[2]
        _AA_CACHE_BYTES = max(0, _AA_CACHE_BYTES - int(ow) * int(oh) * 4)
    _AA_CACHE[key] = img
    _AA_CACHE_BYTES += w * h * 4


def resolve_color(obj, color: str) -> str:
    """把符号色（如 SystemButtonFace）解析为 #RRGGBB；已是 hex 原样返回。

    PhotoImage.put 只认 RGB 颜色，Tk 的符号色（Windows 系统色）会抛
    ``can't parse color``；所有 draw_* 入口统一先解析，缓存键也随之归一。
    """
    if not color or str(color).startswith("#"):
        return color
    try:
        r, g, b = obj.winfo_rgb(color)
        return f"#{r >> 8:02x}{g >> 8:02x}{b >> 8:02x}"
    except Exception:
        return color


def _keep(canvas: tk.Canvas, img: tk.PhotoImage) -> None:
    refs = getattr(canvas, "_aa_imgs", None)
    if refs is None:
        refs = []
        canvas._aa_imgs = refs    # type: ignore[attr-defined]
    refs.append(img)
    if len(refs) > 32:            # 防泄漏兜底
        del refs[:-8]


def aa_clear(canvas: tk.Canvas) -> None:
    """清空画布并释放此前挂载的 AA 图片引用（替代 ``delete("all")``）。"""
    canvas.delete("all")
    canvas._aa_imgs = []          # type: ignore[attr-defined]


# ── 便捷绘制（坐标均为逻辑像素，自动换算图片尺寸）─────────────
def draw_circle(canvas: tk.Canvas, cx: float, cy: float, diameter: float,
                *, fill: str, bg: str) -> None:
    fill, bg = resolve_color(canvas, fill), resolve_color(canvas, bg)
    d = int(round(diameter))
    img = aa_photo(d, d, circle_spec(d), fill, bg, master=canvas)
    canvas.create_image(cx - d / 2.0, cy - d / 2.0, image=img, anchor="nw")
    _keep(canvas, img)


def draw_ring(canvas: tk.Canvas, cx: float, cy: float, diameter: float,
              *, thickness: float, fill: str, bg: str) -> None:
    fill, bg = resolve_color(canvas, fill), resolve_color(canvas, bg)
    d = int(round(diameter))
    img = aa_photo(d, d, ring_spec(d, thickness), fill, bg, master=canvas)
    canvas.create_image(cx - d / 2.0, cy - d / 2.0, image=img, anchor="nw")
    _keep(canvas, img)


def draw_rrect(canvas: tk.Canvas, x: float, y: float, w: float, h: float,
               r: float, *, fill: str, bg: str) -> None:
    fill, bg = resolve_color(canvas, fill), resolve_color(canvas, bg)
    wi, hi = int(round(w)), int(round(h))
    if wi <= 0 or hi <= 0:
        return
    img = aa_photo(wi, hi, rrect_spec(wi, hi, r), fill, bg, master=canvas)
    canvas.create_image(x, y, image=img, anchor="nw")
    _keep(canvas, img)


def draw_pill(canvas: tk.Canvas, x: float, y: float, w: float, h: float,
              *, fill: str, bg: str) -> None:
    fill, bg = resolve_color(canvas, fill), resolve_color(canvas, bg)
    wi, hi = int(round(w)), int(round(h))
    if wi <= 0 or hi <= 0:
        return
    img = aa_photo(wi, hi, pill_spec(wi, hi), fill, bg, master=canvas)
    canvas.create_image(x, y, image=img, anchor="nw")
    _keep(canvas, img)


def draw_rring(canvas: tk.Canvas, x: float, y: float, w: float, h: float,
               r: float, *, thickness: float, fill: str, bg: str) -> None:
    """圆角矩形描边（fill 为描边色，bg 为描边外侧底色）。"""
    fill, bg = resolve_color(canvas, fill), resolve_color(canvas, bg)
    wi, hi = int(round(w)), int(round(h))
    if wi <= 0 or hi <= 0:
        return
    img = aa_photo(wi, hi, rring_spec(wi, hi, r, thickness), fill, bg, master=canvas)
    canvas.create_image(x, y, image=img, anchor="nw")
    _keep(canvas, img)
