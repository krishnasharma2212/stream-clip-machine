"""The stages a moment goes through (db.py has the status flow). Each function does one bounded piece of work
and is safe to call repeatedly from the supervisor loop (or by hand from the CLI)."""
import datetime as dt
import json
import subprocess
import time
from pathlib import Path

from . import claude, db, extract, frames, publish, render, transcribe
from .config import CLIPS, LOW, PROMPTS, PY, ROOT, S
from .log import err, log

CAND = S["candidates"]
CL = S["clip"]
CLA = S["claude"]


def _now():
    return time.time()


# ---------- 1. a chat spike becomes a candidate ----------
def new_moment(stream, m):
    """stream: dict(key, platform, channel, display, url, viewers); m: detector moment."""
    since = _now() - 3600
    recent = db.q("SELECT id, score, status FROM candidates WHERE stream_key=? AND created>? "
                  "AND status NOT IN ('dropped','failed','rejected','expired')", stream["key"], since)
    score = round(m["peak_score"], 3)
    if len(recent) >= CAND["max_per_stream_hour"]:
        # Only moments nobody has decided on yet can be replaced: a kept/edited/queued/posted one is never dropped
        # (that once deleted a clip whose Instagram post was still waiting).
        open_ = [r for r in recent if r["status"] in ("detected", "extracted", "ready")]
        weakest = min(open_, key=lambda r: r["score"]) if open_ else None
        if weakest is None or score <= weakest["score"]:
            kept = f"weakest open {weakest['score']:.2f}" if weakest else "the others are already kept"
            log("moment", f"{stream['display']}: score {score:.2f} dropped (hourly cap, {kept})")
            return None
        db.set_status(weakest["id"], "dropped", "replaced by a stronger moment (hourly cap)")
    cid = time.strftime("%Y%m%d-%H%M%S", time.localtime(m["moment_ts"])) + "-" + stream["channel"].lower().replace(" ", "")[:20]
    stats = {k: m.get(k) for k in ("peak_z", "peak_rate", "base_rate", "peak_unique", "react", "kinds", "clips", "sample",
                                   "duration", "audio_jump", "trigger", "askers", "asks")}
    db.x("""INSERT OR IGNORE INTO candidates(id, stream_key, platform, channel, display, viewers, onset_ts, peak_ts, end_ts,
            score, stats, status, created, updated) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
         cid, stream["key"], stream["platform"], stream["channel"], stream["display"], stream.get("viewers", 0),
         m["moment_ts"], m["peak_ts"], m["end_ts"], score, json.dumps(stats), "detected", _now(), _now())
    log("moment", f"{cid}: score {score:.2f} z {m['peak_z']:.1f} x{m['peak_rate'] / max(m['base_rate'], 0.05):.1f} "
                  f"{m['peak_unique']} chatters, {m['react']:.0%} reactions, audio +{m.get('audio_jump', 0)} dB [{m.get('trigger')}] | "
                  f"{' / '.join(m['sample'][:4])}"
                  + (f" | {m['askers']} asked how/where: {' / '.join(m['asks'][:3])}" if m.get("askers") else ""))
    return cid


# ---------- 2. cut it out of the buffer + 3. prepare (transcript, sheets) ----------
def extract_due(streams):
    """Cuts every detected candidate whose window has been fully recorded. streams: key -> stream dict."""
    for c in db.q("SELECT * FROM candidates WHERE status='detected' ORDER BY onset_ts"):
        t0, t1 = extract.window(c["onset_ts"])
        if not extract.ready(c["stream_key"], t1):
            if _now() > t1 + S["recording"]["buffer_minutes"] * 60:
                db.set_status(c["id"], "failed", "never recorded (stream dropped?)")
            continue
        d = CLIPS / c["id"]
        try:
            raw, raw_start = extract.cut(c["stream_key"], t0, t1, d)
        except Exception as e:
            db.set_status(c["id"], "failed", f"cut: {e}")
            err("extract", f"{c['id']}: {e}")
            continue
        st = streams.get(c["stream_key"], {})
        moment_at = round(c["onset_ts"] - raw_start, 2)
        meta = {"id": c["id"], "streamer": c["display"], "channel": c["channel"], "platform": c["platform"],
                "url": st.get("url") or (f"https://www.twitch.tv/{c['channel']}" if c["platform"] == "twitch" else ""),
                "stream_title": st.get("title", ""), "viewers": c["viewers"], "moment_at": moment_at,
                "raw_start_utc": dt.datetime.fromtimestamp(raw_start, dt.timezone.utc).isoformat(timespec="seconds"),
                "chat": json.loads(c["stats"] or "{}"),
                "credit": f"twitch.tv/{c['channel']}" if c["platform"] == "twitch" else f"YouTube: {c['display']}"}
        try:
            meta["loudness_jump_db"] = round(extract.excitement(raw, moment_at), 1)
        except Exception:
            meta["loudness_jump_db"] = None
        (d / "meta.json").write_text(json.dumps(meta, indent=1, ensure_ascii=False), encoding="utf-8")
        db.set_status(c["id"], "extracted", clip_dir=str(d))
        log("extract", f"{c['id']}: raw {extract.probe(raw)['duration']:.0f} s, moment at {moment_at} s, "
                       f"loudness +{meta['loudness_jump_db']} dB")


def prepare_one():
    """Transcribe + language check + sheets for the strongest extracted candidate. Returns True if it did work."""
    c = db.one("SELECT * FROM candidates WHERE status='extracted' ORDER BY score DESC LIMIT 1")
    if not c:
        return False
    d = Path(c["clip_dir"])
    try:
        r = subprocess.run([PY, "-m", "gta", "transcribe", c["id"]], cwd=ROOT, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=1200, creationflags=LOW)
        if r.returncode != 0 or not (d / "transcript.json").exists():
            raise RuntimeError(f"transcribe: {(r.stderr or r.stdout)[-300:]}")
        tr = json.loads((d / "transcript.json").read_text(encoding="utf-8"))
        if not transcribe.allowed(tr):
            db.set_status(c["id"], "rejected", f"language {tr['language']}")
            log("prepare", f"{c['id']}: rejected, spoken language {tr['language']}")
            return True
        meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
        dur = extract.probe(d / "raw.mp4")["duration"]
        frames.sheet(d / "raw.mp4", dur, d / "sheet.jpg", marks={meta["moment_at"]: "CHAT SPIKE"})
        frames.layout(d / "raw.mp4", [max(1, meta["moment_at"] - 10), min(dur - 1, meta["moment_at"] + 6)], d / "layout.jpg")
        db.set_status(c["id"], "ready")
        log("prepare", f"{c['id']}: ready ({tr['language']}, {tr['speech_seconds']} s speech)")
    except Exception as e:
        db.set_status(c["id"], "failed", f"prepare: {e}")
        err("prepare", f"{c['id']}: {e}")
    return True


# ---------- 4. triage (Claude, batched) ----------
TRIAGE_SCHEMA = {"type": "object", "properties": {"moments": {"type": "array", "items": {"type": "object", "properties": {
    "id": {"type": "string"}, "score": {"type": "integer", "minimum": 1, "maximum": 10}, "keep": {"type": "boolean"},
    "what": {"type": "string"}, "secret": {"type": "string"}},
    "required": ["id", "score", "keep", "what", "secret"]}}}, "required": ["moments"]}


def _moment_text(c):
    d = Path(c["clip_dir"])
    meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
    tr = json.loads((d / "transcript.json").read_text(encoding="utf-8"))
    m = meta["moment_at"]
    lines = []
    marked = False
    for l in tr["lines"]:
        if l["e"] < m - 30 or l["s"] > m + 45:
            continue
        if not marked and l["s"] >= m:
            lines.append(">>> chat explodes here")
            marked = True
        lines.append(f"[{l['s'] - m:+5.0f}s] {l['text']}")
    ch = meta["chat"]
    return (f"## id: {c['id']}\nstreamer: {meta['streamer']} ({meta['platform']}, {meta['viewers']:,} viewers) | "
            f"chat: z {ch.get('peak_z', 0):.1f}, x{ch.get('peak_rate', 0) / max(ch.get('base_rate', 0.05), 0.05):.1f} normal speed, "
            f"{ch.get('peak_unique')} chatters, {ch.get('react', 0):.0%} reactions {ch.get('kinds')} | streamer louder by "
            f"{meta.get('loudness_jump_db')} dB\nframes: {Path(c['clip_dir']).resolve().relative_to(ROOT).as_posix()}/sheet.jpg "
            f"(the spike's tile is marked red)\nchat typed: {' / '.join(ch.get('sample', [])[:10])}\n"
            f"chat asked how / where ({ch.get('askers') or 0} people): {' / '.join(ch.get('asks') or []) or '-'}\ntranscript:\n" +
            "\n".join(lines[:40]))


def triage_due():
    ready = db.q("SELECT * FROM candidates WHERE status='ready' ORDER BY score DESC")
    if not ready:
        return False
    if claude.paused() or _now() < (db.kv_get("triage_retry_at", 0) or 0):
        return False
    cfg = CLA["triage"]
    last = db.kv_get("last_triage", 0)
    oldest = min(c["updated"] for c in ready)
    if len(ready) < cfg["min_batch"] and _now() - oldest < 90 * 60:
        return False
    if _now() - last < cfg["every_minutes"] * 60 and len(ready) < cfg["max_batch"]:
        return False
    batch = ready[: cfg["max_batch"]]
    tpl = (PROMPTS / "triage.md").read_text(encoding="utf-8")
    prompt = tpl.format(n=len(batch), moments="\n\n".join(_moment_text(c) for c in batch))
    db.kv_set("last_triage", _now())
    r = claude.run("triage", prompt, allowed=["Read"], json_schema=TRIAGE_SCHEMA, name=f"triage-{len(batch)}")
    data = r.get("data") or {}
    if not r["ok"] or not data.get("moments"):
        if not r.get("limit"):                         # a real failure: wait 10 min (a full batch skips the timer)
            db.kv_set("triage_retry_at", _now() + 600)
            err("triage", f"no verdicts ({(r.get('text') or '')[:200]})")
        return True
    for v in data["moments"]:
        c = next((b for b in batch if b["id"] == v["id"]), None)
        if not c:
            continue
        keep = v["keep"] and v["score"] >= 6
        v["secret"] = (v.get("secret") or "").strip()
        db.set_status(c["id"], "keep" if keep else "rejected", v["what"][:300], triage_score=v["score"], triage=v)
    log("triage", ", ".join(f"{v['id'][-18:]}={v['score']}{' (secret)' if v.get('secret') else ''}" for v in data["moments"]))
    return True


# ---------- 5. edit (Claude) ----------
def _styles():
    return S["styles"]["rotation"]


def next_style():
    i = db.kv_get("style_index", 0)
    db.kv_set("style_index", i + 1)
    return _styles()[i % len(_styles())]


def waiting_posts():
    """Edited clips not yet posted on the primary platform (YouTube). An outage elsewhere (Instagram) keeps clips
    'queued' for days: it must not stop new edits."""
    prim = (platforms() or ["youtube"])[0]
    return db.q("""SELECT c.* FROM candidates c WHERE c.status='edited' OR (c.status='queued' AND EXISTS
                   (SELECT 1 FROM posts p WHERE p.cand_id=c.id AND p.platform=? AND p.status IN ('queued','retry','posting')))""",
                prim)


def _secret(c):
    """v2: what the triage said viewers can learn from this moment ('' = nothing)."""
    t = c.get("triage")
    if isinstance(t, str):
        try:
            t = json.loads(t)
        except ValueError:
            t = {}
    return ((t or {}).get("secret") or "").strip()


def _value(c):
    """Edit/post order: triage score, + secret_bonus when there's a secret to explain, fresher wins ties."""
    return ((c["triage_score"] or 0) + (CAND.get("secret_bonus", 1.5) if _secret(c) else 0)
            - 0.12 * (_now() - c["onset_ts"]) / 3600)


def pick_for_edit():
    cutoff = _now() - CAND["max_age_hours"] * 3600
    day = time.time() - 86400
    cands = db.q("SELECT * FROM candidates WHERE status='keep' AND onset_ts>? ORDER BY triage_score DESC, score DESC", cutoff)
    if not cands:   # dry spell (story missions = mostly cutscene spikes): after 6 h without a post, 5/10s may go to the editor
        last = db.one("SELECT MAX(posted_at) t FROM posts WHERE status='posted'")["t"] or 0
        if _now() - last > 6 * 3600 and not waiting_posts():
            cands = db.q("""SELECT * FROM candidates WHERE status='rejected' AND triage_score>=5 AND onset_ts>?
                            AND reason NOT LIKE 'editor:%' AND reason NOT LIKE 'language%' ORDER BY triage_score DESC, score DESC""",
                         _now() - 6 * 3600)
    per_streamer = {}
    # lower(): the same streamer is "TheBurntPeanut" on YouTube and "theburntpeanut" on Twitch
    for r in db.q("SELECT lower(channel) ch, COUNT(*) n FROM candidates WHERE status IN ('edited','queued','done') AND updated>? GROUP BY lower(channel)", day):
        per_streamer[r["ch"]] = r["n"]
    best = None
    for c in cands:
        if per_streamer.get((c["channel"] or "").lower(), 0) >= CAND["max_per_streamer_day"]:
            continue
        val = _value(c)
        if best is None or val > best[0]:
            best = (val, c)
    return best[1] if best else None


def edit_one(force_id=None, style=None):
    c = db.cand(force_id) if force_id else pick_for_edit()
    if not c:
        return False
    d = Path(c["clip_dir"])
    secret = _secret(c)
    if not style and not c.get("style") and secret and S["styles"].get("secret_style", "explainer"):
        style = S["styles"].get("secret_style", "explainer")   # v2: a clip with a secret is always explained
    style = style or c.get("style") or next_style()
    db.set_status(c["id"], "editing", style=style)
    rules = (PROMPTS / "styles.md").read_text(encoding="utf-8").split("## ")
    style_rules = next((r.split("\n", 1)[1].strip() for r in rules if r.startswith(style)), "")
    meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
    rel = d.relative_to(ROOT).as_posix()
    render_cmd = f"./gta.cmd render {c['id']}"
    asks = (meta.get("chat") or {}).get("asks") or []
    prompt = (PROMPTS / "edit.md").read_text(encoding="utf-8").format(
        clip_dir=rel, clip_id=c["id"], style=style, style_rules=style_rules, render_cmd=render_cmd,
        secret=secret or "none found by triage (look for one yourself)",
        asks=" / ".join(asks) or "none",
        streamer=meta["streamer"], platform=meta["platform"].title(), url=meta["url"],
        streamer_tag="".join(ch for ch in meta["streamer"].title() if ch.isalnum()))
    allowed = ["Read", f"Write({rel}/edit.json)", f"Edit({rel}/edit.json)",
               f"Bash({render_cmd})", f"Bash(./gta.cmd render {c['id']}:*)", f"PowerShell(.\\gta.cmd render {c['id']})",
               f"PowerShell({render_cmd})"]
    r = claude.run("edit", prompt, allowed=allowed, name=f"edit-{c['id']}")
    text = (r.get("text") or "").strip()
    edp = d / "edit.json"
    ed = json.loads(edp.read_text(encoding="utf-8")) if edp.exists() else None
    if ed is not None and ed.get("keep") is False:
        db.set_status(c["id"], "rejected", f"editor: {ed.get('reason', '')[:200]}")
        log("edit", f"{c['id']}: skipped by editor: {ed.get('reason')}")
        return True
    if not r["ok"] or not ed:
        db.set_status(c["id"], "keep" if r.get("limit") else "failed", f"edit session: {text[-200:]}")
        return True
    try:                         # make sure the final render matches the final edit.json
        if not (d / "final.mp4").exists() or (d / "final.mp4").stat().st_mtime < edp.stat().st_mtime:
            render.render(d)
    except Exception as e:
        db.set_status(c["id"], "failed", f"render: {e}")
        return True
    for k in ("title", "description"):
        if not ed.get(k):
            db.set_status(c["id"], "failed", f"edit.json has no {k}")
            return True
    db.set_status(c["id"], "edited", style=style)
    log("edit", f"{c['id']}: {style} | {ed['title']}")
    return True


# ---------- 6. queue + 7. post ----------
def platforms():
    return [p for p in ("youtube", "instagram", "tiktok") if S["publish"].get(p, {}).get("enabled")]


def queue_edited():
    for c in db.q("SELECT * FROM candidates WHERE status='edited'"):
        for p in platforms():
            db.x("INSERT OR IGNORE INTO posts(cand_id, platform, status, style) VALUES(?,?,?,?)", c["id"], p, "queued", c["style"])
        db.set_status(c["id"], "queued")


def slots_today(now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    out = []
    for day in (now - dt.timedelta(days=1), now):
        for s in S["publish"]["slots_utc"]:
            h, m = map(int, s.split(":"))
            out.append(day.replace(hour=h, minute=m, second=0, microsecond=0))
    return sorted(out)


def current_slot(now=None):
    """The latest slot that has started (its window lasts until the next slot)."""
    now = now or dt.datetime.now(dt.timezone.utc)
    started = [s for s in slots_today(now) if s <= now]
    return started[-1] if started else None


def post_due(only=None):
    """Posts one clip per platform per slot window. Returns what it posted."""
    slot = current_slot()
    if not slot:
        return []
    done = []
    for p in (only or platforms()):
        if db.one("SELECT id FROM posts WHERE platform=? AND slot=? AND status='posted'", p, slot.timestamp()):
            continue
        last = db.one("SELECT MAX(posted_at) t FROM posts WHERE platform=? AND status='posted'", p)["t"] or 0
        if _now() - last < S["publish"]["min_gap_minutes"] * 60:
            continue
        cutoff = _now() - CAND["max_age_hours"] * 3600
        rows = db.q("""SELECT p.*, c.triage_score, c.triage, c.onset_ts, c.clip_dir FROM posts p JOIN candidates c ON c.id=p.cand_id
                       WHERE p.platform=? AND p.status IN ('queued','retry') AND (p.next_try IS NULL OR p.next_try<=?)
                       AND c.onset_ts>?""", p, _now(), cutoff)
        if not rows:
            continue
        row = max(rows, key=_value)
        done.append(post_one(row, slot))
    return done


def post_one(row, slot=None):
    p, d = row["platform"], Path(row["clip_dir"])
    db.x("UPDATE posts SET status='posting', attempts=attempts+1 WHERE id=?", row["id"])
    try:
        url, info = {"youtube": publish.youtube, "instagram": publish.instagram, "tiktok": publish.tiktok}[p](d)
        db.x("UPDATE posts SET status='posted', posted_at=?, url=?, slot=?, error=NULL WHERE id=?",
             _now(), url, slot.timestamp() if slot else None, row["id"])
        log("post", f"{row['cand_id']} -> {p}: {url}")
        _maybe_done(row["cand_id"])
        return (p, url)
    except publish.PublishError as e:
        tries = row["attempts"] + 1
        status = "retry" if e.retry and tries < 12 else "error"       # stale clips expire anyway (max_age_hours)
        db.x("UPDATE posts SET status=?, error=?, next_try=? WHERE id=?", status, str(e)[:500],
             _now() + min(900 * (2 ** (tries - 1)), 7200), row["id"])
        err("post", f"{row['cand_id']} -> {p}: {status}: {e}")
        return (p, None)
    except Exception as e:
        db.x("UPDATE posts SET status='retry', error=?, next_try=? WHERE id=?", f"crash: {str(e)[:400]}", _now() + 1800, row["id"])
        err("post", f"{row['cand_id']} -> {p}: crash: {e}")
        return (p, None)


def _maybe_done(cid):
    left = db.one("SELECT COUNT(*) n FROM posts WHERE cand_id=? AND status NOT IN ('posted','error','cancelled')", cid)["n"]
    if left == 0:
        db.set_status(cid, "done")


# ---------- housekeeping ----------
def expire():
    cutoff = _now() - CAND["max_age_hours"] * 3600
    for c in db.q("SELECT id FROM candidates WHERE onset_ts<? AND status IN ('detected','extracted','ready','keep','edited','queued')", cutoff):
        db.set_status(c["id"], "expired", "older than max_age_hours")
        db.x("UPDATE posts SET status='cancelled' WHERE cand_id=? AND status IN ('queued','retry')", c["id"])
    # stuck sessions (machine slept mid-edit)
    for c in db.q("SELECT id FROM candidates WHERE status='editing' AND updated<?", _now() - 3 * 3600):
        db.set_status(c["id"], "keep", "edit session never finished: retry")


def reset_stuck():
    """At supervisor start nothing can be running: half-done work goes back to its queue."""
    db.x("UPDATE posts SET status='retry', next_try=NULL WHERE status='posting'")
    for c in db.q("SELECT id FROM candidates WHERE status='editing'"):
        db.set_status(c["id"], "keep", "restarted mid-edit")


MEDIA = {".mp4", ".ts", ".mkv", ".webm", ".m4a", ".wav", ".mp3", ".aac", ".flac"}


def _drop_media(d):
    """Delete a moment's video/audio files, keep the small records (meta.json, transcript, edit.json, sheets) for reports."""
    freed = 0
    for f in d.iterdir():
        if f.is_file() and f.suffix.lower() in MEDIA:
            try:
                n = f.stat().st_size
                f.unlink()
                freed += n
            except OSError:
                pass
    return freed


def cleanup_disk(keep_days=3):
    """Moments are ~90 MB each (2 GB/hour on launch day), so thrown-away ones lose their video soon after the decision:
    dropped / failed / expired after cleanup.media_after_min; rejected after the same delay, except a triage 5+/10 that
    pick_for_edit may still rescue (dry spell), which keeps its video for cleanup.rescue_hours. The folder itself (small
    records) goes after 1 day as before. Posted ("done"): raw.mp4 after keep_days, the folder after 14 days.
    cleanup.protect = moment ids (folder names) that are never touched (e.g. clips used in a reel)."""
    import shutil
    cfg = S.get("cleanup") or {}
    after = cfg.get("media_after_min", 10) * 60
    rescue = cfg.get("rescue_hours", 6) * 3600
    protect = set(cfg.get("protect") or [])
    now, freed = _now(), 0
    # A clip with a post still waiting is never touched, whatever its status says.
    pending = {r["cand_id"] for r in db.q("SELECT cand_id FROM posts WHERE status IN ('queued','retry','posting')")}
    for c in db.q("SELECT id, clip_dir, status, updated, triage_score, reason FROM candidates WHERE clip_dir IS NOT NULL"):
        d = Path(c["clip_dir"])
        if not d.exists() or d.name in protect or c["id"] in protect or c["id"] in pending:
            continue
        age = now - c["updated"]
        st = c["status"]
        if st in ("rejected", "failed", "dropped", "expired"):
            if age > 86400:
                shutil.rmtree(d, ignore_errors=True)
                continue
            rescuable = (st == "rejected" and (c["triage_score"] or 0) >= 5
                         and not (c["reason"] or "").startswith(("editor:", "language")))
            if age > (rescue if rescuable else after):
                freed += _drop_media(d)
        elif st == "done" and age > keep_days * 86400:
            (d / "raw.mp4").unlink(missing_ok=True)
            if age > 14 * 86400:
                shutil.rmtree(d, ignore_errors=True)
    if freed:
        log("cleanup", f"freed {freed / 1e9:.2f} GB of thrown-away moment video")
    free_gb = shutil.disk_usage(CLIPS).free / 1e9
    if free_gb < cfg.get("warn_free_gb", 3):
        err("cleanup", f"only {free_gb:.1f} GB free on the clips drive")
    return freed
