"""gta <command>   (gta.cmd in the project folder; same as .venv\\Scripts\\python -m gta)

  run [--no-post]          the 24/7 machine (what the Windows task starts)
  status                   what's watched, the queue, posts today, next slot, last errors
  doctor                   checks every dependency + logins (ffmpeg, streamlink, Claude, Chrome extension, Instagram)
  discover                 rank the live GTA 6 streams right now
  list [status]            candidates (moments), newest first
  transcribe <id>          captions transcript for one clip (the pipeline runs this in a low-priority process)
  render <id>              build final.mp4 from the clip's edit.json (Claude's edit session runs this)
  edit <id> [--style s]    run the Claude edit session for one candidate now
  publish <id> [--to youtube,instagram,tiktok] [--private] [--test]   post one edited clip now (test: IG only)
  post-now                 post the best waiting clip on every platform now (ignores the slot clock)
  channel-setup            write config/seo.yaml (keywords, defaults, description) into YouTube Studio
  report                   A/B: YouTube views per edit style
  watchdog                 health check (its own task runs it every 20 min); Claude only if a problem persists
  task install|remove      the Windows scheduled tasks: keep `gta run` alive + the watchdog
"""
import json
import os
import subprocess
import time

from .config import DATA, LOGS, ROOT, S, SEO, tool


def main(argv):
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__)
        return 0
    cmd, args = argv[0], argv[1:]
    fn = COMMANDS.get(cmd)
    if not fn:
        print(f"unknown command {cmd}\n{__doc__}")
        return 2
    return fn(args) or 0


def _flag(args, name):
    return name in args


def _opt(args, name, default=None):
    return args[args.index(name) + 1] if name in args and args.index(name) + 1 < len(args) else default


def _beat():
    try:
        return json.loads((DATA / "heartbeat.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def c_run(args):
    if _flag(args, "--no-post"):
        os.environ["GTA_NO_POST"] = "1"
    from .supervisor import Supervisor
    Supervisor().run()


def c_status(args):
    from . import db, pipeline
    beat = _beat()
    age = time.time() - beat.get("t", 0)
    print(f"supervisor: {'RUNNING' if age < 120 else 'NOT RUNNING'} (heartbeat {age:.0f} s ago, pid {beat.get('pid')})")
    for k, w in (beat.get("watching") or {}).items():
        print(f"  watching {w['display']:<18} {w.get('viewers') or 0:>8,} viewers  rec {'ok' if w['recording'] else 'DOWN'}"
              f"  restarts {w['restarts']}  chat base {w['chat_base']}/s")
    for n, t in (beat.get("threads") or {}).items():
        print(f"  {n:<10} {time.time() - t['t']:>5.0f} s ago: {t['doing']}")
    from . import claude
    left = claude.paused()
    if left:
        print(f"Claude: usage limit, triage/edits paused until {time.strftime('%H:%M', time.localtime(time.time() + left))}")
    counts = db.q("SELECT status, COUNT(*) n FROM candidates WHERE created > ? GROUP BY status", time.time() - 86400)
    print("moments (24 h):", ", ".join(f"{c['status']} {c['n']}" for c in counts) or "none")
    day0 = time.time() - 86400
    for p in pipeline.platforms():
        posted = db.q("SELECT cand_id, url, posted_at, style FROM posts WHERE platform=? AND status='posted' AND posted_at>? ORDER BY posted_at", p, day0)
        waiting = db.one("SELECT COUNT(*) n FROM posts WHERE platform=? AND status IN ('queued','retry')", p)["n"]
        errs = db.q("SELECT cand_id, error FROM posts WHERE platform=? AND status IN ('retry','error') ORDER BY id DESC LIMIT 2", p)
        print(f"{p}: {len(posted)} posted in 24 h, {waiting} waiting")
        for r in posted:
            print(f"    {time.strftime('%H:%M', time.localtime(r['posted_at']))} [{r['style']}] {r['url']}")
        for e in errs:
            print(f"    ! {e['cand_id']}: {(e['error'] or '')[:140]}")
    slot = pipeline.current_slot()
    nxt = [s for s in pipeline.slots_today() if s.timestamp() > time.time()]
    print(f"slot now: {slot:%H:%M} UTC" if slot else "", f"| next: {nxt[0]:%H:%M} UTC" if nxt else "")
    lines = (LOGS / "gta.log").read_text(encoding="utf-8", errors="replace").splitlines()[-400:] if (LOGS / "gta.log").exists() else []
    errs = [l for l in lines if "ERROR" in l][-5:]
    if errs:
        print("last errors:\n  " + "\n  ".join(e[:200] for e in errs))
    from . import watchdog
    print(watchdog.summary())


def c_doctor(args):
    ok = True

    def check(name, fn):
        nonlocal ok
        try:
            r = fn()
            print(f"  OK   {name}{': ' + str(r) if r else ''}")
        except Exception as e:
            ok = False
            print(f"  FAIL {name}: {str(e)[:300]}")
    print("tools")
    for t in ("ffmpeg", "ffprobe", "streamlink", "yt-dlp", "node"):
        check(t, lambda t=t: subprocess.run([tool(t), "-version" if t.startswith("ff") else "--version"], capture_output=True,
                                            text=True, timeout=30).stdout.splitlines()[0][:60])
    check("node_modules (@playwright/mcp)", lambda: (ROOT / "node_modules" / "@playwright/mcp").exists() or (_ for _ in ()).throw(RuntimeError("run npm ci")))
    check("Kokoro voice model", lambda: (ROOT / "models" / "kokoro-v1.0.onnx").exists() or (_ for _ in ()).throw(RuntimeError("missing: setup.ps1 downloads it")))
    print("Claude Code")
    from . import claude

    def claude_ok():
        r = subprocess.run([claude.exe(), "-p", "--model", "haiku", "--output-format", "json", "--strict-mcp-config",
                            "--mcp-config", '{"mcpServers":{}}'], input="Reply with exactly: ok", capture_output=True,
                           text=True, encoding="utf-8", timeout=180, cwd=ROOT)
        j = json.loads(r.stdout)
        if j.get("is_error"):
            raise RuntimeError(j.get("result"))
        return f"{claude.exe()} answers '{j.get('result', '').strip()[:20]}'"
    check("claude -p (signed in)", claude_ok)
    print("browser (Playwright Extension, Chrome profile " + os.environ.get("CHROME_PROFILE_DIR", "?") + ")")
    from . import browser

    def yt():
        r = browser.run_code(code="""async (page) => { await page.goto("https://studio.youtube.com/", { waitUntil: "domcontentloaded" });
          await page.waitForTimeout(4000); return { url: page.url(), title: await page.title() }; }""", per_call_timeout=120)
        if "channel-appeal" in r["url"] or "accounts.google" in r["url"]:
            raise RuntimeError(f"wrong/no YouTube login in this profile: {r['url']}")
        return f"{r['title']} {r['url'][:70]}"
    check("YouTube Studio logged in", yt)
    print("Instagram (InstaAutoDM)")

    def ig():
        r = subprocess.run(["node", str(ROOT / "uploader" / "instagram.mjs"), "limit"], capture_output=True, text=True, timeout=60, cwd=ROOT)
        j = json.loads(r.stdout.strip().splitlines()[-1])
        if not j.get("ok"):
            raise RuntimeError(j.get("error"))
        return f"@{j.get('account')}: {j.get('used')}/{j.get('total')} API posts used in 24 h"
    check("AutoDM API + Instagram publish permission", ig)
    print("streams")
    from . import discover
    check("Twitch + YouTube discovery", lambda: ", ".join(f"{s['display']} {s['viewers']:,}" for s in discover.scan()[:4]) or "no eligible streams right now")
    print("ALL GOOD" if ok else "SOMETHING NEEDS FIXING (see FAIL lines)")
    return 0 if ok else 1


def c_discover(args):
    from . import discover
    r = discover.scan()
    pick = {s["key"] for s in discover.choose(r, [])}
    for s in r:
        print(f"{'*' if s['key'] in pick else ' '} {s['platform']:<7} {s['display']:<20} {s['viewers']:>8,}  {s['title'][:70]}")


def c_list(args):
    from . import db
    st = args[0] if args else None
    rows = db.q("SELECT * FROM candidates " + ("WHERE status=? " if st else "") + "ORDER BY created DESC LIMIT 40", *([st] if st else []))
    for r in rows:
        print(f"{r['id']:<38} {r['status']:<9} score {r['score']:.2f} triage {r['triage_score'] or '-':<3} {r['style'] or '':<9} {(r['reason'] or '')[:60]}")


def c_render(args):
    from . import render
    from .config import CLIPS
    r = render.render(CLIPS / args[0])
    print(json.dumps(r))
    print(f"preview: data/clips/{args[0]}/preview.jpg")


def c_transcribe(args):
    from . import transcribe
    from .config import CLIPS
    tr = transcribe.run(CLIPS / args[0])
    print(json.dumps({"language": tr["language"], "words": len(tr["words"]), "speech_seconds": tr["speech_seconds"]}))


def c_edit(args):
    from . import db, pipeline
    cid = args[0]
    c = db.cand(cid)
    if not c:
        print("no such candidate")
        return 1
    if c["status"] not in ("keep", "ready", "edited", "failed", "rejected"):
        print(f"status is {c['status']}")
    pipeline.edit_one(force_id=cid, style=_opt(args, "--style"))
    print(db.cand(cid)["status"])


def c_publish(args):
    from . import db, pipeline, publish
    from .config import CLIPS
    cid = args[0]
    to = (_opt(args, "--to") or ",".join(pipeline.platforms())).split(",")
    d = CLIPS / cid
    for p in to:
        if p == "youtube":
            print(publish.youtube(d, visibility="private" if _flag(args, "--private") else None)[0])
        elif p == "instagram":
            print(publish.instagram(d, test=_flag(args, "--test"))[0])
        elif p == "tiktok":
            print(publish.tiktok(d)[0])
        if not _flag(args, "--private") and not _flag(args, "--test"):
            db.x("INSERT OR IGNORE INTO posts(cand_id, platform, status, style) VALUES(?,?,?,?)", cid, p, "posted",
                 (db.cand(cid) or {}).get("style"))
            db.x("UPDATE posts SET status='posted', posted_at=? WHERE cand_id=? AND platform=?", time.time(), cid, p)


def c_post_now(args):
    from . import db, pipeline
    pipeline.queue_edited()
    for p in pipeline.platforms():
        rows = db.q("""SELECT p.*, c.triage_score, c.onset_ts, c.clip_dir FROM posts p JOIN candidates c ON c.id=p.cand_id
                       WHERE p.platform=? AND p.status IN ('queued','retry') ORDER BY c.triage_score DESC""", p)
        if rows:
            print(pipeline.post_one(rows[0], pipeline.current_slot()))


def c_channel_setup(args):
    from . import browser, publish
    y = SEO["youtube"]
    job = {"channel_id": os.environ.get("YOUTUBE_CHANNEL_ID") or y["channel_id"], "keywords": y["channel_keywords"], "description": y["channel_description"],
           "defaults": y["upload_defaults"]}
    code = publish.build_code("youtube_channel.js", job, DATA / "jobs" / "channel-setup.js")
    print(json.dumps(browser.run_code(filename=code, per_call_timeout=400), indent=1, ensure_ascii=False))


def c_report(args):
    from . import db
    rows = db.q("SELECT * FROM posts WHERE platform='youtube' AND status='posted' AND url IS NOT NULL")
    for r in rows:
        if r["views_at"] and time.time() - r["views_at"] < 3 * 3600:
            continue
        out = subprocess.run([tool("yt-dlp"), "--skip-download", "--print", "%(view_count)s", r["url"]], capture_output=True, text=True, timeout=90)
        try:
            db.x("UPDATE posts SET views=?, views_at=? WHERE id=?", int(out.stdout.strip().splitlines()[-1]), time.time(), r["id"])
        except (ValueError, IndexError):
            pass
    rows = db.q("SELECT style, views, posted_at FROM posts WHERE platform='youtube' AND status='posted' AND views IS NOT NULL")
    by = {}
    for r in rows:
        if time.time() - r["posted_at"] >= 24 * 3600:          # compare only videos at least a day old
            by.setdefault(r["style"] or "?", []).append(r["views"])
    print("YouTube views per style (videos >= 24 h old):")
    for st, v in sorted(by.items(), key=lambda kv: -sorted(kv[1])[len(kv[1]) // 2]):
        v = sorted(v)
        print(f"  {st:<9} n={len(v):<3} median {v[len(v) // 2]:>8,}  mean {sum(v) // len(v):>8,}  best {v[-1]:>8,}")
    days = S["styles"]["ab_report_after_days"]
    if not by:
        print(f"  (nothing old enough yet: run again after {days} days of posting)")


def _task_xml(desc, script, interval, logon, limit):
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.4" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>{desc}</Description></RegistrationInfo>
  <Triggers>
    {'<LogonTrigger><Enabled>true</Enabled><Delay>PT1M</Delay></LogonTrigger>' if logon else ''}
    <TimeTrigger><Repetition><Interval>{interval}</Interval></Repetition><StartBoundary>2026-01-01T00:00:00</StartBoundary><Enabled>true</Enabled></TimeTrigger>
  </Triggers>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries><StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <ExecutionTimeLimit>{limit}</ExecutionTimeLimit><Hidden>true</Hidden>
    <RestartOnFailure><Interval>PT1M</Interval><Count>999</Count></RestartOnFailure>
    <StartWhenAvailable>true</StartWhenAvailable><WakeToRun>false</WakeToRun>
  </Settings>
  <Actions><Exec><Command>powershell.exe</Command>
    <Arguments>-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "{ROOT / script}"</Arguments>
    <WorkingDirectory>{ROOT}</WorkingDirectory></Exec></Actions>
</Task>"""


def c_task(args):
    from .watchdog import TASK
    tasks = {TASK: _task_xml("Keeps the GTA 6 clip machine (gta run) alive", "run.ps1", "PT10M", True, "PT0S"),
             TASK + " watchdog": _task_xml("GTA 6 clip machine health check (Claude only when something stays broken)",
                                           "watchdog.ps1", "PT20M", False, "PT30M")}
    for name, xml in tasks.items():
        if args and args[0] == "remove":
            subprocess.run(["schtasks", "/Delete", "/TN", name, "/F"])
            continue
        f = DATA / "task.xml"
        f.write_text(xml, encoding="utf-16")
        r = subprocess.run(["schtasks", "/Create", "/TN", name, "/XML", str(f), "/F"], capture_output=True, text=True)
        print(name + ": " + (r.stdout or r.stderr).strip())


def c_watchdog(args):
    from . import watchdog
    found = watchdog.check()
    print(watchdog.summary())
    return 1 if found else 0


COMMANDS = {"run": c_run, "status": c_status, "doctor": c_doctor, "discover": c_discover, "list": c_list,
            "render": c_render, "transcribe": c_transcribe, "edit": c_edit, "publish": c_publish, "post-now": c_post_now,
            "channel-setup": c_channel_setup, "report": c_report, "task": c_task,
            "watchdog": c_watchdog}
