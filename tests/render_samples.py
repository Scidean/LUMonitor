"""Render sample LCD frames and contact sheets (development helper)."""

import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "backend"))

from PIL import Image, ImageDraw  # noqa: E402

from lumonitor.renderer import LIBRARY, render_backdrop, render_live  # noqa: E402
from lumonitor.custom_widgets import starter_layout  # noqa: E402

OUT = os.path.join(ROOT, "tests", "output")
os.makedirs(OUT, exist_ok=True)
readings = dict(
    liquid_temp_c=25.9,
    pump_rpm=980,
    pump_duty=25,
    fan_rpm=549,
    fan_duty=20,
    cpu_temp_c=46.0,
    cpu_load=23,
    gpu_temp_c=44.0,
    gpu_load=31,
    gpu_mem_used_mb=2400,
    gpu_mem_total_mb=12288,
    mem_used_pct=42,
)
t = time.time()
tiles = []
for tpl in ["thermal", "aurora", "stack", "pulse"]:
    for unit in ["c", "f"]:
        im = render_live(tpl, readings, unit, "#22d3ee")
        tiles.append(im)
        im.save(f"{OUT}/live_{tpl}_{unit}.png")
print("live 8 renders", round(time.time() - t, 2), "s")
t = time.time()
back = []
for item in LIBRARY:
    im = render_backdrop(item["id"])
    back.append(im)
    im.save(f"{OUT}/bd_{item['id']}.png")
print("backdrops", round(time.time() - t, 2), "s")
sheet = Image.new("RGB", (320 * 4 + 30, 320 * 2 + 10), (20, 20, 25))
mask = Image.new("L", (320, 320), 0)
ImageDraw.Draw(mask).ellipse([0, 0, 319, 319], fill=255)
for i, im in enumerate(tiles):
    col = i // 2
    row = i % 2
    clipped = Image.new("RGB", (320, 320), (10, 12, 18))
    clipped.paste(im, (0, 0), mask)
    sheet.paste(clipped, (col * 330, row * 330))
sheet.save(f"{OUT}/live_sheet.png")
sheet2 = Image.new("RGB", (320 * 3 + 20, 320 * 2 + 10), (20, 20, 25))
for i, im in enumerate(back):
    sheet2.paste(im, ((i % 3) * 330, (i // 3) * 330))
sheet2.save(f"{OUT}/backdrop_sheet.png")
# Custom starter widget, circularly masked
custom = render_live("custom", readings, "c", "#22d3ee", custom=starter_layout("#22d3ee"))
custom.save(f"{OUT}/custom_starter.png")
clipped = Image.new("RGB", (320, 320), (10, 12, 18))
clipped.paste(custom, (0, 0), mask)
clipped.save(f"{OUT}/custom_starter_circle.png")
print("saved")
