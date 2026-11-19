"""Word-level transcript of a raw clip (faster-whisper) + spoken-language check.
Writes <clip>/transcript.json (words with times) and transcript.txt (compact lines Claude reads).
GPU (CUDA) when available, else CPU int8. The model loads once per process.
"""
import json
import subprocess

import numpy as np

from .config import NO_WINDOW, S, tool
from .log import log

T = S["transcribe"]
_model = None


def _cuda_dlls():
    """cuBLAS/cuDNN from the optional pip wheels (setup.ps1 -Gpu installs nvidia-cublas-cu12 + nvidia-cudnn-cu12)."""
    import os
    import site
    for sp in site.getsitepackages():
        root = os.path.join(sp, "nvidia")
        if os.path.isdir(root):
            for sub in os.listdir(root):
                b = os.path.join(root, sub, "bin")
                if os.path.isdir(b):
                    os.add_dll_directory(b)
                    os.environ["PATH"] = b + os.pathsep + os.environ["PATH"]


def _load(force_cpu=False):
    global _model
    if _model is not None and not force_cpu:
        return _model
    from faster_whisper import WhisperModel
    dev = T.get("device", "auto")
    if dev in ("auto", "cuda") and not force_cpu:
        try:
            import ctranslate2
            if ctranslate2.get_cuda_device_count() > 0:
                _cuda_dlls()
                _model = WhisperModel(T["model"], device="cuda", compute_type="int8_float16")
                list(_model.transcribe(np.zeros(32000, np.float32), language="en")[0])   # runs the GPU: fails here without cuBLAS
                log("whisper", f"{T['model']} on CUDA")
                return _model
        except Exception as e:
            log("whisper", f"CUDA not usable ({str(e)[:90]}), using CPU")
    name = T.get("cpu_model", "medium") if T["model"].startswith("large") else T["model"]   # large is too slow on CPU
    import os
    _model = WhisperModel(name, device="cpu", compute_type="int8", cpu_threads=max(2, (os.cpu_count() or 4) - 2))  # leave room for chat/recording
    log("whisper", f"{name} on CPU")
    return _model


def audio16k(path):
    r = subprocess.run([tool("ffmpeg"), "-v", "error", "-i", str(path), "-map", "0:a:0", "-ac", "1", "-ar", "16000",
                        "-f", "f32le", "-"], capture_output=True, creationflags=NO_WINDOW)
    return np.frombuffer(r.stdout, np.float32)


def run(clip_dir, prompt="GTA 6, Grand Theft Auto, Vice City, Leonida, Lucia, Jason, chat, bro"):
    a = audio16k(clip_dir / "raw.mp4")
    if len(a) < 16000:
        raise RuntimeError("no audio")
    def go(m):
        segs, info = m.transcribe(a, word_timestamps=True, beam_size=5, vad_filter=True, temperature=0.0,
                                  vad_parameters=dict(min_silence_duration_ms=300, speech_pad_ms=150),
                                  condition_on_previous_text=False, initial_prompt=prompt)
        return list(segs), info
    try:
        segs, info = go(_load())
    except RuntimeError as e:          # GPU trouble mid-run: CPU from now on
        log("whisper", f"GPU failed ({str(e)[:80]}), switching to CPU")
        segs, info = go(_load(force_cpu=True))
    words, lines = [], []
    for s in segs:
        for w in s.words or []:
            words.append({"w": w.word.strip(), "s": round(w.start, 2), "e": round(w.end, 2), "p": round(w.probability, 2)})
        lines.append({"s": round(s.start, 2), "e": round(s.end, 2), "text": s.text.strip()})
    out = {"language": info.language, "language_prob": round(info.language_probability, 2), "words": words, "lines": lines,
           "speech_seconds": round(sum(l["e"] - l["s"] for l in lines), 1), "duration": round(len(a) / 16000, 2)}
    (clip_dir / "transcript.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    with open(clip_dir / "transcript.txt", "w", encoding="utf-8") as f:
        f.write(f"language {info.language} ({info.language_probability:.2f}), speech {out['speech_seconds']} s of {out['duration']} s\n")
        for l in lines:
            f.write(f"[{l['s']:6.2f}-{l['e']:6.2f}] {l['text']}\n")
    return out


def allowed(tr):
    langs = set(T.get("allowed_languages", ["en"]))
    return tr["language"] in langs or tr["speech_seconds"] < 4   # a near-silent clip can still be a visual moment
