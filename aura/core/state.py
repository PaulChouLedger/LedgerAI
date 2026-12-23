"""
core.state -- Persisted application settings + runtime flags.

All mutations fire bus events so the GUI / voice pipeline react without
coupling.  Settings are saved to data/app_settings.json automatically.

Usage:
    from core.state import state
    name = state.active_user_name            # read
    state.active_user_name = "Elena Marsh"   # write  (auto-saves + emits "state.active_user_name")
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.bus import bus
from core.config import SETTINGS_FILE, DEFAULT_DOCK, MAX_DOCK_SLOTS, TTS_VOLUME


class _State:
    """Thread-safe settings singleton.  Property setters auto-persist + emit."""

    _FIELDS = {
        # field_name: default_value
        "wake_word_enabled":               True,
        "dock":                            None,       # None → use DEFAULT_DOCK
        # Boot / voice enrollment
        "active_user_id":                  None,
        "active_user_name":                None,
        "boot_enrollment_done":            False,
        "color_scheme":                    None,       # None → use DEFAULT_COLOR_SCHEME
        "volume":                          None,       # None → TTS_VOLUME
        "puck_name":                       None,       # the name in the address a computer types, "kitchen" of kitchen.local
        "face_turned":                     None,       # how far round the user turned the face, in degrees; None → 0
        "setup_done":                      False,      # the user has gone through the screen's first setup (the name, then Security)
        "telegram_handle":                 None,       # the Telegram handle typed for the first report; later reports go with it
        "asleep_after_min":                15,         # with nothing happening for this long she sleeps, and the lock locks her; the Security page sets it
        "keeps_what_she_is_told":          True,       # she keeps what the user tells her of himself (llm/told.py); the screen's Memory page switches it
        # The summary report (llm/digest.py): written in these hours, by the board's zone, when it is on.
        # Off on a new device, which has nothing to summarise; the upload page's Reports tab sets them.
        "digest_on":                       False,
        "digest_from":                     1,
        "digest_to":                       6,
    }

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._data: Dict[str, Any] = {}
        self._loaded = False            # load() has been called: the app has read the settings
        # Runtime-only (not persisted)
        self._shutdown = False
        self._restart_listener = False
        self._last_response_question = False

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def load(self) -> None:
        """Load from disk (or create default file)."""
        path = Path(SETTINGS_FILE)
        if path.exists():
            try:
                with open(path) as f:
                    disk = json.load(f)
                for k, default in self._FIELDS.items():
                    self._data[k] = disk.get(k, default)
            except Exception as exc:
                print(f"[state] load error: {exc}")
                self._apply_defaults()
        else:
            self._apply_defaults()
            self._save()
            print(f"[state] created default settings: {path}")
        self._loaded = True

    def _apply_defaults(self) -> None:
        for k, v in self._FIELDS.items():
            self._data.setdefault(k, v)

    def _save(self) -> None:
        path = Path(SETTINGS_FILE)
        path.parent.mkdir(parents=True, exist_ok=True)
        # Written beside the file and put in its place whole, so the file is
        # never half written, whoever reads it and whenever the power goes.
        being_written = path.with_name(path.name + ".new")
        with open(being_written, "w") as f:
            # Only persist non-None values
            out = {k: v for k, v in self._data.items() if v is not None}
            json.dump(out, f, indent=2)
        os.replace(being_written, path)

    # ------------------------------------------------------------------
    # Generic getter / setter (drives the property helpers below)
    # ------------------------------------------------------------------

    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            return self._data.get(key, default)

    def set(self, key: str, value: Any) -> None:
        with self._lock:
            old = self._data.get(key)
            self._data[key] = value
            self._save()
        if old != value:
            bus.emit(f"state.{key}", value=value, old=old)

    # ------------------------------------------------------------------
    # Typed properties  (IDE-friendly, validated)
    # ------------------------------------------------------------------

    @property
    def wake_word_enabled(self) -> bool:
        return bool(self.get("wake_word_enabled", True))

    @wake_word_enabled.setter
    def wake_word_enabled(self, v: bool) -> None:
        self.set("wake_word_enabled", bool(v))

    # ------------------------------------------------------------------
    # Boot / voice enrollment
    # ------------------------------------------------------------------

    @property
    def active_user_id(self) -> Optional[str]:
        return self.get("active_user_id")

    @active_user_id.setter
    def active_user_id(self, v: Optional[str]) -> None:
        self.set("active_user_id", v if v and v.strip() else None)

    @property
    def active_user_name(self) -> Optional[str]:
        return self.get("active_user_name")

    @active_user_name.setter
    def active_user_name(self, v: Optional[str]) -> None:
        self.set("active_user_name", v if v and v.strip() else None)

    @property
    def boot_enrollment_done(self) -> bool:
        return bool(self.get("boot_enrollment_done", False))

    @boot_enrollment_done.setter
    def boot_enrollment_done(self, v: bool) -> None:
        self.set("boot_enrollment_done", bool(v))

    # ------------------------------------------------------------------
    # How loud the loudspeaker is set, 0 to 100 (speech/volume.py sets it)
    # ------------------------------------------------------------------

    @property
    def volume(self) -> int:
        level = self.get("volume")
        return round(TTS_VOLUME * 100) if level is None else int(level)

    @volume.setter
    def volume(self, level: int) -> None:
        self.set("volume", max(0, min(100, int(level))))

    @property
    def puck_name(self) -> Optional[str]:
        return self.get("puck_name")

    @puck_name.setter
    def puck_name(self, name: Optional[str]) -> None:
        self.set("puck_name", name if name else None)

    # How far round the face on the screen is turned, in degrees clockwise,
    # 0 to 360 (screen/screen.py sets it when a finger has turned the face)
    @property
    def face_turned(self) -> float:
        try:
            return float(self.get("face_turned") or 0) % 360
        except (TypeError, ValueError):
            return 0.0

    @face_turned.setter
    def face_turned(self, degrees: float) -> None:
        self.set("face_turned", round(float(degrees) % 360, 1))

    # Whether the user has gone through the first setup on the screen: the
    # puck's name, then the Security page (screen/screen.py sets it)
    @property
    def setup_done(self) -> bool:
        return bool(self.get("setup_done"))

    @setup_done.setter
    def setup_done(self, done: bool) -> None:
        self.set("setup_done", bool(done))

    # The Telegram handle typed for the first report of a problem, without the
    # sign; later reports go with it (screen/screen.py sets it). A reset erases it.
    @property
    def telegram_handle(self) -> str:
        return self.get("telegram_handle") or ""

    @telegram_handle.setter
    def telegram_handle(self, handle: str) -> None:
        self.set("telegram_handle", handle if handle else None)

    # How long she stays open with nothing happening before she goes to sleep,
    # which locks her when the lock is on, in minutes (screen/screen.py sets
    # it from the Security page).
    @property
    def asleep_after_min(self) -> int:
        try:
            return max(1, int(self.get("asleep_after_min") or 15))
        except (TypeError, ValueError):
            return 15

    @asleep_after_min.setter
    def asleep_after_min(self, minutes: int) -> None:
        self.set("asleep_after_min", max(1, int(minutes)))

    # ------------------------------------------------------------------
    # Color scheme
    # ------------------------------------------------------------------

    @property
    def color_scheme(self) -> str:
        v = self.get("color_scheme")
        if v is None:
            from core.config import DEFAULT_COLOR_SCHEME
            return DEFAULT_COLOR_SCHEME
        return v

    @color_scheme.setter
    def color_scheme(self, v: str) -> None:
        from core.config import COLOR_SCHEMES
        if v in COLOR_SCHEMES:
            self.set("color_scheme", v)

    # ------------------------------------------------------------------
    # Dock  (the user's chosen perimeter complications)
    # ------------------------------------------------------------------

    @property
    def dock(self) -> List[str]:
        d = self.get("dock")
        if d is None:
            return list(DEFAULT_DOCK)
        return list(d)

    @dock.setter
    def dock(self, v: List[str]) -> None:
        self.set("dock", list(v)[:MAX_DOCK_SLOTS])

    def dock_add(self, name: str, slot: int | None = None) -> bool:
        """Add complication *name* to the dock.  Returns True if added."""
        d = self.dock
        if name in d:
            return False
        if len(d) >= MAX_DOCK_SLOTS:
            return False
        if slot is not None:
            d.insert(slot, name)
        else:
            d.append(name)
        self.dock = d
        return True

    def dock_remove(self, name: str) -> bool:
        """Remove *name* from dock.  Returns True if removed."""
        d = self.dock
        if name not in d:
            return False
        d.remove(name)
        self.dock = d
        return True

    def dock_swap(self, name: str, new_name: str) -> bool:
        """Replace *name* with *new_name* in-place."""
        d = self.dock
        if name not in d:
            return False
        idx = d.index(name)
        d[idx] = new_name
        self.dock = d
        return True

    # ------------------------------------------------------------------
    # Runtime-only flags (NOT persisted)
    # ------------------------------------------------------------------

    # Aura has something to say or is saying it. Set by the speaker, which
    # puts "tts.started" and "tts.finished" on the bus as it does.
    playing = False

    @property
    def shutdown_requested(self) -> bool:
        return self._shutdown

    def request_shutdown(self) -> None:
        self._shutdown = True
        bus.emit("shutdown")

    @property
    def restart_listener(self) -> bool:
        return self._restart_listener

    @restart_listener.setter
    def restart_listener(self, v: bool) -> None:
        self._restart_listener = v

    @property
    def last_response_question(self) -> bool:
        return self._last_response_question

    @last_response_question.setter
    def last_response_question(self, v: bool) -> None:
        self._last_response_question = v

    # ------------------------------------------------------------------
    # Household engagement — runtime only
    # ------------------------------------------------------------------

    @property
    def conversation_mode_until(self) -> float:
        return getattr(self, "_conversation_mode_until", 0.0)

    @conversation_mode_until.setter
    def conversation_mode_until(self, v: float) -> None:
        self._conversation_mode_until = v

    @property
    def active_household_user(self) -> Optional[str]:
        return getattr(self, "_active_household_user", None)

    @active_household_user.setter
    def active_household_user(self, v: Optional[str]) -> None:
        self._active_household_user = v


# Module-level singleton
state = _State()
