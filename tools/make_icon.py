"""生成应用图标 icon.png / icon.ico（蓝紫渐变 + 播放三角 + 照片图形）。"""
from pathlib import Path

from PIL import Image, ImageDraw

S = 256
OUT = Path(__file__).resolve().parent.parent / "photocull" / "assets"
OUT.mkdir(parents=True, exist_ok=True)

img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
top = (58, 139, 255)   # #3A8BFF
bot = (123, 77, 240)   # #7B4DF0
for y in range(S):
    t = y / (S - 1)
    r = int(top[0] + (bot[0] - top[0]) * t)
    g = int(top[1] + (bot[1] - top[1]) * t)
    b = int(top[2] + (bot[2] - top[2]) * t)
    for x in range(S):
        img.putpixel((x, y), (r, g, b, 255))

mask = Image.new("L", (S, S), 0)
ImageDraw.Draw(mask).rounded_rectangle([6, 6, S - 6, S - 6], radius=52, fill=255)
img.putalpha(mask)

d = ImageDraw.Draw(img)
W = (255, 255, 255, 255)

# 播放三角（右中）
d.polygon([(118, 86), (118, 170), (194, 128)], fill=W)

# 照片图形（左侧）：圆角框 + 太阳 + 山
d.rounded_rectangle([(44, 96), (102, 162)], radius=8, outline=W, width=7)
d.ellipse([(54, 104), (70, 120)], fill=W)
d.polygon([(46, 154), (66, 122), (78, 140), (88, 124), (100, 154)], fill=W)

img.save(OUT / "icon.png")
img.save(OUT / "icon.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48),
                                   (64, 64), (128, 128), (256, 256)])
print("saved:", OUT / "icon.png", OUT / "icon.ico")
