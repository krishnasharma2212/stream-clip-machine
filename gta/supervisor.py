"""The 24/7 process (`gta run`): watches streams, detects moments and drives the pipeline.

Threads:
  discovery   every N min: rank live GTA 6 streams, start/stop watchers (recorder + chat + detector)
  detect      every 1 s: tick each stream's detector; a finished spike becomes a candidate
  work        cut finished windows, transcribe, triage (Claude), expire, disk cleanup
  edit        one Claude edit session at a time, only while fewer than `buffer` clips wait to be posted
  post        at each slot: one post per platform (YouTube/TikTok via the kept-open background tab)
Every thread survives its own errors; data/heartbeat.json says what each is doing (`gta status`).
"""
import json
import os
import threading
import time
import traceback

from . import browser, claude, db, discover, extract, pipeline
from .chat import TwitchChat, YouTubeChat
from .config import DATA, S
from .detector import StreamDetector
from .log import err, log
from .recorder import Recorder

LOCK = DATA / "supervisor.lock"
BEAT = DATA / "heartbeat.json"


class Watcher:
    def __init__(self, s, twitch_chat, on_msg):
        self.s = s
        self.key = s["key"]
        self.rec = Recorder(s["key"], s["url"], s["platform"])
        self.det = StreamDetector(s["key"], lag=2 if s["platform"] == "twitch" else 8)
        self.chat = None if s["platform"] == "twitch" else YouTubeChat(s["key"], s["url"], on_msg)
        self.audio_last = ""     # newest buffer segment the audio watcher has measured

    def start(self):
        self.rec.start()
        if self.chat:
            self.chat.start()

    def stop(self):
        self.rec.stop()
        if self.chat:
            self.chat.stop()


class Supervisor:
    def __init__(self):
        self.watchers = {}
        self.streams = {}
        self.lock = threading.RLock()
        self.twitch = TwitchChat(self.on_msg)
        self.state = {"started": time.time(), "threads": {}}
        self.stop_flag = False

    # ----- chat -> detectors -----
    def on_msg(self, key, ts, author, text):
        w = self.watchers.get(key)
        if w:
            w.det.add(ts, author, text)

    def beat(self, name, what):
        self.state["threads"][name] = {"t": time.time(), "doing": what}

    def _loop(self, name, every, fn):
        def run():
            while not self.stop_flag:
                t0 = time.time()
                try:
                    fn()
                except Exception as e:
                    err(name, f"{e}\n{traceback.format_exc(limit=4)}")
                    self.beat(name, f"error: {str(e)[:120]}")
                time.sleep(max(1.0, every - (time.time() - t0)))
        t = threading.Thread(target=run, name=name, daemon=True)
        t.start()
        return t

    # ----- threads -----
    def discovery(self):
        self.beat("discovery", "scanning")
        ranked = discover.scan()
        pick = discover.choose(ranked, list(self.watchers))
        want = {s["key"]: s for s in pick}
        with self.lock:
            for k in list(self.watchers):
                if k not in want:
                    log("watch", f"stop {k}")
                    self.watchers.pop(k).stop()
            for k, s in want.items():
                self.streams[k] = s
                if k not in self.watchers:
                    log("watch", f"start {s['display']} ({s['platform']}, {s['viewers']:,} viewers): {s['title'][:60]}")
                    w = Watcher(s, self.twitch, self.on_msg)
                    self.watchers[k] = w
                    w.start()
                else:
                    self.watchers[k].s.update(viewers=s["viewers"], title=s["title"])
            self.twitch.set_channels([w.s["channel"] for w in self.watchers.values() if w.s["platform"] == "twitch"])
            db.x("UPDATE streams SET watching=0")
            for k in self.watchers:
                db.x("UPDATE streams SET watching=1 WHERE key=?", k)
        self.beat("discovery", f"watching {len(self.watchers)}: " + ", ".join(w.s["display"] for w in self.watchers.values()))

    def detect(self):
        now = time.time()
        with self.lock:
            ws = list(self.watchers.values())
        for w in ws:
            m = w.det.tick(now)
            if m:
                pipeline.new_moment(w.s, m)
        self.beat("detect", f"{len(ws)} streams")

    def audio(self):
        """The second watcher: loudness of every finished 4 s segment -> that stream's detector."""
        with self.lock:
            ws = list(self.watchers.values())
        for w in ws:
            segs = sorted(w.rec.dir.glob("*.ts"))[:-1]          # the newest one is still being written
            new = [p for p in segs if p.name > w.audio_last][-3:]
            for p in new:
                try:
                    w.det.add_audio(extract.segment_loudness(p))
                except Exception:
                    pass                                        # pruned meanwhile
                w.audio_last = p.name
        self.beat("audio", f"{len(ws)} streams")

    def work(self):
        with self.lock:
            streams = dict(self.streams)
        self.beat("work", "extract")
        pipeline.extract_due(streams)
        self.beat("work", "prepare")
        while pipeline.prepare_one():
            pipeline.extract_due(streams)        # don't let a long transcription queue starve cutting
        self.beat("work", "triage")
        pipeline.triage_due()
        pipeline.expire()
        if time.time() - getattr(self, "_cleaned", 0) > 300:      # every 5 min (moments are ~90 MB each)
            self._cleaned = time.time()
            pipeline.cleanup_disk()
        self.beat("work", "idle")

    def edit(self):
        left = claude.paused()
        if left:
            self.beat("edit", f"Claude usage limit: paused {left / 60:.0f} more min")
            return
        waiting = len(pipeline.waiting_posts())
        if waiting >= 3:
            self.beat("edit", f"{waiting} clips already waiting to post")
            return
        self.beat("edit", "editing")
        did = pipeline.edit_one()
        pipeline.queue_edited()
        self.beat("edit", "idle" if not did else "edited one")

    def post(self):
        self.beat("post", "checking slot")
        pipeline.queue_edited()
        if os.environ.get("GTA_NO_POST"):
            self.beat("post", "posting off (GTA_NO_POST)")
            return
        try:
            browser.keep_open()           # (re)connect the one background tab if a fallback or Chrome restart dropped it
        except Exception as e:
            self.beat("post", f"browser not connected: {str(e)[:100]}")
            return
        out = pipeline.post_due()
        self.beat("post", f"posted {out}" if out else "idle")

    def heartbeat(self):
        with self.lock:
            self.state["watching"] = {k: {"display": w.s["display"], "viewers": w.s.get("viewers"), "recording": w.rec.healthy(),
                                          "restarts": w.rec.restarts, "chat_base": round(w.det.mean or 0, 2)}
                                      for k, w in self.watchers.items()}
        self.state["pid"] = os.getpid()
        self.state["t"] = time.time()
        tmp = BEAT.with_suffix(".tmp")       # atomic: `gta status` / watchdog never read a half-written file
        tmp.write_text(json.dumps(self.state, indent=1, default=str), encoding="utf-8")
        os.replace(tmp, BEAT)

    def run(self):
        if not single_instance():
            log("run", "already running (data/supervisor.lock); exiting")
            return
        pipeline.reset_stuck()
        log("run", "GTA 6 clip machine starting")
        self.twitch.start()
        if not os.environ.get("GTA_NO_POST"):
            try:
                browser.keep_open()           # one background tab for every upload of this process
            except Exception as e:
                err("run", f"browser not connected yet ({e}); will retry at the first post")
        self._loop("discovery", S["discovery"]["every_minutes"] * 60, self.discovery)
        self._loop("detect", 1, self.detect)
        self._loop("audio", 3, self.audio)
        self._loop("work", 10, self.work)
        self._loop("edit", 60, self.edit)
        self._loop("post", 60, self.post)
        self._loop("heartbeat", 30, self.heartbeat)
        try:
            while not self.stop_flag:
                time.sleep(5)
        except KeyboardInterrupt:
            pass
        finally:
            self.stop_flag = True
            for w in list(self.watchers.values()):
                w.stop()
            LOCK.unlink(missing_ok=True)
            log("run", "stopped")


def single_instance():
    try:
        fd = os.open(LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        return True
    except FileExistsError:
        try:
            pid = int(LOCK.read_text() or 0)
        except (OSError, ValueError):
            pid = 0
        if browser._alive(pid):
            return False
        LOCK.unlink(missing_ok=True)
        return single_instance()
