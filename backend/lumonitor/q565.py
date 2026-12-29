"""Q565 encoder for NZXT Kraken Elite (2024) streamed LCD frames.

Q565 is QOI adapted to RGB565.  The wire format is::

    b"q565" + u16 LE width + u16 LE height + operations + 0xff

Only the encoder is used by the application; ``decode_pixels`` is included for
tests and round-trip verification.
"""

from __future__ import annotations

from typing import Iterable, Optional

OP_DIFF = 0b0100_0000
OP_LUMA = 0b1000_0000
OP_DIFF_INDEXED = 0b1010_0000
OP_RUN = 0b1100_0000
OP_RGB565 = 0xFE
OP_END = 0xFF
MAX_RUN = 62


def _split(pixel: int) -> tuple[int, int, int]:
    return pixel >> 11, (pixel >> 5) & 63, pixel & 31


def _slot(pixel: int) -> int:
    return ((pixel & 0xFF) + (pixel >> 8)) & 63


def _diff(a: int, b: int, bits: int) -> int:
    mask = (1 << bits) - 1
    value = (a - b) & mask
    sign = 1 << (bits - 1)
    if value & sign:
        value -= 1 << bits
    return value


def rgb565(r: int, g: int, b: int) -> int:
    return ((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3)


def rgba_to_pixels(rgba: bytes, width: int, height: int) -> list[int]:
    if len(rgba) != width * height * 4:
        raise ValueError("RGBA buffer does not match the frame size")
    return [
        ((rgba[i] >> 3) << 11) | ((rgba[i + 1] >> 2) << 5) | (rgba[i + 2] >> 3)
        for i in range(0, len(rgba), 4)
    ]


def encode_pixels(width: int, height: int, pixels: Iterable[int]) -> bytes:
    if not isinstance(pixels, list):
        pixels = list(pixels)
    if len(pixels) != width * height:
        raise ValueError("pixel count does not match the frame size")
    if width < 1 or height < 1 or width > 4096 or height > 4096:
        raise ValueError("unsupported frame dimensions")

    out = bytearray(b"q565")
    out.extend(int(width).to_bytes(2, "little"))
    out.extend(int(height).to_bytes(2, "little"))
    out_append = out.append
    out_extend = out.extend

    arr = [0] * 64
    arr_r = [0] * 64
    arr_g = [0] * 64
    arr_b = [0] * 64
    prev = 0
    pr = pg = pb = 0
    n = len(pixels)
    i = 0
    while i < n:
        pixel = pixels[i]
        if pixel == prev:
            run = 1
            while i + run < n and pixels[i + run] == prev:
                run += 1
            i += run
            while run >= MAX_RUN:
                out_append(OP_RUN | (MAX_RUN - 1))
                run -= MAX_RUN
            if run > 0:
                out_append(OP_RUN | (run - 1))
            continue
        i += 1
        r, g, b = _split(pixel)
        old_r, old_g, old_b = pr, pg, pb
        prev = pixel
        pr, pg, pb = r, g, b
        slot = _slot(pixel)
        if arr[slot] == pixel:
            out_append(slot)
            continue

        dr = _diff(r, old_r, 5)
        dg = _diff(g, old_g, 6)
        db = _diff(b, old_b, 5)
        if -2 <= dr <= 1 and -2 <= dg <= 1 and -2 <= db <= 1:
            out_append(OP_DIFF | ((dr + 2) << 4) | ((dg + 2) << 2) | (db + 2))
            continue
        drg = dr - dg
        dbg = db - dg
        if -8 <= drg <= 7 and -16 <= dg <= 15 and -8 <= dbg <= 7:
            out_extend((OP_LUMA | (dg + 16), ((drg + 8) << 4) | (dbg + 8)))
        else:
            indexed = None
            for j in range(64):
                dr2 = _diff(r, arr_r[j], 5)
                if -2 <= dr2 <= 1:
                    dg2 = _diff(g, arr_g[j], 6)
                    if -4 <= dg2 <= 3:
                        db2 = _diff(b, arr_b[j], 5)
                        if -2 <= db2 <= 1:
                            indexed = (
                                OP_DIFF_INDEXED | ((dg2 + 4) << 2) | (dr2 + 2),
                                ((db2 + 2) << 6) | j,
                            )
                            break
            if indexed is not None:
                out_extend(indexed)
            else:
                out_extend((OP_RGB565, pixel & 0xFF, (pixel >> 8) & 0xFF))
        arr[slot] = pixel
        arr_r[slot] = r
        arr_g[slot] = g
        arr_b[slot] = b
    out_append(OP_END)
    return bytes(out)


def encode_rgba(rgba: bytes, width: int, height: int) -> bytes:
    return encode_pixels(width, height, rgba_to_pixels(rgba, width, height))


def decode_pixels(data: bytes) -> Optional[tuple[int, int, list[int]]]:
    """Decode a Q565 stream (used by tests)."""
    if len(data) < 8 or data[:4] != b"q565":
        return None
    width = int.from_bytes(data[4:6], "little")
    height = int.from_bytes(data[6:8], "little")
    expected = width * height
    if expected > 4096 * 4096:
        return None
    arr = [0] * 64
    prev = 0
    out: list[int] = []
    pos = 8

    def add(pixel: int, dr: int, dg: int, db: int) -> int:
        r, g, b = _split(pixel)
        return (((r + dr) & 31) << 11) | (((g + dg) & 63) << 5) | ((b + db) & 31)

    while pos < len(data):
        op = data[pos]
        pos += 1
        top = op >> 6
        if top == 0:
            if len(out) >= expected:
                return None
            prev = arr[op]
            out.append(prev)
            continue
        if top == 1:
            if len(out) >= expected:
                return None
            prev = add(prev, ((op >> 4) & 3) - 2, ((op >> 2) & 3) - 2, (op & 3) - 2)
            out.append(prev)
            continue
        if top == 2:
            if pos >= len(data):
                return None
            nxt = data[pos]
            pos += 1
            if not (op & 0x20):
                dg = (op & 31) - 16
                pixel = add(prev, (nxt >> 4) - 8 + dg, dg, (nxt & 15) - 8 + dg)
            else:
                pixel = add(arr[nxt & 63], (op & 3) - 2, ((op >> 2) & 7) - 4, (nxt >> 6) - 2)
        elif op == OP_END:
            break
        elif op == OP_RGB565:
            if pos + 1 >= len(data):
                return None
            pixel = data[pos] | (data[pos + 1] << 8)
            pos += 2
        else:
            run = (op & 63) + 1
            if len(out) + run > expected:
                return None
            out.extend([prev] * run)
            continue
        if len(out) >= expected:
            return None
        arr[_slot(pixel)] = pixel
        prev = pixel
        out.append(pixel)
    if pos != len(data) or len(out) != expected:
        return None
    return width, height, out
