"""
The RAG package.

- rag_client: searches the FAISS index in data/embeddings/ for the LLM (inside aura.py)
- cpu_faiss_auto_ingest: turns the files in data/input/ into that index
  (run by aura/services/ingest_watcher.py, the aura-ingest service)
"""

from .rag_client import RAGClient, get_rag_client

__all__ = [
    'RAGClient',
    'get_rag_client'
]
