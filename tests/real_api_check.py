"""Optional live-hardware integration check (run against a real Kraken Z with access).

Usage: python3 tests/real_api_check.py http://127.0.0.1:8788 TOKEN
Exercises static backdrop, image, GIF, liquid and cooling writes, reporting what happened.
"""

import base64
import io
import json
import os
import sys
import time
import urllib.error
import urllib.request

from PIL import Image, ImageDraw

URL = sys.argv[1].rstrip("/")
TOKEN = sys.argv[2]
HERE = os.path.dirname(os.path.abspath(__file__))


def call(method, path, body=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(URL + path, data=data, method=method)
    req.add_header("X-Lumonitor-Token", TOKEN)
    req.add_header("X-Lumonitor-Request", "1")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            return exc.code, json.loads(raw)
        except Exception:
            return exc.code, {"raw": raw[:200].decode(errors="replace")}


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name + (f" — {extra}" if extra else ""))
    if not cond:
        raise SystemExit(1)


# 1. Backdrop
code, p = call("POST", "/api/lcd/screen", {"type": "builtin", "id": "glacier"})
check("backdrop upload (raw RGBA path)", code == 200 and p["ok"], f"{code} {str(p)[:200]}")
s = p["data"]
check("mode builtin", s["lcd"]["mode"] == "builtin" and s["lcd"]["lastError"] is None, str(s["lcd"]["activeTitle"]))

# 2. Static image
img = Image.new("RGB", (640, 400), (8, 16, 34))
d = ImageDraw.Draw(img)
d.rectangle([0, 220, 640, 400], fill=(14, 48, 78))
d.ellipse([230, 70, 410, 250], fill=(34, 211, 238))
d.text((38, 34), "LUMonitor TEST", fill=(240, 246, 255))
buf = io.BytesIO()
img.save(buf, format="PNG")
code, p = call("POST", "/api/lcd/screen", {"type": "image", "pngBase64": base64.b64encode(buf.getvalue()).decode(), "name": "Test Card"})
check("static image upload", code == 200 and p["ok"] and p["data"]["lcd"]["mode"] == "image", f"{code} {str(p)[:240]}")
asset_id = p["data"]["assets"][0]["id"]

# 3. GIF
with open(os.path.join(HERE, "fixtures", "test-loop.gif"), "rb") as fh:
    gif_b64 = base64.b64encode(fh.read()).decode()
code, p = call("POST", "/api/lcd/screen", {"type": "gif", "gifBase64": gif_b64, "name": "Orbit Loop"})
check("GIF upload", code == 200 and p["ok"] and p["data"]["lcd"]["mode"] == "gif", f"{code} {str(p)[:240]}")

# 4. Re-apply saved image
code, p = call("POST", "/api/lcd/screen", {"type": "asset", "assetId": asset_id})
check("re-apply saved screen", code == 200 and p["ok"] and p["data"]["lcd"]["mode"] == "image", f"{code} {str(p)[:200]}")

# 5. Live again with a different template and wait for at least one background refresh
code, p = call("POST", "/api/lcd/screen", {"type": "live", "template": "aurora", "accent": "#8b5cf6", "refreshInterval": 3})
check("live widget (Aurora)", code == 200 and p["ok"] and p["data"]["lcd"]["mode"] == "live", f"{code} {str(p)[:200]}")
count0 = p["data"]["lcd"]["uploadCount"]
time.sleep(3.6)
code, p = call("GET", "/api/state")
count1 = p["data"]["lcd"]["uploadCount"]
check("live worker auto-refresh", count1 > count0 and p["data"]["lcd"]["lastError"] is None, f"uploads {count0} -> {count1}")

# 6. Cooling: test pump/fan writes with a safe curve; read back live duty after a couple of seconds.
code, p = call("POST", "/api/cooling/pump", {"mode": "curve", "preset": "balanced"})
check("pump curve write", code == 200 and p["ok"], f"{code} {str(p)[:200]}")
code, p = call("POST", "/api/cooling/fan", {"mode": "curve", "preset": "silent"})
check("fan curve write", code == 200 and p["ok"], f"{code} {str(p)[:200]}")
time.sleep(3.0)
code, p = call("GET", "/api/state")
s = p["data"]
print("  after curve writes:", "pump", s["cooling"]["pump"]["current"], "fan", s["cooling"]["fan"]["current"], "liquid", s["readings"]["liquid_temp_c"])
check("telemetry still healthy after writes", s["lcd"]["lastError"] is None and s["readings"]["liquid_temp_c"] > 5, str(s["lcd"]["lastError"]))

# 7. Return to liquid temp
code, p = call("POST", "/api/lcd/screen", {"type": "liquid"})
check("return to liquid temperature", code == 200 and p["ok"] and p["data"]["lcd"]["mode"] == "liquid", f"{code} {str(p)[:200]}")
print("REAL HARDWARE CHECKS PASSED")
