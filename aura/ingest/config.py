"""
ingest.config -- The ingest's settings, all of them here.
"""

from pathlib import Path

# The database, in data/embeddings/: the reset erases that folder, and with it everything that
# was made of the user's documents.
DATABASE = "ingest.db"

# Changed when a table is. Everything in the database is made of what is in data/input/, so one
# that was made another way is emptied and made again; nothing is carried over.
SCHEMA = 1

# How long one process waits for the other to finish writing, in seconds. Two write: the ingest's
# own process, and the app.
BUSY_S = 10.0

# The stages a file goes through, in their order, each with the way it is made now. A stage is
# done once for a file as it is and a way; when the way changes, that stage and those after it
# are done again for every file.
STAGES = (
    ("parse", "1"),     # read, cut into passages, what stands in them as written noted
    ("embed", "1"),     # a vector a passage; the file can be asked about from here
)

# The stage after which a file can be asked about.
FOUND_FROM = "embed"

# A stage that ended the process, or fell over, this many times for one file is given up for it
# until the file changes or the stage is made another way: a file that ends the process must not
# end it for ever.
MOST_TRIES = 3

# --- Cutting (chunk.py) ---

# The longest a passage gets, in characters. Paragraphs under one heading are kept together up
# to this; a longer section is cut between paragraphs. Measured on the household's documents
# with the code this takes the place of, and kept: the search and what the model is given were
# tuned to passages of this size.
PASSAGE_CHARS = 700

# A later piece of a paragraph that was cut begins with the paragraph's first sentence, this
# much of it at the most: "Previously, he co-founded ..." says whom it is about neither to the
# search nor to the model.
LEAD_CHARS = 120

# --- Reading (parse/) ---

# Where a heading cannot be told by its type (a text file, a page read from a picture): a
# paragraph of one line no longer than this, without a full stop at its end.
HEADING_CHARS = 60

# The top and the bottom of a PDF page, as a part of its height, where a running title or a
# page number stands.
PDF_MARGIN = 0.12

# A PDF page is a picture of a page (a scan, a photo) when it has a picture and fewer characters
# of text of its own than this: a scanner's stamp, not the page's text.
SCAN_TEXT_CHARS = 100

# On a page that is a picture, a heading is a line that ends before this part of the width of
# the page's text. A line that goes further is the first line of a paragraph, which Tesseract
# sometimes gives apart from the rest.
HEADING_WIDTH = 0.85

# This many hyphens at line ends of a PDF that are a word's own, and none that is not, and the
# document's others are taken for it too (parse/hyphens.py).
HYPHENS_TELL = 3

# The dots per inch a page that is a picture is given to Tesseract at; 300 is what Tesseract is
# made for.
OCR_DPI = 300

# A line ruled on a page that is a picture (the lines of a table, of a form, under a word) is
# ink for at least this many dots in a row, a third of an inch, at least RULE_DEPTH darker than
# the paper (of 255). The row may wander by RULE_SLACK dots, since a scan is seldom straight.
# With the rules left in, Tesseract lost a third of the words in the cells of tables.
RULE_DOTS = OCR_DPI // 3
RULE_DEPTH = 35
RULE_SLACK = 2

# Tesseract's data for English, one file, eng.traineddata. The install downloads it
# (setup/install_board.sh, TESSDATA_*).
TESSDATA_DIR = Path(__file__).resolve().parents[2] / "models" / "tessdata"
