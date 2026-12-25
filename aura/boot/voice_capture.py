"""
boot.voice_capture -- Lightweight mic capture for the boot phase.

Reads the XVF3800 through ALSA (speech/alsa_mic.py; 2ch, 16kHz, int16).
Uses Silero VAD to detect speech boundaries. Returns raw numpy arrays --
does NOT call Whisper.

Reuses speech.listener._get_vad() (same lazy-init singleton).
"""

from __future__ import annotations

import os
import shutil
import subprocess
import time
import threading
import wave
from typing import Optional

import numpy as np

from core.config import (
    SAMPLE_RATE,
    BOOT_CAPTURE_MAX_S,
    BOOT_CAPTURE_SILENCE_S,
    BOOT_CAPTURE_TIMEOUT_S,
    BOOT_MIC_TIMEOUT_S,
)


def _give(aplay: subprocess.Popen, sound: bytes) -> None:
    """Give aplay all of a prompt's sound and tell it there is no more.
    On a thread of its own: aplay takes the sound as it plays it."""
    try:
        aplay.stdin.write(sound)
    except (OSError, ValueError):
        pass                                    # aplay has ended: the prompt was stopped, or it failed
    finally:
        try:
            aplay.stdin.close()
        except OSError:
            pass


# What is quieter than this, of full scale, is not her voice: the quiet the
# voice leaves at the end of a line (speaker.py's END_SILENCE_S and its own).
VOICE_ENDS_BELOW = 0.01

# How long after a line's last sound was due the boot goes on (wait_until_said).
AFTER_HER_LAST_SOUND_S = 0.15


def _last_sound_at(samples: np.ndarray, channels: int, rate: int) -> Optional[float]:
    """Seconds into a line at which its last sound ends; None when it has none."""
    loud = np.flatnonzero(np.abs(samples) > VOICE_ENDS_BELOW * 32767)
    if loud.size == 0:
        return None
    return (loud[-1] // channels + 1) / rate


class BootMic:
    """Boot-time mic interface: wait for hardware, capture utterances, play prompts."""

    def __init__(self) -> None:
        self._stream = None
        self._alsa_device: Optional[str] = None  # set by wait_for_mic()
        self._play_proc: Optional[subprocess.Popen] = None
        self._said_by: Optional[float] = None     # when the line's last sound is due (monotonic)

    # ------------------------------------------------------------------
    # Mic availability
    # ------------------------------------------------------------------

    def wait_for_mic(self, timeout: float = BOOT_MIC_TIMEOUT_S) -> bool:
        """Block until the XVF3800 USB device appears in ALSA.

        Also pre-loads the Silero VAD model so the first capture_utterance()
        call doesn't stall while the model initialises.

        Returns True if found, False on timeout.
        """
        from speech.listener import _find_alsa_card
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            alsa_dev = _find_alsa_card("Array", max_retries=1)
            if alsa_dev is not None:
                self._alsa_device = alsa_dev
                print(f"[boot_mic] XVF3800 found: {alsa_dev}")
                # Pre-load VAD so first capture doesn't stall
                from speech.listener import _get_vad
                _get_vad()
                return True
            time.sleep(2.0)
        print("[boot_mic] XVF3800 not found within timeout")
        return False

    def _open_stream(self):
        """Open ALSA capture on the ReSpeaker (lazy, reusable).

        Uses alsaaudio directly — PortAudio/sounddevice cannot see the
        ReSpeaker as an input device on Jetson.
        """
        if self._stream is not None:
            return True

        from speech.alsa_mic import AlsaMic

        device = getattr(self, '_alsa_device', None)
        if device is None:
            from speech.listener import _find_alsa_card
            device = _find_alsa_card("Array", max_retries=3) or "hw:1,0"

        for attempt in range(5):
            try:
                self._stream = AlsaMic(
                    device=device,
                    rate=SAMPLE_RATE,
                    period_size=int(SAMPLE_RATE * 0.032),
                )
                print(f"[boot_mic] Stream opened (device={device})")
                return True
            except Exception as e:
                print(f"[boot_mic] Cannot open stream (attempt {attempt+1}/5): {e}")
                self._stream = None
                if attempt < 4:
                    time.sleep(1.0 * (attempt + 1))

        return False

    def close(self):
        """Release the mic stream."""
        if self._stream is not None:
            try:
                self._stream.close()
            except Exception:
                pass
            self._stream = None
            # Give ALSA time to fully release the hardware handle
            time.sleep(0.3)

    # ------------------------------------------------------------------
    # Echo drain
    # ------------------------------------------------------------------

    def drain_echo(self, duration_s: float = 1.5) -> None:
        """Read and discard mic frames to flush speaker echo from the buffer.

        Call this after playing a prompt/TTS and before capture_utterance()
        to prevent Aura's own speech from triggering VAD.
        """
        if not self._open_stream():
            return
        frame_size = int(SAMPLE_RATE * 0.032)
        deadline = time.monotonic() + duration_s
        frames_drained = 0
        while time.monotonic() < deadline:
            try:
                self._stream.read(frame_size)
                frames_drained += 1
            except Exception:
                time.sleep(0.01)
        print(f"[boot_mic] Drained {frames_drained} echo frames ({duration_s:.1f}s)")

    # ------------------------------------------------------------------
    # Capture
    # ------------------------------------------------------------------

    def capture_utterance(
        self,
        max_duration: float = BOOT_CAPTURE_MAX_S,
        silence_timeout: float = BOOT_CAPTURE_SILENCE_S,
        wait_timeout: float = BOOT_CAPTURE_TIMEOUT_S,
    ) -> Optional[np.ndarray]:
        """VAD-gated capture. Returns float32 mono array, or None on timeout.

        1. Waits up to *wait_timeout* for speech to start (VAD > threshold).
        2. Records up to *max_duration* seconds.
        3. Ends on *silence_timeout* seconds of silence.
        """
        if not self._open_stream():
            return None

        import torch
        from speech.listener import _get_vad

        vad = _get_vad()
        frame_size = int(SAMPLE_RATE * 0.032)
        vad_start_thresh = 0.30       # raised from 0.06 — rejects echo/reverb residue
        vad_silence_thresh = 0.04
        mic_channel = 0
        # Echo rejection: compare ch0 (AEC-processed) vs ch1 (raw).
        # Speaker echo: both channels roughly equal (ratio ~0.8-1.0)
        # Real human nearby: ch0 stronger than ch1 (beamforming gain, ratio >1.1)
        echo_ratio_min = 0.9          # ch0/ch1 must exceed this to count as real speech
        echo_rms_min = 0.003          # minimum ch0 RMS to consider (below = silence/noise)
        echo_reject_count = 0         # consecutive frames rejected as echo

        # Phase 1: wait for speech onset
        print(f"[boot_mic] Listening for speech (timeout={wait_timeout:.1f}s, "
              f"vad_thresh={vad_start_thresh}, echo_ratio_min={echo_ratio_min})...")
        deadline = time.monotonic() + wait_timeout
        frame_count = 0
        unread = 0
        while time.monotonic() < deadline:
            try:
                data, _ = self._stream.read(frame_size)
                unread = 0
            except Exception as error:
                # A microphone that was pulled out answers nothing from then
                # on. The stream is given up, so the next capture looks for
                # the microphone again; the voice lock waits here for hours.
                unread += 1
                if unread == 100:
                    print(f"[boot_mic] The microphone stopped answering ({error}); it is opened again at the next capture")
                    self.close()
                    self._alsa_device = None
                    vad.reset_states()
                    time.sleep(2.0)
                    return None
                time.sleep(0.01)
                continue

            if data.ndim > 1:
                mono = data[:, mic_channel].astype(np.float32) / 32768.0
                ch1 = data[:, 1].astype(np.float32) / 32768.0
            else:
                mono = data.astype(np.float32) / 32768.0
                ch1 = mono

            rms = float(np.sqrt(np.mean(mono * mono)))
            rms1 = float(np.sqrt(np.mean(ch1 * ch1)))
            ratio = rms / max(rms1, 0.0001)
            tensor = torch.from_numpy(mono)
            prob = float(vad(tensor, SAMPLE_RATE).detach())
            frame_count += 1
            # Log every half minute (31 frames a second, at 32 ms each): the
            # voice lock listens here for as long as nobody is in the room.
            if frame_count % 930 == 0:
                print(f"[boot_mic] waiting: rms={rms:.4f}  vad={prob:.3f}  "
                      f"ratio={ratio:.2f}  (need vad>={vad_start_thresh} ratio>={echo_ratio_min})")
            if prob >= vad_start_thresh:
                # Echo rejection: if ch0/ch1 ratio is too low or RMS too faint, it's echo
                if rms < echo_rms_min:
                    echo_reject_count += 1
                    if echo_reject_count % 10 == 1:
                        print(f"[boot_mic] Echo reject (low RMS): vad={prob:.3f} rms={rms:.4f}")
                    continue
                if ratio < echo_ratio_min:
                    echo_reject_count += 1
                    if echo_reject_count % 10 == 1:
                        print(f"[boot_mic] Echo reject (ratio): vad={prob:.3f} ratio={ratio:.2f} rms={rms:.4f}")
                    continue
                print(f"[boot_mic] Speech detected! vad={prob:.3f} rms={rms:.4f} ratio={ratio:.2f}"
                      + (f" (rejected {echo_reject_count} echo frames)" if echo_reject_count else ""))
                break
        else:
            # Timed out waiting for speech
            print(f"[boot_mic] Timed out waiting for speech after {wait_timeout:.1f}s")
            vad.reset_states()
            return None

        # Phase 2: record until silence or max_duration
        buffer = []
        rec_deadline = time.monotonic() + max_duration
        silence_start: Optional[float] = None

        # Include the triggering frame
        if data.ndim > 1:
            mono_full = data[:, mic_channel].astype(np.float32) / 32768.0
        else:
            mono_full = data.astype(np.float32) / 32768.0
        buffer.append(mono_full)

        while time.monotonic() < rec_deadline:
            try:
                data2, _ = self._stream.read(frame_size)
            except Exception:
                break

            if data2.ndim > 1:
                mono2 = data2[:, mic_channel].astype(np.float32) / 32768.0
            else:
                mono2 = data2.astype(np.float32) / 32768.0

            buffer.append(mono2)

            tensor2 = torch.from_numpy(mono2)
            prob2 = float(vad(tensor2, SAMPLE_RATE).detach())

            if prob2 < vad_silence_thresh:
                if silence_start is None:
                    silence_start = time.monotonic()
                elif (time.monotonic() - silence_start) >= silence_timeout:
                    break
            else:
                silence_start = None

        vad.reset_states()

        if not buffer:
            print("[boot_mic] No audio frames captured")
            return None

        audio = np.concatenate(buffer)
        duration = len(audio) / SAMPLE_RATE
        rms = float(np.sqrt(np.mean(audio * audio)))
        peak = float(np.max(np.abs(audio)))

        if len(audio) < 2000:  # ~125ms, too short
            print(f"[boot_mic] Capture too short: {duration:.2f}s ({len(audio)} samples)")
            return None

        print(f"[boot_mic] Captured {duration:.2f}s of audio  "
              f"rms={rms:.4f}  peak={peak:.4f}  samples={len(audio)}")

        # Save to /tmp for diagnostic playback
        try:
            import wave as _wave
            diag_path = f"/tmp/boot_capture_{int(time.time())}.wav"
            pcm16 = (np.clip(audio, -1.0, 1.0) * 32767).astype(np.int16)
            with _wave.open(diag_path, "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(SAMPLE_RATE)
                wf.writeframes(pcm16.tobytes())
            print(f"[boot_mic] Diagnostic WAV saved: {diag_path}")
        except Exception as e:
            print(f"[boot_mic] Could not save diagnostic WAV: {e}")

        return audio

    # ------------------------------------------------------------------
    # Prompt playback
    # ------------------------------------------------------------------

    def play_prompt(self, path: str) -> None:
        """Non-blocking audio playback (WAV or MP3) via direct ALSA, as
        loud as the user has set (speech/volume.py: the volume is in the
        samples, and it is the one that holds as the prompt begins).

        MP3s are decoded and turned down by ffmpeg and piped to aplay.
        WAVs are read and turned down here, and given to aplay.
        """
        from core.config import playback_device
        from speech.volume import gain
        if not os.path.isfile(path):
            print(f"[boot_mic] Prompt not found: {path}")
            return

        # Kill any currently playing prompt
        self.stop_prompt()
        self._said_by = None

        is_mp3 = path.lower().endswith(".mp3")

        try:
            if is_mp3 and shutil.which("ffmpeg"):
                # Decode MP3 → raw PCM, pipe to aplay
                ff = subprocess.Popen(
                    ["ffmpeg", "-i", path, "-loglevel", "quiet",
                     "-af", f"volume={gain():.4f}",
                     "-f", "s16le", "-acodec", "pcm_s16le",
                     "-ac", "2", "-ar", "48000", "-"],
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                )
                self._play_proc = subprocess.Popen(
                    ["aplay", "-D", playback_device(),
                     "-f", "S16_LE", "-c", "2", "-r", "48000", "-q"],
                    stdin=ff.stdout,
                    stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                )
                ff.stdout.close()
            else:
                with wave.open(path) as file:
                    rate, channels = file.getframerate(), file.getnchannels()
                    if file.getsampwidth() != 2:
                        raise ValueError(f"its samples are {8 * file.getsampwidth()}-bit, not 16-bit")
                    samples = np.frombuffer(file.readframes(file.getnframes()), dtype="<i2")
                turned_down = np.rint(samples * gain()).astype("<i2").tobytes()
                self._play_proc = subprocess.Popen(
                    ["aplay", "-D", playback_device(),
                     "-f", "S16_LE", "-c", str(channels), "-r", str(rate), "-q"],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                )
                threading.Thread(target=_give, args=(self._play_proc, turned_down),
                                 daemon=True, name="boot-prompt").start()
                ends = _last_sound_at(samples, channels, rate)
                if ends is not None:
                    self._said_by = time.monotonic() + ends
        except Exception as e:
            print(f"[boot_mic] Playback error: {e}")
            self._play_proc = None

    def wait_for_prompt(self, timeout: float = 15.0) -> None:
        """Block until the current prompt finishes playing."""
        if self._play_proc is None:
            return
        try:
            self._play_proc.wait(timeout=timeout)
            rc = self._play_proc.returncode
            if rc != 0:
                stderr = ""
                try:
                    stderr = self._play_proc.stderr.read().decode(errors="replace").strip()
                except Exception:
                    pass
                print(f"[boot_mic] Prompt player exited with code {rc}"
                      + (f": {stderr[:200]}" if stderr else ""))
        except subprocess.TimeoutExpired:
            self.stop_prompt()

    def wait_until_said(self, timeout: float = 15.0) -> None:
        """Block until the current prompt's last sound has been played.

        What follows a line (the boot's music) need not wait for the quiet
        at its end, nor for aplay to drain and end: on the Orin NX the music
        began 2.1 s after her last word so (25 December). The player is left
        to end by itself. A prompt whose end is not known (an MP3) is waited
        for to its end.
        """
        said_by = self._said_by
        if said_by is None:
            self.wait_for_prompt(timeout=timeout)
            return
        until = min(said_by + AFTER_HER_LAST_SOUND_S, time.monotonic() + timeout)
        while time.monotonic() < until:
            proc = self._play_proc
            if proc is None or proc.poll() is not None:
                self.wait_for_prompt(timeout=timeout)       # it has ended: says so if it failed
                break
            time.sleep(0.02)

    def stop_prompt(self) -> None:
        """Kill any running playback."""
        if self._play_proc is not None:
            try:
                if self._play_proc.poll() is None:
                    self._play_proc.terminate()
            except Exception:
                pass
            self._play_proc = None
