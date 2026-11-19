"""Posts a finished clip: YouTube + TikTok through the logged-in Chrome (background tab, scripted), Instagram
through the InstaAutoDM API. A failed scripted upload gets one Claude session (Playwright MCP, foreground tab) to
finish it; the video is handed to the page the same way (fileserve + a ready-made "attach file" snippet), since
the extension isn't allowed to set file inputs directly.

Each function returns (url, info) or raises PublishError(msg, retry: bool).
"""
import json
import os
import subprocess
from pathlib import Path

from . import browser, claude, fileserve
from .config import DATA, NO_WINDOW, PROMPTS, ROOT, S, SEO, UPLOADER, env
from .log import err, log

P = S["publish"]
JOBS = DATA / "jobs"
NOTES = UPLOADER / "NOTES.md"


class PublishError(Exception):
    def __init__(self, msg, retry=True):
        super().__init__(msg)
        self.retry = retry


def build_code(template, job, out):
    """bg.js helpers + an upload template -> one `async (page) => {...}` file for browser_run_code_unsafe."""
    JOBS.mkdir(parents=True, exist_ok=True)
    helpers = (UPLOADER / "bg.js").read_text(encoding="utf-8")
    main = (UPLOADER / template).read_text(encoding="utf-8").replace("__JOB__", json.dumps(job, ensure_ascii=False))
    main = "\n".join(l for l in main.splitlines() if not l.lstrip().startswith("//"))
    out.write_text(f"async (page) => {{\n{helpers}\nreturn await ({main.strip()})(page);\n}}\n", encoding="utf-8")
    return out.resolve().relative_to(ROOT).as_posix()


def _load(clip_dir):
    return (json.loads((clip_dir / "edit.json").read_text(encoding="utf-8")),
            json.loads((clip_dir / "meta.json").read_text(encoding="utf-8")))


def _scripted(platform, template, clip_dir, job, files):
    """Scripted upload; on failure the Claude fallback, both while the files are being served."""
    with fileserve.serve(files) as urls:
        job = {**job, **{f"{k}_url": v for k, v in urls.items()}}
        code = build_code(template, job, JOBS / f"{platform}-{clip_dir.name}.js")
        try:
            res = browser.run_code(filename=code, per_call_timeout=900)
        except Exception as e:                      # connection trouble: retry later, not Claude
            raise PublishError(f"{platform}: browser: {str(e)[:300]}")
        if isinstance(res, dict) and res.get("ok"):
            return res.get("url"), res
        reason = res.get("error") if isinstance(res, dict) else str(res)[:300]
        detail = json.dumps(res, ensure_ascii=False)[:1500] if isinstance(res, dict) else ""
        err(platform, f"{clip_dir.name}: scripted upload failed: {reason}")
        return _claude_fix(platform, clip_dir, job, urls, reason, detail)


def youtube(clip_dir: Path, visibility=None):
    ed, meta = _load(clip_dir)
    y = SEO.get("youtube", {})
    tags = list(dict.fromkeys([*(ed.get("tags") or []), *y.get("base_tags", [])]))
    job = {"channel_id": env("YOUTUBE_CHANNEL_ID") or y.get("channel_id"), "title": ed["title"][:100],
           "description": ed["description"][:4900], "tags": tags, "playlist": P["youtube"].get("playlist"),
           "game_title": S["game"]["youtube_game_title"], "category": "Gaming", "language": "English",
           "visibility": visibility or P["youtube"].get("visibility", "public"), "ai_used": False,
           "filename": f"{clip_dir.name}.mp4"}
    cover = clip_dir / "cover.jpg"
    url, res = _scripted("youtube", "youtube_upload.js", clip_dir, job,
                         {"video": clip_dir / "final.mp4", "cover": cover if cover.exists() else None})
    if not url:
        raise PublishError("youtube: published but no link came back (check Studio)", retry=False)
    log("youtube", f"{clip_dir.name}: {url} | {'; '.join(res.get('warn') or []) or 'all fields set'}")
    vid = (res or {}).get("id")
    if vid:
        res["fixup"] = youtube_fixup(vid)
    return url, res


def youtube_fixup(video_id):
    """Game title + Gaming category + Shorts remixing on the edit page (the upload dialog's game autocomplete is
    often not ready while the video processes). Never fails the post: it's already public."""
    job = {"video_id": video_id, "category": "Gaming", "game_title": S["game"]["youtube_game_title"]}
    try:
        code = build_code("youtube_fixup.js", job, JOBS / f"yt-fixup-{video_id}.js")
        r = browser.run_code(filename=code, per_call_timeout=300)
        log("youtube", f"fixup {video_id}: {'; '.join((r or {}).get('log', []))} {'; '.join((r or {}).get('warn', []))}")
        return r
    except Exception as e:
        err("youtube", f"fixup {video_id}: {e}")
        return {"ok": False, "error": str(e)[:300]}


def tiktok(clip_dir: Path):
    ed, meta = _load(clip_dir)
    job = {"caption": (ed.get("tiktok_caption") or ed["title"])[:2000], "ai_label": ed.get("style") == "narrator",
           "filename": f"{clip_dir.name}.mp4"}
    url, res = _scripted("tiktok", "tiktok_upload.js", clip_dir, job, {"video": clip_dir / "final.mp4"})
    log("tiktok", f"{clip_dir.name}: {url or 'posted'}")
    return url or "https://www.tiktok.com/", res


def instagram(clip_dir: Path, test=False):
    ed, meta = _load(clip_dir)
    cap = clip_dir / "ig_caption.txt"
    cap.write_text(ed.get("ig_caption") or ed["title"], encoding="utf-8")
    cmd = ["node", str(UPLOADER / "instagram.mjs"), "publish", str(clip_dir / "final.mp4"), "--caption-file", str(cap),
           "--account", env("INSTAGRAM_ACCOUNT"), "--cover-ms", str(int(float(ed.get("cover_at", 0.5)) * 1000))]
    if test:
        cmd.append("--test")
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1200,
                       env={**os.environ}, creationflags=NO_WINDOW)
    line = next((l for l in reversed(r.stdout.splitlines()) if l.startswith("{")), None)
    if not line:
        raise PublishError(f"instagram: no answer ({(r.stderr or r.stdout)[-300:]})")
    j = json.loads(line)
    if not j.get("ok"):
        e = j.get("error", "?")
        if "DEPLOYMENT_DISABLED" in e or "402" in e[:6]:
            e = f"the InstaAutoDM server ({env('AUTODM_API_URL')}) answers 402: it's switched off by its host; posts retry by themselves"
        elif "Authentication failed" in e or "AUTH_SECRET changed" in e:
            e = "the AutoDM server can't read the stored Instagram login (its AUTH_SECRET changed): " \
                "reconnect the Instagram account in AutoDM; posts retry by themselves"
        elif "Missing environment variable" in e:
            e = f"the AutoDM server is missing a secret ({e.split('variable', 1)[1].split('.')[0].strip()}): " \
                "add it on the server; posts retry by themselves"
        raise PublishError(f"instagram: {e}", retry=not any(k in e for k in ("code 10", "hashtags", "aspect", "duration")))
    url = j.get("permalink") or "(test: processed, not published)"
    log("instagram", f"{clip_dir.name}: {url}")
    return url, j


# ---------- fallback: Claude + Playwright MCP ----------
ATTACH = {
    "youtube": ("https://studio.youtube.com/channel/{channel_id}/videos/upload?d=ud", "ytcp-uploads-dialog input[type=file]"),
    "tiktok": ("https://www.tiktok.com/tiktokstudio/upload?from=webapp", "input[type=file]"),
}


def _attach_snippet(platform, clip_dir, job, urls):
    """A run_code file that opens the upload page and attaches the video (Claude runs it first)."""
    page_url, sel = ATTACH[platform]
    body = f"""async (page) => {{
  await page.goto({json.dumps(page_url.format(**job))}, {{ waitUntil: "domcontentloaded" }});
  await BG.until(page, (s) => !!document.querySelector(s), {json.dumps(sel)}, 40000, "file input");
  return await BG.giveFile(page, {json.dumps(sel)}, {json.dumps(urls["video"])}, {json.dumps(job.get("filename", "clip.mp4"))}, "video/mp4");
}}"""
    tmp = JOBS / f"attach-{platform}-{clip_dir.name}.tpl.js"
    JOBS.mkdir(parents=True, exist_ok=True)
    tmp.write_text(body, encoding="utf-8")
    helpers = (UPLOADER / "bg.js").read_text(encoding="utf-8")
    out = JOBS / f"attach-{platform}-{clip_dir.name}.js"
    out.write_text(f"async (page) => {{\n{helpers}\nreturn await ({body})(page);\n}}\n", encoding="utf-8")
    tmp.unlink(missing_ok=True)
    return out.resolve().relative_to(ROOT).as_posix()


def _claude_fix(platform, clip_dir, job, urls, reason, detail):
    attach = _attach_snippet(platform, clip_dir, job, urls)
    settings = {k: v for k, v in job.items() if not k.endswith("_url")}
    prompt = (PROMPTS / "publish_fix.md").read_text(encoding="utf-8").format(
        platform=platform, script=f"uploader/{platform}_upload.js", error=f"{reason}\n{detail}", attach=attach,
        settings=json.dumps(settings, ensure_ascii=False, indent=1), notes=NOTES.relative_to(ROOT).as_posix())
    allowed = ["mcp__playwright__*", "Read", f"Edit({NOTES.relative_to(ROOT).as_posix()})", f"Write({NOTES.relative_to(ROOT).as_posix()})"]
    # The fallback drives the page with normal clicks, which need a visible tab: foreground server for this one.
    # Only one connection to the extension at a time: drop the supervisor's kept-open tab while Claude works.
    if browser._KEEP is not None:
        browser._KEEP.close()
        browser._KEEP = None
    r = claude.run("publish_fix", prompt, allowed=allowed, mcp_config=browser.mcp_config(background=False),
                   name=f"fix-{platform}-{clip_dir.name}")
    last = ((r.get("text") or "").strip().splitlines() or [""])[-1]
    if r["ok"] and last.startswith("PUBLISHED"):
        url = last.split(None, 1)[1].strip() if " " in last else ""
        log(platform, f"{clip_dir.name}: posted by the Claude fallback: {url}")
        return url, {"fallback": True}
    raise PublishError(f"{platform}: script failed ({reason}); fallback: {last[:200] or 'no answer'}")
