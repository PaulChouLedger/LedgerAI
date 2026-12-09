"""
shareability -- Score how FORWARD-WORTHY a candidate message is, so the bot
can prefer content people actually share instead of shipping more of it.

WHY THIS EXISTS (2026-09-18). The last growth push ramped message VOLUME and
it backfired hard: reply rate fell 16% -> 8.5% and Aura got kicked from 12/23
groups (see memory: "TG engagement is a distribution problem"). The lesson is
in growth_report.py's composite reward too -- raw message count is
deliberately absent; the target is return visits and explicit positive
signal, not output. So the lever is QUALITY: given a candidate reply she is
already going to send, is this the kind of crisp, specific, quotable line a
human forwards to a friend, or generic filler nobody repeats?

This module is a pure, dependency-free scorer over the candidate TEXT. It
sends nothing, logs nothing, and reads no state -- so it is safe to call on
the hot path in bot.py. stdlib only.

Public API:
  score(text) -> float          # single 0..1 forward-worthiness score
  breakdown(text) -> dict       # the sub-scores that composed it, for tuning

The composite is a weighted sum of five REWARDS minus two PENALTIES, clamped
to [0, 1]. Weights are tuned so a punchy, specific, one-idea line clears ~0.6
and a pure pleasantry sits near the floor. They live HERE, in one place;
change them here.

CALL SITE (the CoS wires this after; do NOT edit bot.py from here):
  in bot.py handle_message, right before `_send_human(...)` sends a GROUP
  reply (~line 2747, after all the _strip_* cleaning), add:

      from shareability import score as _share_score
      if _share_score(response) < 0.35 and not _is_projq:
          log.info("[SHARE] low forward-worthiness %.2f, regenerating: %r",
                   _share_score(response), response[:120])
          # ...one retry with GROUP_STARTER-style "make it quotable" nudge,
          #    or fall through to silence -- an optional reply costs nothing.

  Gate only OPTIONAL sends (lull breakers, riffs, non-question group replies).
  Never suppress a direct answer to a real question on a low score -- a
  correct answer that scores low is still the right message.
"""

from __future__ import annotations

import re

# ---------------------------------------------------------------------------
# Composite weights -- REWARDS sum to 1.0; PENALTIES subtract from the total.
# Tuned so a specific, one-idea, quotable line clears ~0.6 and a generic
# pleasantry lands near 0. Change the mix HERE and nowhere else.
# ---------------------------------------------------------------------------
W_BREVITY = 0.20        # short, one idea -- long walls do not get forwarded
W_HOOK = 0.20           # a concrete hook / a surprise / a contrast
W_SPECIFICITY = 0.25    # a number, a name, a concrete claim (the sharpest tell)
W_QUOTABILITY = 0.20    # a crisp standalone line someone repeats verbatim
W_EMOTION = 0.15        # light emotion -- flat text travels less

P_FILLER = 0.55         # generic AI filler / pure pleasantry (heaviest drag)
P_HEDGING = 0.20        # hedging drains a claim of the punch that gets it shared

# ---------------------------------------------------------------------------
# Lexicons / patterns
# ---------------------------------------------------------------------------

# Generic filler and pure-pleasantry markers. These are the phrases that make a
# line read as boilerplate -- the opposite of forward-worthy.
_FILLER_PATTERNS: tuple[str, ...] = (
    r"\bas an ai\b",
    r"\blet me know if\b",
    r"\bif (?:you have|there's) any(?:thing)?\b",
    r"\bhow are you (?:doing|today)\b",
    r"\bhow's it going\b",
    r"\bfeel free to\b",
    r"\bhappy to help\b",
    r"\b(?:i can|i'm here to) help\b",
    r"\bhelp (?:you )?with anything\b",
    r"\bhope (?:this|that) helps\b",
    r"\bis there anything (?:else )?i can\b",
    r"\bplease let me know\b",
    r"\bthanks for (?:reaching out|your message)\b",
    r"\bhave a (?:great|nice|good) (?:day|one)\b",
)

# Standalone pleasantries: only count as pleasantry-filler when they ARE most
# of the message (a greeting on its own is filler; "hi, the fix shipped" is not).
_GREETING_RE = re.compile(
    r"^\W*(?:hi|hey|hello|good (?:morning|afternoon|evening)|greetings)\b",
    re.I)

# Hedging: drains a claim of the confidence that makes it quotable.
_HEDGE_PATTERNS: tuple[str, ...] = (
    r"\bi think\b", r"\bi guess\b", r"\bi suppose\b", r"\bmaybe\b",
    r"\bperhaps\b", r"\bprobably\b", r"\bkind of\b", r"\bsort of\b",
    r"\bit seems\b", r"\bi'?m not sure\b", r"\bcould be\b", r"\bmight be\b",
    r"\bjust wanted to\b", r"\bmore or less\b",
)

# Surprise / contrast markers -- the shape of a hook or a reversal.
_HOOK_PATTERNS: tuple[str, ...] = (
    r"\bbut\b", r"\byet\b", r"\bactually\b", r"\bturns out\b",
    r"\bnobody\b", r"\bno one\b", r"\bnever\b", r"\bzero\b", r"\bonly\b",
    r"\bfirst\b", r"\bnot\b", r"\bwithout\b", r"\binstead\b",
    r"\bhere'?s (?:the|why|how|what)\b", r"\bthe (?:catch|twist|kicker)\b",
)

# Concrete units / claim markers that read as specific fact, not vibes.
_UNIT_RE = re.compile(
    r"\b\d[\d,\.]*\s?(?:%|x|k|m|bn|b|ms|s|min|h|hr|hrs|gb|mb|kb|tb|fps|"
    r"fixes?|bugs?|users?|days?|weeks?|months?|years?|devices?|groups?)?\b",
    re.I)
_NUMBER_RE = re.compile(r"\d")
# A mid-sentence capitalized token reads as a proper noun / name / product.
_PROPER_RE = re.compile(r"(?<!^)(?<![.!?]\s)\b[A-Z][a-zA-Z0-9]{2,}\b")
# Emotion: light affect, punch, energy -- capped so ALL-CAPS ranting can't win.
_EMOTION_WORDS = (
    "love", "hate", "wild", "insane", "crazy", "brutal", "beautiful",
    "shocking", "stunning", "huge", "massive", "finally", "brilliant",
    "amazing", "incredible", "ridiculous", "unreal", "game-changer",
    "no-brainer", "underrated", "overrated", "damn", "wow", "yikes",
)
_EMOTION_RE = re.compile(
    r"\b(?:" + "|".join(re.escape(w) for w in _EMOTION_WORDS) + r")\b", re.I)

_WORD_RE = re.compile(r"[a-zA-Z0-9'\-]+")
_SENT_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")


def _clamp(x: float) -> float:
    return 0.0 if x < 0 else 1.0 if x > 1 else x


def _words(text: str) -> list[str]:
    return _WORD_RE.findall(text)


def _sentences(text: str) -> list[str]:
    return [s for s in _SENT_SPLIT_RE.split(text.strip()) if s.strip()]


# ---------------------------------------------------------------------------
# Sub-scores -- each returns a float in [0, 1].
# ---------------------------------------------------------------------------

def _brevity_score(words: list[str], sentences: list[str]) -> float:
    """Reward short, one-idea messages; punish walls of text.

    Sweet spot ~6-18 words in one or two sentences (the length of a line
    someone actually forwards). Falls off above that; a one-word grunt also
    scores low -- there is nothing to share.
    """
    n = len(words)
    if n == 0:
        return 0.0
    if n < 4:
        length = n / 4.0                     # too thin to carry an idea
    elif n <= 18:
        length = 1.0                         # the forwardable sweet spot
    elif n <= 40:
        length = 1.0 - (n - 18) / 22.0 * 0.6  # thinning out
    else:
        length = max(0.0, 0.4 - (n - 40) / 100.0)  # wall of text
    # One idea: prefer 1-2 sentences. Each extra sentence past 2 costs a bit.
    ns = len(sentences)
    one_idea = 1.0 if ns <= 2 else max(0.4, 1.0 - (ns - 2) * 0.2)
    return _clamp(0.7 * length + 0.3 * one_idea)


def _hook_score(text: str) -> float:
    """Reward a concrete hook, a surprise, or a contrast/reversal."""
    hits = sum(1 for p in _HOOK_PATTERNS if re.search(p, text, re.I))
    has_dash = bool(re.search(r"\s[-—–:]\s|—", text))  # em/colon aphorism
    score = min(1.0, hits * 0.34)            # ~3 markers saturates
    if has_dash:
        score += 0.30                        # the "X -- Y" punch structure
    return _clamp(score)


def _specificity_score(text: str, words: list[str]) -> float:
    """Reward a number, a name, or a concrete unit'd claim -- the sharpest
    forward-worthiness tell (people share facts, not vibes)."""
    if not words:
        return 0.0
    has_number = bool(_NUMBER_RE.search(text))
    unit_hits = len(_UNIT_RE.findall(text))
    proper_hits = len(_PROPER_RE.findall(text))
    score = 0.0
    if has_number:
        score += 0.45
    score += min(0.30, unit_hits * 0.15)     # "6 fixes", "zero cloud"
    score += min(0.35, proper_hits * 0.18)   # Aura, on-device, product names
    return _clamp(score)


def _quotability_score(text: str, words: list[str],
                       sentences: list[str]) -> float:
    """Reward a crisp standalone line someone repeats verbatim: one or two
    tight sentences, a strong non-hedged opener, no trailing needy question."""
    if not words:
        return 0.0
    ns = len(sentences)
    tightness = 1.0 if ns <= 2 else max(0.3, 1.0 - (ns - 2) * 0.25)
    # A statement travels; an open pleasantry-question does not.
    ends_question = text.rstrip().endswith("?")
    strong_open = not _GREETING_RE.search(text) and not any(
        re.match(p, text.strip(), re.I) for p in (r"i think", r"maybe",
                                                  r"perhaps", r"just wanted"))
    # A short line with a dash aphorism is the quintessential quotable shape.
    aphorism = bool(re.search(r"\s[-—–]\s|—", text)) and \
        len(words) <= 20
    score = 0.5 * tightness
    if strong_open:
        score += 0.25
    if aphorism:
        score += 0.25
    if ends_question:
        score -= 0.20
    return _clamp(score)


def _emotion_score(text: str) -> float:
    """Reward LIGHT emotion; cap it so shouting/ranting cannot win on affect."""
    hits = len(_EMOTION_RE.findall(text))
    exclaim = text.count("!")
    score = min(0.7, hits * 0.35)
    if exclaim == 1:
        score += 0.30                        # one "!" is energy
    elif exclaim >= 3:
        score -= 0.20                        # three is noise, not signal
    return _clamp(score)


# ---------------------------------------------------------------------------
# Penalties -- each returns a float in [0, 1], multiplied by its P_ weight.
# ---------------------------------------------------------------------------

def _filler_penalty(text: str, words: list[str]) -> float:
    hits = sum(1 for p in _FILLER_PATTERNS if re.search(p, text, re.I))
    penalty = min(1.0, hits * 0.5)
    # A message that is mostly a bare greeting is pure pleasantry.
    if _GREETING_RE.search(text) and len(words) <= 8:
        penalty = max(penalty, 0.6)
    return _clamp(penalty)


def _hedging_penalty(text: str) -> float:
    hits = sum(1 for p in _HEDGE_PATTERNS if re.search(p, text, re.I))
    return _clamp(min(1.0, hits * 0.5))


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def breakdown(text: str) -> dict:
    """Return every sub-score plus the composite, for tuning and logging.

    Keys: brevity, hook, specificity, quotability, emotion (rewards, 0..1);
    filler, hedging (penalties, 0..1); reward_total, penalty_total, score.
    """
    text = text or ""
    words = _words(text)
    sentences = _sentences(text)

    brevity = _brevity_score(words, sentences)
    hook = _hook_score(text)
    specificity = _specificity_score(text, words)
    quotability = _quotability_score(text, words, sentences)
    emotion = _emotion_score(text)

    filler = _filler_penalty(text, words)
    hedging = _hedging_penalty(text)

    reward_total = (
        W_BREVITY * brevity
        + W_HOOK * hook
        + W_SPECIFICITY * specificity
        + W_QUOTABILITY * quotability
        + W_EMOTION * emotion
    )
    penalty_total = P_FILLER * filler + P_HEDGING * hedging
    composite = _clamp(reward_total - penalty_total)

    return {
        "brevity": round(brevity, 4),
        "hook": round(hook, 4),
        "specificity": round(specificity, 4),
        "quotability": round(quotability, 4),
        "emotion": round(emotion, 4),
        "filler": round(filler, 4),
        "hedging": round(hedging, 4),
        "reward_total": round(reward_total, 4),
        "penalty_total": round(penalty_total, 4),
        "score": round(composite, 4),
    }


def score(text: str) -> float:
    """Forward-worthiness of `text` in [0, 1]. Higher = more shareable."""
    return breakdown(text)["score"]
