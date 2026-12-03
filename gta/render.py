"""edit.json (written by Claude) + raw.mp4 + transcript.json -> final.mp4 (1080x1920), cover.jpg, preview.jpg.

edit.json keys (prompts/edit.md documents them for Claude):
  style        streamer | narrator | text | explainer (v2: a moment with a secret)
  in, out      raw seconds kept;  cuts [[a,b]] removed inside (dead air)
  cold_open    [a,b] raw seconds played FIRST as a teaser (streamer style), or null
  layout       split (facecam on top, gameplay under) | fit (whole frame on a blurred fill) | crop (one 9:16 crop)
  cam          [x,y,w,h] facecam box, 0-1 of the source frame (split);  game [x,y,w,h] gameplay area (default all)
  focus_x      0-1 centre of the gameplay crop (split/crop)
  hook_text    big text over the first seconds (no emoji: the burned-in font has none); hook_seconds
  narration    {"hook": "...", "outro": "..."} (narrator style)
  caption_skip [[a,b]] raw seconds without captions (game dialogue that has the game's own subtitles, music)
  mute         [[a,b]] raw seconds bleeped (slurs, personal info)
  emphasis     words drawn in green;  end_text  question shown over the last 3 s;  cover_at  final seconds
  explain      (v2) {"title", "steps": [1-3], "at": final s, "seconds", "say"}: a card that answers chat's
               "how / where?", optionally read by the narrator voice (game sound ducked under it)
"""
import json
import os
import re
import subprocess
from pathlib import Path

from . import extract, frames, tts
from .config import NO_WINDOW, ROOT, S, tool
from .log import log

FONT_DIR = ROOT / "assets" / "fonts"
FONT = "Inter Tight"
OW, OH = 1080, 1920
FPS = 30
YELLOW, GREEN, WHITE = "&H0000E6FF&", "&H005EFF4D&", "&H00FFFFFF&"
SWEAR = re.compile(r"^(fuck\w*|motherfuck\w*|shit\w*|bitch\w*|cunt\w*|dick\w*|pussy|asshole\w*)$", re.I)
SLUR = re.compile(r"\bn+[i1!]+gg+(a|ah|as|az|er|ers|uh)?\b|\bf+[a@]+gg?(ot|ots|y)?\b|\br[e3]tard(ed|s)?\b", re.I)


# ---------- timeline ----------
def pieces(ed, dur):
    """[(kind, a, b)] in raw seconds: optional cold open, then in..out minus cuts."""
    a, b = max(0.0, float(ed["in"])), min(dur, float(ed["out"]))
    main = [(a, b)]
    for c0, c1 in sorted(ed.get("cuts") or []):
        nxt = []
        for p0, p1 in main:
            if c1 <= p0 or c0 >= p1:
                nxt.append((p0, p1))
                continue
            if c0 > p0:
                nxt.append((p0, c0))
            if c1 < p1:
                nxt.append((c1, p1))
        main = nxt
    out = []
    co = ed.get("cold_open")
    if co and co[1] - co[0] >= 0.6:
        out.append(("cold", max(0.0, co[0]), min(dur, co[1])))
    out += [("main", p0, p1) for p0, p1 in main if p1 - p0 >= 0.4]
    return out


def offsets(ps):
    o, t = [], 0.0
    for _, a, b in ps:
        o.append(t)
        t += b - a
    return o, t


def to_final(ps, offs, a, b):
    """Raw range -> list of final ranges (a raw range can appear twice: cold open + main)."""
    res = []
    for (_, p0, p1), o in zip(ps, offs):
        lo, hi = max(a, p0), min(b, p1)
        if hi > lo:
            res.append((o + lo - p0, o + hi - p0))
    return res


# ---------- geometry ----------
def geometry(ed, sw, sh):
    lay = ed.get("layout") or ("split" if ed.get("cam") else "fit")
    g = ed.get("game") or [0, 0, 1, 1]
    gx, gy, gw, gh = g[0] * sw, g[1] * sh, g[2] * sw, g[3] * sh
    fx = float(ed.get("focus_x", 0.5))
    geo = {"layout": lay}
    if lay == "split" and ed.get("cam"):
        cx, cy, cw, ch = (ed["cam"][0] * sw, ed["cam"][1] * sh, ed["cam"][2] * sw, ed["cam"][3] * sh)
        cam_h = int(max(520, min(760, OW * ch / max(cw, 1))) // 2 * 2)
        # crop the cam box to the panel's aspect (grow the short side, centred on the box, kept inside the frame)
        asp = OW / cam_h
        if cw / ch > asp:
            nh, nw = cw / asp, cw
        else:
            nw, nh = ch * asp, ch
        nw, nh = min(nw, sw), min(nh, sh)
        x0 = min(max(cx + cw / 2 - nw / 2, 0), sw - nw)
        y0 = min(max(cy + ch / 2 - nh / 2, 0), sh - nh)
        game_h = OH - cam_h
        cwid = min(gw, gh * OW / game_h)
        gx0 = min(max(gx + fx * gw - cwid / 2, gx), gx + gw - cwid)
        geo.update(cam=(nw, nh, x0, y0), cam_h=cam_h, game=(cwid, gh, gx0, gy), game_h=game_h,
                   hook_y=cam_h + 250, cap_y=cam_h, credit=(30, cam_h + 72, 7), explain_y=cam_h + 380)
    elif lay == "crop":
        cwid = min(gw, gh * OW / OH)
        gx0 = min(max(gx + fx * gw - cwid / 2, gx), gx + gw - cwid)
        geo.update(layout="crop", game=(cwid, gh, gx0, gy), hook_y=430, cap_y=1240, credit=(30, 250, 7), explain_y=640)
    else:
        fg_h = int(OW * gh / gw) // 2 * 2
        fg_y = int((OH - fg_h) / 2 - 80) // 2 * 2
        geo.update(layout="fit", game=(gw, gh, gx, gy), fg_h=fg_h, fg_y=fg_y, hook_y=fg_y - 200,
                   cap_y=fg_y + fg_h + 150, credit=(30, fg_y - 12, 1), explain_y=max(260, fg_y - 330))
    return geo


def _even(v):
    return int(v) // 2 * 2


def video_filter(geo, n_inputs, clip_dir):
    cat = "".join(f"[{i}:v][{i}:a]" for i in range(n_inputs)) + f"concat=n={n_inputs}:v=1:a=1[vc][ac]"
    f = [cat, f"[vc]fps={FPS},setsar=1[v0]"]
    if geo["layout"] == "split":
        cw, ch, cx, cy = geo["cam"]
        gw, gh, gx, gy = geo["game"]
        f += ["[v0]split=2[c][g]",
              f"[c]crop={_even(cw)}:{_even(ch)}:{_even(cx)}:{_even(cy)},scale={OW}:{geo['cam_h']}:flags=lanczos[cs]",
              f"[g]crop={_even(gw)}:{_even(gh)}:{_even(gx)}:{_even(gy)},scale={OW}:{geo['game_h']}:flags=lanczos[gs]",
              "[cs][gs]vstack=inputs=2[vl]"]
    elif geo["layout"] == "crop":
        gw, gh, gx, gy = geo["game"]
        f += [f"[v0]crop={_even(gw)}:{_even(gh)}:{_even(gx)}:{_even(gy)},scale={OW}:{OH}:flags=lanczos[vl]"]
    else:
        gw, gh, gx, gy = geo["game"]
        f += ["[v0]split=2[b][f]",
              f"[b]crop={_even(gw)}:{_even(gh)}:{_even(gx)}:{_even(gy)},scale=-2:{OH},crop={OW}:{OH},gblur=sigma=28,"
              f"eq=brightness=-0.13:saturation=1.15[bg]",
              f"[f]crop={_even(gw)}:{_even(gh)}:{_even(gx)}:{_even(gy)},scale={OW}:{geo['fg_h']}:flags=lanczos[fg]",
              f"[bg][fg]overlay=0:{geo['fg_y']}[vl]"]
    fontsdir = Path(os.path.relpath(FONT_DIR, clip_dir)).as_posix()   # ffmpeg runs inside the clip folder
    f.append(f"[vl]ass=captions.ass:fontsdir={fontsdir},format=yuv420p[vout]")
    return f


# ---------- captions (ASS) ----------
def _ts(t):
    t = max(0.0, t)
    return f"{int(t // 3600)}:{int(t // 60 % 60):02d}:{int(t % 60):02d}.{int(round(t % 1 * 100)) % 100:02d}"


def _clean(word, muted):
    w = word.strip()
    if muted or SLUR.search(w):
        return "#" * max(3, min(5, len(w)))
    core = re.sub(r"[^\w']", "", w)
    if SWEAR.match(core or ""):
        return w[0] + "*" * (len(core) - 1) + w[len(core):] if core else w
    return w


def chunks(words, max_words=3, max_chars=16):
    out, cur = [], []
    for w in words:
        if cur:
            gap = w["s"] - cur[-1]["e"]
            text_len = sum(len(x["t"]) + 1 for x in cur) + len(w["t"])
            if len(cur) >= max_words or text_len > max_chars or gap > 0.45 or re.search(r"[.?!]$", cur[-1]["t"]):
                out.append(cur)
                cur = []
        cur.append(w)
    if cur:
        out.append(cur)
    return out


def build_ass(ed, tr, ps, offs, total, geo, credit, out):
    skip = ed.get("caption_skip") or []
    mute = ed.get("mute") or []
    emph = {e.lower().strip(".,!?") for e in (ed.get("emphasis") or [])}
    hook_s = float(ed.get("hook_seconds") or 2.6)
    ev = []
    for (_, p0, p1), o in zip(ps, offs):
        ws = []
        for w in tr.get("words", []):
            mid = (w["s"] + w["e"]) / 2
            if not (p0 <= mid < p1) or any(a <= mid < b for a, b in skip):
                continue
            t = _clean(w["w"], any(a <= mid < b for a, b in mute) or bool(SLUR.search(w["w"])))
            if t:
                ws.append({"t": t.upper(), "s": o + max(w["s"], p0) - p0, "e": o + min(w["e"], p1) - p0, "raw": w["w"]})
        for ch in chunks(ws):
            end = ch[-1]["e"] + 0.15
            for i, w in enumerate(ch):
                st = ch[0]["s"] if i == 0 else w["s"]
                en = ch[i + 1]["s"] if i + 1 < len(ch) else end
                parts = []
                for j, x in enumerate(ch):
                    col = YELLOW if j == i else (GREEN if x["raw"].lower().strip(".,!?") in emph else WHITE)
                    parts.append(f"{{\\c{col}}}{x['t']}")
                pop = "\\fscx82\\fscy82\\t(0,90,\\fscx100\\fscy100)" if i == 0 else ""
                ev.append(("Cap", st, en, f"{{\\an5\\pos(540,{geo['cap_y']}){pop}}}" + " ".join(parts)))
    hook = (ed.get("hook_text") or "").strip()
    if hook:
        ev.append(("Hook", 0.0, min(hook_s, total), f"{{\\an5\\pos(540,{geo['hook_y']})\\fscx70\\fscy70"
                                                     f"\\t(0,120,\\fscx100\\fscy100)}}{_esc(hook.upper())}"))
    end_text = (ed.get("end_text") or "").strip()
    ex = ed.get("explain") or {}
    steps = [str(x).strip() for x in (ex.get("steps") or []) if str(x).strip()][:3]
    if steps:
        a = min(max(float(ex.get("at") or 0.0), 0.0), max(total - 2.0, 0.0))
        b = min(total, a + max(3.0, float(ex.get("seconds") or 5.0)))
        y0 = geo["explain_y"]
        title = _esc((ex.get("title") or "HOW IT WORKS").strip().upper()[:28])
        ev.append(("ExTitle", a, b, f"{{\\an5\\pos(540,{y0})\\fad(120,120)\\fscx80\\fscy80\\t(0,140,\\fscx100\\fscy100)}}{title}"))
        for i, st in enumerate(steps):
            t0 = a + 0.35 + 0.45 * i                      # steps land one after another
            num = f"{i + 1}. " if len(steps) > 1 else ""
            ev.append(("ExStep", t0, b, f"{{\\an5\\pos(540,{y0 + 118 + 96 * i})\\fad(120,120)}}{_esc(num + st.upper()[:40])}"))
    if end_text and total > 8:
        ev.append(("Hook", total - 3.0, total, f"{{\\an5\\pos(540,{geo['hook_y']})\\fad(150,0)}}{_esc(end_text.upper())}"))
    if credit:
        x, y, an = geo["credit"]
        ev.append(("Credit", 0.0, total, f"{{\\an{an}\\pos({x},{y})}}{_esc(credit)}"))
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {OW}
PlayResY: {OH}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,{FONT},80,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,7,3,5,60,60,0,1
Style: Hook,{FONT},74,&H00111111,&H00FFFFFF,&H00FFFFFF,&H00000000,-1,0,0,0,100,100,0,0,3,16,0,5,90,90,0,1
Style: ExTitle,{FONT},70,&H00111111,&H00FFFFFF,&H005EFF4D,&H00000000,-1,0,0,0,100,100,0,0,3,18,0,5,90,90,0,1
Style: ExStep,{FONT},56,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,-1,0,0,0,100,100,0,0,3,14,0,5,70,70,0,1
Style: Credit,{FONT},34,&H00FFFFFF,&H00FFFFFF,&H00000000,&H78000000,-1,0,0,0,100,100,0,0,1,3,1,7,30,30,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = [f"Dialogue: {2 if s in ('Hook', 'ExTitle', 'ExStep') else 1},{_ts(a)},{_ts(b)},{s},,0,0,0,,{txt}" for s, a, b, txt in ev if b > a]
    out.write_text(head + "\n".join(lines) + "\n", encoding="utf-8")


def _esc(t):
    return t.replace("{", "(").replace("}", ")").replace("\n", "\\N")


# ---------- audio ----------
def audio_filter(ed, ps, offs, total, narr, n_inputs):
    mute = []
    for a, b in ed.get("mute") or []:
        mute += to_final(ps, offs, a, b)
    f, chain = [], "[ac]"
    if mute:
        expr = "+".join(f"between(t,{a:.2f},{b:.2f})" for a, b in mute)
        f.append(f"{chain}volume=0:enable='{expr}'[am]")
        chain = "[am]"
    duck = []
    mix = [chain]
    k = n_inputs
    for start, (wav, dur) in narr:
        duck.append((start - 0.05, start + dur + 0.1))
        f.append(f"[{k}:a]adelay={int(start * 1000)}|{int(start * 1000)},apad=whole_dur={total:.2f}[n{k}]")
        mix.append(f"[n{k}]")
        k += 1
    if duck:
        g = 10 ** (S["voice"]["duck_db"] / 20)
        expr = "+".join(f"between(t,{a:.2f},{b:.2f})" for a, b in duck)
        f.append(f"{chain}volume={g:.3f}:enable='{expr}'[ad]")
        mix[0] = "[ad]"
    if mute:
        expr = "+".join(f"between(t,{a:.2f},{b:.2f})" for a, b in mute)
        f.append(f"sine=frequency=1000:sample_rate=48000:duration={total:.2f},volume=0.12,volume=0:enable='not({expr})'[beep]")
        mix.append("[beep]")
    if len(mix) > 1:
        f.append(f"{''.join(mix)}amix=inputs={len(mix)}:normalize=0:duration=first[amx]")
        chain = "[amx]"
    else:
        chain = mix[0]
    f.append(f"{chain}loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000[aout]")
    return f


# ---------- encode ----------
_ENC = None


def encoder():
    """First hardware H.264 encoder that actually works here, else libx264."""
    global _ENC
    if _ENC:
        return _ENC
    for name, args in (("h264_nvenc", ["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", "21", "-b:v", "0",
                                       "-maxrate", "16M", "-bufsize", "24M", "-profile:v", "high"]),
                       ("h264_qsv", ["-c:v", "h264_qsv", "-global_quality", "22", "-maxrate", "16M", "-bufsize", "24M"]),
                       ("h264_amf", ["-c:v", "h264_amf", "-quality", "quality", "-rc", "qvbr", "-qvbr_quality_level", "22"])):
        r = subprocess.run([tool("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=1080x1920:d=0.5", *args, "-f", "null", "-"],
                           capture_output=True, creationflags=NO_WINDOW)
        if r.returncode == 0:
            _ENC = args
            log("render", f"encoder {name}")
            return _ENC
    _ENC = ["-c:v", "libx264", "-preset", "medium", "-crf", "20", "-maxrate", "16M", "-bufsize", "24M", "-profile:v", "high"]
    log("render", "encoder libx264")
    return _ENC


def _loudness_fix(fin, target=-14.0):
    """One-pass loudnorm lands 2-3 LU low on short clips: measure, then exact gain + limiter (video copied)."""
    r = subprocess.run([tool("ffmpeg"), "-hide_banner", "-i", str(fin), "-af", "ebur128=framelog=quiet", "-f", "null", "-"],
                       capture_output=True, text=True, creationflags=NO_WINDOW)
    m = re.findall(r"I:\s+(-?[\d.]+) LUFS", r.stderr)
    if not m:
        return
    gain = target - float(m[-1])
    if abs(gain) < 0.7:
        return
    tmp = fin.with_name("final.tmp.mp4")
    r = subprocess.run([tool("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y", "-i", str(fin), "-c:v", "copy",
                        "-af", f"volume={gain:.2f}dB,alimiter=limit=0.89:level=false", "-c:a", "aac", "-b:a", "192k",
                        "-ar", "48000", "-movflags", "+faststart", str(tmp)], capture_output=True, creationflags=NO_WINDOW)
    if r.returncode == 0 and tmp.exists():
        os.replace(tmp, fin)


def render(clip_dir: Path):
    clip_dir = Path(clip_dir)
    ed = json.loads((clip_dir / "edit.json").read_text(encoding="utf-8"))
    tr = json.loads((clip_dir / "transcript.json").read_text(encoding="utf-8"))
    meta = json.loads((clip_dir / "meta.json").read_text(encoding="utf-8"))
    pr = extract.probe(clip_dir / "raw.mp4")
    ps = pieces(ed, pr["duration"])
    if not ps:
        raise ValueError("edit.json keeps nothing (in/out/cuts)")
    offs, total = offsets(ps)
    geo = geometry(ed, pr["width"], pr["height"])

    narr = []
    style = ed.get("style")
    n = ed.get("narration") or {}
    voiced = style in ("narrator", "explainer")
    if voiced and n.get("hook"):
        wav, d = tts.say(n["hook"])
        narr.append((0.15, (wav, d)))
        ed["hook_seconds"] = max(float(ed.get("hook_seconds") or 0), d + 0.4)
    if voiced and n.get("outro"):
        wav, d = tts.say(n["outro"])
        narr.append((max(0.0, total - d - 0.35), (wav, d)))
    ex = ed.get("explain") or {}
    if (ex.get("say") or "").strip() and ex.get("steps"):   # v2: the narrator reads the trick over the card
        wav, d = tts.say(ex["say"].strip())
        at = min(max(float(ex.get("at") or 0.0) + 0.3, 0.0), max(total - d - 0.2, 0.0))
        narr.append((at, (wav, d)))
        if d + 0.6 > float(ex.get("seconds") or 5.0):
            ex["seconds"] = d + 0.6                         # the card stays while the voice talks

    credit = meta.get("credit")
    build_ass(ed, tr, ps, offs, total, geo, credit, clip_dir / "captions.ass")

    cmd = [tool("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y"]
    for _, a, b in ps:
        cmd += ["-ss", f"{a:.3f}", "-t", f"{b - a:.3f}", "-i", "raw.mp4"]
    for _, (wav, _) in narr:
        cmd += ["-i", str(wav)]
    fc = video_filter(geo, len(ps), clip_dir) + audio_filter(ed, ps, offs, total, narr, len(ps))
    (clip_dir / "filter.txt").write_text(";\n".join(fc), encoding="utf-8")
    cmd += ["-filter_complex_script", "filter.txt", "-map", "[vout]", "-map", "[aout]", *encoder(),
            "-pix_fmt", "yuv420p", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart", "final.mp4"]
    r = subprocess.run(cmd, cwd=clip_dir, capture_output=True, text=True, creationflags=NO_WINDOW)
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg render failed: {r.stderr[-1200:]}")
    fin = clip_dir / "final.mp4"
    _loudness_fix(fin)
    fp = extract.probe(fin)
    cover_at = min(max(float(ed.get("cover_at", 0.4)), 0.0), fp["duration"] - 0.1)
    img = frames.grab(fin, cover_at, OW)
    if img:
        img.save(clip_dir / "cover.jpg", quality=92)
    frames.preview(fin, fp["duration"], clip_dir / "preview.jpg")
    log("render", f"{clip_dir.name}: {fp['duration']:.1f} s, {geo['layout']}, style {style}")
    return {"final": str(fin), "duration": round(fp["duration"], 2), "layout": geo["layout"], "pieces": len(ps)}
