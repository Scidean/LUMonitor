from PIL import Image, ImageDraw
import math, os
out = os.path.join(os.path.dirname(__file__), "test-loop.gif")
frames = []
W = 240
for i in range(12):
    im = Image.new("RGB", (W, W), (8, 14, 30))
    d = ImageDraw.Draw(im)
    cx = cy = W // 2
    for j in range(36):
        a = j / 36 * math.tau + i / 12 * math.tau
        r = 74 + 10 * math.sin(a * 3 + i / 2)
        x = cx + r * math.cos(a); y = cy + r * math.sin(a)
        t = j / 36
        c = (int(34 + 210 * t), int(211 - 100 * t), int(238 + 10 * (1 - t)))
        rad = 6 + 7 * t
        d.ellipse([x - rad, y - rad, x + rad, y + rad], fill=c)
    d.ellipse([cx - 28, cy - 28, cx + 28, cy + 28], fill=(139, 92, 246))
    d.ellipse([cx - 12, cy - 12, cx + 12, cy + 12], fill=(240, 244, 255))
    d.text((18, 18), "ORBIT LOOP", fill=(220, 235, 250))
    frames.append(im)
frames[0].save(out, save_all=True, append_images=frames[1:], duration=90, loop=0, optimize=True)
print(os.path.getsize(out))
