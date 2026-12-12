"""A QR code, so the screen can show an address for a phone's camera.

The code is worked out by Project Nayuki's generator (qrcodegen.py, MIT).
Nothing is fetched and nothing but the standard library is imported. The
screen draws it; nothing is written to a file, since what is in the code may
be a key.
"""

from __future__ import annotations

from device.qrcodegen import QrCode


def modules(text: str) -> list[str]:
    """The QR code for `text`, row by row: each row a string with "1" for a
    dark module and "0" for a light one. Without the white margin a camera
    needs around it, which is whoever draws it's to leave (four modules)."""
    code = QrCode.encode_text(text, QrCode.Ecc.MEDIUM)
    size = code.get_size()
    return ["".join("1" if code.get_module(x, y) else "0" for x in range(size)) for y in range(size)]
