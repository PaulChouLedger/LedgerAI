"""
The documents the user gave the device, and the search in them.

- documents: reads a file and cuts it into passages
- index:     the index file, and the embedding model that makes it
- ingest:    keeps the index in step with data/input/ (run by aura-ingest.service)
- search:    finds the passages a question is about (inside aura.py, for the LLM)

Nothing here imports the rest of the app; the ingest runs without it.
"""
