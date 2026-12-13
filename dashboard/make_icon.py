#!/usr/bin/env python3
"""把 web/public/favicon.svg 照画成 dashboard/leetgpu.ico(exe 和快捷方式的图标)。
SVG 很简单(渐变圆角底 + 3x3 格子), 直接用 Pillow 按同样的坐标画, 不引 SVG 渲染库。
改了 favicon.svg 记得同步这里的数字, 然后 python dashboard/make_icon.py。"""
from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
S = 1024          # 先画大图再缩, 边缘才平滑
k = S / 64        # SVG viewBox 是 64x64


def lerp(a, b, t):
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def main():
    blue, purple = (0x25, 0x63, 0xEB), (0x8B, 0x5C, 0xF6)
    # 对角线渐变: stop .3 蓝 -> 1 紫, 投影到 (1,1) 方向
    grad = Image.new("RGB", (S, S))
    px = grad.load()
    for y in range(S):
        for x in range(S):
            t = (x + y) / (2 * (S - 1))
            px[x, y] = lerp(blue, purple, min(max((t - 0.3) / 0.7, 0), 1))
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, S - 1, S - 1), radius=14 * k, fill=255)
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    img.paste(grad, (0, 0), mask)

    cells = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(cells)
    opac = [[.95, .95, .55], [.95, .55, .3], [.55, .3, .3]]
    for r, row in enumerate(opac):
        for c, a in enumerate(row):
            x, y = (13 + 14 * c) * k, (13 + 14 * r) * k
            d.rounded_rectangle((x, y, x + 10 * k, y + 10 * k), radius=2.5 * k, fill=(255, 255, 255, round(a * 255)))
    img = Image.alpha_composite(img, cells)

    out = HERE / "leetgpu.ico"
    img.resize((256, 256), Image.LANCZOS).save(out, sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])
    print(f"-> {out}")


if __name__ == "__main__":
    main()
