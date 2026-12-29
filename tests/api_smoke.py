"""Smoke-test the backend API against a running demo server.

Usage: python3 tests/api_smoke.py URL TOKEN
"""

import base64
import io
import json
import sys
import time
import urllib.error
import urllib.request

from PIL import Image, ImageDraw

URL = sys.argv[1].rstrip("/")
TOKEN = sys.argv[2]


def call(method, path, body=None, raw=False):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(URL + path, data=data, method=method)
    req.add_header("X-Lumonitor-Token", TOKEN)
    req.add_header("X-Lumonitor-Request", "1")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            payload = resp.read()
            return resp.status, payload if raw else json.loads(payload)
    except urllib.error.HTTPError as exc:
        payload = exc.read()
        try:
            return exc.code, json.loads(payload)
        except Exception:
            return exc.code, payload


def expect(cond, msg):
    if not cond:
        raise AssertionError(msg)


def state():
    status, payload = call("GET", "/api/state")
    expect(status == 200 and payload["ok"], f"state failed: {payload}")
    return payload["data"]


def main():
    s = state()
    print("initial", s["device"]["access"], s["lcd"]["mode"], s["lcd"]["brightness"], "pts", len(s["history"]))
    expect(s["device"]["connected"], "demo should be connected")
    expect(len(s["history"]) > 100, "demo history should be prefilled")

    # --- Cooling ---------------------------------------------------------
    code, p = call("POST", "/api/cooling/pump", {"mode": "curve", "preset": "silent"})
    expect(code == 200 and p["ok"], f"pump preset failed: {p}")
    pump = p["data"]["cooling"]["pump"]
    expect(pump["configured"] and pump["preset"] == "silent" and pump["mode"] == "curve", "pump config")
    curve = [[20, 30], [30, 50], [40, 80], [50, 100]]
    code, p = call("POST", "/api/cooling/pump", {"mode": "curve", "curve": curve})
    expect(code == 200 and p["ok"], f"pump custom failed: {p}")
    expect(p["data"]["cooling"]["pump"]["preset"] == "custom", "custom detect")
    expect(p["data"]["cooling"]["pump"]["curve"] == curve, "custom curve")
    code, p = call("POST", "/api/cooling/fan", {"mode": "fixed", "fixed": 45})
    expect(code == 200 and p["ok"], f"fan fixed failed: {p}")
    expect(p["data"]["cooling"]["fan"]["fixed"] == 45 and p["data"]["cooling"]["fan"]["mode"] == "fixed", "fan fixed")
    code, p = call("POST", "/api/cooling/pump", {"mode": "curve", "curve": [[20, 5], [30, 40]]})
    expect(code == 400 and not p["ok"], f"pump below min should fail: {code} {p}")
    code, p = call("POST", "/api/cooling/fan", {"mode": "fixed", "fixed": 120})
    expect(code == 400, "fan >100 should fail")
    code, p = call("POST", "/api/cooling/pump/reset", {})
    expect(code == 200 and p["data"]["cooling"]["pump"]["fixed"] == 100, f"pump reset: {p}")

    # --- Live LCD --------------------------------------------------------
    code, p = call("POST", "/api/lcd/screen", {"type": "live", "template": "aurora", "accent": "#8b5cf6", "refreshInterval": 3})
    expect(code == 200 and p["ok"], f"live apply failed: {p}")
    lcd = p["data"]["lcd"]
    expect(lcd["mode"] == "live" and lcd["activeTitle"].startswith("Aurora"), f"live state {lcd}")
    count0 = lcd["uploadCount"]
    time.sleep(3.8)
    lcd2 = state()["lcd"]
    expect(lcd2["uploadCount"] > count0, f"live refresh did not happen: {count0} -> {lcd2['uploadCount']}")
    print("live uploads", count0, "->", lcd2["uploadCount"])

    code, png = call("POST", "/api/lcd/preview", {"template": "pulse", "accent": "#22d3ee"}, raw=True)
    expect(code == 200 and png[:8] == b"\x89PNG\r\n\x1a\n", "preview png")
    print("preview bytes", len(png))

    code, p = call("POST", "/api/lcd/brightness", {"value": 55})
    expect(code == 200 and p["data"]["lcd"]["brightness"] == 55, f"brightness: {p}")
    code, p = call("POST", "/api/lcd/orientation", {"value": 90})
    expect(code == 200 and p["data"]["lcd"]["orientation"] == 90, f"orientation: {p}")
    expect(p["data"]["lcd"]["mode"] == "live", "live should be re-applied after rotation")

    # --- Static image ----------------------------------------------------
    img = Image.new("RGB", (640, 640), (16, 24, 44))
    d = ImageDraw.Draw(img)
    d.ellipse([120, 120, 520, 520], fill=(34, 211, 238))
    d.text((220, 300), "HELLO", fill=(8, 12, 20))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    b64 = base64.b64encode(buf.getvalue()).decode()
    code, p = call("POST", "/api/lcd/screen", {"type": "image", "pngBase64": b64, "name": "Test Card"})
    expect(code == 200 and p["ok"], f"image upload failed: {p}")
    s = p["data"]
    expect(s["lcd"]["mode"] == "image" and len(s["assets"]) == 1, f"asset state {s['lcd']}")
    asset_id = s["assets"][0]["id"]
    code, raw = call("GET", f"/api/assets/{asset_id}/file", raw=True)
    expect(code == 200 and raw[:8] == b"\x89PNG\r\n\x1a\n", "asset file")
    print("image asset", asset_id, s["assets"][0]["size"])

    # --- GIF -------------------------------------------------------------
    frames = []
    for i in range(8):
        fr = Image.new("RGB", (160, 160), (10 + i * 20, 20, 60))
        ImageDraw.Draw(fr).ellipse([30 + i * 4, 30, 110 + i * 4, 110], fill=(250, 120 + i * 10, 40))
        frames.append(fr)
    gbuf = io.BytesIO()
    frames[0].save(gbuf, format="GIF", save_all=True, append_images=frames[1:], duration=100, loop=0)
    gb64 = base64.b64encode(gbuf.getvalue()).decode()
    code, p = call("POST", "/api/lcd/screen", {"type": "gif", "gifBase64": gb64, "name": "Test Loop"})
    expect(code == 200 and p["ok"], f"gif upload failed: {p}")
    s = p["data"]
    expect(s["lcd"]["mode"] == "gif" and len(s["assets"]) == 2, f"gif state {s['lcd']} {len(s['assets'])}")
    gif_asset = s["assets"][0]
    print("gif asset", gif_asset)
    # re-apply saved GIF after switching to builtin
    code, p = call("POST", "/api/lcd/screen", {"type": "builtin", "id": "solar"})
    expect(code == 200 and p["data"]["lcd"]["mode"] == "builtin", f"builtin failed: {p}")
    code, png = call("GET", "/api/library/solar.png", raw=True)
    expect(code == 200 and png[:8] == b"\x89PNG\r\n\x1a\n", "library image")
    code, p = call("POST", "/api/lcd/screen", {"type": "asset", "assetId": gif_asset["id"]})
    expect(code == 200 and p["data"]["lcd"]["mode"] == "gif", f"asset apply failed: {p}")

    # --- Settings --------------------------------------------------------
    code, p = call("POST", "/api/settings", {"unit": "f", "closeToTray": False, "restoreOnExit": False})
    expect(code == 200 and p["data"]["settings"]["unit"] == "f", f"settings failed: {p}")
    code, p = call("POST", "/api/settings", {"unit": "kelvin"})
    expect(code == 400, "bad unit should fail")
    code, p = call("POST", "/api/settings/reset", {})
    expect(code == 200 and p["data"]["settings"]["unit"] == "c", f"reset failed: {p}")

    # --- Liquid + deletes ------------------------------------------------
    code, p = call("POST", "/api/lcd/screen", {"type": "liquid"})
    expect(code == 200 and p["data"]["lcd"]["mode"] == "liquid", "liquid apply")
    for a in list(p["data"]["assets"]):
        code, p2 = call("DELETE", f"/api/assets/{a['id']}")
        expect(code == 200 and p2["ok"], f"delete failed: {code} {str(p2)[:300]}")
    expect(not state()["assets"], "all assets should be deleted")
    # invalid requests
    code, p = call("POST", "/api/lcd/screen", {"type": "nope"})
    expect(code == 400 and not p["ok"], "bad screen type")
    code, p = call("POST", "/api/setup/udev", {})
    print("udev endpoint ->", code, str(p)[:200])
    print("ALL SMOKE TESTS PASSED")


if __name__ == "__main__":
    main()
