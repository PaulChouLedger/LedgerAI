"""
ingest.parse.pictures -- A picture of a page, read by LightOnOCR.

The answering model on the puck cannot be given a picture, and a second copy of
it beside the one that answers does not fit. LightOnOCR 2.1B is the reader of
the comparison of 16 December that fits in the ingest: two files, about a
gigabyte, Apache-2.0, from ggml-org's GGUF of lightonai/LightOnOCR-2-1B.

    ready()         both files are where the install puts them
    read(png)       the words on the picture
    as_blocks(page) those words as PyMuPDF gives a page's
    close()         the model given back

Tesseract stays for a pictured page when these files are not there: it is the
reader of print, and a board that has not had the files yet still reads a scan
of print. A word this reader writes that is not on the page looks right, so a
passage of such a page is marked as read from a picture (config.READ_FROM_A_PICTURE).
"""

from __future__ import annotations

import base64
import ctypes
import re
from pathlib import Path

from ingest import config
from ingest.records import Unreadable

MODEL_FILE = "LightOnOCR-2-1B-Q8_0.gguf"
SEES_FILE = "mmproj-LightOnOCR-2-1B-Q8_0.gguf"
MODELS_DIR = Path(__file__).resolve().parents[3] / "models"
# A page of a note is a few hundred words; the comparison of 16 December held 700.
MOST_TOKENS = 700
# The picture as the model is given it. 150 is enough for a page of writing and
# keeps the picture's tokens down; Tesseract is given 300 (config.OCR_DPI).
DPI = 150

_loaded = None
_quiet = None          # the log callback, kept so that it is not collected


def ready() -> bool:
    """Whether both of the reader's files are where the install puts them."""
    return (MODELS_DIR / MODEL_FILE).is_file() and (MODELS_DIR / SEES_FILE).is_file()


def close() -> None:
    """Give the model's memory back. The next picture loads it again."""
    global _loaded
    if _loaded is not None:
        _loaded.close()
        _loaded = None


def read(png: bytes) -> str:
    """The words on a PNG of a page. Raises Unreadable when the reader is not there."""
    if not ready():
        raise Unreadable("it is a picture, and the reader of pictures is not installed")
    llm = _model()
    shown = {"type": "image_url",
             "image_url": {"url": "data:image/png;base64," + base64.b64encode(png).decode()}}
    llm.reset()
    reply = llm.create_chat_completion([{"role": "user", "content": [shown]}],
                                       max_tokens=MOST_TOKENS, temperature=0.0)
    return plain(reply["choices"][0]["message"].get("content") or "")


def as_blocks(page) -> list[dict]:
    """The words on a page that is a picture, as PyMuPDF gives a page's blocks."""
    return blocks_of(read(_png_of(page)), page.rect)


def _png_of(page) -> bytes:
    """The picture of the page. A page that is one photograph is given at the photograph's own
    size; any other pictured page is drawn at DPI."""
    import pymupdf
    info = page.get_image_info()
    if len(info) == 1:
        box = pymupdf.Rect(info[0]["bbox"])
        if (box.x0 <= 1 and box.y0 <= 1
                and abs(box.x1 - page.rect.x1) < 2 and abs(box.y1 - page.rect.y1) < 2
                and info[0]["width"] and info[0]["height"]):
            zoom = pymupdf.Matrix(info[0]["width"] / page.rect.width, info[0]["height"] / page.rect.height)
            return page.get_pixmap(matrix=zoom, colorspace=pymupdf.csRGB).tobytes("png")
    return page.get_pixmap(dpi=DPI, colorspace=pymupdf.csRGB).tobytes("png")


def plain(text: str) -> str:
    """The words without what the reader puts round them: a heading's marks, a list's, italics."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    text = re.sub(r"```\w*", "", text)
    text = re.sub(r"<[^>\n]{1,40}>", " ", text)
    lines = []
    for line in text.splitlines():
        line = re.sub(r"^#{1,6}\s*", "", line)
        line = re.sub(r"^[-*+]\s+", "", line)
        lines.append(line.strip().strip("*").strip())
    return "\n".join(lines).strip()


def blocks_of(text: str, rect) -> list[dict]:
    """`text` as the blocks pdf.py reads of a page: a paragraph a block, a line a line."""
    width, height = rect.width, rect.height
    blocks, y = [], height * 0.15
    for paragraph in re.split(r"\n\s*\n", text.strip()):
        lines = [line.strip() for line in paragraph.splitlines() if line.strip()]
        if not lines:
            continue
        short = (len(lines) == 1 and len(lines[0]) <= config.HEADING_CHARS
                 and lines[0][-1] not in ".,;:?!")
        right = width * (0.55 if short else 0.92)
        drawn = []
        for line in lines:
            drawn.append({"spans": [{"text": line, "size": 12.0, "flags": 0}],
                          "bbox": [width * 0.08, y, right, y + 14]})
            y += 16
        top = drawn[0]["bbox"][1]
        blocks.append({"bbox": [width * 0.08, top, right, y], "lines": drawn})
        y += 10
    return blocks


def _hush() -> None:
    """The seeing part writes each page's encoding to stderr unless it is told not to."""
    global _quiet
    import llama_cpp
    from llama_cpp import mtmd_cpp
    if _quiet is None:
        @llama_cpp.llama_log_callback
        def quiet(level, text, user_data):
            return
        _quiet = quiet
    llama_cpp.llama_log_set(_quiet, ctypes.c_void_p(0))
    mtmd_cpp.mtmd_log_set(_quiet, ctypes.c_void_p(0))
    mtmd_cpp.mtmd_helper_log_set(_quiet, ctypes.c_void_p(0))


def _model():
    """The reader, loaded once. llama-cpp-python is the board's, with the part that sees."""
    global _loaded
    if _loaded is None:
        import llama_cpp
        from llama_cpp import llama_chat_format as formats
        _hush()
        _loaded = llama_cpp.Llama(
            model_path=str(MODELS_DIR / MODEL_FILE), n_ctx=8192, n_gpu_layers=-1, verbose=False,
            chat_handler=formats.MTMDChatHandler(clip_model_path=str(MODELS_DIR / SEES_FILE), verbose=False))
    return _loaded
