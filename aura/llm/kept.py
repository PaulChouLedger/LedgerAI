"""
llm.kept -- Says on the bus what she keeps of what the user told her of
himself, and does what the screen's Memory page asks.

    listens: "told.look"                 what is kept, and is the keeping on
             "told.forget"   id          that thing is to be forgotten (the
                                         number it was listed with)
             "told.forget_all"           everything is
             "told.keep"     on=bool     she is to keep what she is told, or
                                         no longer
    emits:   "told.listed"   on, sections    after each of the four, when
                                         what is kept changes by itself (a
                                         thing kept when a conversation has
                                         ended, one forgotten by voice), and
                                         once when this starts: the setting,
                                         and every section in the store's
                                         order, each {key, name, things}, a
                                         thing {id, said, when, limit}

The page (aura/screen/MemoryPage.qml; Aura UI's) was built to these words
against a stand-in, tools/ui/told_stand_in.py, and this is that stand-in's
part in the app: the store is llm/told.py, the setting a field of
core/state.py.

The face shows a thing as forgotten, and the switch as moved, only when
"told.listed" says so: it is the only answer there is, and after six
seconds without it the page says that the thing was not forgotten. So it is
said after everything that is asked, done or not.

Whatever hears the screen is run on Qt's thread and has to return at once:
what is asked is put in a queue here, and one thread of this module's own
carries it out and answers. The model is never asked.

It is said once when this starts, unasked: the screen asks when she has
started ("boot.complete"), and aura.py makes the client, and with it this,
as it hears the same word, after the screen has asked.

The screen has no page while she is locked, so nothing is asked then.

Nothing is written to the log but what was asked for and how many things
there are: never his words.
"""

from __future__ import annotations

import queue
import threading
from typing import Callable, Optional

import llm.told as told_of
from core.bus import bus as the_bus

ASKED = ("told.look", "told.forget", "told.forget_all", "told.keep")


class Kept:
    """On the bus for the store. `keeper` is the client's (llm/keeps.py):
    told to forget everything, what waits there to be kept goes too, and
    so do the conversations that were put away (`talk`)."""

    def __init__(self, bus=None, told: Optional[told_of.Told] = None, keeper=None, talk=None) -> None:
        self._bus = bus if bus is not None else the_bus
        self._told = told
        self.keeper = keeper
        self.talk = talk        # forgets every conversation that was put away (llm/engine.py, `forget_said`)
        self._jobs: queue.Queue = queue.Queue()
        self._heard = {"told.look": self._look, "told.forget": self._forget, "told.forget_all": self._forget_all,
                       "told.keep": self._keep}
        for event, hears in self._heard.items():
            self._bus.on(event, hears)
        self.told.on_change = self._on_change
        self._thread = threading.Thread(target=self._run, daemon=True, name="kept")
        self._thread.start()
        self._jobs.put(lambda: None)        # what is kept, said once as this starts

    @property
    def told(self) -> told_of.Told:
        return self._told if self._told is not None else told_of.told

    def close(self) -> None:
        for event, hears in self._heard.items():
            self._bus.off(event, hears)
        if self.told.on_change == self._on_change:
            self.told.on_change = None
        self._jobs.put(None)

    def listed(self) -> dict:
        """What "told.listed" says."""
        return {"on": told_of.is_on(), "sections": self.told.listed()}

    # ----- What the screen asks: each returns at once -----

    def _look(self, **_kw) -> None:
        self._jobs.put(lambda: None)

    def _forget(self, id=None, **_kw) -> None:      # noqa: A002 (the word the bus has for it)
        def forget() -> None:
            try:
                number = int(id)
            except (TypeError, ValueError):
                print("[told] The screen asked to forget a thing without its number: nothing is forgotten")
                return
            if self.told.forget(number) is None:
                print("[told] The screen asked to forget a thing that is not kept: nothing is forgotten")
        self._jobs.put(forget)

    def _forget_all(self, **_kw) -> None:
        def forget_all() -> None:
            waiting = self.keeper.forget_all() if self.keeper is not None else 0
            self.told.forget_all()
            said = self.talk() if self.talk is not None else 0
            if said:
                print(f"[told] {said} exchange(s) of earlier conversations are forgotten too")
            if waiting:
                print(f"[told] {waiting} thing(s) said in the conversation that is going on will not be kept either")
        self._jobs.put(forget_all)

    def _keep(self, on=True, **_kw) -> None:
        def keep() -> None:
            told_of.keep(on)
            print("[told] The keeping was switched " + ("on" if on else "off: nothing more is kept, and what is kept is still used")
                  + ", at the screen")
        self._jobs.put(keep)

    # ----- What is kept changed by itself -----

    def _on_change(self) -> None:
        # What this thread itself changed, it says when it has done it.
        if threading.current_thread() is not self._thread:
            self._jobs.put(lambda: None)

    # ----- The one thread that does it -----

    def _run(self) -> None:
        while True:
            job: Optional[Callable[[], None]] = self._jobs.get()
            if job is None:
                return
            try:
                job()
            except Exception as error:      # the disk; said by its kind, which has nothing of his in it
                print(f"[told] What the screen asked could not be done: {type(error).__name__}")
            try:
                self._bus.emit("told.listed", **self.listed())
            except Exception as error:
                print(f"[told] What is kept could not be said to the screen: {type(error).__name__}")


_one: Optional[Kept] = None
_making = threading.Lock()


def start(keeper=None, talk=None) -> Kept:
    """The one of the process, made at the first call. A client that is made anew (the simulation
    makes one a conversation) brings its keeper, and nothing else is made again. `talk` forgets
    every conversation that was put away."""
    global _one
    with _making:
        if _one is None:
            _one = Kept(keeper=keeper, talk=talk)
        else:
            _one.keeper, _one.talk = keeper, talk if talk is not None else _one.talk
        return _one
