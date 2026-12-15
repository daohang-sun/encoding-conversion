# -*- coding: utf-8 -*-
"""生成应用图标 packaging/app.ico（多尺寸，T-H）。

设计：深蓝渐变圆角方块 + 蓝色双向转换环 + 白色「文A」字样，
在 16px 小尺寸下仍保持可辨识轮廓。只在构建前跑一次，产物已随仓库提交；
需要 Pillow。用法：python packaging/make_icon.py
"""

from __future__ import annotations

import math
import os
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

HERE = Path(__file__).resolve().parent
OUT = HERE / "app.ico"

SIZES = [16, 24, 32, 48, 64, 128, 256]

BG_TOP = (62, 88, 112)      # #3e5870 深蓝灰渐变上
BG_BOTTOM = (27, 42, 58)    # #1b2a3a 渐变下
ACCENT = (84, 176, 238)     # #54b0ee 转换环主色
ACCENT_LIGHT = (150, 214, 255)
FG = (255, 255, 255)
SHADOW = (8, 16, 26, 120)

_FONT_CANDIDATES = [
    r"C:\Windows\Fonts\msyhbd.ttc",
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\segoeuib.ttf",
    r"C:\Windows\Fonts\arialbd.ttf",
]


def _font(size: int):
    for path in _FONT_CANDIDATES:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    return ImageFont.load_default()


def _rounded_mask(size: int, radius: int) -> Image.Image:
    mask = Image.new("L", (size, size), 0)
    draw = ImageDraw.Draw(mask)
    draw.rounded_rectangle([0, 0, size - 1, size - 1], radius=radius, fill=255)
    return mask


def _background(size: int) -> Image.Image:
    radius = int(size * 0.22)
    grad = ImageOps.colorize(
        Image.linear_gradient("L").resize((size, size), Image.BICUBIC),
        black=BG_TOP,
        white=BG_BOTTOM,
    ).convert("RGBA")
    mask = _rounded_mask(size, radius)
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    img.paste(grad, (0, 0), mask)

    # 顶部/边缘高光，增加层次感
    hi = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(hi)
    d.rounded_rectangle(
        [0, 0, size - 1, size - 1], radius=radius,
        outline=(255, 255, 255, 46), width=max(1, int(size * 0.018)),
    )
    d.rounded_rectangle(
        [0, 0, size - 1, int(size * 0.42)], radius=radius,
        fill=(255, 255, 255, 12),
    )
    hi.putalpha(Image.composite(hi.getchannel("A"), Image.new("L", (size, size), 0), mask))
    return Image.alpha_composite(img, hi)


def _draw_ring(img: Image.Image) -> None:
    s = img.size[0]
    overlay = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    cx = cy = s / 2.0
    radius = s * 0.355
    stroke = max(2, int(round(s * 0.055)))
    bbox = [cx - radius, cy - radius, cx + radius, cy + radius]

    def pt(angle_deg: float, r: float = radius):
        rad = math.radians(angle_deg)
        return cx + r * math.cos(rad), cy + r * math.sin(rad)

    def arrow(angle_deg: float, color) -> None:
        tip = pt(angle_deg + 9, radius)
        back_a = pt(angle_deg - 5, radius + stroke * 0.95)
        back_b = pt(angle_deg - 5, radius - stroke * 0.95)
        d.polygon([tip, back_a, back_b], fill=color)

    # 两段圆弧 + 箭头，构成循环转换的视觉意象
    for start, end, color in (
        (198, 322, ACCENT),
        (18, 142, ACCENT_LIGHT),
    ):
        d.arc(bbox, start=start, end=end, fill=color, width=stroke)
        arrow(end, color)

    # 轻微柔化并合成
    overlay = overlay.filter(ImageFilter.GaussianBlur(max(0.6, s * 0.004)))
    img.alpha_composite(overlay)


def _draw_glyphs(img: Image.Image) -> None:
    s = img.size[0]
    font = _font(int(s * 0.40))
    draw = ImageDraw.Draw(img)
    text = "文A"
    box = draw.textbbox((0, 0), text, font=font)
    tw, th = box[2] - box[0], box[3] - box[1]
    x = (s - tw) / 2 - box[0]
    y = (s - th) / 2 - box[1]

    # 文字投影
    shadow = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    sd.text((x + s * 0.012, y + s * 0.02), text, font=font, fill=SHADOW)
    shadow = shadow.filter(ImageFilter.GaussianBlur(max(0.8, s * 0.012)))
    img.alpha_composite(shadow)
    draw.text((x, y), text, font=font, fill=FG)


def _render(size: int) -> Image.Image:
    # 以 4 倍超采样绘制再缩小，边缘更干净
    scale = 4
    s = size * scale
    img = _background(s)
    _draw_ring(img)
    _draw_glyphs(img)
    return img.resize((size, size), Image.LANCZOS)


def main() -> int:
    frames = [_render(size) for size in SIZES]
    frames[-1].save(OUT, format="ICO", sizes=[(s, s) for s in SIZES])
    print(f"图标已生成: {OUT}  尺寸: {SIZES}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
