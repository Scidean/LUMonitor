"""Optional live-hardware check for custom widgets (real Kraken Z only).

Usage: python3 tests/real_custom_check.py http://127.0.0.1:PORT TOKEN
Saves a starter custom widget, applies it as a live screen, verifies a
background refresh on the real cooler and then switches back to liquid temp.
"""

import json
import sys
import time
import urllib.error
import urllib.request

URL = sys.argv[1].rstrip("/")
TOKEN = sys.argv[2]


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
        return exc.code, json.loads(exc.read())


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name + (f" — {extra}" if extra else ""))
    if not cond:
        raise SystemExit(1)


layout = {
    "background": "ocean",
    "elements": [
        {"id": "ring", "type": "ring", "sensor": "liquid_temp", "x": 160, "y": 142, "radius": 96, "thickness": 10, "min": 15, "max": 60, "colorMode": "accent", "showTrack": True},
        {"id": "brand", "type": "text", "text": "CUSTOM CHECK", "x": 160, "y": 52, "size": 11, "weight": "bold", "color": "#d7f3fb", "tracking": 1.7},
        {"id": "label", "type": "text", "text": "LIQUID TEMP · °C", "x": 160, "y": 98, "size": 10, "weight": "medium", "color": "#67e8f9", "tracking": 1.4},
        {"id": "temp", "type": "metric", "sensor": "liquid_temp", "label": "LIQUID", "showLabel": False, "x": 160, "y": 142, "size": 78, "color": "#f4f7fc", "showUnit": False, "decimals": 1},
        {"id": "pump", "type": "metric", "sensor": "pump_rpm", "label": "PUMP", "showLabel": True, "labelSize": 9, "labelColor": "#8493ac", "x": 108, "y": 250, "size": 17, "color": "#f4f7fc", "showUnit": True, "decimals": 0},
        {"id": "fan", "type": "metric", "sensor": "fan_rpm", "label": "FAN", "showLabel": True, "labelSize": 9, "labelColor": "#8493ac", "x": 212, "y": 250, "size": 17, "color": "#f4f7fc", "showUnit": True, "decimals": 0},
    ],
}

code, res = call("POST", "/api/widgets", {"name": "Starter Widget", "layout": layout})
check("save custom widget", code == 200 and res["ok"], str(res)[:180])
widget = res["data"]["widget"]
wid = widget["id"]

code, res = call("GET", "/api/state")
if any(w["id"] == wid for w in res["data"]["widgets"]):
    pass
else:
    check("widget listed", False)

code, res = call("POST", "/api/lcd/screen", {
    "type": "live", "template": "custom", "accent": "#22d3ee", "refreshInterval": 3,
    "custom": widget["layout"], "widgetId": wid, "widgetName": "Starter Widget",
})
check("apply custom widget (real upload)", code == 200 and res["ok"] and res["data"]["lcd"]["mode"] == "live", str(res)[:220] if not res.get("ok") else "")
state = res["data"]
check("custom live active", state["lcd"]["live"]["template"] == "custom" and state["lcd"]["activeTitle"] == "Starter Widget · Live", f"{state['lcd']['activeTitle']} uploads={state['lcd']['uploadCount']}")
uploads0 = state["lcd"]["uploadCount"]
time.sleep(3.8)
code, res = call("GET", "/api/state")
s = res["data"]
check("custom live worker refreshed on hardware", s["lcd"]["uploadCount"] > uploads0 and not s["lcd"]["lastError"], f"uploads {uploads0} -> {s['lcd']['uploadCount']} err={s['lcd']['lastError']}")

code, res = call("POST", "/api/lcd/screen", {"type": "liquid"})
check("back to liquid temperature", code == 200 and res["ok"] and res["data"]["lcd"]["mode"] == "liquid", f"{res['data']['lcd']['activeTitle'] if res.get('ok') else res}")
print("REAL CUSTOM WIDGET CHECK PASSED")
