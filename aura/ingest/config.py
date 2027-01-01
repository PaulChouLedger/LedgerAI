"""
ingest.config -- The ingest's settings, all of them here.
"""

from pathlib import Path

# The database, in data/embeddings/: the reset erases that folder, and with it everything that
# was made of the user's documents.
DATABASE = "ingest.db"

# Changed when a table is. Everything in the database is made of what is in data/input/, so one
# that was made another way is emptied and made again; nothing is carried over. A schema that
# only added tables (store/base.py, ADDED) is the one case a file is brought on: it is given
# them, and the stage that fills them is done for its documents as for new ones. The one thing in
# it that is made of no file is the conversations that have ended (store/talk.py): their tables
# are kept whatever becomes of the others.
SCHEMA = 4

# How long one process waits for the other to finish writing, in seconds. Two write: the ingest's
# own process, and the app.
BUSY_S = 10.0

# The stages a file goes through, in their order, each with the way it is made now. A stage is
# done once for a file as it is and a way; when the way changes, that stage and those after it
# are done again for every file.
STAGES = (
    ("parse", "3"),     # read, cut into passages, what stands in them as written noted
                        # (3: a page that is a picture is read by LightOnOCR when its files are there,
                        #     and a passage of it is marked as read from a picture)
    ("embed", "1"),     # a vector a passage; the file can be asked about from here
    ("dates", "1"),     # which day each date in it is (dates.py, days.py); a file is asked about meanwhile
    ("names", "1"),     # which names it has, and which of all the names are one thing (names.py, entities.py)
)

# Appended to the parse version only for Excel files. Changing the sheet reader
# must not send unrelated scans through OCR again.
SHEET_LAYOUT = "1"
# ... and for Word files, when the way their headings are told changes (parse/word.py).
WORD_LAYOUT = "1"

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

# The heading a passage of a page that was a picture is kept under, so that what was read
# from a picture is marked as such. A word the reader made up looks right.
READ_FROM_A_PICTURE = "Read from a picture"

# --- The vectors (embed.py) ---

# The embedding model, a sentence-transformers name. setup/install_board.sh downloads the model
# of the same name; a test keeps the two in step. It runs on the CPU and reads English.
EMBEDDING_MODEL = "BAAI/bge-small-en-v1.5"

# The passages given to the embedding model at once. After each lot it is noted how far the file
# is, so on a board, where a passage takes about a quarter of a second, the figure moves every
# two seconds; and the stage is left, so that whatever is more pressing can be done between two.
EMBEDDED_AT_ONCE = 8

# --- The search (search.py, words.py) ---

# How much a word of a sentence counts when the question has it as the one who does it, or as
# what is done ("founder" for "founded"), where a word the question has itself counts 1.
DOER_COUNTS = 0.5
# "found" and longer: "use" and "user", "own" and "owner" are not taken for one another.
DOER_FROM_LETTERS = 4

# The embedding model's scores of this many questions are kept: a question is looked up by
# meaning and then by its words, alone and with those before it, and the model is run once for each.
QUESTIONS_KEPT = 4

# --- How far a file is (stages.py) ---

# How far a file is, is a share of its work, counted in passages: a passage embedded is one.
# What reading a page is worth beside that, and a page that is a picture, which LightOnOCR
# reads when its files are there (Tesseract otherwise). Worked out for a board, not measured
# there: LightOnOCR took about 14 s a page on the Mac, Tesseract 0.5 s. Where they are wrong
# the figure moves unevenly; it is never wrong about which way.
A_PAGE_AS_PASSAGES = 0.5
A_SCANNED_PAGE_AS_PASSAGES = 80.0
# How many passages a page is taken to become, while the pages are still read and nobody knows.
PASSAGES_A_PAGE = 4.0
# While the pages are read, how far the file is is noted this far apart at the closest, in
# seconds: a hundred pages are read in a few.
NOTED_EVERY_S = 0.5
# The most that is said of a file that cannot be asked about yet.
NOT_YET = 0.99

# --- The process (run.py) ---

# How often the folder of the user's files is looked at, in seconds. A new file is taken at the
# second look that finds it as it was: one that is still being written is left.
POLL_S = 2.0

# How long the embedding model is kept after it was last used, in seconds. A process that has
# used it holds half a gigabyte more than one that has not, and dropping the model gives almost
# none of it back, so the process starts itself again, with a clean memory. Files that arrive
# within this time of each other share one load of the model.
MODEL_KEPT_S = 60

# --- The days of a document's dates (days.py, dates.py) ---

# The day a document was written is looked for among the dates in its first so many characters.
OWN_DAY_WITHIN = 400
# How sure the first date there is the document's own day: where it begins a line or stands after
# "Date:", "Dated" or "Sent", as a letter's and a mail's does; and anywhere else.
OWN_DAY_LABELLED = 0.95
OWN_DAY_FIRST = 0.7
# She is told which day a date is (api.Documents.days) when that is at least this sure, and of so
# many dates at the most with one answer.
DAY_SAID_FROM = 0.8
DAYS_SAID = 6

# --- What a conversation is about (memory/thread.py) ---

# An answer rests on the passage, of those it was given, that is closest to it for the embedding
# model and has most of its words: a passage that has all the answer says that the question did
# not counts this much more than one that has none of it, where the closest is 1.
RESTS_ON_WORDS = 0.5
# ... and on any other that comes within this of the first, this many at the most: an answer
# put together from two places is of both.
RESTS_ON_WITHIN = 0.1
RESTS_ON = 2

# --- Names and things (names.py, entities.py, named.py) ---

# How sure two names are of one thing (entities.py): a name with an initial where one other has
# the word; one word that is the first of one name of two words, in one document; one that is
# the first or last word of one longer name any other way; one of several that fit; an address and the name before its "@"; an address and a
# name whose last word, or every word, it has.
SAME_BY_INITIAL = 0.9
SAME_BY_PART = 0.8
POSSIBLY_BY_PART = 0.6
ONE_OF_SEVERAL = 0.4
SAME_BY_ADDRESS = 0.9
POSSIBLY_BY_ADDRESS = 0.5
# A word of a name ties it to another from this many letters: "Li" and "Al" are in too many.
NAME_WORD_LETTERS = 3
# A link of a link is followed this far, and while the two together are at least this sure:
# "Margaret Oyelaran", her firm's address, and "Maggie" who writes from it.
LINKS_FOLLOWED = 2
LINKED_FROM = 0.3
# From this sure on two names are said to be of one thing; under it, that they may be.
SAID_SAME_FROM = 0.8
# A question's words name the things whose names have them when those are this many at the most
# (named.py): "Oyelaran" names her and her firm; a word a dozen names have names nobody.
NAMED_IN_PART = 3
# A name heard a sound off (named.py): a word is held against another by its sound when both
# have this many sounds at the least; up to SOUND_SHORT sounds they may differ in one, longer
# ones in two. And it is taken for one thing, or given as one of HEARD_AMONG at the most.
SOUND_FROM = 3
SOUND_SHORT = 5
HEARD_AMONG = 3

# A conversation that was put away (memory/keep.py): its title is the first thing asked, cut to
# this many characters; and its exchanges are given their vectors this many at a time.
TITLE_CHARS = 80
TALK_EMBEDDED_AT_ONCE = 16
