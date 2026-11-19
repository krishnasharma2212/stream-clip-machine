"""Drives the logged-in Chrome profile through the Playwright MCP server in extension mode.

The Playwright Extension (installed in the Chrome profile CHROME_PROFILE_DIR, logged in to YouTube/TikTok) relays
CDP to the MCP server; PLAYWRIGHT_MCP_EXTENSION_TOKEN skips its "allow?" dialog.

Tabs: the extension gives every MCP *connection* its own tab (tested: --shared-browser-context doesn't change
that in extension mode). So:
  * the 24/7 supervisor calls keep_open() once: ONE connection for its whole life, every upload reuses its tab;
  * a one-off call (CLI, tests) opens a connection, does its work and closes its tab at the end;
  * a Claude fallback session gets mcp_config() and is told to close its tab when done.
One user at a time: everything goes through locked().
"""
import asyncio
import contextlib
import json
import os
import threading
import time
from pathlib import Path

from .config import DATA, ROOT, env

CLI = ROOT / "node_modules" / "@playwright" / "mcp" / "cli.js"
LOCK = DATA / "browser.lock"
OUT = DATA / "mcp-output"


def server_args(background=True):
    # --background: never activate the tab or focus Chrome. A hidden tab doesn't paint, so the upload scripts
    # (uploader/bg.js) drive animation frames themselves and use plain DOM + keyboard, never Playwright locators.
    # background=False only for the Claude fallback, whose normal click tools need a visible tab.
    a = [str(CLI), "--extension", "--output-dir", str(OUT), "--timeout-action", "15000"]
    if background:
        a.insert(2, "--background")
    prof = env("CHROME_PROFILE_DIR")
    if prof:
        a += ["--profile-dir-name", prof]
    return a


def server_env():
    tok = env("PLAYWRIGHT_MCP_EXTENSION_TOKEN")
    if not tok:
        raise RuntimeError("PLAYWRIGHT_MCP_EXTENSION_TOKEN is empty in .env (copy it from the Playwright Extension page)")
    return {"PLAYWRIGHT_MCP_EXTENSION_TOKEN": tok}


def _params():
    from mcp import StdioServerParameters
    OUT.mkdir(parents=True, exist_ok=True)
    return StdioServerParameters(command="node", args=server_args(), env=server_env(), cwd=str(ROOT))


def mcp_config(background=False):
    """Claude Code --mcp-config file with only this Playwright server (written to data/, holds the token)."""
    f = DATA / ("mcp-bg.json" if background else "mcp.json")
    f.write_text(json.dumps({"mcpServers": {"playwright": {
        "type": "stdio", "command": "node", "args": server_args(background), "env": server_env()}}}, indent=1), encoding="utf-8")
    return f


@contextlib.contextmanager
def locked(wait=1800):
    """Exclusive use of the browser (stale locks of dead processes are taken over)."""
    t0 = time.time()
    while True:
        try:
            fd = os.open(LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            break
        except FileExistsError:
            try:
                pid = int(LOCK.read_text() or 0)
            except (OSError, ValueError):
                pid = 0
            if pid != os.getpid() and (not _alive(pid) or time.time() - LOCK.stat().st_mtime > 3 * 3600):
                LOCK.unlink(missing_ok=True)
                continue
            if time.time() - t0 > wait:
                raise TimeoutError("browser is busy (data/browser.lock)")
            time.sleep(5)
    try:
        yield
    finally:
        LOCK.unlink(missing_ok=True)


def _alive(pid):
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code))
        ctypes.windll.kernel32.CloseHandle(h)
        return code.value == 259                                     # STILL_ACTIVE
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


async def _do(client, calls, per_call_timeout):
    results = []
    for name, args in calls:
        r = await client.call_tool(name, args, read_timeout_seconds=per_call_timeout)
        text = "\n".join(getattr(b, "text", "") for b in (r.content or []))
        results.append({"tool": name, "error": bool(r.is_error), "text": text})
        if r.is_error:
            break
    return results


class _Persistent:
    """One MCP connection (= one tab) kept open in a background event loop for the life of the process."""

    def __init__(self):
        self.loop = asyncio.new_event_loop()
        self.client = None
        self.stop = None
        self.ready = threading.Event()
        self.error = None
        threading.Thread(target=self.loop.run_forever, daemon=True, name="browser").start()
        self._connect()

    def _connect(self):
        self.ready.clear()
        self.error = None
        asyncio.run_coroutine_threadsafe(self._hold(), self.loop)
        if not self.ready.wait(90) or self.error:
            raise RuntimeError(f"couldn't connect to the Playwright Extension: {self.error or 'timeout'}")

    async def _hold(self):
        from mcp import Client
        self.stop = asyncio.Event()
        try:
            async with Client(_params(), read_timeout_seconds=900) as c:
                self.client = c
                self.ready.set()
                await self.stop.wait()
        except Exception as e:   # connection lost or never made
            self.error = e
            self.ready.set()
        finally:
            self.client = None

    def call(self, calls, per_call_timeout, total_timeout):
        for attempt in (1, 2):
            if self.client is None:
                self._connect()
            fut = asyncio.run_coroutine_threadsafe(_do(self.client, calls, per_call_timeout), self.loop)
            try:
                return fut.result(total_timeout)
            except Exception:
                if attempt == 2:
                    raise
                self.close()          # broken connection: reconnect once (that opens a fresh tab)

    def close(self):
        if self.stop is not None:
            self.loop.call_soon_threadsafe(self.stop.set)
        for _ in range(50):
            if self.client is None:
                break
            time.sleep(0.1)


_KEEP = None


def keep_open():
    """Supervisor: hold one browser connection (one tab) for the life of this process."""
    global _KEEP
    if _KEEP is None:
        _KEEP = _Persistent()
    return _KEEP


async def _oneshot(calls, per_call_timeout, close_tab):
    from mcp import Client
    async with Client(_params(), read_timeout_seconds=per_call_timeout) as c:
        try:
            return await _do(c, calls, per_call_timeout)
        finally:
            if close_tab:   # this connection's tab: don't leave it behind
                with contextlib.suppress(Exception):
                    await c.call_tool("browser_run_code_unsafe", {"code": "async (page) => { await page.close(); return 'closed'; }"},
                                      read_timeout_seconds=20)


def call(calls, per_call_timeout=900, total_timeout=1800, lock=True, close_tab=True):
    """calls = [(tool_name, {args}), ...]. Returns [{tool, error, text}].
    Uses the supervisor's kept-open tab when there is one, else a one-off connection whose tab is closed after."""
    def go():
        if _KEEP is not None:
            return _KEEP.call(calls, per_call_timeout, total_timeout)
        return asyncio.run(asyncio.wait_for(_oneshot(calls, per_call_timeout, close_tab), total_timeout))
    if not lock:
        return go()
    with locked():
        return go()


def run_code(code=None, filename=None, url=None, **kw):
    """Optional navigate, then one browser_run_code_unsafe. Returns the code's return value (parsed JSON if it is)."""
    calls = []
    if url:
        calls.append(("browser_navigate", {"url": url}))
    calls.append(("browser_run_code_unsafe", {"filename": str(filename)} if filename else {"code": code}))
    res = call(calls, **kw)
    last = res[-1]
    if last["error"]:
        raise RuntimeError(f"{last['tool']} failed: {last['text'][:1500]}")
    return parse_result(last["text"])


def parse_result(text):
    """Playwright MCP wraps results as '### Result\\n<json>\\n### Ran Playwright code...'."""
    body = text
    if "### Result" in text:
        body = text.split("### Result", 1)[1].split("\n### ", 1)[0].strip()
    try:
        return json.loads(body)
    except (ValueError, TypeError):
        return body


def js_job(template: Path, job: dict, out: Path):
    """Copy a JS template with `const JOB = __JOB__;` filled in (the run_code VM can't read files or argv)."""
    src = template.read_text(encoding="utf-8")
    if "__JOB__" not in src:
        raise ValueError(f"{template.name} has no __JOB__ placeholder")
    out.write_text(src.replace("__JOB__", json.dumps(job, ensure_ascii=False)), encoding="utf-8")
    return out
