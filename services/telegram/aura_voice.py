"""Aura's Area31 cadence, measured off the owner's own posts. On the RTX.

Owner, 2026-08-31: "make aura tg on the main channel more active,
mimicked by my past posts on it. model it from the RTX." Then, on being
shown the audit and the three options: "you choose between the 3 options.
send it."

WHY THIS IS THE ONE THAT SHIPPED. The audit said the channel is not
quiet — 182 posts in 14 days, median gap 1.6 h, never a gap over 3.6 h,
straight through 00:00-05:00, and 180 of the 182 from one generator that
circles 13 themes and reuses 17 opening phrases verbatim. "More active"
cannot mean "more often" at that rate. What it can mean, and what the
owner named himself, is that none of it sounds like anybody.

THE CORPUS. data/tg_feed.jsonl, which handle_message writes for the
website. Filtered to the owner's ids BEFORE anything else is read, so no
other member's text is ever loaded — the corpus is his own voice, which
is what was asked for, and it keeps a public channel's traffic out of
everything downstream. data/telegram/ was the obvious place to look and
has nothing: profiles.json records "message_count": 653 for him and not
one word of it.

WHAT IS COPIED IS CADENCE, NOT IDENTITY. She is Aura. He is the owner who
teases her and threatens her with the scrap heap. The first offline run
of this model got that wrong and the result is the reason the filters
below exist: given only style rules, the 70B produced, in his voice, for
a live public channel —

    "we're working on a top secret project with NASA"
    "our team just landed a huge grant for climate research"
    "our engineers just broke the world record for fastest algorithm"

Every one passed a style check perfectly, because style and truth are
orthogonal and only one of them was being enforced. A first-person-plural
claim is the exact shape a fabricated announcement takes, so `we`, `our`
and `us` are refused outright, along with any mention of partners,
funding, records, customers or hiring.

This is the same lesson as the _NO_FABRICATION block in
content_engine.py, one level up: that one stops her inventing a ramen
place she visited, this one stops her inventing a company milestone.

DEGRADES LOUDLY. If the feed is missing or too thin, voice_block()
returns "" and off_voice() passes everything — she reverts to the old
prompt exactly as before — and it logs a warning every time. A voice
model that silently stopped applying would be indistinguishable from one
that was working, which is the failure this project keeps paying for.
"""
from __future__ import annotations

import json
import logging
import os
import re
import time

log = logging.getLogger(__name__)

FEED = os.environ.get(
    "AURA_TG_FEED",
    os.path.join(os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__)))), "data", "tg_feed.jsonl"))
AREA31 = -1003025733750
AURAVISION = -1002111119265          # "auravision | $ledger"
#: ── BOTH ROOMS (2026-08-31) ──────────────────────────────────────────
#: Owner: "use the acccumulated posts in the main aura vision channel."
#: Area31 has 124 of his posts and auravision has 24 — and 24 is under
#: MIN_CORPUS, deliberately, because a cadence fitted to two dozen
#: messages sounds like two dozen messages. So the corpus is BOTH rooms:
#: it is one man's voice either way, and dropping the Area31 half to
#: honour the letter of the request would produce a worse model of him in
#: the room he actually asked about.
#:
#: The auravision half also stops at 2026-04-09, when the bot lost access
#: to that channel. It is 143 days stale and it cannot grow until the bot
#: is a member again. Said out loud in the log every load, because a
#: corpus quietly ageing out is indistinguishable from a fresh one.
ROOMS = {AREA31: "Area31", AURAVISION: "auravision"}
OWNER_IDS = {110875514, 5460850697}
#: ── AND THE LEGACY ROWS HAVE NO user_id ──────────────────────────────
#: April's feed writer did not record it, so his 24 auravision posts have
#: user_id None and would be invisible to an id filter. They are matched
#: on display name INSTEAD — but ONLY when the id is missing, never as an
#: alternative to it. A row that carries an id must match the id, so a
#: member who renames themselves "The Real Paul Chou" tomorrow cannot
#: inject text into the corpus.
OWNER_NAME = "the real paul chou"
MIN_CORPUS = 25
RELOAD_S = 3600           # the corpus grows; re-read hourly

EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿️]")

#: worn out by the CURRENT generator in this very channel — measured, not
#: guessed: 17 opening phrases were reused verbatim, up to 5 times each
BANNED_OPENERS = (
    "does anyone actually", "unpopular opinion", "is it just me",
    "anyone else think", "hot take", "am i the only", "what if",
    "the real tragedy", "crypto's", "gaming's",
)

#: see the header. None of these can be known to be true by a generator.
CLAIM_WORDS = re.compile(
    r"\b(nasa|partner(ship|ing|ed)?|grant|funding|raised|round|acquir|"
    r"world record|patent|fda|contract|customer|client|deal|"
    r"announc|hiring|investor|valuation|revenue|series [abc]|ipo|"
    r"university|government|military|defen[cs]e)\b", re.I)
FIRST_PERSON_PLURAL = re.compile(r"\b(we|we're|we've|our|ours|us)\b", re.I)

_CACHE: dict = {"ts": 0.0, "posts": [], "prof": None}

#: ── A LEADING QUOTE MARK DEFEATED THE OPENER FILTER (2026-08-31) ─────
#: The very first message posted under this model went out as:
#:
#:     "anyone else think that movie endings are just a form of
#:      emotional blackmail?"
#:
#: — wrapped in literal quotes, and using "anyone else think", which is
#: IN BANNED_OPENERS. It got through because the check was
#: `low.startswith(b)` and the string starts with a double quote, so no
#: opener ever matched. One punctuation character disabled a content
#: filter, silently, on the first live use.
#:
#: The lesson is the general one: NORMALISE BEFORE YOU MATCH. A filter
#: that inspects raw model output is matching against whatever decoration
#: the model chose to add that time. Everything below now runs on the
#: cleaned string, and clean() is exported so the SEND path uses the same
#: text the gate judged — otherwise the two disagree about what is being
#: posted, which is how this got out in the first place.
_WRAP = ' \t\r\n"“”‘’\'`*_'


def cap_emojis(text: str, maxn: int = 1) -> str:
    """Emoji discipline (Paul 2026-11-15: 'way too many emojis, sounds like a ditz').
    Keep at most `maxn` emoji; strip the rest. 2+ emoji reads as a bubbly mascot and
    undercuts trust — the prompt asks for near-zero, this GUARANTEES it on the send path."""
    if not text:
        return text
    found = EMOJI.findall(text)
    if len(found) <= maxn:
        return text
    kept = 0
    def _sub(m):
        nonlocal kept
        if kept < maxn:
            kept += 1
            return m.group(0)
        return ""
    out = EMOJI.sub(_sub, text)
    return " ".join(out.split())  # tidy any double spaces left behind


def clean(text: str) -> str:
    """Strip the decoration a chat model adds around a one-liner, and cap emoji."""
    t = (text or "").strip()
    #: repeatedly, because models produce  *"like this"*
    for _ in range(4):
        s = t.strip(_WRAP)
        if s == t:
            break
        t = s
    return cap_emojis(" ".join(t.split()))


def _load() -> tuple[list[str], dict | None]:
    if time.time() - _CACHE["ts"] < RELOAD_S and _CACHE["prof"]:
        return _CACHE["posts"], _CACHE["prof"]
    posts: list[str] = []
    per_room: dict = {AREA31: 0, AURAVISION: 0}
    newest: dict = {AREA31: 0.0, AURAVISION: 0.0}
    try:
        with open(FEED) as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                except json.JSONDecodeError:
                    continue
                #: owner only, known rooms only, before anything else
                if r.get("chat_id") not in ROOMS or not r.get("text"):
                    continue
                uid = r.get("user_id")
                if uid is None:
                    #: legacy row — name is all there is. See OWNER_NAME.
                    if str(r.get("name", "")).strip().lower() != OWNER_NAME:
                        continue
                elif uid not in OWNER_IDS:
                    continue
                posts.append(r["text"].strip())
                per_room[r["chat_id"]] += 1
                newest[r["chat_id"]] = max(newest[r["chat_id"]],
                                           float(r.get("ts") or 0))
    except OSError as e:
        log.warning("aura_voice: cannot read %s (%s) — VOICE MODEL OFF, "
                    "falling back to the generic starter prompt", FEED, e)
        _CACHE.update(ts=time.time(), posts=[], prof=None)
        return [], None
    if len(posts) < MIN_CORPUS:
        log.warning("aura_voice: only %d owner posts in the feed (need %d) "
                    "— VOICE MODEL OFF; a cadence fitted to that would "
                    "sound like %d posts", len(posts), MIN_CORPUS, len(posts))
        _CACHE.update(ts=time.time(), posts=[], prof=None)
        return [], None

    n = len(posts)
    w = sorted(len(p.split()) for p in posts)
    prof = dict(
        n=n,
        words_median=w[n // 2],
        words_p90=w[int(n * 0.9)],
        lower_start=sum(1 for p in posts if p[:1].islower()) / n,
        question=sum(1 for p in posts if p.rstrip().endswith("?")) / n,
        one_liner=sum(1 for p in posts if len(p.split()) <= 5) / n,
    )
    _CACHE.update(ts=time.time(), posts=posts, prof=prof)
    log.info("aura_voice: %d owner posts; lowercase %.0f%%, median %d words, "
             "questions %.0f%%", n, 100 * prof["lower_start"],
             prof["words_median"], 100 * prof["question"])
    #: PER ROOM AND HOW STALE — a corpus quietly ageing out looks exactly
    #: like a fresh one from the totals alone, and the auravision half
    #: cannot grow at all while the bot is not a member of that channel.
    for cid, label in ROOMS.items():
        age = ((time.time() - newest[cid]) / 86400) if newest[cid] else -1
        log.info("aura_voice:   %-11s %3d posts, newest %.0f days old%s",
                 label, per_room[cid], age,
                 "  <-- FROZEN, bot is not in this chat" if age > 30 else "")
    return posts, prof


def voice_block() -> str:
    """Appended to the starter prompt. Empty (and logged) if no corpus."""
    posts, prof = _load()
    if not prof:
        return ""
    #: longest first shows the model his range; the tail shows his recent
    #: register. Twelve of each is enough to set cadence without the model
    #: starting to paraphrase specific messages.
    shots = sorted(posts, key=lambda t: -len(t))[:12] + posts[-12:]
    return (
        "\n\nVOICE — copy the CADENCE of the messages below. They are the "
        "channel owner's. You are NOT him: he is the one who teases you "
        "and threatens to turn you into scrap, and you answer back as "
        "yourself.\n"
        f"- start lowercase (he does {prof['lower_start']:.0%} of the time)\n"
        f"- median {prof['words_median']} words, almost never over "
        f"{prof['words_p90']}\n"
        f"- statements, not questions — he ends on '?' only "
        f"{prof['question']:.0%} of the time\n"
        f"- {prof['one_liner']:.0%} of his messages are five words or fewer; "
        "short is normal\n"
        "- dry, unbothered, a little sharp; warm to the room\n"
        "- never say 'we', 'our' or 'us' — you speak only for yourself\n"
        "- never state a fact about the company, its partners, customers, "
        "funding, hiring or records; you do not know any of those\n\n"
        + "\n".join(f"- {t}" for t in shots)
        + "\n\nCopy the cadence. Do not reuse their subjects.\n")


def off_voice(text: str) -> str | None:
    """Reason to refuse, or None. Runs at the LAST GATE before sending.

    A lull breaker is an OPTIONAL message: silence costs nothing and a bad
    one costs a lot, because it enters the group history and comes back as
    conversation context on the next lull. Refusing is always cheap.
    """
    posts, prof = _load()
    #: NORMALISE BEFORE MATCHING — see clean(). The first live message
    #: under this model slipped a banned opener past the filter with a
    #: single leading quote character.
    t = clean(text)
    if not t:
        return None
    low = t.lower()
    #: these two do not depend on the corpus and are the dangerous class,
    #: so they apply even when the voice model is off
    if CLAIM_WORDS.search(t):
        return "unverifiable claim about the business"
    if FIRST_PERSON_PLURAL.search(t):
        return "speaks as the company ('we'/'our')"
    if not prof:
        return None
    for b in BANNED_OPENERS:
        #: not just startswith: "so, does anyone actually..." is the same
        #: filler with a hedge bolted on, and the model reaches for it the
        #: moment the bare opener is refused
        if low.startswith(b) or f" {b}" in low[:40]:
            return f"opener worn out in this channel: {b!r}"
    #: ── QUESTION RATE (2026-08-31) ───────────────────────────────────
    #: He ends on '?' 10% of the time and the old generator did 32%, so
    #: question-shaped filler is a big part of what reads as a bot. This
    #: does NOT ban questions — a lull breaker legitimately uses them —
    #: it bans the GENERIC ones, which is what the opener list above is
    #: for. What is refused here is the tell that survives both: a
    #: question aimed at nobody, opening with a bare interrogative.
    if t.rstrip().endswith("?") and re.match(
            r"^(is|are|does|do|did|will|would|can|could|should|has|have|"
            r"what|why|who|when|how)\b", low):
        return "generic question, aimed at nobody"
    if len(t.split()) > prof["words_p90"] + 6:
        return "longer than he ever writes"
    if t[:1].isupper() and prof["lower_start"] > 0.5:
        return "starts uppercase"
    return None
