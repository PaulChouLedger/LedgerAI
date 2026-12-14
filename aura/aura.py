#!/usr/bin/env python3
"""
Aura -- the app's entry point. It starts the parts and connects them.

The screen comes first (screen/: it draws her start while the models load),
then the boot (boot/orchestrator.py), which loads the models. When the boot
is complete the voice pipeline is started and she says her welcome.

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

# Ensure package imports resolve from this folder
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Qt needs a display. The systemd unit and the boot script set one; this is
# for a manual start over SSH, where none is set.
os.environ.setdefault("DISPLAY", ":0")

from core.bus import bus          # noqa: E402
from core.state import state      # noqa: E402
from core import config           # noqa: E402
from core.memlog import memlog  # noqa: E402


def _watch_the_microphone() -> None:
    """Send the microphone its settings whenever it comes back on USB.

    The boot and each start of the app send them too (boot/start_aura.sh).
    A return on USB is the one that happens while the app is already running.
    """
    import importlib.util
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "boot", "tune_xvf3800.py")
    try:
        spec = importlib.util.spec_from_file_location("tune_xvf3800", script)
        if spec is None or spec.loader is None:
            raise ImportError(script)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        threading.Thread(target=module.watch, name="mic-tune", daemon=True).start()
    except Exception as exc:
        print(f"[aura] The microphone's settings will not be sent when it comes back: {exc}")


def main() -> int:
    memlog("process start")

    # The loudspeaker's card is opened before anything else, and kept open:
    # it brings its loudness up over the first second after that, and her
    # first line is said as the screen appears, half a second from here.
    from speech.loudspeaker import loudspeaker
    loudspeaker.keep_awake()

    _watch_the_microphone()

    # 1. Load persisted settings
    state.load()
    print("[aura] settings loaded")

    # 2. The screen, from the start: it shows how far the boot has come.
    #    It hears what the parts do on the bus; nothing here tells it.
    from screen.screen import Screen        # before Qt is loaded: it sets what the board's driver needs
    from PySide6.QtCore import QMetaObject, Qt
    from PySide6.QtGui import QGuiApplication

    app = QGuiApplication(sys.argv[:1])
    # The log says how smoothly it was drawn. The first picture of her start
    # is kept where the session finds it at the next (boot/aura_session.sh):
    # in the account's own folder and not in data/, because it is nothing of
    # the user's, and no reset, update or deploy has to know of it.
    screen = Screen(logs=True, keeps=os.path.expanduser("~/.cache/aura/first_picture.png"))
    memlog.delta("screen shown")

    # What the screen asks for the moment the boot is complete (whether
    # there is a network) is answered from before then.
    from device.wifi import Wifi
    Wifi()

    # The lock, from before the boot: the model that tells voices apart is
    # loaded while the others are (boot/lock.py).
    lock = None
    if config.VOICE_ENROLLMENT_ENABLED:
        from boot.lock import Lock
        lock = Lock()

    # 3. Start boot orchestrator (runs on daemon thread)
    from boot.orchestrator import BootOrchestrator
    orchestrator = BootOrchestrator()
    orchestrator.start()

    # 4. When boot completes: start the voice pipeline and what goes with it.
    _voice_started = threading.Event()

    def _on_boot_complete(**_kw):
        """Fires on the orchestrator thread."""
        print("[aura] boot.complete received — starting normal mode")
        memlog.delta("boot.complete received")

        # Voice pipeline
        from speech.listener import Listener
        from speech.speaker import Speaker
        from speech.volume import Volume
        from llm.client import LLMClient

        llm_client = LLMClient()
        listener = Listener()
        speaker = Speaker()
        Volume()        # the loudspeaker at the level the settings keep
        from device.report import Reporter
        from device.update import Updater, mark_booted
        installed = mark_booted(config.WORKSPACE_ROOT)   # this start finished: the pack stays
        Reporter().start(installed=installed)   # reports, sent on the bot the puck already has; and that a pack was installed
        Updater().start()      # a pack, if a newer one is published

        # Wire: transcript → voice command or LLM → speaker
        from dialog.conversation import Conversation
        from dialog.shutdown import Shutdown
        conversation = Conversation(speaker, llm_client)
        Shutdown(speaker)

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

        # Start the upload page (HTTPS :8080, the code on the screen → data/input/ → the
        # ingest). It also shows what the ingest made of each document, takes
        # the user's name, and tells the screen's files page what it shows.
        # The voice app runs without it, so a failure here is reported and
        # start-up carries on.
        try:
            from device.upload import start as _start_upload
            from rag.index import listing
            _start_upload(lambda: listing(config.DATA_DIR), state)
        except Exception as exc:
            print(f"[aura] upload page NOT started: {exc}")

        # Store references for shutdown
        _on_boot_complete._listener = listener
        _on_boot_complete._speaker = speaker
        _voice_started.set()

        def _welcome(**_kw):
            # Play pre-synthesized welcome (rendered during boot, zero delay)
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
                    from boot.conversation_engine import WELCOME_ANYWAY
                    welcome_text = WELCOME_ANYWAY       # it says that she listens: it is the user's turn
                    welcome_wav = "/tmp/aura_welcome.wav"
                    print(f"[aura] Synthesizing welcome (fallback): \"{welcome_text}\"")
                    _synth_to_file(welcome_text, "warm", welcome_wav)
                    speaker.enqueue_wav(welcome_wav)
            # The welcome is a greeting: for the listener's five seconds after
            # it she hears a question with no wake phrase. The line while she
            # was still starting is already over, and is not this.
            conversation.the_welcome()

        # She starts locked when the user has the lock on: the welcome is
        # said when her owner's voice or the passcode has opened her, and
        # until then she says what opens her and answers nobody.
        if lock is not None and lock.start(speaker):
            bus.once("lock.opened", _welcome)
        else:
            _welcome()

    bus.once("boot.complete", _on_boot_complete)

    # 5. Graceful shutdown. It may be asked for from any thread; Qt is told
    #    to end on its own.
    def _quit(*_):
        if _voice_started.is_set():
            if hasattr(_on_boot_complete, "_household"):
                _on_boot_complete._household.stop()
            if hasattr(_on_boot_complete, "_listener"):
                _on_boot_complete._listener.stop()
            if hasattr(_on_boot_complete, "_speaker"):
                _on_boot_complete._speaker.stop()
        state.request_shutdown()
        QMetaObject.invokeMethod(app, "quit", Qt.ConnectionType.QueuedConnection)

    signal.signal(signal.SIGINT,  _quit)
    signal.signal(signal.SIGTERM, _quit)

    # 6. Told to shut down, and the seconds for calling it off are over
    #    (dialog/shutdown.py counts them and says what is said)
    def _on_shutdown_execute(**_kw):
        print("[aura] Powering off")
        _quit()
        import subprocess
        subprocess.Popen(["sudo", "systemctl", "poweroff"], close_fds=True)

    bus.on("shutdown.execute", _on_shutdown_execute)

    # 7. The board is to be started again: the ten seconds before a restart
    #    are over (dialog/shutdown.py), or another part that has counted
    #    seconds of its own says so
    def _on_restart_execute(**_kw):
        from dialog.shutdown import restart_the_board
        refused = restart_the_board()
        if refused:
            # A board without the sudo rule for it (setup/install_board.sh
            # --stage system): the app alone starts again, as it does for the
            # pucks' update (its unit has Restart=always).
            print(f"[aura] The board was NOT restarted: {refused}. The app ends, and its unit starts it again")
        else:
            print("[aura] The board is restarting")
        _quit()

    bus.on("restart.execute", _on_restart_execute)

    print("[aura] boot mode active — waiting for services")
    rc = app.exec()
    screen.close()
    memlog("shutdown")
    memlog.summary()
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
