"""Generate the original default notification sounds for BookScreenshot.

Every sound is synthesized from scratch with the Python standard library (sine
partials with an exponential decay), so no third-party audio is involved.
Released under CC0 1.0 Universal (public domain), like the generated files.

Usage:  python tools/generate_default_sounds.py
"""

from __future__ import annotations

import math
import struct
import wave
from pathlib import Path

SAMPLE_RATE = 44100
DURATION = 1.0  # seconds
PEAK = 0.34  # of full scale: quiet enough for repeated use
OUTPUT = Path(__file__).resolve().parents[1] / "sounds" / "default"

# C-major pentatonic-friendly pitches (Hz)
E3, F3, A3 = 164.81, 174.61, 220.00
C4, E4, G4 = 261.63, 329.63, 392.00
C5, E5, G5 = 523.25, 659.25, 783.99
D6 = 1174.66

SOFT = ((1.0, 1.0), (2.0, 0.30), (3.0, 0.10))  # bell-like, gentle
DULL = ((1.0, 1.0), (2.0, 0.12))  # rounder, lower-key timbre
AIRY = ((1.0, 1.0), (2.0, 0.40), (4.0, 0.12))  # slightly brighter

# name -> (timbre, [(frequency, start_seconds, relative_gain, decay_seconds), ...])
SOUNDS = {
    "capture_started": (SOFT, [(G4, 0.00, 1.0, 0.30), (C5, 0.16, 1.0, 0.42)]),
    "capture_paused": (SOFT, [(E5, 0.00, 0.85, 0.20), (C5, 0.18, 0.85, 0.26)]),
    "capture_resumed": (SOFT, [(C5, 0.00, 0.85, 0.20), (E5, 0.16, 0.90, 0.30)]),
    "capture_completed": (
        SOFT,
        [(C5, 0.00, 0.8, 0.30), (E5, 0.14, 0.9, 0.34), (G5, 0.28, 1.0, 0.46)],
    ),
    "capture_failed": (DULL, [(E4, 0.00, 0.95, 0.34), (A3, 0.24, 1.0, 0.52)]),
    "pdf_generated": (AIRY, [(G5, 0.00, 0.8, 0.18), (D6, 0.10, 0.7, 0.26)]),
}


def render(timbre, notes) -> list[float]:
    total = int(SAMPLE_RATE * DURATION)
    samples = [0.0] * total
    weight = sum(amp for _ratio, amp in timbre)
    for frequency, start, gain, decay in notes:
        first = int(start * SAMPLE_RATE)
        for i in range(first, total):
            t = (i - first) / SAMPLE_RATE
            attack = min(1.0, t / 0.008)  # 8 ms fade-in: no click
            envelope = attack * math.exp(-t / decay)
            if t > 0.05 and envelope < 1e-4:  # note has fully decayed
                break
            tone = sum(amp * math.sin(2 * math.pi * frequency * ratio * t) for ratio, amp in timbre)
            samples[i] += gain * envelope * tone / weight
    fade = int(0.06 * SAMPLE_RATE)  # 60 ms fade-out
    for i in range(fade):
        samples[total - 1 - i] *= i / fade
    top = max(abs(value) for value in samples) or 1.0
    return [value / top * PEAK for value in samples]


def write_wav(path: Path, samples: list[float]) -> None:
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(SAMPLE_RATE)
        handle.writeframes(b"".join(struct.pack("<h", int(round(v * 32767))) for v in samples))


def main() -> None:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    for name, (timbre, notes) in SOUNDS.items():
        write_wav(OUTPUT / f"{name}.wav", render(timbre, notes))
        print("wrote", OUTPUT / f"{name}.wav")


if __name__ == "__main__":
    main()
