"""
test_shareability -- proof that the forward-worthiness scorer separates a
punchy, specific line from a generic pleasantry, stays in range, and exposes
its sub-scores. Pure stdlib; no Telegram, no LLM, no state.

Run:  python3 test_shareability.py     (from services/telegram)
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from shareability import score, breakdown  # noqa: E402

PUNCHY = ("Aura shipped 6 security fixes overnight — zero cloud, "
          "all on-device.")
GENERIC = ("Hello! How are you doing today? Let me know if I can help "
           "with anything!")

EXPECTED_KEYS = {
    "brevity", "hook", "specificity", "quotability", "emotion",
    "filler", "hedging", "reward_total", "penalty_total", "score",
}

# A few extra cases to show the ordering is not a fluke.
WALL = ("So basically I was just thinking that maybe, if it's okay with you, "
        "we could perhaps consider looking into the possibility of exploring "
        "some options around this topic at some point, but I'm really not sure "
        "and it kind of depends on a lot of different factors honestly.")
HEDGED = "I think maybe the update could probably be sort of useful, I guess."


def main() -> int:
    s_punchy = score(PUNCHY)
    s_generic = score(GENERIC)
    b_punchy = breakdown(PUNCHY)
    b_generic = breakdown(GENERIC)

    print("punchy  :", f"{s_punchy:.3f}", PUNCHY)
    print("   ", {k: b_punchy[k] for k in ("brevity", "hook", "specificity",
                                           "quotability", "emotion", "filler",
                                           "hedging")})
    print("generic :", f"{s_generic:.3f}", GENERIC)
    print("   ", {k: b_generic[k] for k in ("brevity", "hook", "specificity",
                                            "quotability", "emotion", "filler",
                                            "hedging")})
    print("wall    :", f"{score(WALL):.3f}")
    print("hedged  :", f"{score(HEDGED):.3f}")

    failures = []

    # 1. The punchy specific line scores CLEARLY higher than the pleasantry.
    if not s_punchy > s_generic:
        failures.append(f"punchy ({s_punchy:.3f}) not > generic "
                        f"({s_generic:.3f})")
    if not (s_punchy - s_generic) >= 0.30:
        failures.append(f"separation too small: {s_punchy:.3f} vs "
                        f"{s_generic:.3f} (want >= 0.30 gap)")

    # 2. score() is always in [0, 1].
    for label, text in (("punchy", PUNCHY), ("generic", GENERIC),
                        ("wall", WALL), ("hedged", HEDGED), ("empty", ""),
                        ("blank", "   ")):
        sv = score(text)
        if not (0.0 <= sv <= 1.0):
            failures.append(f"score({label}) out of range: {sv}")

    # 3. breakdown() exposes every expected sub-score key.
    missing = EXPECTED_KEYS - set(b_punchy)
    if missing:
        failures.append(f"breakdown missing keys: {sorted(missing)}")

    # 4. Every sub-score itself is in [0, 1].
    for k, v in b_punchy.items():
        if not (0.0 <= v <= 1.0):
            failures.append(f"breakdown[{k}]={v} out of range")

    # 5. The punchy line earns real specificity credit (number + name).
    if not b_punchy["specificity"] > b_generic["specificity"]:
        failures.append("punchy specificity not > generic")

    # 6. The pleasantry trips the filler penalty.
    if not b_generic["filler"] > 0:
        failures.append("generic pleasantry did not trip filler penalty")

    if failures:
        print("\nFAIL:")
        for f in failures:
            print("  -", f)
        return 1
    print("\nOK: all assertions passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
