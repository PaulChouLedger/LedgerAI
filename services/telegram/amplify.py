"""Amplify proactive content for forward-worthiness (2026-09-20).

Paul: "amplify — that is the obvious move." The bot already had a SHAREABLE prompt
arm and (as of today) a shareability scorer; this joins them into a best-of-N pick for
PROACTIVE content only (lull breakers / conversation starters — never replies to a real
person, never a direct answer). It generates the base draft plus one shareable-nudged
variant and keeps whichever scores higher — so the chosen line is NEVER LESS forward-worthy
than the base, and on a tie or any failure it falls through to the base unchanged.

This does NOT change WHETHER or WHERE she posts: every anti-ban rail (warmth gate,
room-welcome guard, annoyance backoff, hourly rate, looks_fabricated) still runs exactly as
before, on the chosen text. It only improves the phrasing of what was already going out.
Reversible with no code change: AURA_AMPLIFY=0.
"""
from __future__ import annotations

import config
from shareability import score

try:
    from persona import SHAREABLE_INJECTION
except Exception:  # persona optional at import time
    SHAREABLE_INJECTION = (
        "[SHAREABLE — make this exceptionally quotable and screenshot-worthy: one crisp "
        "idea, a concrete hook, no filler.]"
    )


def amplified_starter(starter_prompt: str, system: str, gen_fn) -> str | None:
    """Best-of-2 for a PROACTIVE starter. gen_fn(prompt, system) -> str|None.

    Runs synchronously (call it inside the same executor the plain llm_call used).
    Returns the base draft unless a shareable-nudged variant scores strictly higher.
    """
    base = gen_fn(starter_prompt, system)
    if not base or not getattr(config, "AMPLIFY", True):
        return base
    try:
        variant = gen_fn(starter_prompt + "\n\n" + SHAREABLE_INJECTION, system)
    except Exception:
        variant = None
    if variant and score(variant) > score(base):
        return variant
    return base
