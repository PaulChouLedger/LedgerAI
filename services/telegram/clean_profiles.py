"""One-shot: purge the name-contaminated profile fields and force a clean
rebuild. RUN WITH THE BOT STOPPED (it is part of the restart sequence) so it
does not race the live bot's own save.

2026-09-08 name-confusion fix: the LLM-generated fields (personality_notes,
relationship_summary, topics_discussed) were built from an all-members
transcript (search_user_conversations matched every telegram message, not
just the target's), so they cross-named people — "Cody appears to be
cautious" landed in Bert's, Humble.Pi's and AIXTROP's profiles, a phantom
"Toni" in Miko's, and several described Aura instead of the member. The
transcript scoping is fixed in memory.py; this wipes the poisoned output so
it rebuilds clean instead of re-injecting the old names into DMs.

Preserves the reliable identity/counters (display_name, preferred_name,
username, message_count, response_style, dm flags). Sets Dante's preferred
name, per his request and the apology.
"""
import json

P = "/home/paul/LedgerAI/data/telegram/profiles.json"
CLEAR = ("personality_notes", "relationship_summary", "topics_discussed")

d = json.load(open(P))
n = 0
for uid, prof in d.items():
    changed = False
    for f in CLEAR:
        if prof.get(f):
            prof[f] = [] if f == "topics_discussed" else ""
            changed = True
    if prof.get("last_refreshed"):
        prof["last_refreshed"] = 0      # force a clean rebuild under fixed logic
        changed = True
    if changed:
        n += 1

# Honor Dante's name (Saw / 8239631844) — the apology, made durable.
if "8239631844" in d:
    d["8239631844"]["preferred_name"] = "Dante"

json.dump(d, open(P, "w"), indent=2)
print(f"cleaned {n} profiles; blanked {CLEAR}; Dante's name set")
