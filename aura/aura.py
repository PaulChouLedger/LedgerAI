#!/usr/bin/env python3
"""
Aura -- the app's entry point. It starts the parts and connects them.

The screen comes first (screen/: it draws her start while the models load),
then the boot (boot/orchestrator.py), which loads the models. When the boot
is complete the voice pipeline is started; she says her welcome then, or
when the first setup on the screen is gone through.

    cd aura && python3 aura.py
"""

from __future__ import annotations

import faulthandler
import os
import signal
import sys
import threading
import warnings

# A process that is ended by a fault in a library (a segmentation fault, an abort) says nothing of itself:
# on 14 December the app ended so on the Orin NX, and its log had not a word of it. With this the log has
# what every thread was doing in Python at that moment, the one that fell first. Before anything else is
# imported, so that a fall while the libraries load is in it too. The process ends as it would have.
faulthandler.enable()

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
    from speech.chime import chime
    chime.start()           # a chime when the wake phrase is heard (speech/chime.py)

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

    # ... and so is what its Time zone page asks: which zone the board is in,
    # which there are, and the one that is tapped set (device/zone.py).
    from device.zone import Zone
    Zone()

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

    def _on_boot_complete(without=(), **_kw):
        """Fires on the orchestrator thread. `without` names the models she
        started without ("whisper", "llm"), which is none in a start as it
        should be: the boot waits for both (boot/orchestrator.py)."""
        print("[aura] boot.complete received — starting normal mode")
        memlog.delta("boot.complete received")

        # Voice pipeline
        from speech.listener import Listener
        from speech.speaker import Speaker
        from speech.volume import Volume
        from llm.client import LLMClient

        llm_client = LLMClient()
        # What is said after her answer with no wake phrase is answered only
        # in her owner's voice, once she has learned it: the lock says whose it is.
        listener = Listener(her_owner=lock)
        from speech.whisper_engine import whisper_engine
        from llm.library import names_of_documents
        whisper_engine.names_from(lambda most: names_of_documents(config.DATA_DIR, most))   # Whisper knows his documents' names
        speaker = Speaker()
        Volume()        # the loudspeaker at the level the settings keep
        from device.report import Reporter
        from device.update import Updater, mark_booted
        if without:
            # Not a start that finished: a pack that brought it is put back (setup/update_guard.sh),
            # and what is there besides (the screen, the Wi-Fi, the update, the report) is for putting it right.
            print(f"[aura] She started without {' and '.join(without)}: this start is not counted as a finished one")
        else:
            mark_booted(config.WORKSPACE_ROOT)      # this start finished; a new pack stays once it has also looked for the next
        Reporter().start()     # reports, sent on the bot the puck already has; and what became of a pack
        Updater(speaker=speaker).start()   # a pack, if a newer one is published; and the proof that this one can still look
        from llm.digest_writer import digester
        digester.start()       # the summary report, in his hours or when he asks for one (llm/digest_writer.py)

        # Wire: transcript → voice command or LLM → speaker
        from dialog.conversation import Conversation
        from dialog.shutdown import Shutdown
        conversation = Conversation(speaker, llm_client, her_owner=lock)
        from boot import summary
        conversation.greets_with_the_summary(summary)   # her greeting says a summary report is ready (boot/summary.py)
        Shutdown(speaker)
        # Spoken to while she cannot hear or cannot answer, she says which (boot/without.py).
        from boot.without import Without, said_of
        Without(speaker)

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
            from llm.library import listing
            _start_upload(lambda: listing(config.DATA_DIR), state, getattr(lock, "_passcode", None))
        except Exception as exc:
            print(f"[aura] upload page NOT started: {exc}")

        # Store references for shutdown
        _on_boot_complete._listener = listener
        _on_boot_complete._speaker = speaker
        _voice_started.set()

        def _welcome(**_kw):
            # The welcome the voice made during the boot (no wait for it now)
            welcome_wav = orchestrator._welcome_wav
            summary = getattr(orchestrator, "_welcome_summary", ())
            if welcome_wav and os.path.isfile(welcome_wav):
                print(f"[aura] Playing pre-synthesized welcome: {welcome_wav}")
                speaker.enqueue_wav(welcome_wav)
            elif without:
                print("[aura] The boot did not make the line that says what is wrong: the voice makes it now")
                speaker.enqueue(said_of(without))
            else:
                # The boot did not make it: the voice makes one now, a line
                # of the same lists, with the user's name when there is one.
                # No recording stands in for it.
                from boot.conversation_engine import write_greeting
                from boot.summary import summary_greeting
                print("[aura] The boot made no welcome: the voice makes one now")
                said, event, values = summary_greeting(True, state.active_user_name)
                if said:
                    summary = (event, values)
                    speaker.enqueue(said)
                else:
                    speaker.enqueue(write_greeting(name=state.active_user_name))
            # The welcome is a greeting: for the listener's five seconds after
            # it she hears a question with no wake phrase. The line while she
            # was still starting is already over, and is not this. What she
            # says of a start without a model is no greeting, and is not
            # replied to.
            if not without:
                conversation.the_welcome(summary)

        # She starts locked when the user has the lock on: the welcome is
        # said when her owner's voice or the passcode has opened her, and
        # until then she says what opens her and answers nobody.
        # The lock is started here, also on a new device: its page is how a
        # voice is learned in the first setup, and she is not locked then
        # (there is neither a voice nor a passcode yet).
        started_locked = lock is not None and lock.start(speaker)

        def _say_the_welcome(**_kw):
            if started_locked:
                bus.once("lock.opened", _welcome)
            else:
                _welcome()

        # The first setup is typed on the screen. She does not say the
        # welcome, and does not listen for a question, until it is gone
        # through: the room while a name is typed is not a question.
        if state.setup_done:
            _say_the_welcome()
        else:
            print("[aura] The first setup is on the screen: the welcome waits until it is done")
            bus.once("setup.done", _say_the_welcome)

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
