"""gta watchdog: its own Windows task runs it every 20 min (`gta task install`).

Healthy machine = a few pure-Python checks, zero Claude tokens. A problem only costs tokens when it is still there
on the next check, wasn't handled in the last `cooldown_hours`, and today's `max_per_day` isn't used up. Then one
short headless Claude session (settings claude.watchdog: Sonnet, low effort) gets the evidence already gathered in
its prompt, fixes what it can and says whether to restart `gta run`. Results: [watchdog] lines in logs/gta.log and
data/watchdog.json (the last one is shown by `gta status`).
"""
import datetime as dt
import json
import os
import shutil
import subprocess
import time

from .config import DATA, LOGS, ROOT, S
from .log import err, log

W = S["claude"].get("watchdog", {})
STATE = DATA / "watchdog.json"
TASK = "GTA6 clip machine"
SCHEMA = {"type": "object", "required": ["fixed", "restart", "summary"], "properties": {
    "fixed": {"type": "boolean"}, "restart": {"type": "boolean"}, "summary": {"type": "string"}}}


def _beat():
    try:
        return json.loads((DATA / "heartbeat.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _tail(path, n):
    try:
        return path.read_text(encoding="utf-8", errors="replace").splitlines()[-n:]
    except OSError:
        return []


def _slots_missed(since):
    """Post slots that started after `since` and are over 45 min old (a post had time to go out)."""
    now = dt.datetime.now(dt.timezone.utc)
    n = 0
    for back in (2, 1, 0):
        day = now - dt.timedelta(days=back)
        for s in S["publish"]["slots_utc"]:
            h, m = map(int, s.split(":"))
            t = day.replace(hour=h, minute=m, second=0, microsecond=0).timestamp()
            n += since < t < now.timestamp() - 2700
    return n


def problems():
    """{key: description}. Keys stay the same while the same problem lasts (that's what strikes count)."""
    from . import db, pipeline
    out = {}
    free = shutil.disk_usage(DATA).free / 1e9
    if free < W.get("min_free_gb", 15):
        out["disk_low"] = f"only {free:.1f} GB free on the data drive"
    beat = _beat()
    age = time.time() - beat.get("t", 0)
    if age > 900:
        out["supervisor_down"] = f"no heartbeat for {age / 60:.0f} min (the 10-min task should restart `gta run`)"
        return out
    for n, t in (beat.get("threads") or {}).items():
        a = time.time() - t["t"]
        if a > 3600:
            out[f"stuck:{n}"] = f"thread {n} silent for {a / 60:.0f} min, last doing: {str(t['doing'])[:150]}"
    watching = beat.get("watching") or {}
    if not watching:
        out["not_watching"] = "supervisor is running but watches no stream"
    elif not any(w["recording"] for w in watching.values()):
        out["recording_down"] = "every recorder is DOWN: " + ", ".join(w["display"] for w in watching.values())
    for p in pipeline.platforms():
        last = db.one("SELECT MAX(posted_at) t FROM posts WHERE platform=? AND status='posted'", p)["t"] or 0
        missed = _slots_missed(max(last, time.time() - 86400))
        if missed >= 2:
            waiting = db.one("SELECT COUNT(*) n FROM posts WHERE platform=? AND status IN ('queued','retry')", p)["n"]
            out[f"no_posts:{p}"] = (f"{p}: {missed} slots passed with no post, {waiting} clips waiting"
                                    + (" (posting is failing)" if waiting else " (nothing edited to post)"))
        errs = db.q("SELECT id FROM posts WHERE platform=? AND status='error' AND id > ?", p,
                    db.kv_get(f"watchdog_err_seen:{p}", 0))
        if len(errs) >= 2:
            out[f"post_errors:{p}:{errs[-1]['id']}"] = f"{p}: {len(errs)} posts gave up with an error"
    return out


def _load():
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def check():
    st = _load()
    now = time.time()
    found = problems()
    seen = st.get("seen", {})
    seen = {k: seen.get(k, now) for k in found}                 # first time each current problem was seen
    handled = {k: t for k, t in st.get("handled", {}).items() if now - t < W.get("cooldown_hours", 4) * 3600}
    sessions = [t for t in st.get("sessions", []) if now - t < 86400]
    due = {k: v for k, v in found.items() if now - seen[k] >= 600 and k not in handled}   # 2nd check or later
    st.update(t=now, seen=seen, handled=handled, sessions=sessions, problems=found)
    if not found:
        st["ok_since"] = st.get("ok_since") or now
    else:
        st["ok_since"] = None
        log("watchdog", "problems: " + " | ".join(found.values()))
    from . import claude
    if due and len(sessions) >= W.get("max_per_day", 3):
        log("watchdog", f"not starting Claude: {len(sessions)} sessions in 24 h already (max_per_day)")
    elif due and claude.paused():
        log("watchdog", "not starting Claude: usage limit pause")
    elif due:
        st["sessions"].append(now)
        st["last"] = fix(due)
        for k in due:
            handled[k] = now
            if k.startswith("post_errors:"):
                _, p, mx = k.split(":")
                from . import db
                db.kv_set(f"watchdog_err_seen:{p}", int(mx))
    STATE.write_text(json.dumps(st, indent=1), encoding="utf-8")
    return found


def _sh(*cmd):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180, cwd=ROOT)
        return (r.stdout + r.stderr).strip()
    except Exception as e:
        return f"({e})"


def fix(due):
    from . import claude
    py = str(ROOT / ".venv" / "Scripts" / "python.exe")
    status = _sh(py, "-m", "gta", "status")
    errs, last = [], None
    for line in reversed(_tail(LOGS / "gta.log", 3000)):     # newest first, one line per distinct error
        if "ERROR" in line:
            key = line[15:90]
            if key != last:
                errs.append(line[:300])
            last = key
        if len(errs) >= 25:
            break
    run_out = "\n".join(_tail(LOGS / "run.out.log", 30)) if "supervisor_down" in due else "(supervisor is running)"
    prompt = (ROOT / "prompts" / "watchdog.md").read_text(encoding="utf-8")
    for k, v in {"{problems}": "\n".join(f"- {v}" for v in due.values()), "{status}": status[-3000:],
                 "{errors}": "\n".join(reversed(errs)) or "(none)", "{run_out}": run_out[-2500:],
                 "{previous}": (_load().get("last") or {}).get("summary", "(none)")}.items():
        prompt = prompt.replace(k, v)
    gta = ".venv/Scripts/python -m gta"
    allowed = [f"Read({d}/**)" for d in ("gta", "uploader", "config", "prompts", "logs")] + [
        "Read(README.md)", "Read(RESEARCH.md)", "Edit(gta/**)", "Edit(uploader/**)", "Edit(config/settings.yaml)",
        f"Bash({gta} status)", f"Bash({gta} doctor)", f"Bash({gta} discover)", f"Bash({gta} list:*)",
        "PowerShell(.\\gta.cmd status)", "PowerShell(.\\gta.cmd doctor)", "PowerShell(.\\gta.cmd discover)"]
    log("watchdog", f"starting Claude for: {', '.join(due)}")
    r = claude.run("watchdog", prompt, allowed=allowed, json_schema=SCHEMA, name="watchdog",
                   timeout_min=W.get("timeout_minutes", 15))
    d = r.get("data") or {}
    res = {"t": time.time(), "problems": list(due.values()), "ok": r["ok"], "fixed": bool(d.get("fixed")),
           "restart": bool(d.get("restart")), "summary": (d.get("summary") or r["text"] or "")[:600]}
    log("watchdog", f"Claude: {'fixed' if res['fixed'] else 'not fixed'}{', restarting' if res['restart'] else ''}: "
                    f"{res['summary'][:300]}")
    if res["restart"] or "supervisor_down" in due:
        restart()
    return res


def restart():
    """Stop `gta run` (and its recorders) and start the task again: picks up code/settings changes."""
    from .browser import _alive
    pid = _beat().get("pid") or 0
    if pid and _alive(pid):
        _sh("taskkill", "/PID", str(pid), "/T", "/F")
        time.sleep(5)
    (DATA / "supervisor.lock").unlink(missing_ok=True)
    out = _sh("schtasks", "/Run", "/TN", TASK)
    log("watchdog", f"restarted gta run: {out[:120]}")


def summary():
    st = _load()
    if not st:
        return "watchdog: never ran (gta task install adds it)"
    age = (time.time() - st.get("t", 0)) / 60
    s = f"watchdog: checked {age:.0f} min ago, " + ("all OK" if not st.get("problems") else
                                                    f"{len(st['problems'])} problem(s): " + " | ".join(st["problems"].values()))
    if st.get("last"):
        L = st["last"]
        s += f"\n  last Claude fix {time.strftime('%m-%d %H:%M', time.localtime(L['t']))}: {L['summary'][:200]}"
    return s
