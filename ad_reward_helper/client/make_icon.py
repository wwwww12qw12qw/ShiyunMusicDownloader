#!/usr/bin/env python3
"""生成 client/app.ico：蓝紫渐变圆角方块 + 白色耳机。用 1024 画布画完再缩到各尺寸。

用法（music-listen 目录）:
    <bundled python> client/make_icon.py
"""
from pathlib import Path

from PIL import Image, ImageDraw

S = 1024
OUT = Path(__file__).with_name("app.ico")

ico = Image.new("RGBA", (S, S), (0, 0, 0, 0))

# 对角渐变 #0a84ff → #5e5ce6
grad = Image.new("RGB", (S, S))
px = grad.load()
a, b = (10, 132, 255), (94, 92, 230)
for y in range(S):
    for x in range(S):
        t = (x + y) / (2 * (S - 1))
        px[x, y] = tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))

mask = Image.new("L", (S, S), 0)
ImageDraw.Draw(mask).rounded_rectangle((0, 0, S - 1, S - 1), radius=232, fill=255)
ico.paste(grad, (0, 0), mask)

d = ImageDraw.Draw(ico)
W = (255, 255, 255, 255)

# 头梁：上半圆弧
d.arc((232, 236, 792, 796), start=180, end=360, fill=W, width=96)
# 两只耳罩：圆角竖块
d.rounded_rectangle((176, 470, 322, 800), radius=73, fill=W)
d.rounded_rectangle((702, 470, 848, 800), radius=73, fill=W)

# 耳罩内挖一道蓝，做出 C 形轮廓（和不透明渐变同色的槽，看起来是镂空）
slots = Image.new("L", (S, S), 0)
sd = ImageDraw.Draw(slots)
sd.rounded_rectangle((242, 566, 300, 742), radius=29, fill=255)
sd.rounded_rectangle((724, 566, 782, 742), radius=29, fill=255)
grad_masked = grad.convert("RGBA")
ico.paste(grad_masked, (0, 0), Image.composite(slots, Image.new("L", (S, S), 0), mask))

sizes = [(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (24, 24), (16, 16)]
ico.save(OUT, format="ICO", sizes=sizes)
print(OUT, OUT.stat().st_size, "bytes")
