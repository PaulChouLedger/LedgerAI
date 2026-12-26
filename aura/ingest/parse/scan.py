"""
ingest.parse.scan -- A page of a PDF that is a picture (a scan, a photo): its text.

When LightOnOCR's files are there (parse/pictures.py) that reader is used: it
reads handwriting, which Tesseract does not. Tesseract stays for such a page
when those files are not there, and for print it is still the quicker reader.

Tesseract is inside PyMuPDF; its data for English is one file the install
downloads (config.TESSDATA_DIR). The lines ruled on the page (of a table, of
a form, under a word) are taken out of the picture first: left in, Tesseract
lost a third of the words in the cells of tables.
"""

from __future__ import annotations

from ingest import config
from ingest.records import Unreadable


def recognised(page, flags: int) -> list[dict]:
    """The blocks of text on a page that is a picture, as PyMuPDF gives a page's, read from the
    picture without its ruled lines."""
    import numpy
    import pymupdf

    from ingest.parse import pictures
    if pictures.ready():
        return pictures.as_blocks(page)
    if not (config.TESSDATA_DIR / "eng.traineddata").exists():
        raise Unreadable("it is a scan, and the text recognition is not installed")
    picture = page.get_pixmap(dpi=config.OCR_DPI, colorspace=pymupdf.csGRAY)
    grey = numpy.frombuffer(picture.samples, numpy.uint8).reshape(picture.height, picture.width)
    picture = pymupdf.Pixmap(pymupdf.csGRAY, picture.width, picture.height, without_rules(grey).tobytes(), False)
    # Tesseract answers with a PDF of the picture and the text it read in it. It reads nothing in a grey picture.
    answer = pymupdf.Pixmap(pymupdf.csRGB, picture).pdfocr_tobytes(compress=False, language="eng",
                                                                  tessdata=str(config.TESSDATA_DIR))
    with pymupdf.open(stream=answer) as read:
        dots = page.rect.width / read[0].rect.width         # the blocks are placed as on the page, not on the picture
        return read[0].get_textpage(flags=flags, matrix=pymupdf.Matrix(dots, dots)).extractDICT()["blocks"]


def without_rules(grey):
    """The picture of a page (a numpy array of greys, 0 for black) with the lines ruled on it
    painted over in the colour of the paper."""
    import numpy

    paper = numpy.median(grey)
    dark = grey < paper - config.RULE_DEPTH
    clean = grey.copy()
    for ink, picture in ((dark, clean), (dark.T, clean.T)):     # the rules across the page, then those down it
        near = ink.copy()                                       # ink here, or up to RULE_SLACK dots above or below
        for by in range(1, config.RULE_SLACK + 1):
            near[by:] |= ink[:-by]
            near[:-by] |= ink[by:]
        picture[in_a_row(near, config.RULE_DOTS)] = paper
    return clean


def in_a_row(ink, dots: int):
    """Where a dot is one of at least `dots` side by side that are all ink."""
    import numpy

    height, width = ink.shape
    if width < dots:
        return numpy.zeros(ink.shape, bool)

    def summed(values):                 # summed(values)[:, n] is the sum of the first n of each row
        return numpy.concatenate([numpy.zeros((height, 1), numpy.int32), numpy.cumsum(values, axis=1, dtype=numpy.int32)], axis=1)

    inked = summed(ink)
    whole = inked[:, dots:] - inked[:, :-dots] == dots      # whole[:, n]: the dots n to n + dots - 1 are all ink
    starts = summed(whole)
    last = numpy.arange(width) + 1
    return starts[:, numpy.minimum(last, width - dots + 1)] - starts[:, numpy.maximum(last - dots, 0)] > 0
