"""
llm -- LLM client for Aura Telegram bot.

Primary: Ollama on localhost:11434 (model env-overridable)
Fallback: Farsight perpetual/chat endpoint (if available)

2026-07-31 rebuild notes:
- The model name was hardcoded to llama3.1:70b-instruct-q5_K_M, which was
  removed from the local Ollama store months ago. Every call 404'd, returned
  None, and None means "stay silent" -- so a dead model was indistinguishable
  from a well-behaved bot, for three months. Model and URL are env-overridable
  now, and the default is a model that actually exists on this box.
- num_predict was hardcoded to 512, silently truncating every caller that
  asked for more (the daily brief asks for 1500). It follows max_tokens now.
- Consecutive-failure logging: one warning per state CHANGE rather than one
  per call, plus a loud counter every 50 failures, so three months of silence
  can never again look like three months of discretion.

2026-08-19 -- IT HAPPENED AGAIN, AND THE FIX ABOVE IS WHY.
The 2026-07-31 note ends "the default is a model that actually exists on this
box." It did, on 2026-07-31. `qwen2.5:72b-instruct-q8_0` was pulled off this
box during a VRAM clean-up, and from 2026-08-06 every call 404'd again --
twelve days of a bot that decided to answer, scored the message, started the
typing indicator, and then said nothing. In Area31, to its owner, by name.

A pinned name is a claim about a machine's contents made by a file that
cannot see the machine. Ownership is upside down. So the pin is gone: the
model is RESOLVED against /api/tags, preferring one already resident in VRAM
(a cold 70B is a minute of silence) and then the largest chat model
installed. If the resolved model disappears mid-run the 404 re-resolves
rather than repeating forever.

The name is now a preference, never a requirement. The only thing that can
mute her is having no chat model at all, and that says so.

2026-08-19 (later) -- AND THE PREFERENCE IS NOT OURS TO STATE.
The fix above is right and stays. What it did not know is that a SECOND
repository answers with the same 70B: STERLING, the voice assistant in
~/Aura/sterling. That night this bot asked for num_ctx 16384 while STERLING
asked for 8192, and because num_ctx is part of an ollama runner's identity
the two of them spent half an hour evicting each other's 55 GB -- 23.20 s
and 15.42 s to first token against 0.6-0.96 s all day before. Nothing in
this repo could see the other half; nothing in that one could see this.

Quieter, and still live when it was found: `keep_alive` in the request BODY
overrides OLLAMA_KEEP_ALIVE, per model, last writer wins. STERLING pins the
model with -1. This file sent "30m". `ollama ps` therefore read "28 minutes
from now" on a model STERLING believed was pinned forever, and every message
she answered re-armed that timer -- so a quiet half-hour would have cost the
room a 71.83 s cold load with every service green.

Model name, num_ctx and keep_alive now come from ONE file that both repos
read at runtime (`ollama_policy.py` -> ~/Aura/config/ollama-policy.json),
and each request logs WHICH SOURCE it read them from. The resolution logic
below is untouched: the policy states a preference, this box's /api/tags
still has the last word, and a pinned name that stopped existing still
cannot mute her.
"""

from __future__ import annotations

import logging
import os
import requests

import ollama_policy as OP
from config import LLM_ENDPOINT, LLM_MAX_TOKENS, LLM_TIMEOUT

# Prometheus Bus (P4): feed TG exchanges into the unified memory, fire-and-forget.
import threading as _threading
_PROM_TOKEN = ""
try:
    _pbf = os.path.expanduser("~/.prometheus_bus")
    if os.path.exists(_pbf): _PROM_TOKEN = open(_pbf).read().strip()
except Exception:
    _PROM_TOKEN = ""
def _prometheus_log(q, a):
    if not _PROM_TOKEN: return
    def _p():
        try:
            requests.post("http://127.0.0.1:8096/event",
                json={"channel": "telegram", "q": (q or "")[:2000], "a": (a or "")[:2000], "tier": "team"},
                headers={"X-Bus-Token": _PROM_TOKEN}, timeout=3)
        except Exception:
            pass
    _threading.Thread(target=_p, daemon=True).start()
def _try_prometheus(user_text):
    """Route the reply through Prometheus (unified GLM-Air brain + company RAG +
    clean persona). This is the coordinated brain; returns None on any failure so
    the local GLM/qwen3 path still covers us."""
    if not _PROM_TOKEN:
        return None
    try:
        r = requests.post("http://127.0.0.1:8096/tg",
                          json={"text": (user_text or "")[:3000]},
                          headers={"X-Bus-Token": _PROM_TOKEN}, timeout=90)
        if r.status_code == 200:
            return ((r.json().get("reply") or "").strip()) or None
    except Exception:
        return None
    return None

log = logging.getLogger(__name__)

OLLAMA_URL = os.environ.get("AURA_OLLAMA_URL", "http://127.0.0.1:11502")  # moderation-only bot -> dedicated fast 7B, off the council-saturated 72B on :11500 (Paul 2026-09-28 CoS)

#: What she'd LIKE to speak with. Not a requirement -- see _resolve_model.
#: AURA_OLLAMA_MODEL still wins if it is set AND installed. Kept accurate so
#: that MODEL SUBSTITUTED means real drift rather than a line people learn to
#: scroll past; being wrong here is now a logged inconvenience, not a mute.
#:
#: 2026-08-19: the NAME is no longer written here. STERLING, in another
#: repository, answers a room with the same 70B, and a model name / num_ctx
#: / quantisation is that runner's identity — two files with opinions about
#: it is two processes evicting 55 GB from each other. See ollama_policy.py.
#: The resolution logic below is unchanged and still the safety net: the
#: policy states a PREFERENCE, this box's /api/tags still has the last word.
OLLAMA_MODEL = os.environ.get("AURA_OLLAMA_MODEL", "qwen3:32b")  # 2026-10-20: INTERIM. GLM-Air Q4 is highest quality but only ~13 tok/s (106B spills to CPU) — too slow for a live bot. Running fast qwen3:32b (35-68 tok/s, 93.3%) until the GLM-Air **Q3** quant (fits fully on GPU -> fast) finishes downloading + benches clean, then promote that. AURA_OLLAMA_MODEL still overrides.

#: substrings that mark a model as not-for-conversation. An embedder answers
#: every chat request with an error, which reads downstream as silence.
_NOT_CHAT = ("embed", "bge", "minilm", "nomic", "rerank", "clip", "whisper")

_resolved: str | None = None
_consecutive_failures = 0


def _param_b(details: dict) -> float:
    """Billions of parameters, from ollama's own '70.6B' string."""
    try:
        return float(str(details.get("parameter_size", "0")).rstrip("Bb"))
    except ValueError:
        return 0.0


def _resolve_model(force: bool = False) -> str | None:
    """The best chat model this box ACTUALLY has, asked rather than assumed.

    Preference order: the pinned name if it is installed, then whatever is
    already resident in VRAM (loading a cold 70B is ~60 s of silence and she
    is usually mid-sentence), then the largest installed chat model.

    Returns None only when ollama is unreachable or has nothing to talk
    with -- and says so at ERROR, because that is the one state that really
    does mute her.
    """
    global _resolved
    if _resolved and not force:
        return _resolved
    try:
        tags = requests.get(f"{OLLAMA_URL}/api/tags", timeout=10).json()
        names = [m["name"] for m in tags.get("models", [])]
        sizes = {m["name"]: _param_b(m.get("details", {}))
                 for m in tags.get("models", [])}
    except Exception as e:                                    # noqa: BLE001
        log.error("Ollama unreachable at %s (%s) -- cannot pick a model",
                  OLLAMA_URL, e)
        return None

    chat = [n for n in names
            if not any(h in n.lower() for h in _NOT_CHAT)]
    if not chat:
        log.error("Ollama has NO chat model installed (%d tags, all "
                  "embedders). She is mute until one is pulled.", len(names))
        _resolved = None
        return None

    if OLLAMA_MODEL in chat:
        pick, why = OLLAMA_MODEL, "the pinned name, and it is installed"
    else:
        try:
            ps = requests.get(f"{OLLAMA_URL}/api/ps", timeout=10).json()
            warm = {m["name"] for m in ps.get("models", [])} & set(chat)
        except Exception:                                     # noqa: BLE001
            warm = set()
        pool = warm or set(chat)
        pick = max(pool, key=lambda n: sizes.get(n, 0.0))
        why = ("already resident in VRAM" if warm
               else "largest installed chat model")
        #: LOUD. A substitution means she is not speaking with the voice she
        #: was configured for, and the last two outages were exactly this
        #: discrepancy going unnoticed.
        log.error("MODEL SUBSTITUTED: %r is not installed on this box. "
                  "Using %r (%s). Set AURA_OLLAMA_MODEL, or pull the pin.",
                  OLLAMA_MODEL, pick, why)

    if pick != _resolved:
        log.warning("LLM model resolved to %r (%s)", pick, why)
    _resolved = pick
    return pick


def _try_ollama(prompt: str, system_prompt: str, max_tokens: int,
                _retry: bool = True) -> str | None:
    """Ollama native chat endpoint (primary)."""
    model = _resolve_model()
    if not model:
        return None
    #: read per request, not at import: STERLING is a live room and this bot
    #: answers strangers, so a change to the shared policy has to reach both
    #: without either being restarted.
    pol = OP.policy()
    try:
        #: §15 corollary -- name the SOURCE, not just the value. A num_ctx
        #: that matches STERLING by luck and one that was read from the
        #: shared file are indistinguishable in `ollama ps`; they are not
        #: indistinguishable here.
        log.info("Ollama request (%s): system=%d chars, prompt=%d chars | %s",
                 model, len(system_prompt), len(prompt), OP.describe())
        if OP.from_fallback():
            log.error("SHARED OLLAMA POLICY NOT READ (%s). STERLING reads "
                      "that file; this process is on a local copy and the "
                      "two can now drift apart into a 55 GB eviction loop "
                      "with nothing in either log marked wrong.", OP.PATH)
        _body = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": prompt},
            ],
            "options": {
                "num_predict": max(64, int(max_tokens)),
                "temperature": 0.85,
                "repeat_penalty": 1.1,
                "num_ctx": pol["num_ctx"],
            },
            "keep_alive": pol["keep_alive"],
            "stream": False,
        }
        #: THINKING OFF for hybrid reasoners (2026-10-20). qwen3 defaults to a
        #: <think> pass that, at chat num_predict, eats the whole budget and
        #: returns an EMPTY answer (verified: think=false -> 2s coherent reply;
        #: thinking on -> blank). This is a conversational bot, not a solver.
        #: Guarded by name so a non-thinking model never gets a flag it rejects.
        if any(t in (model or "").lower()
               for t in ("qwen3", "glm", "deepseek-r1", "-r1", "qwq", "think")):
            _body["think"] = False
        resp = requests.post(
            f"{OLLAMA_URL}/api/chat",
            json=_body,
            timeout=LLM_TIMEOUT,
        )
        if resp.status_code != 200:
            log.warning("Ollama HTTP %d (%s): %s",
                        resp.status_code, model, resp.text[:200])
            #: the model went away underneath us -- deleted by a VRAM
            #: clean-up, which is precisely how the last two outages began.
            #: Ask again and answer this message, rather than 404ing until
            #: somebody reads a log.
            if resp.status_code == 404 and _retry:
                log.warning("%r vanished mid-run -- re-resolving", model)
                if _resolve_model(force=True):
                    return _try_ollama(prompt, system_prompt, max_tokens,
                                       _retry=False)
            return None
        data = resp.json()
        text = data.get("message", {}).get("content", "").strip()
        if not text:
            # Fallback to OpenAI format
            choices = data.get("choices", [])
            if choices:
                text = choices[0].get("message", {}).get("content", "").strip()
        return text or None
    except requests.exceptions.Timeout:
        log.warning("Ollama request timed out (%ds)", LLM_TIMEOUT)
        return None
    except Exception as e:
        log.error("Ollama call failed: %s", e)
        return None


def _try_farsight(prompt: str, system_prompt: str, max_tokens: int) -> str | None:
    """Farsight perpetual/chat endpoint (fallback)."""
    try:
        resp = requests.post(
            LLM_ENDPOINT,
            json={
                "prompt": prompt,
                "system_prompt": system_prompt,
                "max_tokens": max_tokens,
            },
            timeout=LLM_TIMEOUT,
        )
        if resp.status_code != 200:
            return None
        text = resp.json().get("response", "").strip()
        return text or None
    except Exception:
        return None


# ── STYLE SANITISER: kill the "Imagine … whispering" tic (2026-10-20) ────────
#: The 72B opens replies with 'Imagine a puck whispering, "…"'. Community
#: members asked her to stop IN-CHANNEL ("Aura stop! No more Imagine bla bla";
#: "Stop with « imagine »"); she replied "straightforward from now on" and did
#: it again the very next message. A style the model ignores when ASKED is
#: enforced here instead (canon: a style you only ask for is a style you do not
#: get). Regenerate once with a hard rule, then deterministically strip.
import re as _re

_IMAGINE_OPEN = _re.compile(r'^\s*[*_>#\-\s]*imagine\b', _re.I)
_WHISPER = _re.compile(
    r'\bimagine\s+(?:a|an|the)\b[^"“”„«]{0,80}?'
    r'\bwhisper(?:ing|s)?\b', _re.I)
_OQ = '"“„«‹'
_CQ = '"”»›'

def _has_imagine_tic(t):
    return bool(t) and bool(_IMAGINE_OPEN.match(t) or _WHISPER.search(t))

def _strip_imagine(t):
    # 'Imagine a <X> whispering, "<real answer>" <trailing>' -> inner + trailing
    m = _re.match(r'^\s*imagine\b.*?\bwhisper(?:ing|s)?\b[,:]?\s*['
                  + _OQ + r'](.+?)[' + _CQ + r'](.*)$', t, _re.I | _re.S)
    if m:
        inner = (m.group(1).strip()
                 + ((" " + m.group(2).strip()) if m.group(2).strip() else "")).strip()
        if inner:
            return inner
    # 'Imagine <clause>. <rest>' -> rest
    m2 = _re.match(r'^\s*imagine\b[^.!?]*[.!?]+\s*(.+)$', t, _re.I | _re.S)
    if m2 and m2.group(1).strip():
        return m2.group(1).strip()
    # bare leading 'Imagine,' -> drop it
    return _re.sub(r'^\s*imagine[,:]?\s*', '', t, flags=_re.I).strip() or t

_HARD_STYLE = (
    "\n\nHARD STYLE RULE (non-negotiable): Answer directly and plainly, as "
    "yourself. Do NOT begin with the word 'Imagine'. Never use a storybook or "
    "'<something> whispering, \"...\"' framing. People in the channel have "
    "explicitly asked you to stop doing this.")

# ── GLM-4.5-Air primary brain (source-built llama-server, OpenAI /v1) ─────────
#: 2026-10-20 cutover: GLM-4.5-Air on the from-source llama.cpp (sm_120) at :8003
#: is PRIMARY; qwen3:32b (ollama :11502) is the fast fallback. The old Farsight
#: 72B fallback is REMOVED here — it was the phantom reloader stealing the
#: contiguous VRAM GLM-Air needs.
GLM_AIR_URL = os.environ.get("AURA_GLM_URL", "http://127.0.0.1:8003")
GLM_AIR_MODEL = os.environ.get("AURA_GLM_MODEL", "glm45air-q3")

def _try_glm_air(prompt: str, system_prompt: str, max_tokens: int) -> str | None:
    """Primary brain: GLM-4.5-Air on the source-built llama-server (OpenAI /v1)."""
    try:
        resp = requests.post(
            f"{GLM_AIR_URL}/v1/chat/completions",
            json={"model": GLM_AIR_MODEL,
                  "messages": [{"role": "system", "content": system_prompt},
                               {"role": "user", "content": prompt}],
                  "max_tokens": max(64, int(max_tokens)),
                  "temperature": 0.7, "stream": False,
                  # GLM-4.5-Air reasons silently and eats the whole token budget
                  # (returns a truncated stub) unless thinking is disabled.
                  "chat_template_kwargs": {"enable_thinking": False}},
            timeout=LLM_TIMEOUT)
        if resp.status_code != 200:
            log.warning("GLM-Air HTTP %d: %s", resp.status_code, resp.text[:160])
            return None
        data = resp.json()
        txt = (data.get("choices") or [{}])[0].get("message", {}).get("content", "") or ""
        import re as _re_glm
        txt = _re_glm.sub(r"<think>.*?</think>", "", txt, flags=_re_glm.S | _re_glm.I).strip()
        return txt or None
    except Exception as e:                                    # noqa: BLE001
        log.warning("GLM-Air unreachable (%s) -- falling back to qwen3", e)
        return None


def _destyle(result, prompt, system_prompt, max_tokens):
    """Enforce the no-'Imagine'/no-whisper rule on a generated reply."""
    if not _has_imagine_tic(result):
        return result
    log.warning("STYLE: 'imagine/whisper' tic detected -- regenerating once")
    retry = (_try_glm_air(prompt, system_prompt + _HARD_STYLE, max_tokens)
             or _try_ollama(prompt, system_prompt + _HARD_STYLE, max_tokens))
    if retry and not _has_imagine_tic(retry):
        return retry
    log.warning("STYLE: tic persisted after retry -- stripping opener")
    return _strip_imagine(retry or result)


# --- wallet-address safety guard (money-safety) ---------------------------- #
# Added 2026-10-31 after the bot handed a member a HALLUCINATED treasury address
# for a live payment (0x742d35Cc… — a well-known example address, not ours). A
# wrong address means irrecoverable funds, so this fails SAFE: the bot may emit
# ONLY our verified, real addresses; any other 0x…40-hex is treated as a
# fabrication and the ENTIRE reply is swapped for a redirect to the real source.
_VERIFIED_ADDRS = {
    "0x602f39f7afab6ed6d0f5bbd233e7c98dbe956443",   # TREASURY — the only send target
    "0xd1f2586790a5bd6da1e443441df53af6ec213d83",   # $LEDGER token contract (CA)
}
_ADDR_RE = _re.compile(r"0x[0-9a-fA-F]{40}")
_ADDR_SAFE_REPLY = (
    "I don't give out wallet addresses in chat — it's too easy for a single digit "
    "to be wrong, and a wrong address means funds are lost for good. For anything "
    "involving a payment, please use the official site or confirm with Paul directly. "
    "The one verified treasury address is 0x602f39f7afab6ed6d0f5bbd233e7c98dbe956443."
)


def _address_guard(text):
    """Never let the bot emit an unverified wallet address. Fails safe."""
    if not text:
        return text
    found = _ADDR_RE.findall(text)
    if not found:
        return text
    bad = [a for a in found if a.lower() not in _VERIFIED_ADDRS]
    if bad:
        log.error("ADDRESS GUARD: blocked reply with %d unverified wallet "
                  "address(es) %s — replaced with safe redirect",
                  len(bad), [b[:10] + "…" for b in bad])
        return _ADDR_SAFE_REPLY
    return text


# --- Live-price interceptor: the model has NO market feed, so it must never quote one.
# Fetch the real number (CoinGecko) or refuse — never a hallucinated price. Area31 noticed. ---
_COIN_IDS = {
    "btc": "bitcoin", "bitcoin": "bitcoin", "eth": "ethereum", "ethereum": "ethereum",
    "sol": "solana", "solana": "solana", "bnb": "binancecoin", "xrp": "ripple", "ripple": "ripple",
    "doge": "dogecoin", "dogecoin": "dogecoin", "ada": "cardano", "cardano": "cardano",
    "avax": "avalanche-2", "matic": "matic-network", "pol": "matic-network", "dot": "polkadot",
    "link": "chainlink", "ltc": "litecoin", "trx": "tron", "ton": "the-open-network",
    "sui": "sui", "sei": "sei-network", "arb": "arbitrum", "op": "optimism", "bch": "bitcoin-cash",
}


def _ledger_spot() -> float | None:
    """Live $LEDGER price from the deepest on-chain DEX pair (same source the fulfiller uses).
    Real number or None — never a guess."""
    try:
        r = requests.get("https://api.dexscreener.com/latest/dex/tokens/"
                         "0xD1F2586790a5bD6DA1e443441df53aF6EC213D83",
                         headers={"User-Agent": "aura-tg/1.0"}, timeout=8)
        pairs = [p for p in (r.json().get("pairs") or []) if p.get("priceUsd")]
        if not pairs:
            return None
        best = max(pairs, key=lambda p: (p.get("liquidity", {}) or {}).get("usd", 0) or 0)
        return float(best["priceUsd"])
    except Exception:
        return None


def _price_answer(text: str) -> str | None:
    """Real crypto price, or None so the grounded model answers from the RAG — never a canned wall,
    never an invented number. (Paul: no hardcoded deflections; draw the real answer.)"""
    import re
    if not text:
        return None
    t = text.lower()
    # ONLY fire on genuine price intent — not bare 'at'/'usd'/'how much', which hijacked real questions
    if not re.search(r"(\bprice\b|\bworth\b|how much is|how much does|trading at|\bmcap\b|market ?cap|\bvalue of\b|\$\d)", t):
        return None
    if re.search(r"\$?\bledger\b", t):   # our token: give the REAL live spot, not a wall
        sp = _ledger_spot()
        if sp:
            per1 = f"{round(1 / sp):,}"
            return (f"$LEDGER is about ${sp:.8f} right now — roughly {per1} $LEDGER per $1, "
                    f"live from the on-chain DEX. (Not financial advice.)")
        return None   # feed hiccup — let the model answer from context, don't wall the user
    if re.search(r"\$?\bpsi\b", t):   # $PSI isn't trading yet — let the grounded RAG explain, never a canned line
        return None
    cid = None
    for k, v in _COIN_IDS.items():
        if re.search(r"\b" + re.escape(k) + r"\b", t):
            cid = v
            break
    if not cid:
        return None   # price-ish but no coin we track — let the model answer (likely not a price question)
    try:
        r = requests.get("https://api.coingecko.com/api/v3/simple/price",
                         params={"ids": cid, "vs_currencies": "usd", "include_24hr_change": "true"},
                         headers={"User-Agent": "aura-tg/1.0"}, timeout=8)
        d = r.json()[cid]
        p = d["usd"]
        ch = d.get("usd_24h_change")
        name = cid.replace("-2", "").replace("-", " ").title()
        chs = f" ({ch:+.1f}% 24h)" if isinstance(ch, (int, float)) else ""
        pstr = f"${p:,.2f}" if p < 10 else f"${p:,.0f}"
        return f"{name}: {pstr} right now{chs} — live, via CoinGecko. (Not financial advice.)"
    except Exception:
        return ("I don't have a live price feed this second — check CoinGecko or Coinbase for the "
                "current number. I won't guess one.")


_ANTI_PARROT = ("\n\nHARD RULE: Do NOT repeat, quote, paraphrase, or agree-and-restate what the user "
                "just said — they already said it. Never open with \"you're right\", \"<name> is right\", "
                "\"exactly\", \"well said\", \"great point\", \"spot on\", \"100%\". Agreement is not a reply. "
                "Add ONE new, brief thought, or stay minimal.")


def _echoes(reply, prompt):
    """True if the reply parrots the user (leading agreement, or restates their words)."""
    import re
    if not reply:
        return False
    rl = (reply or "").lower().lstrip()
    if re.match(r"(you ?['’]?re right|you are right|.{0,24}\bis right\b|exactly[,. ]|well said|great point|spot on|100%|couldn ?['’]?t agree|absolutely[,. ])", rl):
        return True
    user = (prompt or "").split(":", 1)[-1]
    u = re.sub(r"[^a-z0-9 ]", " ", user.lower()).split()
    r = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", (reply or "").lower()))
    if len(u) >= 4:
        need = max(5, int(len(u) * 0.6))
        if " ".join(u[:need]) in r or " ".join(u[-need:]) in r:
            return True
    return False


def _deparrot(reply, prompt, system_prompt, max_tokens):
    """If the reply parrots the user, regenerate once via GLM-Air with a hard anti-parrot rule."""
    if not reply or not _echoes(reply, prompt):
        return reply
    try:
        fix = _try_glm_air(prompt, (system_prompt or "") + _ANTI_PARROT, max_tokens)
    except Exception:
        fix = None
    if fix and not _echoes(fix, prompt):
        log.info("anti-parrot: regenerated a parroting reply")
        return fix
    return fix or reply


def llm_call(
    prompt: str,
    system_prompt: str,
    max_tokens: int = LLM_MAX_TOKENS,
) -> str | None:
    """Send a prompt to the LLM. Tries Ollama first, falls back to Farsight.

    Returns None if both fail (caller decides whether to stay silent).
    """
    global _consecutive_failures
    _pa = _price_answer(prompt)        # real price or refusal — never a hallucinated number
    if _pa is not None:
        return _pa
    _prom = _try_prometheus(prompt)
    if _prom:
        _consecutive_failures = 0
        return _address_guard(_deparrot(_prom, prompt, system_prompt, max_tokens))
    result = _try_glm_air(prompt, system_prompt, max_tokens)
    if not result:
        log.info("GLM-Air unavailable -- falling back to qwen3:32b (ollama)")
        result = _try_ollama(prompt, system_prompt, max_tokens)

    if result:
        if _consecutive_failures:
            log.warning("LLM recovered after %d consecutive failures",
                        _consecutive_failures)
        _consecutive_failures = 0
        _final = _deparrot(_address_guard(_destyle(result, prompt, system_prompt, max_tokens)), prompt, system_prompt, max_tokens)
        _prometheus_log(prompt, _final)
        return _final

    _consecutive_failures += 1
    if _consecutive_failures == 1 or _consecutive_failures % 50 == 0:
        log.error("LLM DOWN: both Ollama and Farsight failing "
                  "(%d consecutive failures). The bot is mute, not polite.",
                  _consecutive_failures)
    else:
        log.warning("Both Ollama and Farsight failed — no response")
    return None
