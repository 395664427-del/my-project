#!/usr/bin/env python3
"""
Vectorized numpy generator for warm, pleasant Lofi/Tech background music track.
Generates in <1 second!
"""

import numpy as np
import subprocess
from pathlib import Path

SAMPLE_RATE = 44100
DURATION = 58.0  # seconds

def note_freq(name):
    notes = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B']
    octave = int(name[-1])
    n = name[:-1]
    midi = 12 * (octave + 1) + notes.index(n)
    return 440.0 * (2.0 ** ((midi - 69) / 12.0))

CHORDS = [
    [note_freq('A2'), note_freq('C3'), note_freq('E3'), note_freq('G3'), note_freq('B3')],
    [note_freq('F2'), note_freq('A2'), note_freq('C3'), note_freq('E3'), note_freq('G3')],
    [note_freq('C3'), note_freq('E3'), note_freq('G3'), note_freq('B3'), note_freq('D4')],
    [note_freq('G2'), note_freq('C3'), note_freq('D3'), note_freq('G3'), note_freq('B3')],
]

def generate_bgm_fast(out_path: Path):
    t = np.linspace(0, DURATION, int(SAMPLE_RATE * DURATION), endpoint=False)
    bpm = 116.0
    beat_sec = 60.0 / bpm
    bar_sec = beat_sec * 4.0

    bar_idx = (t / bar_sec).astype(int) % len(CHORDS)
    t_in_bar = t % bar_sec
    envelope = np.sin((t_in_bar / bar_sec) * np.pi) ** 0.5

    # Sum chords
    chord_audio = np.zeros_like(t)
    for b_idx, chord in enumerate(CHORDS):
        mask = (bar_idx == b_idx)
        if not np.any(mask):
            continue
        t_sub = t[mask]
        sub_val = np.zeros_like(t_sub)
        for f in chord:
            sub_val += np.sin(2.0 * np.pi * f * t_sub) * 0.7 + np.sin(4.0 * np.pi * f * t_sub) * 0.2
        chord_audio[mask] = (sub_val / len(chord)) * envelope[mask] * 0.18

    # Subtle kick pulse
    beat_in_bar = (t_in_bar / beat_sec) % 2.0
    kick_mask = beat_in_bar < 0.2
    kick_t = beat_in_bar[kick_mask] / 0.2
    kick_f = 90.0 * (1.0 - kick_t) + 45.0
    kick_env = (1.0 - kick_t) ** 2
    kick_audio = np.zeros_like(t)
    kick_audio[kick_mask] = np.sin(2.0 * np.pi * kick_f * t[kick_mask]) * kick_env * 0.20

    master = np.clip(chord_audio + kick_audio, -0.95, 0.95)
    int_samples = (master * 32767).astype(np.int16)

    # Write wav directly
    wav_path = out_path.with_suffix(".wav")
    import wave
    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(int_samples.tobytes())

    cmd = ["ffmpeg", "-y", "-i", str(wav_path), "-codec:a", "libmp3lame", "-qscale:a", "2", str(out_path)]
    subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if wav_path.exists():
        wav_path.unlink()
    print(f"✓ 愉悦轻快科技 BGM 已生成: {out_path}")

if __name__ == "__main__":
    generate_bgm_fast(Path("remotion_showcase/public/bgm_pleasant.mp3"))
