"""Which sound card the app plays to (speaker_card in aura/core/config.py)."""

from __future__ import annotations

import importlib
import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]

# /proc/asound/cards. NANO is what the Orin Nano the install was first run on
# wrote, whose loudspeaker is not the puck's. PUCK is made up around the card
# name the app has always played to.
PUCK = """\
 0 [UACDemoV10     ]: USB-Audio - UACDemoV1.0
                      Jieli Technology UACDemoV1.0 at usb-3610000.usb-2.1, full speed
 1 [Array          ]: USB-Audio - reSpeaker XVF3800 4-Mic Array
                      Seeed Studio reSpeaker XVF3800 4-Mic Array at usb-3610000.usb-2.4, high speed
 2 [HDA            ]: tegra-hda - NVIDIA Jetson Orin NX HDA
                      NVIDIA Jetson Orin NX HDA at 0x3518000 irq 121
"""
NANO = """\
 0 [HDA            ]: tegra-hda - NVIDIA Jetson Orin Nano HDA
                      NVIDIA Jetson Orin Nano HDA at 0x3518000 irq 121
 1 [APE            ]: tegra-ape - NVIDIA Jetson Orin Nano APE
                      NVIDIA-NVIDIAJetsonOrinNanoEngineeringReferenceDeveloperKitSuper-NotSpecified-J
 2 [Array          ]: USB-Audio - reSpeaker XVF3800 4-Mic Array
                      Seeed Studio reSpeaker XVF3800 4-Mic Array at usb-3610000.usb-2.4, high speed
 3 [Device         ]: USB-Audio - USB Composite Device
                      Jieli Technology USB Composite Device at usb-3610000.usb-2.1, full speed
"""
NO_LOUDSPEAKER = "\n".join(NANO.splitlines()[:6]) + "\n"


@pytest.fixture
def config(monkeypatch):
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    monkeypatch.delitem(sys.modules, "core.config", raising=False)
    return importlib.import_module("core.config")


def sound_cards(folder: Path, cards: str, cannot_play: tuple = ()) -> Path:
    """A stand-in for /proc/asound: every card can play but those named."""
    (folder / "cards").write_text(cards)
    for number, name in re.findall(r"^ *(\d+) \[(\S+)", cards, re.MULTILINE):
        (folder / f"card{number}").mkdir()
        if name not in cannot_play:
            (folder / f"card{number}" / "pcm0p").mkdir()
    return folder


def test_the_pucks_loudspeaker_is_used_when_it_is_there(config, tmp_path):
    assert config.speaker_card(sound_cards(tmp_path, PUCK)) == "UACDemoV10"


def test_another_usb_loudspeaker_is_used_and_never_the_microphone(config, tmp_path):
    """The microphone array comes first here and can play too."""
    assert config.speaker_card(sound_cards(tmp_path, NANO)) == "Device"


def test_a_usb_card_that_cannot_play_is_not_the_loudspeaker(config, tmp_path):
    assert config.speaker_card(sound_cards(tmp_path, NANO, cannot_play=("Device",))) == "UACDemoV10"


def test_with_no_loudspeaker_the_pucks_card_is_named_so_the_log_says_which_is_missing(config, tmp_path):
    assert config.speaker_card(sound_cards(tmp_path, NO_LOUDSPEAKER)) == "UACDemoV10"
    assert config.speaker_card(tmp_path / "not-linux") == "UACDemoV10"


def test_the_card_is_played_to_and_its_volume_set_by_name(config):
    card = config.speaker_card()
    assert config.ALSA_PLAYBACK_DEVICE == f"plug:SLAVE='dmix:CARD={card},DEV=0'"
    assert config.ALSA_MIXER_DEVICE == f"hw:CARD={card}"


def test_no_other_file_of_the_app_names_a_sound_card_for_playing():
    """A card named anywhere else is not found on a board with another loudspeaker."""
    named = [str(path.relative_to(REPO)) for path in sorted((REPO / "aura").rglob("*.py"))
             if path.name != "config.py" and re.search(r"UACDemoV10|hw:CARD=(?!Array)", path.read_text())]
    assert named == []


def test_the_boot_script_names_the_microphones_card():
    """Card numbers change from boot to boot; on the Nano the microphone was card 1 and then card 2."""
    script = (REPO / "boot" / "start_aura.sh").read_text()
    assert "amixer -c Array " in script
    assert not re.search(r"amixer -c \d", script)
