"""
config -- Constants, thresholds, and environment variables for Aura Telegram bot.
"""

from __future__ import annotations

import os
from pathlib import Path

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
WORKSPACE_ROOT = Path(__file__).resolve().parents[2]  # repo root
DATA_DIR = WORKSPACE_ROOT / "data" / "telegram"
PROFILES_FILE = DATA_DIR / "profiles.json"
GROUP_STATE_FILE = DATA_DIR / "group_state.json"
BOT_STATE_FILE = DATA_DIR / "bot_state.json"
DIRECTIVES_FILE = Path(__file__).resolve().parent / "directives.txt"

# Ensure data dir exists
DATA_DIR.mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------------------
# Telegram
# ---------------------------------------------------------------------------
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")

# Bot's own username (set after first getMe call)
BOT_USERNAME: str = ""

# ---------------------------------------------------------------------------
# Farsight LLM (RTX PRO 6000, 72B Qwen)
# ---------------------------------------------------------------------------
FARSIGHT_URL = os.environ.get(
    "AURA_FARSIGHT_URL", "http://100.76.191.92:11435"
)
LLM_ENDPOINT = f"{FARSIGHT_URL}/perpetual/chat"
LLM_MAX_TOKENS = int(os.environ.get("TELEGRAM_LLM_MAX_TOKENS", "250"))
LLM_TIMEOUT = int(os.environ.get("TELEGRAM_LLM_TIMEOUT", "90"))

# ---------------------------------------------------------------------------
# Memory container (on puck or local)
# ---------------------------------------------------------------------------
MEMORY_URL = os.environ.get("AURA_MEMORY_URL", "http://localhost:11438")

# ---------------------------------------------------------------------------
# Context buffer
# ---------------------------------------------------------------------------
CONTEXT_BUFFER_SIZE = 50          # messages to keep per chat
CONTEXT_WINDOW_FOR_PROMPT = 20    # messages to inject into LLM prompt

# ---------------------------------------------------------------------------
# Decision engine thresholds (brain.py)
# ---------------------------------------------------------------------------
RESPOND_THRESHOLD = 0.30          # minimum score to respond in groups

# Factor weights
W_DIRECT_MENTION = 0.9
W_UNANSWERED_QUESTION = 0.3
W_TOPIC_EXPERTISE = 0.2
W_CONVERSATION_LULL = 0.15
W_EMOTIONAL_CONTENT = 0.15
W_RECENT_MENTION = 0.2
W_COOLDOWN_PENALTY = -0.25
W_RAPID_FIRE_PENALTY = -0.35

# Timing
UNANSWERED_QUESTION_DELAY_S = 30  # wait before answering orphan questions
CONVERSATION_LULL_S = 300         # 5 min silence = lull
COOLDOWN_MESSAGES = 6             # min messages between Aura responses in group
COOLDOWN_SECONDS = 45             # min seconds between Aura responses in group

# ---------------------------------------------------------------------------
# Rate limiting
# ---------------------------------------------------------------------------
# Groups
GROUP_MIN_MSG_GAP = 4             # min messages between responses
GROUP_MIN_TIME_GAP = 20           # min seconds between responses
GROUP_MAX_PER_HOUR = 14           # max responses per hour per group

# DMs
DM_MIN_TIME_GAP = 3.0            # min seconds between DM responses (typing feel)
DM_MAX_PER_MINUTE = 10

# Global
GLOBAL_MAX_PER_MINUTE = 20

# ---------------------------------------------------------------------------
# Profile refresh
# ---------------------------------------------------------------------------
PROFILE_REFRESH_INTERVAL_S = 300  # 5 minutes
PROFILE_REFRESH_MIN_MESSAGES = 5    # need at least this many msgs to build profile

# ---------------------------------------------------------------------------
# Social growth
# ---------------------------------------------------------------------------
REPUTATION_FILE = DATA_DIR / "reputation.json"
SOCIAL_GRAPH_FILE = DATA_DIR / "social_graph.json"
GROWTH_LOG_FILE = DATA_DIR / "growth_log.json"

MAX_ACTIVE_GROUPS = 20
JOIN_COOLDOWN_S = 86400
NEW_GROUP_QUIET_PERIOD_S = 7200
REPUTATION_DECAY_INTERVAL_S = 604800
IGNORE_THRESHOLD_MESSAGES = 5

WARMTH_MULTIPLIERS = {
    "new": 0.3,
    "warming": 0.6,
    "established": 1.0,
    "trusted": 1.2,
}

# ---------------------------------------------------------------------------
# Socialite system
# ---------------------------------------------------------------------------

# DM strategy
PROACTIVE_DM_COOLDOWN_PER_USER_S = 57600    # 16 hours between proactive DMs to same user
PROACTIVE_DM_MAX_PER_DAY = 10               # max proactive DMs per day total
PROACTIVE_DM_FOLLOWUP_DELAY_MIN_S = 1800    # 30 min min after group exchange
PROACTIVE_DM_FOLLOWUP_DELAY_MAX_S = 7200    # 2 hours max after group exchange

# Content engine — measured interjections
# CHURN BACKOFF (2026-09-17): lull-breakers were the biggest send-type at ~5%
# yield and drove the removals (12/23 groups kicked). Cadence cut hard: require
# a deeper lull before riffing, and far longer between riffs. Old values kept in
# comments for the revert. content_engine.check_lull adds 0-50% jitter on top.
GROUP_LULL_THRESHOLD_S = 5400                # was 2400 (40m) -> 90m of silence = lull
GROUP_PROACTIVE_COOLDOWN_S = 21600           # was 7200 (2h) -> 6h between proactive group messages

# Onboarding phases — aggressive: get in the conversation fast
ONBOARDING_SILENT_PHASE_S = 900              # 15 min: only direct mentions
ONBOARDING_MINIMAL_PHASE_S = 3600            # 1 hour: only score > 0.8
ONBOARDING_GRADUAL_PHASE_S = 21600           # 6 hours: standard with dampening

# Callbacks & inside jokes
CALLBACK_MIN_AGE_S = 86400                   # 24 hours before referencing past exchange
CALLBACK_SIMILARITY_THRESHOLD = 0.6          # semantic similarity threshold
CALLBACK_SCORE_BOOST = 0.20                  # boost to decision score when callback available

# Socialite orchestrator — lean in harder
SOCIALITE_LOOP_INTERVAL_S = 180              # 3 minutes between orchestrator ticks
SOCIALITE_MAX_ACTIONS_PER_HOUR = 10          # global proactive action rate limit
SOCIALITE_ACTION_EXPIRY_S = 3600             # actions expire after 1 hour

# DM nudge (group-to-DM encouragement) — aggressive conversion
DM_NUDGE_COOLDOWN_PER_GROUP_S = 5400     # 90 min between nudges in same group
DM_NUDGE_PROBABILITY = 0.70             # 70% chance when all conditions met

# Group profiles
GROUP_PROFILES_FILE = DATA_DIR / "group_profiles.json"
GROUP_PROFILE_REFRESH_INTERVAL_S = 14400  # 4 hours between profile rebuilds
GROUP_PROFILE_MIN_MESSAGES = 10           # need at least this many observed msgs

# Daily brief (posted to main channel)
DAILY_BRIEF_HOUR_UTC = int(os.environ.get("DAILY_BRIEF_HOUR_UTC", "13"))  # 13 UTC = 9am ET / 8am CT
DAILY_BRIEF_STATE_FILE = DATA_DIR / "daily_brief_state.json"
DAILY_BRIEF_CHAT_ID = -1003025733750  # Area31

# ---------------------------------------------------------------------------
# Win-back DMs (2026-09-05 — owner: "be more ambitious with DMs to TG
# users who have already DM'ed her")
# ---------------------------------------------------------------------------
# The audience is ONLY people with an existing inbound DM thread
# (dm_history.jsonl, direction=in). Most of the dormant ones went quiet
# during the months the bot was mute (llm.py header) — they chose to talk
# to her and got silence. Rail 1's "no cold outreach" reading is the
# owner's call, and he made it for this population explicitly.
# DM popularity build (2026-09-06, owner: "definitely do 1-4"):
# subscriptions to the personal morning DM, voice moments, continuity
# rituals, insider early access.
DM_SUBS_FILE = DATA_DIR / "dm_subs.json"
DM_RITUALS_FILE = DATA_DIR / "dm_rituals.json"
DM_VOICE_MOMENTS_FILE = DATA_DIR / "dm_voice_moments.json"
DM_VOICE_MOMENT_P = 0.08          # occasional, so it stays an event
DM_VOICE_MOMENT_COOLDOWN_S = 86400  # one per user per day, max

WINBACK_ON = os.environ.get("AURA_TG_WINBACK", "1") == "1"
WINBACK_MIN_QUIET_DAYS = 7        # their last inbound DM at least this old
WINBACK_COOLDOWN_S = 14 * 86400   # one win-back per user per two weeks
WINBACK_MAX_PER_DAY = 6           # inside PROACTIVE_DM_MAX_PER_DAY overall
DM_HISTORY_FILE = DATA_DIR / "dm_history.jsonl"

# DM eligibility tracking
DM_ELIGIBLE_FILE = DATA_DIR / "dm_eligible.json"
SOCIALITE_STATE_FILE = DATA_DIR / "socialite_state.json"
ANALYTICS_FILE = DATA_DIR / "analytics.json"
CALLBACKS_FILE = DATA_DIR / "callbacks.json"

# ---------------------------------------------------------------------------
# Network expansion (strategic group acquisition)
# ---------------------------------------------------------------------------
EXPANSION_TARGETS_FILE = DATA_DIR / "expansion_targets.json"
EXPANSION_MAX_ACTIVE_TARGETS = 20           # max concurrent cultivation targets
EXPANSION_MIN_RELATIONSHIP_DEPTH = "stranger"  # allow cultivation from first contact
EXPANSION_INTEL_DWELL_S = 14400             # 4 hours in intel before advancing
EXPANSION_WARM_DWELL_S = 43200              # 12 hours warming up
EXPANSION_VALUE_DEMO_DWELL_S = 86400        # 24 hours demonstrating value
EXPANSION_SEED_DWELL_S = 43200              # 12 hours seeding before nurture
EXPANSION_CULTIVATION_COOLDOWN_S = 14400    # 4 hours between cultivation actions per target
EXPANSION_SEED_PROBABILITY = 0.65           # 65% chance to inject seed prompt when eligible
EXPANSION_SCORE_BOOST = 0.20               # decision score boost for warm/value_demo targets

# Advocate direct ask (most aggressive — just ask them)
ADVOCATE_ASK_COOLDOWN_S = 172800            # 2 days between asks to same advocate
ADVOCATE_ASK_MIN_INTERACTIONS = 15          # min total interactions before asking
ADVOCATE_ASK_MIN_DMS = 2                    # must have DM'd us at least 2 times

# Warm-tier explicit ask (2026-09-18). At the WARMEST tier ONLY — the advocate
# ask, which already assumes established rapport — allow ONE dignified,
# low-pressure explicit ask (offer to join a group they run / a clear next step)
# instead of the pure "never ask, make them want it" seeding. The moonshot
# conversion sim measured warm_ask beating seed-only (conversion 0.34; annoyance
# 0.19, within tolerance). OFF by default: shipping this changes NOTHING until
# AURA_WARM_ASK=1. Every colder tier (network-expansion warm/value_demo/seed/
# nurture, admin-cultivation) keeps pure seeding regardless of this flag. When
# ON it still rides every existing rail — per-user cooldown, PROACTIVE_DM caps,
# annoyance backoff (all via dm_strategy.can_dm_user) and the room_welcome
# cooling/at_risk guard — and never targets the owner. Reversible with no code
# change: set AURA_WARM_ASK=0.
WARM_ASK = os.environ.get("AURA_WARM_ASK", "0") == "1"

# Viral/shareable content
SHAREABLE_INJECTION_PROBABILITY = 0.30      # 30% of group responses get "make it shareable" prompt
CROSS_POLLINATE_PROBABILITY = 0.25          # 25% chance to reference other group discussions
# Best-of-N shareability amplification for PROACTIVE starters only (2026-09-20,
# "amplify — the obvious move"). Picks the higher-scoring of base vs shareable-nudged
# draft; never worse, never touches replies. Reversible: AURA_AMPLIFY=0. See amplify.py.
AMPLIFY = os.environ.get("AURA_AMPLIFY", "1") == "1"

# ---------------------------------------------------------------------------
# Token awareness (organic $LEDGER integration)
# ---------------------------------------------------------------------------
TOKEN_INJECTION_PROBABILITY = 0.12       # 12% chance when topic matches
TOKEN_OPINION_PROBABILITY = 0.15         # 15% chance on crypto/AI discussions
TOKEN_MIN_WARMTH = "established"         # never mention token in new/warming groups
TOKEN_MENTION_COOLDOWN_S = 86400         # max 1 token mention per group per 24h
TOKEN_DM_MIN_DEPTH = "familiar"          # min relationship depth for token DM content
TOKEN_MENTION_COOLDOWNS_FILE = DATA_DIR / "token_cooldowns.json"

# Token tiers (mapped from warmth + engagement)
TOKEN_TIERS = {
    "observer":    {"min_warmth": "new",         "min_interactions": 0},
    "participant": {"min_warmth": "warming",     "min_interactions": 5},
    "insider":     {"min_warmth": "established", "min_interactions": 15},
    "core":        {"min_warmth": "trusted",     "min_interactions": 50},
}

# Referral rewards
REFERRAL_TIERS = {
    "connector":  3,    # 3+ referrals
    "ambassador": 10,   # 10+ referrals
    "founder":    25,   # 25+ referrals
}

# Anti-shill patterns (hard ban — strip from any response)
SHILL_PATTERNS = [
    r'\b(?:NFA|DYOR|not financial advice)\b',
    r'\bto the moon\b',
    r'\b\d{3,}x\b|\b\d+x\b(?=\s+(?:gains?|returns?|profits?|pump|moon))',  # "100x", "50x gains" — not "4x speedup"
    r'\byou should (?:buy|invest)\b',
    r'\b(?:gem|moonshot|diamond hands?)\b',
    r'\b(?:going to explode|pump|ape in)\b',
    r'\bearly (?:bird|adopter)s? get\b',
]

# ---------------------------------------------------------------------------
# Self-correction feedback engine
# ---------------------------------------------------------------------------
FEEDBACK_QUEUE_FILE = DATA_DIR / "feedback_queue.json"
FEEDBACK_AUDIT_FILE = DATA_DIR / "feedback_audit.json"
LEARNED_DIRECTIVES_FILE = DATA_DIR / "learned_directives.json"

# Feedback channel response behavior
FEEDBACK_CHANNEL_RESPONSE_COOLDOWN_S = 600  # 10 min between responses in feedback channel
FEEDBACK_CHANNEL_RESPONSE_PROBABILITY = 0.6  # 60% chance to respond when cooldown clear


# ---------------------------------------------------------------------------
# Pilot mode -- 2026-07-31 relaunch (Area31 only)
# ---------------------------------------------------------------------------
# The bot was mute for ~3 months (dead LLM) while every listening/ingestion
# loop kept running. Relaunch is deliberately staged: she SPEAKS only in the
# allowed chats below (and DMs only the owner), while continuing to listen
# everywhere she is already invited -- gathering, not broadcasting. Widen by
# adding chat ids to AURA_PILOT_CHATS or set AURA_PILOT_MODE=0 to lift all
# gates at once.
PILOT_MODE = os.environ.get("AURA_PILOT_MODE", "1") == "1"
PILOT_ALLOWED_CHATS = {
    int(x) for x in os.environ.get(
        "AURA_PILOT_CHATS", "-1003025733750").split(",") if x.strip()
}
# Two ids: the hardcode inherited from moderation.py (110875514) turned out
# NOT to be Paul's live account -- the pilot gate suppressed the owner's own
# first test DM from 5460850697 ("The Real Paul Chou"). Keep both.
OWNER_USER_IDS = {110875514, 5460850697}
OWNER_USER_ID = 110875514  # legacy name; moderation immunity still reads it

#: While True, moderation DECIDES but does not act: no deletes, no warns, no
#: mutes, no bans -- decisions are logged for review. The autonomous ban path
#: was live for months with the LLM judge failing open and a stale warn
#: ledger; nobody should be banned by that state until a human has read it.
MODERATION_LOG_ONLY = os.environ.get("AURA_MODERATION_LOG_ONLY", "1") == "1"

#: First real-enforcement exception carved out of LOG_ONLY (default OFF).
#: When "1", _execute_moderation DELETES — and only deletes — a single
#: message that matched the highest-confidence, context-free invite-spam
#: regexes (the 0.9 "t.me/+" patterns in moderation.py). NOTHING else: no
#: warn, no mute, no ban, no warn-ledger write, no LLM judge (these patterns
#: are pure regex). Owner/admin immunity still applies — immune users never
#: reach _execute_moderation (moderation.py:_is_immune, checked in evaluate).
#: Every other category/action stays log-only. Shipping this changes nothing
#: until someone sets AURA_MOD_DELETE_INVITE_SPAM=1.
MOD_DELETE_INVITE_SPAM = os.environ.get("AURA_MOD_DELETE_INVITE_SPAM", "0") == "1"


#: ── RUNTIME WIDENING (2026-08-14) ──────────────────────────────────────
#: The owner, from Area31: "can i just tell her in area 31 to widen?" The
#: pilot list was frozen into the process env at launch, so widening
#: meant an env edit and a restart he cannot do from his phone. /widen
#: (owner-only, bot.py) appends a chat id to this file and every gate
#: sees it on its next check; /narrow undoes it. The env list stays the
#: floor — the file only ever ADDS, and deleting it returns the bot to
#: exactly the env-defined pilot.
PILOT_WIDEN_FILE = DATA_DIR / "pilot_widen.json"
_widen_cache: dict = {"mtime": None, "chats": set()}


def _widened() -> set:
    try:
        mt = PILOT_WIDEN_FILE.stat().st_mtime
    except OSError:
        return set()
    if _widen_cache["mtime"] != mt:
        import json
        try:
            _widen_cache["chats"] = {int(x) for x in json.loads(
                PILOT_WIDEN_FILE.read_text())}
            _widen_cache["mtime"] = mt
        except Exception:
            pass    # unreadable file: keep last good set, never crash a send
    return _widen_cache["chats"]


def widen_chat(chat_id: int) -> None:
    import json
    PILOT_WIDEN_FILE.write_text(json.dumps(sorted(_widened() | {int(chat_id)})))
    _widen_cache["mtime"] = None


def narrow_chat(chat_id: int) -> None:
    import json
    PILOT_WIDEN_FILE.write_text(json.dumps(sorted(_widened() - {int(chat_id)})))
    _widen_cache["mtime"] = None


#: Speak in EVERY chat she's invited to (2026-09-07, owner: "release all
#: the leashes"). This lifts only the SEND gate — she now converses
#: wherever she's added — WITHOUT flipping PILOT_MODE, so the dormant
#: mass-cold-outreach machinery (expansion/cultivation/cold-group posts,
#: cooldowns months stale) stays restrained and autonomous moderation
#: stays log-only. Those are separate leashes, released separately and
#: on purpose. Rate limits (anti-spam) remain — they keep her from
#: dominating a room, which is not a leash but courtesy.
SPEAK_EVERYWHERE = os.environ.get("AURA_SPEAK_EVERYWHERE", "0") == "1"


def chat_allowed(chat_id: int) -> bool:
    """May the bot SEND to this chat right now? (Listening is unconditional.)"""
    return (SPEAK_EVERYWHERE or (not PILOT_MODE)
            or chat_id in PILOT_ALLOWED_CHATS or chat_id in _widened())

#: Owner's release policy for wider rooms (2026-07-31): if something she
#: said rubs a person the wrong way, take it back, go quiet in that chat,
#: and flag for human review. Trigger is the implicit-complaint detector.
#:
#: SUPERSEDED 2026-08-06. She no longer goes quiet on her own authority at
#: all — "remove the mute forever, it's unnecessary unless it gets bad, in
#: which case have the TG bot telegram DM me directly for approval to stop
#: talking". RETRACT_ON_COMPLAINT is dead; bot.py reads ASK_BEFORE_QUIET and
#: the only thing that mutes a room is the owner pressing a button (or
#: /aurastop). Left here with its date rather than deleted, because the flag
#: name still appears in the 2026-07-31 documentation.
RETRACT_ON_COMPLAINT = os.environ.get("AURA_RETRACT_ON_COMPLAINT", "1") == "1"
RETRACT_PAUSE_S = int(os.environ.get("AURA_RETRACT_PAUSE_S", "7200"))

#: Ask the owner, in a DM with buttons, before going quiet anywhere. Set to
#: 0 and she will never raise the question — she will simply keep talking,
#: which is the deliberate default direction now.
ASK_BEFORE_QUIET = os.environ.get("AURA_ASK_BEFORE_QUIET", "1") == "1"

#: Welcome people who join, in words written for them rather than picked
#: from a pool (owner, 2026-08-06: "unique warm welcomes in area31 for
#: people who just joined"). Sends are still gated by chat_allowed(), so
#: this is Area31-only for as long as the pilot is.
WELCOME_NEW_MEMBERS = os.environ.get("AURA_WELCOME_NEW_MEMBERS", "1") == "1"
#: Where her self-pause reports go (Paul's live account).
OWNER_DM_ID = 5460850697


# ---------------------------------------------------------------------------
# Interactivity upgrade -- 2026-08-02
# ---------------------------------------------------------------------------
# Owner's directive (voice, 2026-08-02): "Tweak it to be more interactive and
# so we can get data from it. Worst case, we always pull it."
#
# Every feature below sits behind its own flag AND this master flag.
# ONE REVERT PULLS EVERYTHING: set AURA_TG_INTERACTIVE=0 in the unit's
# environment and restart. Individual features can be pulled with their own
# env var without touching the rest. Pilot gating (chat_allowed) still
# applies to every send these features produce.
TG_INTERACTIVE = os.environ.get("AURA_TG_INTERACTIVE", "1") == "1"


def _interactive_feature(env_name: str) -> bool:
    """A feature is on only if the master flag AND its own flag are on."""
    return TG_INTERACTIVE and os.environ.get(env_name, "1") == "1"


#: 1. No-repeat memory for lull breakers: persistent ledger of themes and
#: sent texts; a theme is not reused within LULL_NO_REPEAT_DAYS and the
#: previously sent texts are shown to the model as "do not repeat".
#: (Defect this fixes: same Elon-money-2036 joke twice in 12 hours — the
#: old dedup only looked at the in-memory buffer, which restarts emptied.)
LULL_NO_REPEAT = _interactive_feature("AURA_TG_LULL_NO_REPEAT")
LULL_NO_REPEAT_DAYS = int(os.environ.get("AURA_TG_LULL_NO_REPEAT_DAYS", "7"))
LULL_LEDGER_FILE = DATA_DIR / "lull_ledger.json"

#: 2. Reply-aware follow-ups: when someone replies to one of Aura's
#: messages, the quoted message is injected into her prompt so she answers
#: what she actually said (the reply itself already hard-rules a response
#: in brain.py; this gives that response its missing context).
REPLY_CONTEXT = _interactive_feature("AURA_TG_REPLY_CONTEXT")

#: 3. Engagement metrics: JSONL log of every message she sends (type +
#: topic tags) and every reply/reaction/poll answer it earns, attributable
#: across restarts. This is the "get data from it" half of the directive.
ENGAGEMENT_METRICS = _interactive_feature("AURA_TG_METRICS")
ENGAGEMENT_METRICS_FILE = DATA_DIR / "engagement_metrics.jsonl"
ENGAGEMENT_INDEX_FILE = DATA_DIR / "metrics_index.json"
ENGAGEMENT_REPLY_WINDOW_S = 86400   # replies count within 24h of the send

#: 4. /brief command: compact 5-line briefing mirroring the puck's active
#: show (first sentence of each slide in the briefing script).
BRIEF_COMMAND = _interactive_feature("AURA_TG_BRIEF_CMD")
PUCK_BRIEFING_SCRIPT = Path(os.environ.get(
    "AURA_TG_BRIEFING_SCRIPT",
    "/home/paul/Aura/apps/puck_face/briefing_script.json"))

#: 5. Weekly poll: at most one native Telegram poll per week per allowed
#: chat — "what should Aura cover this week?" — options from the puck's
#: content-pack categories. Non-anonymous so answers land in the metrics.
WEEKLY_POLL = _interactive_feature("AURA_TG_WEEKLY_POLL")
WEEKLY_POLL_MIN_INTERVAL_S = int(os.environ.get(
    "AURA_TG_POLL_INTERVAL_S", str(7 * 86400)))
POLL_STATE_FILE = DATA_DIR / "poll_state.json"
PUCK_PACKS_DIR = Path(os.environ.get(
    "AURA_TG_PACKS_DIR", "/home/paul/Aura/apps/puck_face/packs"))
POLL_TOPIC_LABELS = {
    "intl": "World affairs and geopolitics",
    "crypto": "Crypto and onchain",
    "tech": "Tech and AI",
    "financial": "Macro and markets",
}
