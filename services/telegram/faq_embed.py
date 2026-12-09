"""Semantic FAQ router — embeds the vetted intent phrases on the RTX (ollama mxbai-embed-large)
and cosine-matches an incoming question by MEANING, so a vetted answer fires regardless of how
the question is phrased. The ANSWER is still the vetted verbatim string (faq_current.json); this
only makes CANDIDATE SELECTION intelligent instead of substring-brittle. The LLM confirmation gate
in faq_responder still runs on top.

Fail-safe by design: if the embedder or the embeddings file is unavailable, semantic_match returns
(None, 0.0) and the keyword matcher carries on unchanged — no regression, ever.

Rebuild embeddings:  python3 faq_embed.py --build
"""
from __future__ import annotations
import json, os, time, hashlib, urllib.request, pathlib
import numpy as np

try:
    import config  # type: ignore
    _DATA_DIR = pathlib.Path(config.DATA_DIR)
except Exception:
    _DATA_DIR = pathlib.Path(__file__).resolve().parents[2] / "data" / "telegram"

FAQ_FILE = _DATA_DIR / "faq_current.json"
EMB_FILE = _DATA_DIR / "faq_embeddings.json"
OLLAMA = os.environ.get("AURA_EMBED_URL", "http://localhost:11434/api/embeddings")
MODEL = os.environ.get("AURA_EMBED_MODEL", "mxbai-embed-large")
TIMEOUT = int(os.environ.get("AURA_EMBED_TIMEOUT", "8"))
SIM_STRONG = float(os.environ.get("AURA_EMBED_SIM_STRONG", "0.82"))  # -> conf 0.9
SIM_OK = float(os.environ.get("AURA_EMBED_SIM_OK", "0.64"))          # -> conf 0.7


def _embed(text: str) -> np.ndarray:
    body = json.dumps({"model": MODEL, "prompt": text}).encode()
    req = urllib.request.Request(OLLAMA, data=body, headers={"Content-Type": "application/json"})
    v = json.loads(urllib.request.urlopen(req, timeout=TIMEOUT).read())["embedding"]
    a = np.asarray(v, dtype=np.float32)
    n = np.linalg.norm(a)
    return a / n if n else a


def _faq_hash() -> str:
    return hashlib.md5(FAQ_FILE.read_bytes()).hexdigest()


def build() -> int:
    """Embed every intent's phrases (+ description) -> faq_embeddings.json, tagged with the FAQ hash."""
    faq = json.loads(FAQ_FILE.read_text(encoding="utf-8"))
    vecs, owner = [], []
    for it in faq.get("intents", []):
        texts = list(it.get("phrases", []))
        if it.get("description"):
            texts.append(it["description"])
        for p in texts:
            try:
                vecs.append(_embed(p).tolist()); owner.append(it["id"])
            except Exception as e:  # noqa: BLE001
                print("embed fail:", it.get("id"), repr(p)[:40], e)
    EMB_FILE.write_text(json.dumps(
        {"hash": _faq_hash(), "model": MODEL, "built": int(time.time()), "owner": owner, "vecs": vecs}))
    return len(vecs)


_CACHE: dict = {"hash": None, "owner": [], "mat": None}


def _ensure_loaded() -> bool:
    try:
        h = _faq_hash()
    except Exception:
        return False
    if _CACHE["mat"] is not None and _CACHE["hash"] == h:
        return True
    try:
        d = json.loads(EMB_FILE.read_text(encoding="utf-8"))
    except Exception:
        return False
    if d.get("hash") != h:          # embeddings are stale vs the current FAQ -> don't trust them
        return False
    _CACHE["hash"] = d["hash"]; _CACHE["owner"] = d["owner"]
    _CACHE["mat"] = np.asarray(d["vecs"], dtype=np.float32)
    return _CACHE["mat"].size > 0


def semantic_match(text: str):
    """(intent_id, confidence) by meaning, or (None, 0.0). Never raises."""
    try:
        if not _ensure_loaded():
            return None, 0.0
        q = _embed(text)
        sims = _CACHE["mat"] @ q               # cosine (all vectors are unit-normalized)
        best: dict = {}
        for i, oid in enumerate(_CACHE["owner"]):
            s = float(sims[i])
            if s > best.get(oid, -2.0):
                best[oid] = s
        if not best:
            return None, 0.0
        bid = max(best, key=best.get); bs = best[bid]
        if bs >= SIM_STRONG:
            return bid, 0.9
        if bs >= SIM_OK:
            return bid, 0.7
        return None, 0.0
    except Exception:
        return None, 0.0


if __name__ == "__main__":
    import sys
    if "--build" in sys.argv:
        print("embedded", build(), "phrase vectors ->", EMB_FILE)
    else:
        print(semantic_match(" ".join(sys.argv[1:]) or "does my vault ledger become psi"))
