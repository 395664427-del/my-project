#!/usr/bin/env python3
"""
Generate Hollywood Trailer SFX track (Braaam, Sub-bass drop, Glitch, Laser ping, Riser).
Designed for 16:9 projection in presentation room.
"""

import numpy as np
import wave
import subprocess
from pathlib import Path

SR = 44100
DUR = 51.0  # seconds

def make_braaam(t_start, dur=3.5):
    t = np.linspace(0, dur, int(SR * dur), endpoint=False)
    # Heavy distorted brass + sub bass: 55Hz + 110Hz + 165Hz
    f0 = 55.0
    sig = np.sin(2 * np.pi * f0 * t) * 0.6 + np.sin(2 * np.pi * f0 * 2 * t) * 0.4 + np.sin(2 * np.pi * f0 * 3 * t) * 0.2
    # Slight frequency bend downwards
    sig *= np.exp(-t * 0.8)
    # Distortion saturation
    sig = np.tanh(sig * 2.5) * 0.7
    return sig

def make_sub_drop(dur=1.5):
    t = np.linspace(0, dur, int(SR * dur), endpoint=False)
    # 130Hz -> 30Hz exponential drop
    f = 130.0 * np.exp(-t * 2.8) + 30.0
    phase = 2 * np.pi * np.cumsum(f) / SR
    sig = np.sin(phase) * (1.0 - t / dur) ** 2 * 0.8
    return sig

def main():
    total_samples = int(SR * DUR)
    master = np.zeros(total_samples, dtype=np.float32)

    def add_sound(sig, start_sec):
        start_idx = int(start_sec * SR)
        end_idx = min(total_samples, start_idx + len(sig))
        master[start_idx:end_idx] += sig[:end_idx - start_idx]

    # 1. Opening Wakeup Braaam (0.0s)
    add_sound(make_braaam(0.0, 4.0), 0.0)
    add_sound(make_sub_drop(2.0), 0.0)

    # 2. Glitch Break at 7.5s (Transition to Mistake)
    add_sound(make_sub_drop(1.2), 7.5)

    # 3. Freeze & Laser Lock at 16.0s (Video Arts Awakes)
    add_sound(make_braaam(16.0, 3.0), 16.0)

    # 4. Impact Confirmed Boom at 26.0s
    add_sound(make_sub_drop(2.5), 26.0)

    # 5. Warp Speed at 36.0s
    add_sound(make_braaam(36.0, 3.0), 36.0)

    # 6. Grand Finale Boom at 44.0s
    add_sound(make_braaam(44.0, 5.0), 44.0)
    add_sound(make_sub_drop(3.0), 44.0)

    # Normalize
    master = np.clip(master, -0.95, 0.95)
    int_samples = (master * 32767).astype(np.int16)

    wav_path = Path("remotion_showcase/public/trailer_sfx.wav")
    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(int_samples.tobytes())

    mp3_path = Path("remotion_showcase/public/trailer_sfx.mp3")
    cmd = ["ffmpeg", "-y", "-i", str(wav_path), "-codec:a", "libmp3lame", "-qscale:a", "2", str(mp3_path)]
    subprocess.run(cmd, check=True)
    if wav_path.exists():
        wav_path.unlink()

    print(f"✓ 影院预告片重低音与冲击音效已生成: {mp3_path.resolve()}")

if __name__ == "__main__":
    main()
