#!/usr/bin/env python3
"""
Aura 2.0 -- Master entry point.

Boot-first startup: shows Falcon animation while models load,
optionally enrolls the user's voice, then crossfades to the normal GUI.

    cd aura && python3 aura.py
"""

from __future__ import annotations

import os
import signal
import sys
import threading
import warnings

# Suppress noisy deprecation warnings from dependencies
warnings.filterwarnings("ignore", message=".*pkg_resources is deprecated.*")
warnings.filterwarnings("ignore", message=".*LoRACompatibleLinear.*")
warnings.filterwarnings("ignore", category=FutureWarning, module="diffusers")

# Ensure package imports resolve from v8/
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Qt needs a display. The systemd unit and the boot script set one; this is
# for a manual start over SSH, where none is set.
os.environ.setdefault("DISPLAY", ":0")

from core.bus import bus          # noqa: E402
from core.state import state      # noqa: E402
from core import config           # noqa: E402
from core.memlog import memlog  # noqa: E402


def main() -> int:
    memlog("process start")

    # 1. Load persisted settings
    state.load()
    print("[aura] settings loaded")
    print(f"[aura] dock: {state.dock}")

    # 2. Qt application (create early so window can render during boot)
    from PyQt5.QtWidgets import QApplication
    from PyQt5.QtCore import Qt

    QApplication.setAttribute(Qt.AA_SynthesizeMouseForUnhandledTouchEvents, True)
    QApplication.setAttribute(Qt.AA_SynthesizeTouchForUnhandledMouseEvents, True)
    app = QApplication(sys.argv)
    memlog.delta("PyQt5 app created")

    # 3. GUI window in boot mode (falcon animation)
    from gui.window import AuraWindow
    window = AuraWindow(boot_mode=True)
    window.show()
    memlog.delta("GUI window shown")

    # The loudspeaker is kept awake from before the boot's first sound.
    from speech.loudspeaker import loudspeaker
    loudspeaker.keep_awake()

    # 4. Start boot orchestrator (runs on daemon thread)
    from boot.orchestrator import BootOrchestrator
    orchestrator = BootOrchestrator()
    orchestrator.start()

    # 5. When boot completes: discover complications, start voice pipeline,
    #    transition GUI to normal mode.
    #    Closures capture `window`, `app` etc.
    _voice_started = threading.Event()

    def _on_boot_complete(**_kw):
        """Fires on the orchestrator thread — kick work back to main."""
        print("[aura] boot.complete received — starting normal mode")
        memlog.delta("boot.complete received")

        # Discover & register all complications
        from gui.complications import registry
        registry.load()
        print(f"[aura] complications: {[c.name for c in registry.get_all()]}")

        # Voice pipeline
        from speech.listener import Listener
        from speech.speaker import Speaker
        from speech.volume import Volume
        from device.wifi import Wifi
        from llm.client import LLMClient

        llm_client = LLMClient()
        listener = Listener()
        speaker = Speaker()
        Volume()        # the loudspeaker at the level the settings keep
        Wifi()          # the networks, for the screen's Wi-Fi page
        from device.report import Reporter
        Reporter().start()     # a spoken report, sent on the bot the puck already has

        # Wire: transcript → voice command or LLM → speaker
        from dialog.conversation import Conversation
        from dialog.shutdown import Shutdown
        Conversation(speaker, llm_client)
        Shutdown(speaker)

        # Wire: speaking state → GUI
        bus.on("tts.started", lambda **_kw2: (setattr(window, "speaking", True), setattr(window, "thinking", False)))
        bus.on("tts.finished", lambda **_kw2: setattr(window, "speaking", False))
        bus.on("tts.amplitude", lambda level=0.0, **_kw2: setattr(window, "audio_amplitude", level))

        # Wire: listening + thinking states → GUI
        bus.on("listener.vad", lambda active=False, **kw: setattr(window, "listening", active))
        bus.on("llm.started", lambda **_kw2: setattr(window, "thinking", True))
        bus.on("llm.finished", lambda **_kw2: setattr(window, "thinking", False))

        # Start voice threads
        speaker.start()
        listener.start()
        print("[aura] voice pipeline started")
        memlog.delta("voice pipeline started")

        # Household engagement (speaker ID greetings, new-voice enrollment),
        # switched in core/config.py. The reference is stored only when it
        # starts, so _quit() stops it only if it is running.
        if config.HOUSEHOLD_SERVICE_ENABLED:
            from dialog.household import HouseholdEngagement
            _enrollment = getattr(orchestrator, '_enrollment', None)
            if _enrollment is None:
                # Fallback: create enrollment instance
                from boot.enrollment import VoiceEnrollment
                _enrollment = VoiceEnrollment()
            household = HouseholdEngagement(speaker, llm_client, _enrollment)
            household.start()
            _on_boot_complete._household = household

        print(f"[aura] household service: {'on' if config.HOUSEHOLD_SERVICE_ENABLED else 'off'}")

        # Start the upload page (HTTPS :8080, password → data/input/ → the
        # ingest). It also shows what the ingest made of each document, and
        # takes the user's name.
        # The voice app runs without it, so a failure here is reported and
        # start-up carries on.
        try:
            from device.upload import start as _start_upload
            from rag.index import listing
            _start_upload(lambda: listing(config.DATA_DIR), state)
        except Exception as exc:
            print(f"[aura] upload page NOT started: {exc}")

        # Start system monitor (hardware metrics → bus events for GUI)
        from device.system_monitor import SystemMonitor
        sysmon = SystemMonitor()
        sysmon.start()

        # Auto-start BLE so AuraConnect can discover puck without manual tap
        try:
            from gui.auraconnect_page import start_ble
            start_ble()
            print("[aura] BLE auto-started (AuraConnect discoverable)")
        except Exception as exc:
            print(f"[aura] BLE auto-start failed: {exc}")

        # Store references for shutdown
        _on_boot_complete._listener = listener
        _on_boot_complete._speaker = speaker
        _on_boot_complete._sysmon = sysmon
        _voice_started.set()

        # Begin GUI crossfade from boot → normal
        window.transition_to_normal()

        # Welcome greeting + optional tour for first-time users
        is_first = orchestrator._enrolled_this_boot

        # 1. Play pre-synthesized welcome (rendered during boot, zero delay)
        welcome_wav = orchestrator._welcome_wav
        if welcome_wav and os.path.isfile(welcome_wav):
            print(f"[aura] Playing pre-synthesized welcome: {welcome_wav}")
            speaker.enqueue_wav(welcome_wav)
        else:
            # Orchestrator's pre-bake didn't land. Try the random voiceline
            # pool first (no LLM, no synth -- just pick a WAV) before
            # falling back to having the voice make it now.
            name = state.active_user_name or "friend"
            played = False
            if not is_first:
                try:
                    from speech.voicelines import random_voiceline
                    cat = ("welcome_returning" if name not in ("User", "friend")
                           else "welcome_guest")
                    picked = random_voiceline(cat)
                    if picked:
                        wav, text, _style = picked
                        print(f"[aura] Pre-baked welcome [{cat}]: \"{text}\"")
                        speaker.enqueue_wav(wav)
                        played = True
                except Exception as e:
                    print(f"[aura] voiceline lookup failed: {e}")
            if not played:
                from speech.speaker import _synth_to_file
                if is_first:
                    welcome_text = f"Welcome to AuraVision, {name}. I'm so glad you're here."
                else:
                    welcome_text = "Hey. I'm Aura. What's on your mind?"
                welcome_wav = "/tmp/aura_welcome.wav"
                print(f"[aura] Synthesizing welcome (fallback): \"{welcome_text}\"")
                _synth_to_file(welcome_text, "warm", welcome_wav)
                speaker.enqueue_wav(welcome_wav)

        # 2. Tour of complications — only on first boot
        #    Each tour line can highlight a specific complication on the dial
        if is_first:
            def _play_tour():
                """Play tour WAVs with complication highlights (runs on speaker thread)."""
                import time as _time
                for i, line in enumerate(BootOrchestrator.TOUR_LINES):
                    highlight = line[2] if len(line) > 2 else None
                    # Highlight the complication being described
                    bus.emit("tour.highlight", comp_name=highlight)
                    if BootOrchestrator.tour_wavs_ready():
                        speaker.enqueue_wav(BootOrchestrator.tour_wav_path(i))
                    else:
                        speaker.enqueue(line[0])
                    # Wait for the WAV to start playing
                    _time.sleep(0.5)
                    # Wait until it has been said
                    while speaker.is_playing():
                        _time.sleep(0.2)
                    _time.sleep(0.6)  # brief pause between tour steps
                # Clear highlight after tour
                bus.emit("tour.highlight", comp_name=None)

            print("[aura] Starting complication tour (first boot)")
            threading.Thread(target=_play_tour, daemon=True, name="tour").start()
        else:
            print("[aura] Returning user — skipping tour")

    bus.once("boot.complete", _on_boot_complete)

    # 6. Graceful shutdown
    def _quit(*_):
        if _voice_started.is_set():
            if hasattr(_on_boot_complete, "_household"):
                _on_boot_complete._household.stop()
            if hasattr(_on_boot_complete, "_listener"):
                _on_boot_complete._listener.stop()
            if hasattr(_on_boot_complete, "_speaker"):
                _on_boot_complete._speaker.stop()
        state.request_shutdown()
        app.quit()

    signal.signal(signal.SIGINT,  _quit)
    signal.signal(signal.SIGTERM, _quit)

    # 7. Told to shut down, and the seconds for calling it off are over
    #    (dialog/shutdown.py counts them and says what is said)
    def _on_shutdown_execute(**_kw):
        print("[aura] Powering off")
        _quit()
        import subprocess
        subprocess.Popen(["sudo", "systemctl", "poweroff"], close_fds=True)

    bus.on("shutdown.execute", _on_shutdown_execute)

    # 8. Asleep (dialog/conversation.py keeps whether she is): the screen
    #    is dark, the microphone listens on
    bus.on("sleep.begin", lambda **_kw: window.enter_sleep())
    bus.on("sleep.wake", lambda **_kw: window.exit_sleep())

    print("[aura] boot mode active — waiting for services")
    rc = app.exec_()
    memlog("shutdown")
    memlog.summary()
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
