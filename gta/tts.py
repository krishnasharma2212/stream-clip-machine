"""Narrator voice lines (narrator style only): offline Kokoro (models/kokoro-v1.0.onnx + voices-v1.0.bin).
Lines are cached by text+voice+speed in data/tts/."""
import hashlib
import subprocess

import numpy as np
import soundfile as sf

from .config import DATA, MODELS, NO_WINDOW, S, tool

V = S["voice"]
_k = None


def _kokoro():
    global _k
    if _k is None:
        m, v = MODELS / "kokoro-v1.0.onnx", MODELS / "voices-v1.0.bin"
        if not (m.exists() and v.exists()):
            raise RuntimeError("Kokoro model missing in models/: run setup.ps1")
        from kokoro_onnx import Kokoro
        _k = Kokoro(str(m), str(v))
    return _k


def say(text, voice=None, speed=None):
    """-> (wav path at 48 kHz mono, seconds). Leading/trailing silence trimmed."""
    voice, speed = voice or V["voice"], speed or V["speed"]
    key = hashlib.sha1(f"{text}|{voice}|{speed}".encode()).hexdigest()[:16]
    out = DATA / "tts" / f"{key}.wav"
    out.parent.mkdir(parents=True, exist_ok=True)
    if not out.exists():
        samples, sr = _kokoro().create(text, voice=voice, speed=speed, lang="en-us")
        a = np.asarray(samples, np.float32)
        on = np.where(np.abs(a) > 0.01)[0]
        if len(on):
            a = a[max(0, on[0] - int(0.03 * sr)): on[-1] + int(0.08 * sr)]
        tmp = out.with_suffix(".raw.wav")
        sf.write(tmp, a, sr)
        subprocess.run([tool("ffmpeg"), "-v", "error", "-y", "-i", str(tmp), "-ar", "48000", "-ac", "1", str(out)],
                       check=True, creationflags=NO_WINDOW)
        tmp.unlink(missing_ok=True)
    info = sf.info(out)
    return out, info.frames / info.samplerate
