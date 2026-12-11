"""
core.gpu -- GPU mutual exclusion for Jetson unified memory.

Single lock guards all CUDA-touching operations (Whisper transcribe, LLM generate).
The voice (Pocket TTS) runs on the CPU, in a program of its own, and does NOT need this lock.
"""

import threading

gpu_lock = threading.Lock()
