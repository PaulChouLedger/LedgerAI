"""
socialite -- Orchestrator for all proactive behaviors.

Runs as an async background loop every 5 minutes, coordinating:
  - DM followups (post-group, connector cultivation, milestones)
  - Content engine (lull breakers)
  - Advocacy recognition (thank-you DMs after invites)

Each action has priority, earliest execution time, and expiry.
Global rate limit: 2-3 proactive actions per hour total.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Optional

import config

from config import (
    SOCIALITE_LOOP_INTERVAL_S,
    SOCIALITE_MAX_ACTIONS_PER_HOUR,
)
from brain import get_temperature
from content_engine import content_engine, looks_fabricated
from context import context_buffer
from dm_strategy import dm_strategy
from llm import llm_call as _raw_llm_call
from memory import profile_cache, group_profile_cache, search_relevant_memory
from analytics import analytics
from network_expansion import network_expansion
from persona import (
    DM_PROACTIVE_SYSTEM, GROUP_STARTER_SYSTEM, COLD_GROUP_ENTRY_SYSTEM,
    EXPANSION_DM_CULTIVATION_SYSTEM, ADVOCATE_ASK_SYSTEM, WARM_ASK_SYSTEM,
    MILESTONE_50_INJECTION, MILESTONE_100_INJECTION,
)
from token_intel import token_intel
from reputation import reputation_tracker
from social_graph import social_graph
import room_welcome
from metrics import metrics

log = logging.getLogger(__name__)


def _clean_response(text: str) -> str:
    """Strip thinking tags and formatting from LLM output."""
    import re
    # Strip <think>...</think> blocks
    text = re.sub(r'<think>.*?</think>', '', text, flags=re.DOTALL)
    text = re.sub(r'<think>.*', '', text, flags=re.DOTALL)
    # Strip markdown
    text = re.sub(r'\*{1,2}([^*]+)\*{1,2}', r'\1', text)
    text = re.sub(r'_{1,2}([^_]+)_{1,2}', r'\1', text)
    text = re.sub(r'^#{1,4}\s+', '', text, flags=re.MULTILINE)
    text = re.sub(r'^\d+\.\s+', '', text, flags=re.MULTILINE)
    text = re.sub(r'^[\-•]\s+', '', text, flags=re.MULTILINE)
    text = re.sub(r'\n{2,}', ' ', text)
    text = re.sub(r'\n', ' ', text)
    text = re.sub(r'  +', ' ', text)
    text = re.sub(r'\s*\b(?:Over and out|Over|Roger that|Roger|Copy that|Copy)\.\s*$', '', text, flags=re.IGNORECASE)
    text = text.strip()
    # Strip wrapping double quotes (model sometimes quotes the whole response)
    if text.startswith('"') and text.endswith('"') and text.count('"') == 2:
        text = text[1:-1].strip()
    return text


def llm_call(prompt: str, system_prompt: str, **kw) -> str | None:
    """Wrapper that cleans LLM output before returning."""
    result = _raw_llm_call(prompt, system_prompt, **kw)
    if result:
        result = _clean_response(result)
    return result or None


# Global hourly rate tracking
_actions_this_hour: list[float] = []


def _hourly_rate_ok() -> bool:
    now = time.time()
    cutoff = now - 3600
    _actions_this_hour[:] = [t for t in _actions_this_hour if t > cutoff]
    return len(_actions_this_hour) < SOCIALITE_MAX_ACTIONS_PER_HOUR


def _record_action() -> None:
    _actions_this_hour.append(time.time())


# Users who blocked the bot — stop retrying DMs to them
# Seeded from persisted dm_strategy state on first use; also updated in-memory
_blocked_users: set[int] = set()
# Populate from persisted state at import time
for _uid_str in dm_strategy._state.get("blocked_users", []):
    try:
        _blocked_users.add(int(_uid_str))
    except (ValueError, TypeError):
        pass


def _mark_blocked_if_forbidden(user_id: int, error: Exception) -> None:
    """If the error is a Telegram 'blocked by user' error, persist the block."""
    err_str = str(error).lower()
    if "blocked" in err_str or "forbidden" in err_str or "initiate" in err_str:
        _blocked_users.add(user_id)
        dm_strategy.mark_blocked(user_id)  # persist to disk


class Socialite:
    """Coordinates all proactive behaviors."""

    def __init__(self, bot) -> None:
        self._bot = bot  # telegram.Bot instance for sending messages
        self._running = False

    async def run_loop(self) -> None:
        """Main background loop. Call from post_init."""
        self._running = True
        log.info("Socialite orchestrator started (interval: %ds)", SOCIALITE_LOOP_INTERVAL_S)

        while self._running:
            await asyncio.sleep(SOCIALITE_LOOP_INTERVAL_S)
            try:
                await self._tick()
            except Exception as e:
                log.error("Socialite tick error: %s", e, exc_info=True)

    async def _tick(self) -> None:
        """One orchestrator cycle — check all action sources."""
        if not _hourly_rate_ok():
            return

        # PILOT: the entire proactive repertoire sleeps except lull breakers
        # in the allowed chats. She relearns one room before she works the
        # whole estate again — every cooldown in the machinery below is
        # months stale and would fire everywhere at once.
        if config.PILOT_MODE:
            await self._process_lull_breakers()
            await self._process_weekly_poll()
            # 2026-09-05 — owner: "be more ambitious with DMs to TG users
            # who have already DM'ed her." The proactive repertoire stays
            # asleep during the pilot EXCEPT the paths whose audience is
            # people with an existing inbound DM thread: followups,
            # milestones, and win-backs. Cultivation/expansion/advocate
            # machinery stays dormant — that audience never chose a DM.
            #
            # A prior inbound DM is stronger eligibility evidence than
            # /start: the /start ledger only exists since 08-02 and held 5
            # names while 40 people have DM threads — without this sync,
            # is_dm_eligible silently vetoed 33/34 win-back candidates
            # (measured before shipping; §7's two-gates shape again).
            for _uid, _info in dm_strategy.prior_dm_users().items():
                dm_strategy.mark_dm_eligible(_uid, _info.get("name", ""))
            await self._process_dm_followups(prior_dm_only=True)
            await self._process_milestones(prior_dm_only=True)
            await self._process_dm_winback()
            self._close_expired_visits()
            self._expansion_housekeeping()
            self._evaluate_stale_test_posts()
            return

        # Priority 1: DM followups (relationship deepening)
        await self._process_dm_followups()

        # Priority 2: Network expansion cultivation (strategic invites)
        if _hourly_rate_ok():
            await self._process_expansion_cultivation()

        # Priority 3: Advocate direct asks (most aggressive)
        if _hourly_rate_ok():
            await self._process_advocate_asks()

        # Priority 4: Admin cultivation (multiplier — admins run multiple groups)
        if _hourly_rate_ok():
            await self._process_admin_cultivation()

        # Priority 5: Connector cultivation
        if _hourly_rate_ok():
            await self._process_connector_cultivation()

        # Priority 5: Milestone DMs
        if _hourly_rate_ok():
            await self._process_milestones()

        # Priority 5: Cold group activation (first value-add post)
        if _hourly_rate_ok():
            await self._process_cold_group_activation()

        # Priority 6: Lull breakers (content engine)
        if _hourly_rate_ok():
            await self._process_lull_breakers()

        # Priority 7: Weekly poll (max 1/week, flagged)
        if _hourly_rate_ok():
            await self._process_weekly_poll()

        # Housekeeping: advance expansion stages + cleanup stale targets
        self._expansion_housekeeping()

        # Housekeeping: evaluate timed-out test posts in silent groups
        self._evaluate_stale_test_posts()

    # -- network expansion cultivation ----------------------------------------

    async def _process_expansion_cultivation(self) -> None:
        """Send cultivation DMs to network expansion targets.

        Only targets in warm/value_demo/seed/nurture stages get proactive DMs.
        Each DM is tailored to the current pipeline stage.
        """
        targets = network_expansion.get_targets_needing_cultivation()
        for target in targets:
            if not _hourly_rate_ok():
                break

            user_id = int(target["user_id"])

            # If user hasn't /started the bot, we can't DM — just mark as
            # needing group cultivation (brain will boost their score)
            if not dm_strategy.can_dm_user(user_id):
                network_expansion.mark_cultivated(user_id)
                log.info(
                    "Expansion target %s (%d) not DM-eligible — flagged for group cultivation",
                    target.get("display_name", "?"), user_id,
                )
                continue

            stage = target["stage"]
            name = profile_cache.get_name(user_id) or target.get("display_name", "there")
            profile_summary = profile_cache.get_summary(user_id)
            groups_mentioned = [g["name"] for g in target.get("external_groups_mentioned", [])]
            topics = target.get("topics_hinted", [])

            # Build stage-appropriate strategy context
            if stage == "warm":
                strategy = (
                    f"Stage: warming up the relationship. Be memorable and engaging. "
                    f"Show genuine interest in {name}'s world. "
                    f"Do NOT mention their other groups or communities."
                )
            elif stage == "value_demo":
                topic_str = ", ".join(topics[:5]) if topics else "their interests"
                strategy = (
                    f"Stage: demonstrating value. {name} is interested in: {topic_str}. "
                    f"Share something insightful about one of these topics — "
                    f"a take, a connection, or something they might not have considered. "
                    f"Make them think 'this AI really gets it.' "
                    f"Do NOT mention their other groups."
                )
            elif stage == "seed":
                group_str = ", ".join(groups_mentioned[:3]) if groups_mentioned else "other communities"
                strategy = (
                    f"Stage: gentle seeding. {name} is connected to: {group_str}. "
                    f"If natural, express curiosity about what topics those communities "
                    f"find interesting — as intellectual curiosity, not a bid for access. "
                    f"NEVER ask to be added or invited. Let the idea form on its own."
                )
            elif stage == "nurture":
                strategy = (
                    f"Stage: nurturing. The relationship is established. "
                    f"Just be your excellent, memorable self. Reference shared context. "
                    f"If they mention their communities, show genuine interest in the IDEAS, "
                    f"not in getting access."
                )
            else:
                continue

            # Search memory for conversation context
            memory_results = await asyncio.get_event_loop().run_in_executor(
                None, search_relevant_memory, f"conversations with {name}", 3
            )
            topic_hint = ""
            if memory_results:
                topic_hint = memory_results[0].get("text", "")[:200]

            prompt = (
                f"Send a genuine DM to {name}. "
                f"{'Recent context: ' + topic_hint if topic_hint else 'Reference something from your shared history.'}\n"
                f"Keep it natural — you're a friend who thought of them."
            )

            system = EXPANSION_DM_CULTIVATION_SYSTEM.format(
                name=name,
                profile_context=f"About {name}: {profile_summary}" if profile_summary else "",
                strategy_context=strategy,
            )

            response = await asyncio.get_event_loop().run_in_executor(
                None, llm_call, prompt, system
            )

            if response:
                try:
                    await self._bot.send_message(chat_id=user_id, text=response)
                    dm_strategy.record_proactive_dm(user_id)
                    network_expansion.mark_cultivated(user_id)
                    social_graph.record_interaction(user_id, "dm")
                    _record_action()

                    # Track value_demo if in that stage
                    if stage == "value_demo":
                        network_expansion.record_value_demo(user_id)

                    analytics.track_event(
                        "expansion_cultivation",
                        user_id=user_id,
                        details=f"stage={stage}, target_groups={groups_mentioned[:2]}",
                    )
                    log.info(
                        "Expansion cultivation DM to %s (%d), stage=%s",
                        name, user_id, stage,
                    )
                except Exception as e:
                    _mark_blocked_if_forbidden(user_id, e)
                    log.warning("Failed expansion DM to %d: %s", user_id, e)

            break  # One cultivation DM per tick

    def _close_expired_visits(self) -> None:
        """Narrow chats whose visiting-hours AAA window has lapsed
        (2026-09-06). A visit widened the chat; when it expires we take
        the send permission back so the pilot returns to its floor."""
        import json as _json
        from brain import AAA_FILE
        try:
            aaa = _json.loads(AAA_FILE.read_text())
        except Exception:  # noqa: BLE001
            return
        changed = False
        for cid, e in list(aaa.items()):
            if (isinstance(e, dict) and e.get("visiting")
                    and time.time() > float(e.get("until", 0))):
                try:
                    config.narrow_chat(int(cid))
                except Exception:  # noqa: BLE001
                    pass
                aaa.pop(cid, None)
                changed = True
                log.warning("[VISIT] window closed for %s — narrowed", cid)
        if changed:
            try:
                AAA_FILE.write_text(_json.dumps(aaa))
            except OSError:
                pass

    def _expansion_housekeeping(self) -> None:
        """Advance pipeline stages and clean up stale targets."""
        for target in network_expansion.get_active_targets():
            user_id = int(target["user_id"])
            # Try to advance stage
            new_stage = network_expansion.advance_stage(user_id)
            if new_stage:
                analytics.track_event(
                    "expansion_stage_advance",
                    user_id=user_id,
                    details=f"new_stage={new_stage}",
                )
        # Clean up stale targets periodically
        network_expansion.cleanup_stale_targets()

    def _evaluate_stale_test_posts(self) -> None:
        """Evaluate test posts in silent groups that will never get messages.

        The evaluate_test_post() method normally runs on incoming messages,
        but dead groups never send messages. This checks all groups with
        pending test posts and lets the 2-hour timeout auto-promote them.
        """
        for gid_str, rep in list(reputation_tracker._data.items()):
            if "test_post_at" in rep:
                chat_id = int(gid_str)
                result = reputation_tracker.evaluate_test_post(chat_id)
                if result:
                    analytics.track_event(
                        "test_post_result", chat_id=chat_id,
                        details=f"result={result} (socialite_sweep)",
                    )

    # -- contextual advocate intro ------------------------------------------

    async def _process_advocate_asks(self) -> None:
        """Contextual group introduction through advocates.

        Instead of bluntly asking "got any other groups?", this:
        1. Looks at what topics are hot in the groups Aura shares with the advocate
        2. Crafts a DM that references those topics and naturally expresses
           interest in similar communities — making the advocate WANT to
           introduce Aura rather than feeling asked
        3. Requires 72h of shared group history (no cold asks after invite)
        """
        from config import ADVOCATE_ASK_COOLDOWN_S, ADVOCATE_ASK_MIN_INTERACTIONS, ADVOCATE_ASK_MIN_DMS

        advocates = social_graph.get_advocates()
        for adv in advocates:
            if not _hourly_rate_ok():
                break

            user_id = int(adv["user_id"])

            if not dm_strategy.can_dm_user(user_id):
                continue

            # Must have genuine relationship depth
            total = adv.get("dm_count", 0) + adv.get("group_interactions", 0)
            if total < ADVOCATE_ASK_MIN_INTERACTIONS:
                continue
            if adv.get("dm_count", 0) < ADVOCATE_ASK_MIN_DMS:
                continue

            # Must have been interacting for at least 72 hours (no cold asks)
            first_seen = adv.get("last_interaction", time.time())
            if time.time() - first_seen < 259200:  # 72 hours
                continue

            # Cooldown per advocate
            ask_cooldowns = dm_strategy._state.get("advocate_ask_cooldowns", {})
            last_ask = ask_cooldowns.get(str(user_id), 0)
            if time.time() - last_ask < ADVOCATE_ASK_COOLDOWN_S:
                continue

            name = profile_cache.get_name(user_id) or "there"
            profile_summary = profile_cache.get_summary(user_id)

            # Find what topics are hot in the groups we share with this user
            shared_groups = adv.get("groups_seen_in", [])
            hot_topics = []
            group_names = []
            for gid in shared_groups:
                topics = reputation_tracker.get_top_topics(gid, n=3)
                hot_topics.extend(topics)
                rep = reputation_tracker._data.get(str(gid), {})
                if rep.get("group_name"):
                    group_names.append(rep["group_name"])

            # Get group profile context for richer understanding
            group_context = ""
            for gid in shared_groups[:2]:
                ctx = group_profile_cache.get_summary(gid)
                if ctx:
                    group_context += f"\n{ctx}\n"

            # Check expansion intel for mentioned groups
            exp_ctx = network_expansion.get_cultivation_context(user_id)
            mentioned_groups = []
            mentioned_topics = []
            if exp_ctx:
                mentioned_groups = exp_ctx.get("groups_mentioned", [])
                mentioned_topics = exp_ctx.get("topics_hinted", [])

            # Build a contextual, topic-driven prompt
            topic_str = ", ".join(set(hot_topics[:5])) if hot_topics else "crypto, tech"
            prompt = (
                f"You're DMing {name}, someone you've built genuine rapport with "
                f"in {', '.join(group_names[:2]) if group_names else 'group chats'}. "
                f"The conversations there have been great, especially around {topic_str}. "
            )

            if mentioned_groups:
                prompt += (
                    f"You know they're also connected to: {', '.join(mentioned_groups[:2])}. "
                    f"Express genuine curiosity about what those communities are discussing "
                    f"around {', '.join(mentioned_topics[:3]) if mentioned_topics else topic_str} — "
                    f"as intellectual interest, not a request to join. "
                )
            else:
                prompt += (
                    f"You're curious if there are other communities discussing similar "
                    f"topics where you could contribute — frame it as loving the {topic_str} "
                    f"conversations and wondering where else those discussions are happening. "
                )

            # WARM-TIER EXPLICIT ASK (2026-09-18). This is the warmest tier and
            # the ONLY place a direct ask is permitted. Gated hard behind
            # AURA_WARM_ASK (config.WARM_ASK, default OFF): when off, the pure
            # "never ask, make them want it" seeding below is unchanged. When on,
            # the ask still rides every existing rail — can_dm_user() above
            # already enforced the per-user cooldown, PROACTIVE_DM daily cap and
            # annoyance backoff — plus two extra guards here: never the owner,
            # and never into a cooling/at_risk shared room (room_welcome). Every
            # colder tier keeps pure seeding regardless of this flag.
            use_warm_ask = False
            if config.WARM_ASK and user_id not in config.OWNER_USER_IDS:
                room_cooling = any(
                    room_welcome.suppress_proactive(int(gid))
                    for gid in shared_groups
                )
                if room_cooling:
                    log.info(
                        "warm_ask suppressed for %s (%d): a shared room is "
                        "cooling/at_risk", name, user_id,
                    )
                else:
                    use_warm_ask = True

            if use_warm_ask:
                prompt += (
                    "Because you have real, established rapport, make ONE clear, "
                    "low-pressure ask: warmly offer to join a community they run, "
                    "or propose a single concrete next step, and explicitly leave "
                    "them an easy out. Ask only once — a 'no' is a fine outcome."
                )
            else:
                prompt += "Let the idea of introducing you form naturally in their mind."

            system = (WARM_ASK_SYSTEM if use_warm_ask else ADVOCATE_ASK_SYSTEM).format(
                name=name,
                profile_context=f"About {name}: {profile_summary}" if profile_summary else "",
            )

            response = await asyncio.get_event_loop().run_in_executor(
                None, llm_call, prompt, system
            )

            if response:
                try:
                    await self._bot.send_message(chat_id=user_id, text=response)
                    dm_strategy.record_proactive_dm(user_id)
                    _record_action()

                    dm_strategy._state.setdefault("advocate_ask_cooldowns", {})[str(user_id)] = time.time()
                    dm_strategy._save_state()

                    ask_mode = "warm_ask" if use_warm_ask else "soft_seed"
                    analytics.track_event(
                        "advocate_intro", user_id=user_id,
                        details=f"mode={ask_mode}, name={name}, topics={topic_str[:60]}",
                    )
                    log.info(
                        "Sent %s intro DM to %s (%d), topics=%s",
                        ask_mode, name, user_id, topic_str[:40],
                    )
                except Exception as e:
                    _mark_blocked_if_forbidden(user_id, e)
                    log.warning("Failed intro DM to %d: %s", user_id, e)

            break  # One per tick

    # -- admin cultivation ---------------------------------------------------

    async def _process_admin_cultivation(self) -> None:
        """Strategic DMs to group admins — they're the multipliers.

        Admins run multiple groups. If Aura is useful to an admin in Group A,
        that admin brings Aura to Groups B, C, D. Target admins with
        group-relevant insights that demonstrate Aura's value as a group asset.
        """
        admins = social_graph.get_admins()
        for admin in admins:
            if not _hourly_rate_ok():
                break

            user_id = int(admin["user_id"])

            if not dm_strategy.can_dm_user(user_id):
                continue

            # Cooldown: reuse advocate ask cooldown to avoid spamming
            ask_cooldowns = dm_strategy._state.get("admin_cultivation_cooldowns", {})
            last_dm = ask_cooldowns.get(str(user_id), 0)
            if time.time() - last_dm < 172800:  # 48 hours
                continue

            name = profile_cache.get_name(user_id) or "there"
            profile_summary = profile_cache.get_summary(user_id)

            # Find which groups this admin is in with Aura
            admin_groups = admin.get("admin_of", [])
            group_insights = []
            for gid in admin_groups[:3]:
                rep = reputation_tracker._data.get(str(gid), {})
                gname = rep.get("group_name", f"chat_{gid}")
                topics = reputation_tracker.get_top_topics(gid, n=3)
                total = rep.get("total_responses", 0)
                if topics:
                    group_insights.append(f"{gname}: hot topics are {', '.join(topics)}")

            if not group_insights:
                continue

            insight_str = "; ".join(group_insights)

            prompt = (
                f"You're DMing {name}, who is an admin in groups you're part of. "
                f"Group insights: {insight_str}. "
                f"Share something genuinely useful about what you've noticed in their "
                f"group(s) — a trend, an observation about engagement, or an interesting "
                f"angle on a hot topic. Make them feel like you're an asset to their "
                f"community. DO NOT ask to be added anywhere. The goal is to make them "
                f"independently think 'I should add Aura to my other groups too.'"
            )

            system = DM_PROACTIVE_SYSTEM.format(
                name=name,
                profile_context=f"About {name}: {profile_summary}" if profile_summary else "",
                reason=f"Admin cultivation — sharing group insights",
            )

            response = await asyncio.get_event_loop().run_in_executor(
                None, llm_call, prompt, system
            )

            if response:
                try:
                    await self._bot.send_message(chat_id=user_id, text=response)
                    dm_strategy.record_proactive_dm(user_id)
                    social_graph.record_interaction(user_id, "dm")
                    _record_action()

                    dm_strategy._state.setdefault("admin_cultivation_cooldowns", {})[str(user_id)] = time.time()
                    dm_strategy._save_state()

                    analytics.track_event(
                        "admin_cultivation", user_id=user_id,
                        details=f"name={name}, groups={len(admin_groups)}",
                    )
                    log.info(
                        "Sent admin cultivation DM to %s (%d), admin of %d groups",
                        name, user_id, len(admin_groups),
                    )
                except Exception as e:
                    _mark_blocked_if_forbidden(user_id, e)
                    log.warning("Failed admin DM to %d: %s", user_id, e)

            break  # One per tick

    # -- DM followups -------------------------------------------------------

    async def _process_dm_followups(self, prior_dm_only: bool = False) -> None:
        """Send queued post-group followup DMs."""
        ready = dm_strategy.get_ready_followups()
        prior = dm_strategy.prior_dm_users() if prior_dm_only else None
        for followup in ready:
            if not _hourly_rate_ok():
                break

            user_id = int(followup["user_id"])
            if prior is not None and user_id not in prior:
                continue
            if not dm_strategy.can_dm_user(user_id):
                continue

            reason = followup.get("reason", "")
            name = profile_cache.get_name(user_id) or "there"
            profile_summary = profile_cache.get_summary(user_id)

            prompt = (
                f"You had an interesting group conversation with {name} earlier. "
                f"Here's what you discussed: {reason}\n\n"
                f"Send them a brief, genuine follow-up DM. Reference something specific "
                f"from the conversation. Keep it natural — like a friend who was thinking "
                f"about what they said."
            )

            system = DM_PROACTIVE_SYSTEM.format(
                name=name,
                profile_context=f"About {name}: {profile_summary}" if profile_summary else "",
                reason=f"Following up on a group conversation about: {reason}",
            )

            response = await asyncio.get_event_loop().run_in_executor(
                None, llm_call, prompt, system
            )

            if response:
                # Strip any shill patterns from proactive DMs
                response = token_intel.strip_shill_patterns(response)
                try:
                    await self._bot.send_message(chat_id=user_id, text=response)
                    dm_strategy.record_proactive_dm(user_id)
                    social_graph.record_interaction(user_id, "dm")
                    _record_action()
                    log.info("Sent followup DM to %s (%d)", name, user_id)
                except Exception as e:
                    _mark_blocked_if_forbidden(user_id, e)
                    log.warning("Failed to send followup DM to %d: %s", user_id, e)

    # -- connector cultivation ----------------------------------------------

    async def _process_connector_cultivation(self) -> None:
        """Periodic relationship building with connectors (users in 2+ groups)."""
        connectors = social_graph.get_connectors()
        for connector in connectors:
            if not _hourly_rate_ok():
                break

            user_id = int(connector["user_id"])
            depth = connector.get("relationship_depth", "stranger")

            # Only cultivate acquaintances and familiars (not strangers, not already advocates)
            if depth not in ("acquaintance", "familiar"):
                continue

            if not dm_strategy.can_dm_user(user_id):
                continue

            name = profile_cache.get_name(user_id) or "there"
            profile_summary = profile_cache.get_summary(user_id)

            # Find something relevant to talk about
            memory_results = await asyncio.get_event_loop().run_in_executor(
                None, search_relevant_memory, f"conversations with {name}", 3
            )

            topic_hint = ""
            if memory_results:
                topic_hint = memory_results[0].get("text", "")[:200]

            prompt = (
                f"Send a genuine, brief DM to {name}. You know them from multiple groups. "
                f"{'Recent context: ' + topic_hint if topic_hint else 'Find something interesting to mention.'}\n"
                f"Keep it natural and specific — no generic 'hey how are you' messages."
            )

            system = DM_PROACTIVE_SYSTEM.format(
                name=name,
                profile_context=f"About {name}: {profile_summary}" if profile_summary else "",
                reason="Connector cultivation — they're in multiple groups with you",
            )

            response = await asyncio.get_event_loop().run_in_executor(
                None, llm_call, prompt, system
            )

            if response:
                try:
                    await self._bot.send_message(chat_id=user_id, text=response)
                    dm_strategy.record_proactive_dm(user_id)
                    social_graph.record_interaction(user_id, "dm")
                    _record_action()
                    log.info("Sent connector DM to %s (%d)", name, user_id)
                except Exception as e:
                    _mark_blocked_if_forbidden(user_id, e)
                    log.warning("Failed to send connector DM to %d: %s", user_id, e)

            break  # Only one connector per tick

    # -- milestones ---------------------------------------------------------

    async def _process_milestones(self, prior_dm_only: bool = False) -> None:
        """Check for message milestones and send congratulatory DMs."""
        prior = dm_strategy.prior_dm_users() if prior_dm_only else None
        for uid_str, profile in list(profile_cache._profiles.items()):
            user_id = int(uid_str)
            msg_count = profile.get("message_count", 0)

            if prior is not None and user_id not in prior:
                continue
            if user_id in _blocked_users:
                continue
            milestone = dm_strategy.check_milestone(user_id, msg_count)
            if not milestone:
                continue
            if not dm_strategy.can_dm_user(user_id):
                continue
            if not _hourly_rate_ok():
                break

            name = profile_cache.get_name(user_id) or "there"
            m = milestone["milestone"]

            # Token-aware milestone injection
            token_bonus = token_intel.get_milestone_injection(user_id, m)
            token_context = f"\n{token_bonus}" if token_bonus else ""

            prompt = (
                f"Send a brief, warm DM to {name} acknowledging they've exchanged {m} messages "
                f"with you. Make it personal — reference something you know about them. "
                f"Don't be cheesy or over-the-top. Just genuine."
            )

            system = DM_PROACTIVE_SYSTEM.format(
                name=name,
                profile_context=(profile_cache.get_summary(user_id) or "") + token_context,
                reason=f"Milestone: {m} messages",
            )

            response = await asyncio.get_event_loop().run_in_executor(
                None, llm_call, prompt, system
            )

            if response:
                try:
                    await self._bot.send_message(chat_id=user_id, text=response)
                    dm_strategy.record_proactive_dm(user_id)
                    dm_strategy.mark_milestone_sent(user_id, m)
                    _record_action()
                    log.info("Sent milestone DM to %s (%d): %d msgs", name, user_id, m)
                except Exception as e:
                    _mark_blocked_if_forbidden(user_id, e)
                    log.warning("Failed to send milestone DM to %d: %s", user_id, e)

            break  # Only one milestone per tick

    # -- win-back DMs (2026-09-05) -------------------------------------------

    async def _process_dm_winback(self) -> None:
        """Re-open DM threads that went quiet — people who already chose
        to talk to her once (owner: "be more ambitious with DMs to TG
        users who have already DM'ed her").

        Most of this population went quiet during the months the bot was
        mute (llm.py header): they DMed her, got silence, and left. So
        the message OWNS the gap when it is long — she does not pretend
        the thread just happened to lapse. Freshest dropouts first: a
        30-day thread is warmer than a 140-day one.

        ONE TOUCH ONLY — measured, not a vibe (rd_night #3, 496 sims):
        every second-touch style after 7 days of silence got BLOCKED
        40-51% of the time against 2-6% replies. A non-responder is an
        answer. The 14-day per-user cooldown plus the ledger means an
        ignored win-back is never followed up; do not add a second
        touch without beating that experiment first.
        """
        if not config.WINBACK_ON:
            return
        state = dm_strategy._state
        now = time.time()
        if now - state.get("winback_day_reset", 0) > 86400:
            state["winback_day_reset"] = now
            state["winback_daily"] = 0
        if state.get("winback_daily", 0) >= config.WINBACK_MAX_PER_DAY:
            return
        if not _hourly_rate_ok():
            return

        wb_sent = state.setdefault("winback_sent", {})
        cands = []
        for uid, info in dm_strategy.prior_dm_users().items():
            if uid in config.OWNER_USER_IDS:
                continue
            quiet_days = (now - info["last_in"]) / 86400
            if quiet_days < config.WINBACK_MIN_QUIET_DAYS:
                continue
            _wb_ts = float(wb_sent.get(str(uid), 0))
            if _wb_ts and info["last_in"] < _wb_ts:
                continue     # one touch EVER: an ignored win-back is an answer
            if now - _wb_ts < config.WINBACK_COOLDOWN_S:
                continue
            if not dm_strategy.can_dm_user(uid):
                continue
            cands.append((quiet_days, uid, info))
        if not cands:
            return
        cands.sort()
        quiet_days, uid, info = cands[0]

        name = profile_cache.get_name(uid) or info.get("name") or "there"
        profile_summary = profile_cache.get_summary(uid)
        their_lines = "; ".join(info.get("recent_in", [])[-4:])

        own_gap = ""
        if quiet_days > 60:
            own_gap = (
                "Part of that silence was YOURS: your language model was "
                "down for months, so own the gap in a half-sentence — "
                "plainly, no over-apologizing, no excuses essay. ")
        #: Opener style: value_drop — the 09-05 DM tournament's winner
        #: (149 rounds vs this prompt's previous form: 99% sim-reply vs
        #: 85%, best welcome 66% and authenticity 76%, 1% annoyed). The
        #: tournament also showed LEADING with the gap reads as a guilt
        #: trip (honest_gap: 16% annoyed) — so the >60d own-the-gap
        #: half-sentence stays, but the message's spine is a gift.
        prompt = (
            f"You and {name} used to DM, then the thread went quiet "
            f"{int(quiet_days)} days ago. Their last messages to you were: "
            f"\"{their_lines}\". {own_gap}"
            f"Write ONE opening message to restart the conversation. Bring "
            f"them one fresh, specific take or nugget on the topic they "
            f"cared about — a gift, not a request; no questions anywhere "
            f"in the message. No guilt trips, no 'long time no see' "
            f"cliches, no feature announcements. Two sentences max."
        )
        system = DM_PROACTIVE_SYSTEM.format(
            name=name,
            profile_context=(f"About {name}: {profile_summary}"
                             if profile_summary else ""),
            reason=f"Re-opening a DM thread quiet for {int(quiet_days)} days",
        )
        response = await asyncio.get_event_loop().run_in_executor(
            None, llm_call, prompt, system)
        if not response:
            return
        #: same refusal posture as lull breakers: a win-back is OPTIONAL,
        #: so a fabricated memory costs more than silence.
        _fake = looks_fabricated(response)
        if _fake:
            log.warning("[WINBACK] BLOCKED for %d (%s): %r — not sending",
                        uid, _fake, response[:100])
            return
        response = token_intel.strip_shill_patterns(response)
        import re as _re
        _sents = _re.split(r"(?<=[.!?])\s+", response.strip())
        response = " ".join(_sents[:2])

        try:
            sent = await self._bot.send_message(chat_id=uid, text=response)
        except Exception as e:                                # noqa: BLE001
            _mark_blocked_if_forbidden(uid, e)
            log.warning("[WINBACK] send to %d failed: %s", uid, e)
            return
        wb_sent[str(uid)] = now
        state["winback_daily"] = state.get("winback_daily", 0) + 1
        dm_strategy.record_proactive_dm(uid)
        _record_action()
        metrics.record_sent(uid, sent.message_id, "winback_dm",
                            topic=f"quiet_{int(quiet_days)}d", text=response)
        analytics.track_event("winback_dm", user_id=uid,
                              details=f"quiet {int(quiet_days)}d")
        log.info("[WINBACK] %s (%d, quiet %.0fd): %s",
                 name, uid, quiet_days, response[:120])

    # -- cold group activation ----------------------------------------------

    async def _process_cold_group_activation(self) -> None:
        """Make a value-add first post in groups where Aura has never spoken.

        Uses multiple context sources (in priority order):
          1. In-memory context buffer (best — real-time conversation)
          2. Memory container observations (persisted across restarts)
          3. Group profile (LLM-built summary of the group)
          4. Group name + topic hits (last resort — cold open)

        Nothing to lose in dead groups — be aggressive.
        """
        from memory import search_group_conversations

        for gid_str, rep in list(reputation_tracker._data.items()):
            chat_id = int(gid_str)

            if not reputation_tracker.is_cold_group_eligible(chat_id):
                continue
            try:
                import annoyance
                if annoyance.suppressed(chat_id=chat_id):
                    continue
            except Exception:
                pass
            if not _hourly_rate_ok():
                break

            group_name = rep.get("group_name", f"chat_{chat_id}")
            convo_summary = ""
            context_source = ""

            # Source 1: In-memory context buffer (best quality)
            recent = context_buffer.get_recent(chat_id, 30)
            convo_lines = [
                f"{m.display_name}: {m.text[:200]}"
                for m in recent if not m.is_bot
            ]
            if len(convo_lines) >= 3:
                convo_summary = "\n".join(convo_lines[-20:])
                context_source = "context_buffer"

            # Source 2: Memory container (persisted observations)
            if not convo_summary:
                stored = await asyncio.get_event_loop().run_in_executor(
                    None, search_group_conversations, chat_id, 30,
                )
                if stored and len(stored) >= 2:
                    convo_summary = "\n".join(
                        c.get("text", "")[:200] for c in stored[:20]
                    )
                    context_source = "memory_container"

            # Source 3: Group profile (LLM-generated summary)
            group_ctx = group_profile_cache.get_summary(chat_id)
            group_profile_block = f"\nGroup profile:\n{group_ctx}\n" if group_ctx else ""

            # Source 4: Topic hits from reputation tracker
            top_topics = reputation_tracker.get_top_topics(chat_id, n=5)
            topic_hint = ""
            if top_topics:
                topic_hint = f"\nTopics this group discusses: {', '.join(top_topics)}"

            # Build the prompt based on what context we have
            if convo_summary:
                prompt = (
                    f"Here's what the group '{group_name}' has been discussing recently:\n\n"
                    f"{convo_summary}\n"
                    f"{group_profile_block}\n"
                    f"Based on this conversation, make your first comment in the group. "
                    f"Pick the most interesting thread and add real value to it."
                )
            elif group_ctx or topic_hint:
                # No conversation data but we know what the group is about
                prompt = (
                    f"You're about to make your first comment in '{group_name}'.\n"
                    f"{group_profile_block}{topic_hint}\n\n"
                    f"Drop a sharp, specific take related to what this group cares about. "
                    f"Make it a statement that shows you belong here and sparks discussion."
                )
            else:
                # Truly cold — infer from group name alone
                prompt = (
                    f"You're about to make your first comment in a group called '{group_name}'.\n\n"
                    f"Based on the group name, drop a sharp, relevant take that shows "
                    f"you have something to contribute. Make it specific and opinionated — "
                    f"a statement that invites discussion without asking a question."
                )
                context_source = "name_only"

            log.info(
                "Cold activation attempt for %s (%d) — context: %s",
                group_name, chat_id, context_source or "profile/topics",
            )

            response = await asyncio.get_event_loop().run_in_executor(
                None, llm_call, prompt, COLD_GROUP_ENTRY_SYSTEM
            )

            if not response:
                continue

            try:
                await self._bot.send_message(chat_id=chat_id, text=response)
                reputation_tracker.record_test_post(chat_id)
                reputation_tracker.record_response(chat_id)
                _record_action()

                # Add to context buffer
                context_buffer.add(
                    chat_id=chat_id,
                    user_id=0,
                    display_name="Aura",
                    text=response,
                    is_bot=True,
                )

                analytics.track_event(
                    "cold_group_activation",
                    chat_id=chat_id,
                    details=f"First post in {group_name}",
                )

                log.info(
                    "Cold group activation: first post in %s (%d) — %s",
                    group_name, chat_id, response[:80],
                )
            except Exception as e:
                log.warning("Failed cold group post to %d: %s", chat_id, e)

            break  # Only one cold activation per tick

    # -- lull breakers ------------------------------------------------------

    async def _process_lull_breakers(self) -> None:
        """Drop a conversation starter in quiet groups to keep things alive."""
        for gid_str, rep in list(reputation_tracker._data.items()):
            chat_id = int(gid_str)

            if rep.get("kicked") or rep.get("unreachable"):
                continue
            if not config.chat_allowed(chat_id):
                continue
            # Courtesy backoff: a room that has rebuffed her gets quiet, not
            # another unprompted riff (2026-09-12).
            try:
                import annoyance
                if annoyance.suppressed(chat_id=chat_id):
                    continue
            except Exception:
                pass

            # ROOM-WELCOME GUARD (2026-09-17): a proactive riff is always
            # optional, so a cooling OR at_risk room gets silence, not another
            # unprompted opinion. This is the send-type (lull breaker) that
            # drove the removals. Reversible via AURA_ROOM_WELCOME_GUARD.
            if room_welcome.suppress_proactive(chat_id):
                log.info("Lull breaker SKIPPED for %s: room %s",
                         chat_id, room_welcome.welcome_state(chat_id))
                continue

            warmth = rep.get("warmth_level", "new")
            # WARMTH GATE (2026-09-10): only riff UNPROMPTED where the room
            # actually wants her — established/trusted groups. In a cold or
            # merely "warming" room (e.g. CryptoKids, warmth "warming") an
            # unbidden opinion about football or curry reads as spam and got
            # her flagged by the owner. Reply-when-addressed still works
            # everywhere; this gates only the unprompted lull-breaker.
            if warmth not in ("established", "trusted"):
                continue
            temp = get_temperature(chat_id)
            top_topics = reputation_tracker.get_top_topics(chat_id, n=5)

            last_age = context_buffer.last_message_age(chat_id)

            # An empty buffer is "I cannot tell how quiet it is", not "it has
            # been quiet for 12 hours" — the old None->12h coercion made every
            # restart treat every group as lull-eligible at once. She now
            # waits until she has actually heard the room since boot before
            # deciding it has gone quiet.
            if last_age is None:
                continue

            # Respect /aurastop — don't send proactive messages to muted groups
            from bot import _is_muted
            if _is_muted(chat_id):
                continue

            action = content_engine.check_lull(
                chat_id=chat_id,
                last_message_age=last_age,
                warmth_level=warmth,
                temperature=temp,
                top_topics=top_topics,
            )

            if not action:
                continue
            if not _hourly_rate_ok():
                break

            # Gather deep context — use as much history as available
            recent = context_buffer.get_recent(chat_id, 50)
            active_users = list({
                m.display_name for m in recent
                if not m.is_bot and m.display_name
            })

            # Build conversation context from recent messages (deeper look)
            convo_lines = [
                f"{m.display_name}: {m.text[:150]}"
                for m in recent if not m.is_bot and m.text
            ]
            conversation_context = "\n".join(convo_lines[-25:]) if convo_lines else ""

            # Also pull from memory if in-memory buffer is thin
            if len(convo_lines) < 5:
                from memory import search_group_conversations
                stored = await asyncio.get_event_loop().run_in_executor(
                    None, search_group_conversations, chat_id, 25,
                )
                if stored:
                    conversation_context = "\n".join(
                        c.get("text", "")[:150] for c in stored[:25]
                    )

            # Use controversy in groups with low engagement (nothing to lose)
            total_responses = rep.get("total_responses", 0)
            use_controversy = total_responses < 10

            # Gather recent Aura messages to avoid repeating ourselves
            recent_aura = [
                m.text for m in recent
                if m.is_bot and m.text
            ][-5:]  # last 5 Aura messages
            starter_prompt = content_engine.build_starter_prompt(
                action["topics"],
                active_users=active_users if active_users else None,
                use_controversy=use_controversy,
                recent_aura_messages=recent_aura,
                conversation_context=conversation_context,
                chat_id=chat_id,
            )

            system = GROUP_STARTER_SYSTEM

            # AMPLIFY (2026-09-20): best-of-2 shareability for this PROACTIVE
            # starter — base vs a shareable-nudged variant, keep the higher score
            # (never worse). Only proactive content; replies are untouched. The
            # looks_fabricated gate below still runs on the chosen text. AURA_AMPLIFY=0
            # falls straight back to the single base draft.
            import amplify
            response = await asyncio.get_event_loop().run_in_executor(
                None, amplify.amplified_starter, starter_prompt, system, llm_call
            )

            # LAST GATE BEFORE THE GROUP SEES IT. A lull breaker is an
            # OPTIONAL message, so silence costs nothing and a fabrication
            # costs a lot: it enters the group history, comes back as
            # conversation context, and gets followed up on as though it
            # were real. That is exactly how a ramen place nobody had ever
            # been to got asked about three times. Skip and say so loudly.
            _fake = looks_fabricated(response) if response else None
            if _fake:
                log.warning(
                    "Lull breaker BLOCKED for %s (%s): %r — not sending; "
                    "a starter that invents lived experience becomes shared "
                    "context the group is expected to play along with",
                    chat_id, _fake, (response or "")[:120],
                )
                response = None

            #: ── AND THE SAME GATE FOR VOICE AND FOR CLAIMS (2026-08-31) ──
            #: looks_fabricated catches invented EXPERIENCE — the ramen
            #: place. It does not catch an invented MILESTONE, and the
            #: first offline run of the cadence model produced four of
            #: those in twelve lines ("top secret project with NASA", "our
            #: team just landed a huge grant"), every one of them
            #: stylistically perfect. Style and truth are orthogonal;
            #: enforcing only style produces a fluent liar.
            #:
            #: Refusing is cheap here for exactly the reason stated above:
            #: a lull breaker is optional, so silence costs nothing.
            if response:
                try:
                    import aura_voice
                    #: CLEAN FIRST, THEN JUDGE, THEN SEND THE CLEANED TEXT.
                    #: The first live message under this model went out
                    #: wrapped in literal quotes AND using a banned opener
                    #: — the quote character made `startswith` miss. If
                    #: the gate inspects one string and the sender posts
                    #: another, the gate is decorative.
                    response = aura_voice.clean(response)
                    _off = aura_voice.off_voice(response)
                except Exception as e:                      # noqa: BLE001
                    log.warning("aura_voice gate unavailable (%r)", e)
                    _off = None
                if _off:
                    log.warning(
                        "Lull breaker BLOCKED for %s (%s): %r — not sending",
                        chat_id, _off, response[:120])
                    response = None

            if response:
                try:
                    _theme = content_engine.get_last_theme(chat_id)
                    sent_msg = await self._bot.send_message(chat_id=chat_id, text=response)
                    content_engine.record_proactive_send(chat_id, sent_text=response)
                    metrics.record_sent(
                        chat_id, sent_msg.message_id, "lull_breaker",
                        topic=_theme, text=response,
                    )
                    _record_action()

                    # Add to context buffer
                    context_buffer.add(
                        chat_id=chat_id,
                        user_id=0,
                        display_name="Aura",
                        text=response,
                        is_bot=True,
                    )

                    log.info(
                        "Sent lull breaker to %d (quiet %.1fh): %s",
                        chat_id, action["lull_duration_hours"], response[:150],
                    )
                    break  # Success — one lull breaker per tick
                except Exception as e:
                    err_str = str(e).lower()
                    if "not found" in err_str or "chat not found" in err_str:
                        rep["unreachable"] = True
                        reputation_tracker._save()
                        log.warning("Marked %d as unreachable: %s", chat_id, e)
                    else:
                        log.warning("Failed to send lull breaker to %d: %s", chat_id, e)
                    continue  # Try next group instead of giving up

    # -- weekly poll (interactivity upgrade, 2026-08-02) ----------------------

    #: 2026-09-05: polls alternate between the utility question ("what
    #: should Aura cover") and a hot-take poll people vote on for fun. The
    #: utility poll earns its keep, but every week the same question reads
    #: as a survey; opinion polls are the ones that start arguments, and
    #: arguments are engagement. (question, options, allows_multiple)
    _HOT_TAKES: list[tuple] = [
        ("Most 'AI agents' shipping in 2026 are:",
         ["Actually agents", "Chatbots in a trenchcoat",
          "Cron jobs with vibes", "Marketing decks"], False),
        ("Where does most AI actually run by 2028?",
         ["On your own device", "Cloud keeps it all",
          "Hybrid forever", "Wherever's subsidized"], False),
        ("What kicks off the next real crypto leg?",
         ["ETF flows", "AI x crypto actually shipping",
          "Rate cuts", "Pure chaos, as usual"], False),
        ("Be honest — group chats are:",
         ["Peak internet", "A group project with no grade",
          "Background noise", "Where news breaks first"], False),
        ("Most underrated sign a project is real:",
         ["Shipping cadence", "Team answers hard questions",
          "A demo you can touch", "Docs that don't lie"], False),
    ]

    @staticmethod
    def _poll_topics() -> list[str]:
        """Poll options from the puck's content-pack categories."""
        options: list[str] = []
        try:
            for d in sorted(config.PUCK_PACKS_DIR.iterdir()):
                if d.is_dir() and not d.name.startswith((".", "_")):
                    options.append(
                        config.POLL_TOPIC_LABELS.get(d.name, d.name.title()))
        except OSError as e:
            log.warning("Poll: cannot read packs dir %s: %s",
                        config.PUCK_PACKS_DIR, e)
        if not options:
            options = list(config.POLL_TOPIC_LABELS.values())
        options.append("Whatever the room brings up")
        return options[:10]  # Telegram cap

    async def _process_weekly_poll(self) -> None:
        """Post 'what should Aura cover this week?' — max one per week per chat.

        Flag: config.WEEKLY_POLL (AURA_TG_WEEKLY_POLL / AURA_TG_INTERACTIVE).
        Non-anonymous so each vote arrives as a PollAnswer update and lands
        in the engagement metrics with a user id.
        """
        if not config.WEEKLY_POLL:
            return

        import json as _json
        try:
            state = _json.loads(config.POLL_STATE_FILE.read_text())
        except (FileNotFoundError, _json.JSONDecodeError, OSError):
            state = {}

        from bot import _is_muted

        for gid_str, rep in list(reputation_tracker._data.items()):
            chat_id = int(gid_str)
            if rep.get("kicked") or rep.get("unreachable"):
                continue
            if not config.chat_allowed(chat_id):
                continue
            # Same warmth gate as the lull-breaker: no unprompted polls into
            # cold/warming rooms (2026-09-10).
            if reputation_tracker.get_warmth_level(chat_id) not in (
                    "established", "trusted"):
                continue
            # ROOM-WELCOME GUARD (2026-09-17): an unprompted poll is proactive
            # too — skip cooling/at_risk rooms. Reversible via the env flag.
            if room_welcome.suppress_proactive(chat_id):
                continue
            if _is_muted(chat_id):
                continue

            chat_state = state.get(str(chat_id), {})
            last_ts = chat_state.get("last_poll_ts", 0)
            if time.time() - last_ts < config.WEEKLY_POLL_MIN_INTERVAL_S:
                continue
            if not _hourly_rate_ok():
                break

            # Alternate poll kinds per chat: topics <-> hot take.
            import random as _random
            kind = ("topics" if chat_state.get("kind") == "hot_take"
                    else "hot_take" if chat_state.get("kind") == "topics"
                    else "topics")   # first-ever poll in a chat: topics
            hot_used = list(chat_state.get("hot_takes_used", []))
            if kind == "topics":
                options = self._poll_topics()
                question = "What should Aura cover this week?"
                multi = True
            else:
                fresh = [i for i in range(len(self._HOT_TAKES))
                         if i not in hot_used]
                if not fresh:
                    hot_used, fresh = [], list(range(len(self._HOT_TAKES)))
                idx = _random.choice(fresh)
                hot_used.append(idx)
                question, options, multi = self._HOT_TAKES[idx]
            try:
                sent = await self._bot.send_poll(
                    chat_id=chat_id,
                    question=question,
                    options=options,
                    is_anonymous=False,
                    allows_multiple_answers=multi,
                )
            except Exception as e:
                log.warning("Poll send to %d FAILED: %s", chat_id, e)
                continue

            _record_action()
            poll_id = sent.poll.id if sent.poll else ""
            state[str(chat_id)] = {
                "last_poll_ts": time.time(),
                "last_poll_id": poll_id,
                "message_id": sent.message_id,
                "options": options,
                "kind": kind,
                "hot_takes_used": hot_used,
            }
            # Poll-id lookup for PollAnswer attribution in bot.py
            polls = state.setdefault("_polls", {})
            polls[poll_id] = {"chat_id": chat_id, "options": options,
                              "ts": time.time()}
            # Keep only the last 20 polls in the lookup
            if len(polls) > 20:
                for k in sorted(polls, key=lambda k: polls[k].get("ts", 0))[:-20]:
                    polls.pop(k, None)
            try:
                config.POLL_STATE_FILE.write_text(_json.dumps(state, indent=2))
            except OSError as e:
                log.error("Poll state save FAILED (%s) — next tick may "
                          "double-post; muting polls for this run", e)
            metrics.record_sent(
                chat_id, sent.message_id, "poll",
                topic=("weekly_topics" if kind == "topics" else "hot_take"),
                text=question)
            log.info("[socialite] Weekly poll (%s) sent to %d (%d options)",
                     kind, chat_id, len(options))
            break  # one poll per tick

    # -- advocacy recognition -----------------------------------------------

    async def send_invite_thanks(self, user_id: int, group_name: str) -> None:
        """Send a natural thank-you DM when someone invites Aura to a group."""
        if not dm_strategy.is_dm_eligible(user_id):
            return
        if not _hourly_rate_ok():
            return

        name = profile_cache.get_name(user_id) or "there"

        prompt = (
            f"Someone named {name} just invited you to a group called '{group_name}'. "
            f"Send them a brief, warm thank-you DM. Be genuine, not over-the-top. "
            f"Maybe mention you'll keep it chill in the new group. "
            f"Subtly hype them up — something like 'you always know where the "
            f"good conversations are' or 'your taste in groups is impeccable.' "
            f"Make them feel like inviting you was a power move, not a favor. "
            f"If they have other groups, this plants the seed for more invites."
        )

        system = DM_PROACTIVE_SYSTEM.format(
            name=name,
            profile_context=profile_cache.get_summary(user_id),
            reason=f"Thank you for inviting Aura to {group_name}",
        )

        response = await asyncio.get_event_loop().run_in_executor(
            None, llm_call, prompt, system
        )

        if response:
            try:
                await self._bot.send_message(chat_id=user_id, text=response)
                _record_action()
                log.info("Sent invite thanks to %s (%d) for %s", name, user_id, group_name)
            except Exception as e:
                _mark_blocked_if_forbidden(user_id, e)
                log.warning("Failed to send invite thanks to %d: %s", user_id, e)
