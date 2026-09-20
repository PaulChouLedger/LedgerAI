"""Best-of-N amplifier: never worse than base; flag + failure fall back to base."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config, amplify

DULL = "Hey everyone, how is everyone doing today? Just checking in!"
PUNCHY = "Aura runs 100% on-device — your voice never touches the cloud. That's the whole point."

def gen(prompt, system):
    # the shareable-nudged prompt (contains the injection) yields the punchy line
    return PUNCHY if amplify.SHAREABLE_INJECTION[:12] in prompt else DULL

def gen_variant_fails(prompt, system):
    if amplify.SHAREABLE_INJECTION[:12] in prompt:
        raise RuntimeError("llm down")
    return DULL

ok = 0
config.AMPLIFY = True
r = amplify.amplified_starter("starter", "sys", gen)
assert r == PUNCHY, r
assert amplify.score(r) >= amplify.score(DULL)
print("ok  picks the higher-shareability variant (never worse)"); ok += 1

config.AMPLIFY = False
assert amplify.amplified_starter("starter", "sys", gen) == DULL
print("ok  flag off -> base draft unchanged"); ok += 1

config.AMPLIFY = True
assert amplify.amplified_starter("starter", "sys", gen_variant_fails) == DULL
print("ok  variant generation fails -> falls back to base"); ok += 1

assert amplify.amplified_starter("starter", "sys", lambda p, s: None) is None
print("ok  no base -> None (nothing to send)"); ok += 1

print(f"\nALL PASS ({ok} tests)")
