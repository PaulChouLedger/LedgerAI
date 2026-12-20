"""
ingest -- What is made of the user's documents, and how it is found again.

A file that arrives in data/input/ is taken through stages, each done once
for the file as it is and able to be done again: it is read (parse/), cut
into passages (chunk.py), what stands in it as written is noted
(extract.py), and each passage is given its vector (embed.py). Everything
that is made is in one database (store/), a job a stage a file (queue.py),
and the chat side asks for it through one module (api.py).

It took the place of aura/rag/, which was deleted on 19 December.
"""
