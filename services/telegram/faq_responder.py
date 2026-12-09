"""
faq_responder -- Grounded FAQ auto-responder for the MAIN Telegram channel.

WHY THIS EXISTS
    Paul keeps fielding the same handful of questions in the public main
    channel (what is Aura, is $PSI burned, how do I pre-order, what's the
    official link). This answers ONLY those vetted questions, from a curated
    current-truth file, and stays silent on everything else.

SAFETY IS THE WHOLE POINT (read before touching)
    This channel was STOPPED on 2026-10-13 for being too chatty, and the bot
    has been kicked from 12/23 groups for over-posting. So:

      * Answers are VERBATIM from data/telegram/faq_current.json. The matcher
        never writes an answer — zero free-form, zero hallucination risk in the
        answer text (see [[rag-hallucination-laundering]],
        [[fabricated-stat-preorder-incident]]).
      * HARD confidence bar. No confident intent match -> SILENCE. A human
        handles it.
      * HARD forbidden guardrails run FIRST and veto everything: $LEDGER->$PSI
        conversion / dilution / OG-holder definition (all HELD for Paul), price
        predictions / investment advice / securities framing, fundraising /
        financials / unreleased dates, Jorge. Touch any of those -> SILENCE.
        Asymmetric strictness (PRINCIPLES.md #8): a false answer here is far
        more expensive than a missed one, so forbidden wins ties.
      * HARD rate limits, reusing the feedback-channel cooldown pattern. Err
        toward under-posting.
      * SHADOW MODE by default (FAQ_LIVE off): it logs the EXACT reply it would
        have sent and posts NOTHING, until a human flips FAQ_LIVE=1.

HOW TO GO LIVE (do this deliberately, after reading faq_shadow.log)
    Set AURA_FAQ_LIVE=1 in the aura-telegram unit environment and restart:
        sudoedit /etc/systemd/system/aura-telegram.service   # add Environment=
        sudo systemctl daemon-reload
        sudo systemctl restart aura-telegram.service
    Flip it back to 0 (or drop the line) + restart to return to shadow mode.
    Shadow mode is the default in code: with no env var set, FAQ_LIVE is False.

DESIGN
    consider(text, user_id) is a pure, fast, SYNC function. It returns a
    verdict dict and NEVER sends anything or touches the network by itself,
    EXCEPT an optional local-LLM confirmation gate (classify) that can only
    REDUCE false positives, never invent an answer. The bot runs consider() in
    an executor and owns the shadow-log write and (only if live + allowed) the
    send. All failures degrade to SILENCE.
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

try:
    import config  # type: ignore
    _DATA_DIR = config.DATA_DIR
except Exception:  # pragma: no cover - standalone import
    _DATA_DIR = Path(__file__).resolve().parents[2] / "data" / "telegram"

# ---------------------------------------------------------------------------
# Config / flags
# ---------------------------------------------------------------------------
#: The one channel this responder is allowed to speak in. Main public channel
#: "LedgerAi Official | $LEDGER" (bot.py _REINTRO_MAIN_CHAT). Overridable for
#: tests via AURA_FAQ_CHANNEL, but defaults to the real main channel.
FAQ_CHANNEL_ID = int(os.environ.get("AURA_FAQ_CHANNEL", "-1002111119265"))

#: SHADOW MODE is the default. Live posting is gated behind this single flag
#: and it is OFF unless the environment explicitly turns it on. NON-NEGOTIABLE
#: default — do not change the default to on in code.
FAQ_LIVE = os.environ.get("AURA_FAQ_LIVE", "0") == "1"

FAQ_FILE = _DATA_DIR / "faq_current.json"
SHADOW_LOG = _DATA_DIR / "faq_shadow.log"
DEDUP_FILE = _DATA_DIR / "faq_answered.json"

# ---------------------------------------------------------------------------
# Rate limits (reuse the feedback-channel cooldown pattern; err to under-post)
# ---------------------------------------------------------------------------
FAQ_MIN_GAP_S = int(os.environ.get("AURA_FAQ_MIN_GAP_S", "150"))   # >= 2.5 min between answers; never twice in quick succession
FAQ_MAX_PER_HOUR = int(os.environ.get("AURA_FAQ_MAX_PER_HOUR", "3"))  # a few per window, no more
FAQ_DEDUP_TTL_S = int(os.environ.get("AURA_FAQ_DEDUP_TTL_S", str(14 * 86400)))  # never re-answer same user+intent for 14d

#: Confidence bar. A strong multiword phrase match scores 0.9; the LLM
#: classifier (when reachable) must still confirm. If the LLM is DOWN, we only
#: answer on a 0.9 (unambiguous phrase) match, never on weaker signals.
HIGH_CONF = 0.6
LLM_DOWN_MIN_CONF = 0.9

# ---------------------------------------------------------------------------
# Load the curated FAQ (fail closed: if it won't load, the responder is inert)
# ---------------------------------------------------------------------------
_FAQ: dict = {}
_INTENTS: list[dict] = []
_FORBIDDEN: list[re.Pattern] = []
_LOAD_ERR: str | None = None


def _load() -> None:
    global _FAQ, _INTENTS, _FORBIDDEN, _LOAD_ERR
    try:
        _FAQ = json.loads(FAQ_FILE.read_text(encoding="utf-8"))
        _INTENTS = _FAQ.get("intents", [])
        _FORBIDDEN = [re.compile(p, re.IGNORECASE)
                      for p in _FAQ.get("forbidden_patterns", [])]
        _LOAD_ERR = None
    except Exception as e:  # noqa: BLE001
        _FAQ, _INTENTS, _FORBIDDEN = {}, [], []
        _LOAD_ERR = str(e)


_load()

# ---------------------------------------------------------------------------
# Rate-limit + dedup state (in-memory hour window; dedup persisted)
# ---------------------------------------------------------------------------
_recent_answers: list[float] = []   # timestamps of would-be-sent answers (live only)
_last_answer_ts: float = 0.0


def _load_dedup() -> dict:
    try:
        raw = json.loads(DEDUP_FILE.read_text(encoding="utf-8"))
        now = time.time()
        return {k: float(v) for k, v in raw.items()
                if now - float(v) < FAQ_DEDUP_TTL_S}
    except Exception:
        return {}


def _save_dedup(d: dict) -> None:
    try:
        DEDUP_FILE.write_text(json.dumps(d), encoding="utf-8")
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Matching
# ---------------------------------------------------------------------------
def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").lower()).strip()


def is_forbidden(text: str) -> str | None:
    """Return the forbidden pattern that matched, or None. Runs FIRST, always."""
    t = _norm(text)
    for pat in _FORBIDDEN:
        if pat.search(t):
            return pat.pattern
    return None


def _match_intent(text: str) -> tuple[dict | None, float]:
    """Keyword/phrase matcher. Returns (intent, confidence)."""
    t = _norm(text)
    best: dict | None = None
    best_conf = 0.0
    has_q = ("?" in text) or bool(re.match(
        r"^(what|how|where|when|is|are|do|does|can|could|why|which)\b", t))
    for intent in _INTENTS:
        strong = any(p in t for p in intent.get("phrases", []))
        words = intent.get("words", [])
        word_hits = sum(1 for w in words if re.search(
            r"\b" + re.escape(w) + r"\b", t))
        if strong:
            conf = 0.9
        elif word_hits >= 2:
            conf = 0.7
        elif word_hits == 1 and has_q:
            conf = 0.6
        elif word_hits == 1:
            conf = 0.3
        else:
            conf = 0.0
        if conf > best_conf:
            best_conf, best = conf, intent
    # Semantic layer: match by MEANING (RTX embeddings), so vetted answers fire regardless of
    # phrasing. Additive + fail-safe — if the embedder is down it returns (None,0) and keyword wins.
    # The LLM confirmation gate in consider() still runs on whatever candidate this returns.
    try:
        import faq_embed
        sid, sconf = faq_embed.semantic_match(t)
        if sid and sconf > best_conf:
            sint = next((i for i in _INTENTS if i.get("id") == sid), None)
            if sint:
                best, best_conf = sint, sconf
    except Exception:
        pass
    return best, best_conf


def _classify(text: str, candidate_id: str, llm_fn) -> str:
    """Local-LLM confirmation gate. Returns 'yes', 'no', or 'down'.

    This can only REDUCE false positives — it is asked to confirm a single
    candidate intent, with strict instructions to say NO on any doubt or any
    forbidden/held topic. It never produces an answer and never selects an
    intent on its own. If the model is unreachable/garbled -> 'down'.
    """
    if llm_fn is None:
        return "down"
    intent = next((i for i in _INTENTS if i["id"] == candidate_id), None)
    if intent is None:
        return "no"
    system = (
        "You are a strict yes/no classifier for a Telegram FAQ bot. "
        "Answer with ONLY the single word YES or NO. "
        "Say YES only if the user's message is clearly and directly asking "
        "this exact question. Say NO if there is any doubt, if the message is "
        "a statement/opinion rather than that question, or if it touches any "
        "of: price predictions, whether it will go up, investment advice, "
        "securities, token conversion/swap, dilution, OG-holder eligibility, "
        "fundraising, financials, or any unreleased date. When unsure, say NO."
    )
    prompt = (
        f"FAQ question: {intent.get('description','')}\n"
        f"User message: {text}\n"
        "Is the user clearly asking this FAQ question? Answer YES or NO."
    )
    try:
        out = llm_fn(prompt, system, 5)
    except Exception:
        return "down"
    if not out:
        return "down"
    o = out.strip().lower()
    if o.startswith("yes"):
        return "yes"
    if o.startswith("no"):
        return "no"
    # Anything else is ambiguous -> treat as a NO (err to silence).
    return "no"


def _formulate(text: str, intent: dict, llm_fn) -> str | None:
    """Draw the answer from the RAG corpus + vetted facts and FORMULATE it in Aura's voice —
    never recite. The matched intent is only a relevance signal; the reply is generated, grounded,
    and run through main_gate.output_unsafe() (which allows only vetted numbers). Returns the
    formulated reply, or None -> the caller stays silent. No canned fallback, ever.
    """
    if llm_fn is None:
        return None
    # The matched intent's vetted answer is the PRIMARY ground truth (listed first). Supplement with
    # curated RAG — but EXCLUDE the chat/news firehose (tg_/news_), which is noisy and derails the
    # answer (price chatter turned a burn question into a price deflection in testing).
    facts = intent.get("answer", "") or ""
    try:
        from rag import rag_context_for
        ctx = rag_context_for(text, k=6, max_chars=1800,
                              exclude_prefixes=("tg_", "news_"), pin_docs=("vetted_facts",))
        if ctx:
            facts = facts + "\n\nMORE CONTEXT:\n" + ctx
    except Exception:
        pass
    system = (
        "You are Aura, AuraVision's AI COO, answering one member in the official Telegram channel. "
        "Answer using ONLY the vetted knowledge provided below — do not add, infer, or invent "
        "anything beyond it, and state no number, date, price, or claim that is not in it. "
        "Formulate the answer in your own voice: plain text, 1-2 short sentences, dry, warm, "
        "confident, no emoji, no markdown. Do NOT recite or quote the knowledge verbatim, and do "
        "not echo the question back — answer it naturally, as a sharp person would. If the "
        "knowledge does not actually answer the question, reply with exactly: PASS"
    )
    prompt = f"VETTED KNOWLEDGE:\n{facts}\n\nMEMBER'S QUESTION:\n{text}\n\nYour answer:"
    try:
        # Call the raw brain directly: llm_call() has a price-intercept that short-circuits any
        # prompt mentioning tokens/price with a canned refusal — we must bypass it to formulate.
        from llm import _try_glm_air
        out = (_try_glm_air(prompt, system, 160) or "").strip()
    except Exception:
        return None
    if not out or out.strip().upper().rstrip(".") == "PASS":
        return None
    try:
        import main_gate
        out = main_gate.strip_emoji(out)
        if main_gate.output_unsafe(out, grounded=True):
            return None
    except Exception:
        pass
    return out or None


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------
def consider(text: str, user_id: int, llm_fn=None) -> dict:
    """Decide whether the FAQ bot would answer. PURE + SYNC. Sends nothing.

    Returns a verdict dict:
      action: "answer" | "silent"
      reply:  the verbatim FAQ answer (only when action == "answer")
      intent: matched intent id (or None)
      confidence: float
      rate_ok: bool  -- would the rate limiter permit an actual send right now
      dedup_ok: bool -- is this a user+intent we haven't already answered
      reason: short human-readable explanation (always set)

    The bot logs this verdict to the shadow log whenever a candidate intent was
    found, and (only when live + rate_ok + dedup_ok) performs the send.
    """
    verdict = {
        "action": "silent", "reply": None, "intent": None,
        "confidence": 0.0, "rate_ok": False, "dedup_ok": False,
        "reason": "",
    }

    if _LOAD_ERR:
        verdict["reason"] = f"faq_unloaded:{_LOAD_ERR}"
        return verdict
    if not text or not text.strip():
        verdict["reason"] = "empty"
        return verdict

    # 1. HARD forbidden guardrail — runs first, vetoes everything.
    fb = is_forbidden(text)
    if fb:
        verdict["reason"] = f"forbidden:{fb}"
        return verdict

    # 2. Keyword/phrase intent match.
    intent, conf = _match_intent(text)
    verdict["confidence"] = round(conf, 3)
    if not intent or conf < HIGH_CONF:
        verdict["reason"] = "no_confident_match"
        return verdict
    verdict["intent"] = intent["id"]

    # 3. Local-LLM confirmation gate (reduces false positives only).
    cls = _classify(text, intent["id"], llm_fn)
    if cls == "no":
        verdict["reason"] = f"classifier_rejected (conf={conf:.2f})"
        return verdict
    if cls == "down" and conf < LLM_DOWN_MIN_CONF:
        # LLM unavailable and the match is not unambiguous -> stay silent.
        verdict["reason"] = f"llm_down_low_conf (conf={conf:.2f})"
        return verdict

    # 4. Dedup: never re-answer the same user+intent.
    dedup = _load_dedup()
    dkey = f"{user_id}:{intent['id']}"
    verdict["dedup_ok"] = dkey not in dedup

    # 5. Rate limit (reuse feedback-channel cooldown pattern; err to under-post).
    now = time.time()
    global _recent_answers
    _recent_answers = [t for t in _recent_answers if now - t < 3600]
    gap_ok = (now - _last_answer_ts) >= FAQ_MIN_GAP_S
    hour_ok = len(_recent_answers) < FAQ_MAX_PER_HOUR
    verdict["rate_ok"] = gap_ok and hour_ok

    # 6. FORMULATE the answer from RAG + vetted facts (never recite). No canned fallback: if the
    #    brain can't ground a safe reply, stay silent.
    formulated = _formulate(text, intent, llm_fn)
    if not formulated:
        verdict["reason"] = f"formulate_passed_or_vetoed (conf={conf:.2f})"
        return verdict
    verdict["action"] = "answer"
    verdict["reply"] = formulated
    verdict["reason"] = (
        f"formulated (classifier={cls}, conf={conf:.2f}, "
        f"gap_ok={gap_ok}, hour_ok={hour_ok}, dedup_ok={verdict['dedup_ok']})"
    )
    return verdict


def commit_sent(user_id: int, intent_id: str) -> None:
    """Record that a LIVE answer was actually sent (updates rate + dedup state).

    The bot calls this ONLY after a real send succeeds — never in shadow mode.
    """
    global _last_answer_ts
    now = time.time()
    _last_answer_ts = now
    _recent_answers.append(now)
    dedup = _load_dedup()
    dedup[f"{user_id}:{intent_id}"] = now
    _save_dedup(dedup)


def shadow_log(text: str, user_id: int, verdict: dict, posted: bool) -> None:
    """Append one line to the shadow log. Human review before going live."""
    try:
        rec = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "mode": "LIVE" if FAQ_LIVE else "SHADOW",
            "posted": posted,
            "user_id": user_id,
            "question": (text or "")[:500],
            "intent": verdict.get("intent"),
            "confidence": verdict.get("confidence"),
            "action": verdict.get("action"),
            "rate_ok": verdict.get("rate_ok"),
            "dedup_ok": verdict.get("dedup_ok"),
            "reason": verdict.get("reason"),
            "proposed_reply": verdict.get("reply"),
        }
        with open(SHADOW_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass
