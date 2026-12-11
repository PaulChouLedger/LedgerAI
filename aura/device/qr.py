"""A QR code as a PNG, so the screen can show a link for a phone to scan.

The drawing is Project Nayuki's generator (qrcodegen.py, MIT). Nothing
here is fetched, and nothing but the standard library is imported, so the
board can draw one after a deploy without a new package.
"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

from device.qrcodegen import QrCode

SCALE = 10          # pixels on a side of one module
BORDER = 4          # the quiet zone, in modules, which a scan needs


def modules(url: str) -> list:
    """The modules of a QR code for `url`: each row, dark modules True."""
    qr = QrCode.encode_text(url, QrCode.Ecc.MEDIUM)
    size = qr.get_size()
    return [[qr.get_module(x, y) for x in range(size)] for y in range(size)]


def write_qr(path: Path, url: str) -> None:
    """Write a QR code for `url` to `path`, black on white, with a quiet zone."""
    rows = modules(url)
    n = len(rows)
    side = (n + BORDER * 2) * SCALE
    raw = bytearray()
    for y in range(side):
        raw.append(0)
        module_y = y // SCALE - BORDER
        for x in range(side):
            module_x = x // SCALE - BORDER
            dark = 0 <= module_x < n and 0 <= module_y < n and rows[module_y][module_x]
            raw.extend(b"\x00\x00\x00" if dark else b"\xff\xff\xff")

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", side, side, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(bytes(raw), 9))
    png += chunk(b"IEND", b"")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(png)
