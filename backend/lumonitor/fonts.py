"""Font catalogue and resolution for custom LCD widgets.

The bundled Noto Sans family is always available.  On Linux we additionally
discover a curated set of common desktop / monospace / display families through
fontconfig (``fc-list``) so users can style labels and sensor readings.  Fonts
are stored in layouts by stable id; if a saved layout names a family that is
missing on another machine the renderer falls back to Noto Sans.
"""

from __future__ import annotations

import subprocess
from functools import lru_cache
from pathlib import Path
from typing import Optional

APP_ROOT = Path(__file__).resolve().parents[2]
BUNDLED_DIR = APP_ROOT / "frontend" / "fonts"

DEFAULT_FONT_ID = "noto-sans"

# id -> display name + fontconfig family name.  ``None`` means bundled.
FONT_CATALOG = [
    {"id": "noto-sans", "name": "Noto Sans (bundled)", "family": None},
    {"id": "noto-sans-mono", "name": "Noto Sans Mono", "family": "Noto Sans Mono"},
    {"id": "noto-serif", "name": "Noto Serif", "family": "Noto Serif"},
    {"id": "dejavu-sans", "name": "DejaVu Sans", "family": "DejaVu Sans"},
    {"id": "dejavu-sans-mono", "name": "DejaVu Sans Mono", "family": "DejaVu Sans Mono"},
    {"id": "dejavu-serif", "name": "DejaVu Serif", "family": "DejaVu Serif"},
    {"id": "liberation-sans", "name": "Liberation Sans", "family": "Liberation Sans"},
    {"id": "liberation-mono", "name": "Liberation Mono", "family": "Liberation Mono"},
    {"id": "liberation-serif", "name": "Liberation Serif", "family": "Liberation Serif"},
    {"id": "ubuntu", "name": "Ubuntu", "family": "Ubuntu"},
    {"id": "ubuntu-mono", "name": "Ubuntu Mono", "family": "Ubuntu Mono"},
    {"id": "ubuntu-condensed", "name": "Ubuntu Condensed", "family": "Ubuntu Condensed"},
    {"id": "hack", "name": "Hack", "family": "Hack"},
    {"id": "inconsolata", "name": "Inconsolata", "family": "Inconsolata"},
    {"id": "adwaita-sans", "name": "Adwaita Sans", "family": "Adwaita Sans"},
    {"id": "adwaita-mono", "name": "Adwaita Mono", "family": "Adwaita Mono"},
]

CATALOG_BY_ID = {item["id"]: item for item in FONT_CATALOG}
KNOWN_FONT_IDS = set(CATALOG_BY_ID)

BUNDLED_FILES = {
    "light": "NotoSans-Light.ttf",
    "regular": "NotoSans-Regular.ttf",
    "medium": "NotoSans-Medium.ttf",
    "bold": "NotoSans-Bold.ttf",
}
WEIGHT_ORDER = ("bold", "medium", "regular", "light")

_FAMILY_TO_ID = {
    item["family"].strip().lower(): item["id"]
    for item in FONT_CATALOG
    if item["family"]
}


def normalize_font_id(value, default: str = DEFAULT_FONT_ID) -> str:
    if isinstance(value, str) and value in KNOWN_FONT_IDS:
        return value
    return default


def _classify_style(style: str) -> Optional[str]:
    text = (style or "").strip().lower()
    if "italic" in text or "oblique" in text:
        return None
    if "semibold" in text or "semi-bold" in text or "demibold" in text or "medium" in text:
        return "medium"
    if "bold" in text:
        return "bold"
    if "light" in text or "thin" in text or "extralight" in text:
        return "light"
    if "regular" in text or "book" in text or "roman" in text or "normal" in text or not text:
        return "regular"
    return None


@lru_cache(maxsize=1)
def discover_font_files() -> dict[str, dict[str, str]]:
    """Return ``{font_id: {weight: path}}`` for curated families installed on the system."""
    found: dict[str, dict[str, str]] = {}
    if not BUNDLED_DIR.exists():
        return found
    try:
        proc = subprocess.run(
            ["fc-list", "--format", "%{family}\t%{style}\t%{file}\n"],
            capture_output=True,
            text=True,
            timeout=6,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return found
    if proc.returncode != 0:
        return found
    for line in proc.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        families, style, path = parts[0], parts[1], parts[2]
        weight = _classify_style(style)
        if weight is None:
            continue
        for family in families.split(","):
            font_id = _FAMILY_TO_ID.get(family.strip().lower())
            if not font_id:
                continue
            bucket = found.setdefault(font_id, {})
            # Prefer a real regular/bold/light file over a variable/alias style.
            existing = bucket.get(weight)
            if existing is None:
                bucket[weight] = path
    return found


@lru_cache(maxsize=1)
def available_fonts() -> list[dict]:
    """Curated font list available for rendering, always including bundled Noto Sans."""
    discovered = discover_font_files()
    result = []
    for item in FONT_CATALOG:
        fid = item["id"]
        if fid == DEFAULT_FONT_ID or discovered.get(fid):
            result.append({"id": fid, "name": item["name"]})
    return result


@lru_cache(maxsize=512)
def resolve_font_path(font_id: str, weight: str = "regular") -> str:
    """Resolve a font id + weight to a font file path (never raises)."""
    fid = normalize_font_id(font_id)
    w = weight if weight in BUNDLED_FILES else "regular"
    fallback = str(BUNDLED_DIR / BUNDLED_FILES.get(w, BUNDLED_FILES["regular"]))
    if fid != DEFAULT_FONT_ID:
        files = discover_font_files().get(fid) or {}
        order = [w, "regular", "medium", "bold", "light"]
        for key in order:
            if files.get(key):
                return files[key]
    if fid == DEFAULT_FONT_ID:
        return str(BUNDLED_DIR / BUNDLED_FILES.get(w, BUNDLED_FILES["regular"]))
    return fallback


def has_font(font_id: str) -> bool:
    fid = normalize_font_id(font_id)
    return fid == DEFAULT_FONT_ID or bool(discover_font_files().get(fid))
