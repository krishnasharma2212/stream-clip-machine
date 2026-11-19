"""Runs Claude Code headless (`claude -p`) for the three jobs that need judgment: triage, edit, publish fix.

Each session: the job's model + effort from settings `claude`, prompt on stdin, only the tools it needs
(--permission-mode dontAsk: anything not allowed is refused, nothing ever waits for a click), no MCP servers
except the Playwright one for publish fixes, project settings only (no user plugins/hooks), JSON output.
Uses the subscription login of whoever is signed in to Claude Code on this machine.
"""
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from .config import DATA, LOGS, LOW, ROOT, S, env
from .log import err, log

CFG = S["claude"]
EMPTY_MCP = DATA / "mcp-none.json"


def exe():
    """The real claude.exe (calling the npm .cmd shim mangles JSON/parentheses through cmd.exe)."""
    if CFG.get("bin") and CFG["bin"] != "claude" and Path(CFG["bin"]).exists():
        return CFG["bin"]
    npm = Path(os.environ.get("APPDATA", "")) / "npm" / "node_modules" / "@anthropic-ai" / "claude-code" / "bin" / "claude.exe"
    if npm.exists():
        return str(npm)
    for name in ("claude.exe", "claude"):
        p = shutil.which(name)
        if p:
            return p
    raise RuntimeError("Claude Code not found: install it (setup.ps1) and sign in once with `claude`")


def _reset_ts(text):
    """'... limit . resets 12:50am (Asia/Kolkata)' / 'resets Thu 05:29' -> unix time (+2 min). Unknown: 30 min."""
    m = re.search(r"resets\s+(?:(mon|tue|wed|thu|fri|sat|sun)\w*\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)?(?:\s*\(([\w/+-]+)\))?",
                  text, re.I)
    if not m:
        return time.time() + 1800
    day, h, mi, ap, zone = m.groups()
    tz = None
    if zone:
        try:
            from zoneinfo import ZoneInfo
            tz = ZoneInfo(zone)
        except Exception:
            tz = None                                  # no tz database: the machine's local time
    now = dt.datetime.now(tz) if tz else dt.datetime.now()
    h = int(h)
    if ap:
        h = h % 12 + (12 if ap.lower() == "pm" else 0)
    t = now.replace(hour=h % 24, minute=int(mi or 0), second=0, microsecond=0)
    if day:
        t += dt.timedelta(days=(["mon", "tue", "wed", "thu", "fri", "sat", "sun"].index(day.lower()[:3]) - now.weekday()) % 7)
    if t <= now:
        t += dt.timedelta(days=7 if day else 1)
    return min(t.timestamp(), time.time() + 7 * 86400) + 120


def paused():
    """Seconds left until the Claude usage limit resets (0 = Claude jobs may run)."""
    from . import db
    return max(0.0, (db.kv_get("claude_paused_until", 0) or 0) - time.time())


def run(job, prompt, *, allowed, mcp_config=None, json_schema=None, name=None, timeout_min=None):
    """job: 'triage' | 'edit' | 'publish_fix' (model/effort from settings). Returns dict(ok, text, data, raw, limit).
    While the subscription's usage limit is hit, returns at once (limit=True) without starting a session."""
    left = paused()
    if left:
        return {"ok": False, "text": f"Claude usage limit: paused {left / 60:.0f} more min", "data": None, "raw": None,
                "limit": True}
    c = CFG[job]
    EMPTY_MCP.write_text('{"mcpServers": {}}', encoding="utf-8")
    cmd = [exe(), "-p", "--model", c["model"], "--effort", c.get("effort", "medium"),
           "--permission-mode", "dontAsk", "--allowedTools", *allowed,
           "--strict-mcp-config", "--mcp-config", str(mcp_config or EMPTY_MCP),
           "--setting-sources", "project,local", "--output-format", "json"]
    if c.get("fallback"):
        cmd += ["--fallback-model", c["fallback"]]
    if json_schema:
        cmd += ["--json-schema", json.dumps(json_schema)]
    if name:
        cmd += ["--name", name]
    envv = {**os.environ, "ENABLE_CLAUDEAI_MCP_SERVERS": "false", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"}
    if not env("GTA_USE_API_KEY"):            # subscription login by default, never a stray API key
        envv.pop("ANTHROPIC_API_KEY", None)
    t0 = time.time()
    tmo = 60 * (timeout_min or CFG.get("timeout_minutes", 35))
    try:
        r = subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           cwd=ROOT, env=envv, timeout=tmo, creationflags=LOW)
    except subprocess.TimeoutExpired:
        err("claude", f"{job} {name or ''}: timed out after {tmo // 60} min")
        return {"ok": False, "text": "timeout", "data": None, "raw": None}
    stamp = time.strftime("%Y%m%d-%H%M%S")
    (LOGS / "claude").mkdir(exist_ok=True)
    (LOGS / "claude" / f"{stamp}-{job}-{name or 'x'}.json").write_text(r.stdout or r.stderr, encoding="utf-8")
    try:
        out = json.loads(r.stdout)
    except ValueError:
        out = {"result": (r.stderr or r.stdout)[-2000:], "is_error": True}
        err("claude", f"{job}: no JSON output (exit {r.returncode}): {(r.stderr or r.stdout)[-400:]}")
    text = out.get("result") or ""
    data = out.get("structured_output")
    ok = not out.get("is_error") and r.returncode == 0
    low = text.lower()
    limit = "limit" in low and ("hit" in low or "reset" in low or "reached" in low) and len(text) < 400
    if limit:                                          # pause every Claude job until the window resets
        from . import db
        until = _reset_ts(text)
        db.kv_set("claude_paused_until", until)
        err("claude", f"usage limit hit: triage/edit/upload fixes paused until {time.strftime('%H:%M', time.localtime(until))}"
                      f" (recording, detection and scripted posting keep running): {text[:120]}")
    log("claude", f"{job} {name or ''}: {'ok' if ok else 'FAILED'} in {time.time() - t0:.0f} s, "
                  f"{out.get('num_turns', '?')} turns{' (usage limit)' if limit else ''}")
    return {"ok": ok and not limit, "text": text, "data": data, "raw": out, "limit": limit}
