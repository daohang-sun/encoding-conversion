# -*- coding: utf-8 -*-
"""生成应用图标 packaging/app.ico（多尺寸、像素对齐、高对比）。

设计：青黛墨绿渐变圆角方块 + 纯白粗体双向转换箭头（与侧栏品牌图标同一意象）。
每个尺寸单独超采样渲染并按原尺寸写入 ICO（不缩放 256 图），小尺寸下加粗笔画、
去掉模糊 / 投影等软边效果，保证标题栏与任务栏的 16 / 20 / 24 / 32 / 40 / 48 /
64 / 128 / 256 px 图都清晰。

产物已随仓库提交；需要 Pillow。用法：python packaging/make_icon.py
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageOps

HERE = Path(__file__).resolve().parent
OUT = HERE / "app.ico"

SIZES = [16, 20, 24, 28, 32, 36, 40, 48, 56, 64, 72, 80, 96, 128, 256]

# 与界面 v4 主题呼应的青黛墨绿渐变
BG_TOP = (64, 142, 122)      # #408E7A
BG_BOTTOM = (31, 79, 68)     # #1F4F44
FG = (255, 255, 255)
HILITE = (255, 255, 255, 26)


def _rounded_mask(size: int, radius: int) -> Image.Image:
    mask = Image.new("L", (size, size), 0)
    draw = ImageDraw.Draw(mask)
    draw.rounded_rectangle([0, 0, size - 1, size - 1], radius=radius, fill=255)
    return mask


def _background(size: int) -> Image.Image:
    radius = int(round(size * 0.22))
    grad = ImageOps.colorize(
        Image.linear_gradient("L").resize((size, size), Image.BICUBIC),
        black=BG_TOP,
        white=BG_BOTTOM,
    ).convert("RGBA")
    mask = _rounded_mask(size, radius)
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    img.paste(grad, (0, 0), mask)
    # 顶部一条极浅的柔光，保持扁平质感、不产生模糊边缘
    hi = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    hd = ImageDraw.Draw(hi)
    hd.rounded_rectangle(
        [0, 0, size - 1, size - 1], radius=radius,
        outline=HILITE, width=max(1, int(round(size * 0.022))),
    )
    hi.putalpha(Image.composite(hi.getchannel("A"), Image.new("L", (size, size), 0), mask))
    return Image.alpha_composite(img, hi)


def _draw_arrows(img: Image.Image) -> None:
    """纯白双向转换箭头；坐标按 0~1 归一化映射到超采样画布。"""
    k = img.size[0]
    d = ImageDraw.Draw(img)

    # 顶部向右箭头（局部加粗，保证 16px 下仍有 2px 实心笔画）
    top = [
        (0.19, 0.310), (0.600, 0.310), (0.600, 0.245),
        (0.835, 0.365), (0.600, 0.485), (0.600, 0.420),
        (0.19, 0.420),
    ]
    # 底部向左箭头
    bottom = [
        (0.81, 0.580), (0.40, 0.580), (0.40, 0.515),
        (0.165, 0.635), (0.40, 0.755), (0.40, 0.690),
        (0.81, 0.690),
    ]
    for poly in (top, bottom):
        d.polygon([(x * k, y * k) for x, y in poly], fill=FG)


def _render(size: int) -> Image.Image:
    # 超采样后缩小：小尺寸用 16 倍采样保证斜边干净，大尺寸用 4~8 倍控制耗时
    if size <= 24:
        scale = 16
    elif size <= 64:
        scale = 8
    else:
        scale = 4
    big = size * scale
    img = _background(big)
    _draw_arrows(img)
    return img.resize((size, size), Image.Resampling.LANCZOS)


def build_frames() -> list[Image.Image]:
    return [_render(size) for size in SIZES]


def main() -> int:
    frames = build_frames()
    # 关键：append_images 让每个尺寸使用自己渲染的帧，而不是把 256 缩成小图
    frames[-1].save(
        OUT,
        format="ICO",
        sizes=[(s, s) for s in SIZES],
        append_images=frames[:-1],
        bitmap_format="bmp",
    )
    print(f"图标已生成: {OUT}  尺寸: {SIZES}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
