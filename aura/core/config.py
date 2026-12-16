"""
core.config -- Paths, hardware settings, colour schemes and switches.

Settings shared by more than one module live here. A setting used by one
module only is a constant at the top of that module (the LLM's in
llm/engine.py, Whisper's in speech/whisper_engine.py, the listener's
speech thresholds in speech/listener.py).
"""

from __future__ import annotations

import re
from pathlib import Path

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
WORKSPACE_ROOT = Path(__file__).resolve().parents[2]      # repo root
DATA_DIR       = WORKSPACE_ROOT / "data"
ASSETS_DIR     = WORKSPACE_ROOT / "assets"
MODELS_DIR     = WORKSPACE_ROOT / "models"   # GGUF files; on the board only, never in git
SETTINGS_FILE  = DATA_DIR / "app_settings.json"

# ---------------------------------------------------------------------------
# Display
# ---------------------------------------------------------------------------
SCREEN_W = 1080
SCREEN_H = 1080
DISPLAY_DIAM_MM = 70.0     # diameter of the round panel

# ---------------------------------------------------------------------------
# Audio / microphone
# ---------------------------------------------------------------------------
# The loudspeaker is a USB sound card. ALSA is given it by name, because the
# numbers of the cards change from one boot to the next.
SPEAKER_CARD = "UACDemoV10"   # the puck's loudspeaker
MIC_CARD     = "Array"        # the XVF3800; it can play too, but has no loudspeaker


def speaker_card(proc_asound: Path = Path("/proc/asound")) -> str:
    """The name of the sound card the loudspeaker is on.

    The puck's own card if it is there. Otherwise the first other USB card
    that can play, so a board with another loudspeaker is heard as well.
    With neither, the puck's name, so the error in the log names it.
    """
    try:
        cards = re.findall(r"^\s*(\d+)\s+\[(\S+)\s*\]:\s+(\S+)",
                           (proc_asound / "cards").read_text(), re.MULTILINE)
    except OSError:
        return SPEAKER_CARD
    names = [name for _number, name, _driver in cards]
    if SPEAKER_CARD in names:
        return SPEAKER_CARD
    for number, name, driver in cards:
        if driver == "USB-Audio" and name != MIC_CARD and (proc_asound / f"card{number}" / "pcm0p").is_dir():
            return name
    return SPEAKER_CARD


_SPEAKER = speaker_card()


def playback_device() -> str:
    """The loudspeaker as of now. Looked up again each time, so a card that
    was not there when the app started is played to once it is plugged in."""
    return f"plug:SLAVE='dmix:CARD={speaker_card()},DEV=0'"


def mixer_device() -> str:
    """The loudspeaker's own volume control, looked up the same way."""
    return f"hw:CARD={speaker_card()}"


# What aplay is told to play to: the card, through ALSA's "dmix", which lets
# several programs play to it at once, and "plug", which brings each sound to
# the card's rate and channels. Several have to: speech/loudspeaker.py plays
# silence to the card for as long as the app runs, because the loudspeaker
# brings its loudness up slowly each time the card is opened. No PipeWire or
# PulseAudio. While anything plays to this, the card itself ("plughw:...")
# is busy, and the other way round. This is the card at the moment the app
# starts; what plays calls playback_device() so a card that arrives later is used.
ALSA_PLAYBACK_DEVICE = playback_device()
# The same card, for putting its own volume control at its top with amixer
# (speech/volume.py; how loud the user has set Aura is in the samples).
ALSA_MIXER_DEVICE    = mixer_device()
SAMPLE_RATE      = 16000
# What the app multiplies the microphone's sound by: nothing, since 15 December. The microphone has a gain
# of its own, which boot/tune_xvf3800.py holds (PP_AGCGAIN), and hands a voice near the puck over at up to
# its full scale. At 3, as this was, a fifth to a third of a loud voice was beyond full scale and cut off
# for the wake word, the speech detector and the lock: of 26 takes of the Mac's voices at the Orin NX in
# its enclosure the listener heard the wake phrase in 14 at 3 and in all 26 at 1, and a quiet voice no
# worse (the wake word's model scores a faint phrase the same at any gain). Only speech/listener.py uses it.
MIC_GAIN         = 1.0

# ---------------------------------------------------------------------------
# TTS
# ---------------------------------------------------------------------------
TTS_VOLUME   = 0.75   # how loud Aura is until the user sets it (0.75 = the level 75 of speech/volume.py, 4.2 dB under the loudest)
TTS_GAIN     = 4.7    # digital gain applied to audio before playback
# The voice itself (its program, its model, whose voice) is in speech/voice.py.

# ---------------------------------------------------------------------------
# Color schemes  (runtime-switchable watch face themes)
# ---------------------------------------------------------------------------
COLOR_SCHEMES = {
    "rafael": {
        # Background
        "bg_base":       (16, 30, 54),
        "bg_fill":       (10, 18, 38),        # window.py fallback fill
        "bg_style":      "lacquer",            # lacquer (blue) vs radial (red)
        "bg_emboss":     (12, 24, 42),
        "bg_thread":     (235, 238, 242),
        "bg_thread_strong": (245, 248, 252),
        "stylesheet_bg": "black",
        "fade_overlay":  (0, 0, 0),
        "rotation_fill": None,                 # None = no pre-rotation fill needed
        # Stars
        "star_white":    (210, 225, 248),
        "star_gold":     (180, 210, 245),
        # Nebula
        "nebula_core":   (60, 130, 220),
        "nebula_mid":    (35, 80, 160),
        "nebula_deep":   (15, 35, 90),
        "nebula_edge":   (10, 20, 55),
        "nebula_bright": (100, 180, 255),
        # Mist
        "mist_color":    (150, 185, 225),
        # Ticks / center ring
        "tick_color":    (195, 215, 240),
        "ring_main":     (145, 175, 215),
        "ring_hi":       (200, 220, 245),
        # Bezel
        "bezel_hi":      (200, 215, 235),
        # Ring palette
        "ring_palette":  "blue",
        # Speaking highlights
        "speak_hi":      (190, 218, 248),
    },
    "ferrari": {
        # Background
        "bg_base":       (54, 10, 16),
        "bg_fill":       (88, 14, 30),
        "bg_style":      "radial",
        "bg_emboss":     (255, 210, 210),
        "bg_thread":     (255, 190, 190),
        "bg_thread_strong": (255, 190, 190),
        "stylesheet_bg": "#580e1e",
        "fade_overlay":  (115, 28, 48),
        "rotation_fill": (88, 14, 30),         # pre-rotation fill to prevent black corners
        # Stars
        "star_white":    (248, 210, 210),
        "star_gold":     (245, 180, 180),
        # Nebula
        "nebula_core":   (220, 60, 60),
        "nebula_mid":    (160, 35, 35),
        "nebula_deep":   (90, 15, 15),
        "nebula_edge":   (55, 10, 10),
        "nebula_bright": (255, 100, 100),
        # Mist
        "mist_color":    (225, 150, 150),
        # Ticks / center ring  (gold/champagne — classic Ferrari pairing)
        "tick_color":    (225, 195, 130),
        "ring_main":     (200, 170, 100),
        "ring_hi":       (240, 215, 150),
        # Bezel
        "bezel_hi":      (230, 205, 140),
        # Ring palette
        "ring_palette":  "red",
        # Speaking highlights
        "speak_hi":      (248, 200, 190),
    },
    "rose_quartz": {
        # Background — warm rose-pink, visible not black
        "bg_base":       (62, 38, 52),
        "bg_fill":       (72, 42, 60),
        "bg_style":      "radial",
        "bg_emboss":     (80, 50, 68),
        "bg_thread":     (230, 210, 225),
        "bg_thread_strong": (240, 220, 235),
        "stylesheet_bg": "#482a3c",
        "fade_overlay":  (72, 42, 60),
        "rotation_fill": (72, 42, 60),
        # Stars — warm pink-white
        "star_white":    (240, 215, 235),
        "star_gold":     (225, 195, 220),
        # Nebula — rose quartz pink, bright and pronounced
        "nebula_core":   (200, 140, 180),
        "nebula_mid":    (160, 95, 135),
        "nebula_deep":   (100, 55, 82),
        "nebula_edge":   (72, 42, 60),
        "nebula_bright": (225, 180, 210),
        # Mist
        "mist_color":    (210, 180, 200),
        # Ticks / center ring — rose quartz pink (200,200,230 tinted warmer)
        "tick_color":    (220, 195, 225),
        "ring_main":     (200, 170, 205),
        "ring_hi":       (235, 215, 240),
        # Bezel
        "bezel_hi":      (225, 205, 230),
        # Ring palette
        "ring_palette":  "pink",
        # Speaking highlights
        "speak_hi":      (230, 205, 230),
    },
    "steel": {
        # Flagship enclosure: true gunmetal gray, near-neutral
        # Background — deep neutral charcoal
        "bg_base":       (20, 20, 22),
        "bg_fill":       (14, 14, 15),
        "bg_style":      "lacquer",
        "bg_emboss":     (26, 27, 28),
        "bg_thread":     (188, 190, 194),       # pure silver threads
        "bg_thread_strong": (210, 212, 215),
        "stylesheet_bg": "black",
        "fade_overlay":  (0, 0, 0),
        "rotation_fill": None,
        # Stars — warm silver
        "star_white":    (215, 215, 218),
        "star_gold":     (182, 182, 186),
        # Nebula — true gray, barely any blue
        "nebula_core":   (82, 84, 90),
        "nebula_mid":    (56, 57, 62),
        "nebula_deep":   (34, 34, 37),
        "nebula_edge":   (20, 20, 22),
        "nebula_bright": (132, 134, 142),
        # Mist — neutral gray
        "mist_color":    (150, 152, 158),
        # Ticks / center ring — bright silver
        "tick_color":    (192, 194, 200),
        "ring_main":     (140, 142, 150),
        "ring_hi":       (210, 212, 218),
        # Bezel — polished silver
        "bezel_hi":      (198, 200, 206),
        # Ring palette
        "ring_palette":  "steel",
        # Speaking highlights — silver flash
        "speak_hi":      (196, 198, 206),
    },
}

# Used until a scheme is chosen on the device (saved in app_settings.json).
DEFAULT_COLOR_SCHEME = "ferrari"

# ---------------------------------------------------------------------------
# Dock defaults  (Topics Center is always available; these are the initial
# complications shown on the perimeter ring before the user customizes)
# ---------------------------------------------------------------------------
DEFAULT_DOCK = ["Topics Center", "Settings", "Mute"]
MAX_DOCK_SLOTS = 3      # 3 complications + 3 domain glyphs interspersed

# ---------------------------------------------------------------------------
# Boot / Falcon animation
# ---------------------------------------------------------------------------
FIXED_ROTATION_DEG = -130.0    # how far the panel is turned in its housing
BOOT_MUSIC_PATH    = ASSETS_DIR / "AuraIntro.mp3"
BOOT_PROMPTS_DIR   = ASSETS_DIR / "boot_prompts"
VOICE_PROFILES_DIR = DATA_DIR / "voice_profiles"

# Timing
BOOT_TOTAL_S       = 120.0
BOOT_SERVICE_TIMEOUT_S = 60.0
BOOT_MIC_TIMEOUT_S = 45.0

# Capture
BOOT_CAPTURE_MAX_S      = 5.0      # max seconds for a single voice capture
BOOT_CAPTURE_SILENCE_S  = 1.5      # silence before ending capture
BOOT_CAPTURE_TIMEOUT_S  = 8.0      # give up waiting for speech

# How like the voice she learned a voice must be to open her
# (boot/enrollment.py): the cosine between the two, as CAM++ gives it
# (boot/voice_model.py). Until 16 December it was resemblyzer's, at the
# user's 0.75 of 14 December, and that model let a third of other voices'
# sentences in at it.
# 0.50 is from the sound kept at the Orin NX on 15 December (44 tries; the
# voice learned from three of his long sentences near the puck, each three
# there are; each try's middle score over them): his whole sentences 0.52 to
# 0.85 near and 0.51 to 0.71 from across the room, and the highest of six
# sentences in the Mac's voices, from a loudspeaker, 0.45. It sits in a
# narrow place and on the passcode's side of it: a voice that is refused
# costs him six digits, a voice let in is the fault. PENDING: no second
# person's voice, live, has been held against his, and that is what sets it.
EMBEDDING_MATCH_THRESHOLD = 0.50    # PENDING: a second live voice

# ---------------------------------------------------------------------------
# Switches
# ---------------------------------------------------------------------------
# Household engagement is off for the MVP, which only speaks when spoken to
# and answers from the user's documents. True makes aura.py start it again.
HOUSEHOLD_SERVICE_ENABLED = False   # dialog/household.py — speaker ID greetings, new-voice enrollment
# The lock (boot/lock.py). With it on, the app has one: the user can give
# her a passcode and have her learn their voice (the screen's Security
# page), and with that switched on there she is locked when she starts and
# when she has slept, until that voice or the passcode opens her. A device
# that was given neither is not locked. With it off the app has no lock and
# the Security page is answered by nobody.
VOICE_ENROLLMENT_ENABLED = True     # aura.py — her owner's voice or a passcode opens her

# ---------------------------------------------------------------------------
# Household engagement
# ---------------------------------------------------------------------------
HOUSEHOLD_PROFILES_FILE         = DATA_DIR / "household_profiles.json"
HOUSEHOLD_IDENTIFY_COOLDOWN     = 30      # seconds between re-identifying same voice
HOUSEHOLD_UNKNOWN_GREET_COOLDOWN = 300    # 5 min between greeting unknown visitors
HOUSEHOLD_CONVERSATION_MODE_S   = 30      # seconds to bypass wake word after proactive speech
HOUSEHOLD_GREETING_COOLDOWN     = 1800    # 30 min before re-greeting same known user
