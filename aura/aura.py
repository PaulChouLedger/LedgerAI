#!/usr/bin/env python3
"""
Aura 2.0 -- Master entry point.

Boot-first startup: shows Falcon animation while containers load,
optionally enrolls the user's voice, then crossfades to the normal GUI.

    cd aura && python3 aura.py
"""

from __future__ import annotations

import os
import signal
import sys
import threading
import time
import warnings

# Suppress noisy deprecation warnings from dependencies
warnings.filterwarnings("ignore", message=".*pkg_resources is deprecated.*")
warnings.filterwarnings("ignore", message=".*LoRACompatibleLinear.*")
warnings.filterwarnings("ignore", category=FutureWarning, module="diffusers")

# Ensure package imports resolve from v8/
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

os.environ.setdefault("DISPLAY", ":0")

# --scheme CLI arg: set color scheme before config imports
import argparse as _argparse
_parser = _argparse.ArgumentParser(description="Aura Voice Assistant")
_parser.add_argument("--scheme", choices=["rafael", "ferrari", "rose_quartz"], default=None,
                     help="Color scheme (default: from env or 'rafael')")
_args, _ = _parser.parse_known_args()
if _args.scheme:
    os.environ["AURA_COLOR_SCHEME"] = _args.scheme

from core.bus import bus          # noqa: E402
from core.state import state      # noqa: E402
from core import config           # noqa: E402
from services.memlog import memlog  # noqa: E402


def main() -> int:
    memlog("process start")

    # 1. Load persisted settings
    state.load()
    print(f"[aura] settings loaded  (llm={state.llm_mode}, tts={state.tts_engine})")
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
        from voice.listener import Listener
        from voice.speaker import Speaker
        from voice.llm_client import LLMClient

        llm_client = LLMClient()
        listener = Listener()
        speaker = Speaker()

        # Wire: transcript → intent check → thinking filler + LLM → speaker
        from voice.intents import detect_intent

        # Track mute state so we can gate transcript processing.
        # The listener stops the mic stream when muted, but a frame captured
        # just before the toggle can still produce a transcript.  This flag
        # ensures we discard it.
        _muted = [False]  # mutable container for closure

        def _on_mute_for_transcript(muted: bool = False, **_kw):
            _muted[0] = muted

        bus.on("mute.toggled", _on_mute_for_transcript)

        def _on_transcript(text: str = "", **_kw2):
            if text:
                # ── Inviolable mute gate ──────────────────────────────
                # If muted, discard everything — no LLM, no TTS, nothing.
                if _muted[0]:
                    print(f"[aura] Ignoring transcript while muted: \"{text[:60]}\"")
                    return

                # ── Demo mode gate ───────────────────────────────────
                # During active demo stages, suppress the main conversation
                # LLM so it doesn't respond to ambient speech.
                if hasattr(_on_boot_complete, "_demo"):
                    _demo = _on_boot_complete._demo
                    _demo_stage = _demo.stage.name if _demo.stage else ""
                    if _demo_stage in ("ANALYZING", "BRIEFING", "FOLLOWUP"):
                        print(f"[aura] Demo active ({_demo_stage}), suppressing main LLM: \"{text[:60]}\"")
                        return

                # Reset conversation mode timer (keep wake-word bypass active
                # while a conversation is flowing)
                if time.time() < state.conversation_mode_until:
                    from core.config import HOUSEHOLD_CONVERSATION_MODE_S
                    state.conversation_mode_until = time.time() + HOUSEHOLD_CONVERSATION_MODE_S

                # If sleeping, any speech wakes up
                if window._sleeping:
                    print(f"[aura] Voice wake from sleep: \"{text}\"")
                    bus.emit("sleep.wake")
                    return

                # Check for local intents (shutdown, etc.) before LLM
                intent = detect_intent(text)
                if intent == "shutdown":
                    print(f"[aura] Shutdown intent detected: \"{text}\"")
                    speaker.enqueue("Initiating shutdown.")
                    bus.emit("shutdown.begin")
                    return
                if intent == "sleep":
                    print(f"[aura] Sleep intent detected: \"{text}\"")
                    speaker.enqueue("Going to sleep. Say my name when you need me.")
                    bus.emit("sleep.begin")
                    return
                if intent == "quiet":
                    print(f"[aura] Quiet intent detected: \"{text}\"")
                    speaker.enqueue("Got it, I'll keep quiet.")
                    return
                # Cancel any in-flight LLM request
                llm_client.abort()

                # Only interrupt speech if user said something substantial.
                # Short backchannel ("yeah", "mmhmm", "ok") shouldn't cut Aura off.
                _backchannel = len(text.split()) <= 2 and len(text) < 15
                if speaker.is_playing() and not _backchannel:
                    speaker.interrupt()
                    print(f"[aura] Interrupted speech for: \"{text[:60]}\"")
                elif speaker.is_playing() and _backchannel:
                    print(f"[aura] Backchannel during speech, not interrupting: \"{text}\"")
                    return  # Don't start a new LLM response for backchannel

                # Breath backchannel — longer for complex queries to mask LLM think time
                speaker.play_breath_backchannel(text)
                threading.Thread(
                    target=llm_client.stream_chat,
                    args=(text,),
                    daemon=True,
                    name="llm-stream",
                ).start()

        bus.on("transcript.ready", _on_transcript)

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
        # Farsight broadcast receiver (accepts TTS from hub)
        from services.broadcast_receiver import start as _start_broadcast
        _start_broadcast()
        listener.start()
        print("[aura] voice pipeline started")
        memlog.delta("voice pipeline started")

        # Start OTA update checker (switched in core/config.py)
        if config.OTA_UPDATER_ENABLED:
            try:
                from core.updater import updater
                updater.start()
            except Exception as exc:
                print(f"[aura] updater failed to start: {exc}", flush=True)
        else:
            print("[aura] update checker: off", flush=True)

        # Household engagement (speaker ID greetings, new-voice enrollment),
        # switched in core/config.py. The reference is stored only when it
        # starts, so _quit() stops it only if it is running.
        if config.HOUSEHOLD_SERVICE_ENABLED:
            from services.household import HouseholdEngagement
            _enrollment = getattr(orchestrator, '_enrollment', None)
            if _enrollment is None:
                # Fallback: create enrollment instance
                from boot.enrollment import VoiceEnrollment
                _enrollment = VoiceEnrollment()
            household = HouseholdEngagement(speaker, llm_client, _enrollment)
            household.start()
            _on_boot_complete._household = household

        print(f"[aura] household service: {'on' if config.HOUSEHOLD_SERVICE_ENABLED else 'off'}")

        # Start file upload server (HTTP :8080 → data/input/ → RAG)
        from services.upload import start as _start_upload
        _start_upload()

        # Start system monitor (hardware metrics → bus events for GUI)
        from services.system_monitor import SystemMonitor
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
            # falling back to live Piper synthesis.
            name = state.active_user_name or "friend"
            played = False
            if not is_first:
                try:
                    from voice.voicelines import random_voiceline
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
                from voice.speaker import _synth_to_file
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
                        speaker.enqueue(line[0], style=line[1])
                    # Wait for the WAV to start playing
                    _time.sleep(0.5)
                    # Wait for playback to finish (state.playing is True while aplay runs)
                    while state.playing or not speaker._wav_q.empty() or not speaker._sentence_q.empty():
                        _time.sleep(0.2)
                    _time.sleep(0.6)  # brief pause between tour steps
                # Clear highlight after tour
                bus.emit("tour.highlight", comp_name=None)

            print("[aura] Starting complication tour (first boot)")
            threading.Thread(target=_play_tour, daemon=True, name="tour").start()
        else:
            print("[aura] Returning user — skipping tour")

        # 3. Demo pipeline (healthcare executive demo)
        if os.environ.get("AURA_DEMO_MODE", "").lower() in ("1", "true", "yes"):
            from services.demo_pipeline import DemoPipeline
            demo = DemoPipeline(speaker, llm_client)
            demo.start()
            _on_boot_complete._demo = demo
            print("[aura] Demo pipeline launched")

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

    # 7. Voice-triggered shutdown (countdown completed without abort)
    def _on_shutdown_execute(**_kw):
        print("[aura] Shutdown countdown complete — powering off")
        _quit()
        # Give Qt a moment to tear down, then hard poweroff
        import subprocess
        subprocess.Popen(["sudo", "systemctl", "poweroff"], close_fds=True)

    def _on_shutdown_abort(**_kw):
        print("[aura] Shutdown aborted by user")
        if _voice_started.is_set() and hasattr(_on_boot_complete, "_speaker"):
            _on_boot_complete._speaker.interrupt()
            _on_boot_complete._speaker.enqueue("Shutdown cancelled.")

    _countdown_words = {
        10: "ten", 9: "nine", 8: "eight", 7: "seven", 6: "six",
        5: "five", 4: "four", 3: "three", 2: "two", 1: "one",
        0: "Goodbye.",
    }

    def _on_shutdown_tick(secs_left: int = 0, **_kw):
        if not _voice_started.is_set():
            return
        if not hasattr(_on_boot_complete, "_speaker"):
            return
        spk = _on_boot_complete._speaker
        word = _countdown_words.get(secs_left)
        if word:
            spk.enqueue(word)

    bus.on("shutdown.execute", _on_shutdown_execute)
    bus.on("shutdown.abort", _on_shutdown_abort)
    bus.on("shutdown.tick", _on_shutdown_tick)

    # 8. Sleep mode (screen off, mic stays alive for wake word)
    def _on_sleep_begin(**_kw):
        print("[aura] Entering sleep mode")
        window.enter_sleep()

    def _on_sleep_wake(**_kw):
        print("[aura] Waking from sleep")
        window.exit_sleep()
        if _voice_started.is_set() and hasattr(_on_boot_complete, "_speaker"):
            _on_boot_complete._speaker.enqueue("Good morning. I'm here.")

    bus.on("sleep.begin", _on_sleep_begin)
    bus.on("sleep.wake", _on_sleep_wake)

    print("[aura] boot mode active — waiting for services")
    rc = app.exec_()
    memlog("shutdown")
    memlog.summary()
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
