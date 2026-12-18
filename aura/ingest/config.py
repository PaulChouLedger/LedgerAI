"""
ingest.config -- The ingest's settings, all of them here.
"""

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
