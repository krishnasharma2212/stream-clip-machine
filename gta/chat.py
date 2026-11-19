"""Live chat readers. Each calls on_msg(stream_key, ts, author, text) for every chat message.

Twitch: one anonymous read-only IRC connection (justinfan) for all watched channels: no account, no key
(tested 2026-11-18; ~100 msgs/12 s on xQc). YouTube: yt-dlp's live_chat downloader writes the chat as it happens;
we tail that file (the chat-downloader library is broken on current YouTube).
"""
import collections
import json
import random
import socket
import subprocess
import threading
import time

from .config import DATA, NO_WINDOW, tool
from .log import err, log

BOTS = {"nightbot", "streamelements", "fossabot", "moobot", "streamlabs", "wizebot", "soundalerts", "sery_bot",
        "botrixoficial", "kofistreambot", "pokemoncommunitygame", "blerp", "own3d", "frostytoolsdotcom", "botbandera"}


class TwitchChat(threading.Thread):
    def __init__(self, on_msg):
        super().__init__(daemon=True, name="twitch-chat")
        self.on_msg = on_msg
        self.want = set()        # channel logins we should be in
        self.joined = set()
        self.sock = None
        self.lock = threading.Lock()
        self.stop_flag = False
        self.q = collections.deque()  # raw PRIVMSG lines: the reader only reads, _consume parses

    def set_channels(self, logins):
        with self.lock:
            self.want = {c.lower() for c in logins}

    def _send(self, line):
        self.sock.send((line + "\r\n").encode("utf-8"))

    def _sync(self):
        with self.lock:
            add, drop = self.want - self.joined, self.joined - self.want
        for c in add:
            self._send(f"JOIN #{c}")
            self.joined.add(c)
            log("chat", f"twitch joined #{c}")
        for c in drop:
            self._send(f"PART #{c}")
            self.joined.discard(c)

    def run(self):
        threading.Thread(target=self._consume, daemon=True, name="twitch-parse").start()
        backoff = 2
        while not self.stop_flag:
            last_srv = ""
            try:
                # big kernel buffer + a reader that only reads: Twitch drops "slow consumers", and a busy CPU
                # (transcription, 4 recordings) during a LOL flood made this one slow
                self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 << 20)
                self.sock.settimeout(10)
                self.sock.connect(("irc.chat.twitch.tv", 6667))
                self.sock.settimeout(1.0)
                self._send("CAP REQ :twitch.tv/tags twitch.tv/commands")
                self._send("PASS SCHMOOPIIE")
                self._send(f"NICK justinfan{random.randint(10000, 99999)}")
                self.joined = set()
                buf, last_rx, t_conn = b"", time.time(), time.time()
                while not self.stop_flag:
                    self._sync()
                    try:
                        data = self.sock.recv(1 << 20)
                        if not data:
                            raise ConnectionError(f"closed by server{' after ' + last_srv[:80] if last_srv else ''}")
                        last_rx = time.time()
                        buf += data
                    except socket.timeout:
                        if time.time() - last_rx > 330:
                            raise ConnectionError("no data for 5 min")
                        continue
                    *lines, buf = buf.split(b"\r\n")
                    for raw in lines:
                        if raw.startswith(b"PING"):
                            self._send("PONG :tmi.twitch.tv")
                        elif b" PRIVMSG #" in raw:
                            self.q.append(raw)
                        elif b" RECONNECT" in raw or b" NOTICE " in raw:
                            last_srv = raw.decode("utf-8", "replace")
                    if time.time() - t_conn > 60:
                        backoff = 2               # stable for a minute: next reconnect is quick again
            except Exception as e:
                err("chat", f"twitch IRC: {e}; reconnecting in {backoff}s")
                try:
                    self.sock.close()
                except Exception:
                    pass
                time.sleep(backoff)
                backoff = min(backoff * 2, 8)    # every second offline is lost chat

    def _consume(self):
        while not self.stop_flag:
            try:
                raw = self.q.popleft()
            except IndexError:
                time.sleep(0.05)
                continue
            try:
                self._line(raw.decode("utf-8", "replace"))
            except Exception:
                pass

    def _line(self, ln):
        if ln.startswith("PING"):
            self._send("PONG :tmi.twitch.tv")
            return
        if " PRIVMSG #" not in ln:
            return
        tags = {}
        if ln.startswith("@"):
            raw, ln = ln[1:].split(" ", 1)
            for kv in raw.split(";"):
                k, _, v = kv.partition("=")
                tags[k] = v
        try:
            prefix, rest = ln.split(" PRIVMSG #", 1)
            chan, text = rest.split(" :", 1)
        except ValueError:
            return
        user = tags.get("display-name") or prefix.lstrip(":").split("!")[0]
        if user.lower() in BOTS:
            return
        ts = int(tags.get("tmi-sent-ts", "0")) / 1000 or time.time()
        self.on_msg(f"twitch:{chan.lower()}", ts, tags.get("user-id") or user.lower(), text)


class YouTubeChat(threading.Thread):
    """yt-dlp writes <dir>/chat.live_chat.json(.part) line by line; we follow it."""

    def __init__(self, key, url, on_msg):
        super().__init__(daemon=True, name=f"yt-chat-{key}")
        self.key, self.url, self.on_msg = key, url, on_msg
        self.dir = DATA / "chat" / key.replace(":", "_")
        self.proc = None
        self.stop_flag = False

    def stop(self):
        self.stop_flag = True
        if self.proc and self.proc.poll() is None:
            self.proc.kill()

    def run(self):
        while not self.stop_flag:
            self.dir.mkdir(parents=True, exist_ok=True)
            for f in self.dir.glob("*"):
                f.unlink(missing_ok=True)
            self.proc = subprocess.Popen([tool("yt-dlp"), "--skip-download", "--write-subs", "--sub-langs", "live_chat",
                                          "-o", str(self.dir / "chat"), self.url],
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
            self._follow()
            if not self.stop_flag:
                time.sleep(10)

    def _follow(self):
        f, pos, t0 = None, 0, time.time()
        while not self.stop_flag:
            if f is None:
                cands = sorted(self.dir.glob("chat.live_chat.json*"), key=lambda p: p.stat().st_mtime)
                cands = [c for c in cands if "Frag" not in c.name]
                if not cands:
                    if self.proc.poll() is not None or time.time() - t0 > 120:
                        return
                    time.sleep(1)
                    continue
                f, pos = cands[-1], 0
            try:
                size = f.stat().st_size
            except FileNotFoundError:
                f = None
                continue
            if size > pos:
                with open(f, "r", encoding="utf-8", errors="replace") as fh:
                    fh.seek(pos)
                    chunk = fh.read()
                    pos = fh.tell()
                lines = chunk.split("\n")
                if not chunk.endswith("\n"):     # half-written line: read it again next time
                    pos -= len(lines[-1].encode("utf-8"))
                    lines = lines[:-1]
                for ln in lines:
                    self._parse(ln)
            elif self.proc.poll() is not None:
                return
            time.sleep(0.5)

    def _parse(self, ln):
        if not ln.strip():
            return
        try:
            d = json.loads(ln)
        except ValueError:
            return
        acts = d.get("replayChatItemAction", {}).get("actions") or d.get("actions") or []
        for a in acts:
            item = a.get("addChatItemAction", {}).get("item", {})
            r = item.get("liveChatTextMessageRenderer") or item.get("liveChatPaidMessageRenderer")
            if not r:
                continue
            parts = []
            for run in r.get("message", {}).get("runs", []):
                if "text" in run:
                    parts.append(run["text"])
                elif "emoji" in run:
                    e = run["emoji"]
                    parts.append((e.get("shortcuts") or [e.get("emojiId", "")])[0])
            ts = int(r.get("timestampUsec", "0")) / 1e6 or time.time()
            author = r.get("authorExternalChannelId") or r.get("authorName", {}).get("simpleText", "?")
            self.on_msg(self.key, ts, author, " ".join(parts))
