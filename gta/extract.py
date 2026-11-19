"""Cuts a moment out of the rolling buffer into data/clips/<id>/raw.mp4 (stream copy, so it's fast and lossless),
then measures how loud the streamer got (the second, non-chat signal: screams/laughs show up as loudness peaks).
"""
import json
import subprocess
from pathlib import Path

import numpy as np

from .config import NO_WINDOW, S, tool
from .recorder import seg_dir, seg_time

CL = S["clip"]


def window(moment_ts):
    """Raw window (wall clock) for a moment: pre_seconds (+ margin) before, post_seconds after."""
    return moment_ts - CL["pre_seconds"] - CL["pre_margin_seconds"], moment_ts + CL["post_seconds"]


def ready(key, t1):
    """True once the buffer has recorded past t1."""
    segs = sorted(seg_dir(key).glob("*.ts"))
    return bool(segs) and seg_time(segs[-1]) >= t1 + 1


def cut(key, t0, t1, out_dir: Path):
    segs = sorted(seg_dir(key).glob("*.ts"))
    times = [seg_time(p) for p in segs]
    pick = []
    for i, (p, st) in enumerate(zip(segs, times)):
        en = times[i + 1] if i + 1 < len(times) else st + S["recording"]["segment_seconds"]
        if en > t0 and st < t1:
            pick.append((p, st))
    if not pick:
        raise RuntimeError("the buffer no longer holds this moment")
    if pick[0][1] > t0 + 8:
        raise RuntimeError(f"buffer starts {pick[0][1] - t0:.0f} s after the window (recording began too late)")
    out_dir.mkdir(parents=True, exist_ok=True)
    lst = out_dir / "segments.txt"
    lst.write_text("".join(f"file '{p.as_posix()}'\n" for p, _ in pick), encoding="utf-8")
    raw = out_dir / "raw.mp4"
    r = subprocess.run([tool("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0",
                        "-i", str(lst), "-c", "copy", "-bsf:a", "aac_adtstoasc", "-movflags", "+faststart", str(raw)],
                       capture_output=True, text=True, creationflags=NO_WINDOW)
    if r.returncode != 0 or not raw.exists():
        raise RuntimeError(f"ffmpeg concat failed: {r.stderr[-400:]}")
    lst.unlink(missing_ok=True)
    return raw, pick[0][1]


def probe(path):
    r = subprocess.run([tool("ffprobe"), "-v", "error", "-show_entries", "format=duration:stream=codec_type,width,height,r_frame_rate",
                        "-of", "json", str(path)], capture_output=True, text=True, creationflags=NO_WINDOW)
    d = json.loads(r.stdout or "{}")
    v = next((s for s in d.get("streams", []) if s.get("codec_type") == "video"), {})
    a = any(s.get("codec_type") == "audio" for s in d.get("streams", []))
    num, den = (v.get("r_frame_rate") or "30/1").split("/")
    return dict(duration=float(d.get("format", {}).get("duration") or 0), width=v.get("width"), height=v.get("height"),
                fps=float(num) / float(den or 1), audio=a)


def loudness(path, hop=0.25):
    """dB RMS per `hop` seconds of the clip's audio (mono 16 kHz)."""
    r = subprocess.run([tool("ffmpeg"), "-v", "error", "-i", str(path), "-map", "0:a:0", "-ac", "1", "-ar", "16000",
                        "-f", "f32le", "-"], capture_output=True, creationflags=NO_WINDOW)
    a = np.frombuffer(r.stdout, np.float32)
    n = int(16000 * hop)
    if len(a) < n:
        return np.zeros(0)
    fr = a[: len(a) // n * n].reshape(-1, n)
    return 20 * np.log10(np.sqrt((fr ** 2).mean(1)) + 1e-9)


def excitement(path, moment_off, hop=0.25):
    """How much louder than its own median the audio got around the moment (dB, p95 of [-6 s, +12 s])."""
    db = loudness(path, hop)
    if not len(db):
        return 0.0
    i0, i1 = max(0, int((moment_off - 6) / hop)), int((moment_off + 12) / hop)
    seg = db[i0:i1]
    if not len(seg):
        return 0.0
    return float(np.percentile(seg, 95) - np.median(db))


def segment_loudness(seg: Path, hop=0.25):
    """[(wall-clock ts, dB)] every `hop` s of one recorded buffer segment (feeds the audio watcher)."""
    try:   # a 4 s segment takes ~0.1 s; under memory pressure ffmpeg can stall: never let it freeze the watcher
        r = subprocess.run([tool("ffmpeg"), "-v", "error", "-i", str(seg), "-map", "0:a:0", "-ac", "1", "-ar", "8000",
                            "-f", "f32le", "-"], capture_output=True, creationflags=NO_WINDOW, timeout=20)
    except subprocess.TimeoutExpired:
        return []
    a = np.frombuffer(r.stdout, np.float32)
    n = int(8000 * hop)
    if len(a) < n:
        return []
    fr = a[: len(a) // n * n].reshape(-1, n)
    db = 20 * np.log10(np.sqrt((fr ** 2).mean(1)) + 1e-9)
    t0 = seg_time(seg)
    return [(t0 + i * hop, float(d)) for i, d in enumerate(db)]
