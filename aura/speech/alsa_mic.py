"""
speech.alsa_mic -- Direct ALSA mic capture for the ReSpeaker XVF3800.

PortAudio/sounddevice cannot see the ReSpeaker as an input device on Jetson,
so we use alsaaudio to talk to ALSA directly.  This module provides a thin
wrapper with the .read() interface listener.py and boot/voice_capture.py use.
"""

from __future__ import annotations

import numpy as np

# ReSpeaker XVF3800 on Jetson: 2 channels over USB, 16kHz, S16_LE.
# Channel 0 = beamformed output (the one we want).
_CHANNELS = 2
_FORMAT_BYTES = 2  # S16_LE

# How much unread audio the card is asked to keep. The app's threads take
# turns, and a busy moment in any of them (speech being made, a program being
# started) can keep the listener from reading for a tenth of a second or two.
# ALSA's default of four periods is 128 ms; whatever was not read by then was
# lost, in the middle of a question. With a second it is read late instead.
BUFFER_S = 1.0


class AlsaMic:
    """ALSA PCM capture handle for the ReSpeaker."""

    def __init__(self, device: str, rate: int = 16000, period_size: int = 512):
        import alsaaudio

        self._pcm = alsaaudio.PCM(
            type=alsaaudio.PCM_CAPTURE,
            mode=alsaaudio.PCM_NORMAL,
            device=device,
            channels=_CHANNELS,
            rate=rate,
            format=alsaaudio.PCM_FORMAT_S16_LE,
            periodsize=period_size,
            periods=round(BUFFER_S * rate / period_size),
        )
        self._channels = _CHANNELS
        # The card may give less than was asked for; this says what it gave.
        kept_s = self._pcm.info()["buffer_size"] / rate
        print(f"[alsa_mic] Opened {device} ({_CHANNELS}ch, {rate}Hz, period={period_size}, "
              f"keeps {kept_s:.2f} s of unread audio)")

    def read(self, frame_count: int) -> tuple[np.ndarray, bool]:
        """Read exactly frame_count frames, return (data, overflowed).

        Returns a (frame_count, channels) int16 ndarray — same shape as
        sounddevice.  Always returns the exact requested size (zero-pads
        if ALSA returns short) so downstream VAD never gets a short chunk.
        `overflowed` is True when the card had to throw unread audio away
        since the last read: the app read too late.
        """
        # alsaaudio.read() returns (length, bytes)
        n_bytes_needed = frame_count * self._channels * _FORMAT_BYTES
        chunks = []
        collected = 0
        overflowed = False

        _empty_reads = 0
        while collected < n_bytes_needed:
            length, data = self._pcm.read()
            if length < 0:
                # Overrun — keep going, flag it
                overflowed = True
                _empty_reads = 0
                continue
            if length > 0 and data:
                chunks.append(data)
                collected += len(data)
                _empty_reads = 0
            else:
                # ALSA returned no data — can happen after device state change.
                # Bail after too many consecutive empties to prevent infinite spin.
                _empty_reads += 1
                if _empty_reads > 50:
                    overflowed = True
                    break

        if not chunks:
            return np.zeros((frame_count, self._channels), dtype=np.int16), True

        raw = b"".join(chunks)
        samples = np.frombuffer(raw, dtype=np.int16)
        n_frames = len(samples) // self._channels
        data_2d = samples[:n_frames * self._channels].reshape(n_frames, self._channels)

        # Guarantee exact frame_count — pad or trim
        if data_2d.shape[0] < frame_count:
            pad = np.zeros((frame_count - data_2d.shape[0], self._channels), dtype=np.int16)
            data_2d = np.concatenate([data_2d, pad])
        elif data_2d.shape[0] > frame_count:
            data_2d = data_2d[:frame_count]

        return data_2d, overflowed

    def close(self):
        """Close the PCM handle."""
        try:
            self._pcm.close()
        except Exception:
            pass
