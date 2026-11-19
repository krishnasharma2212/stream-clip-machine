"""Rolling recording of one live stream: streamlink -> ffmpeg segment muxer -> data/buffer/<key>/<local time>.ts
(4 s pieces, stream copy, no re-encode). Pieces older than buffer_minutes are deleted; extract.py cuts any window
out of what's left. Twitch ads are skipped (--twitch-disable-ads), so an ad break is a gap, not ad footage.
"""
import subprocess
import threading
import time
from pathlib import Path

from .config import BUFFER, NO_WINDOW, S, tool
from .log import err, log

R = S["recording"]


def seg_dir(key):
    return BUFFER / key.replace(":", "_")


def seg_time(p: Path):
    """Wall-clock start of a segment from its name (ffmpeg -strftime, local time)."""
    return time.mktime(time.strptime(p.stem, "%Y%m%d-%H%M%S"))


class Recorder(threading.Thread):
    def __init__(self, key, url, platform):
        super().__init__(daemon=True, name=f"rec-{key}")
        self.key, self.url, self.platform = key, url, platform
        self.dir = seg_dir(key)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.stop_flag = False
        self.sl = self.ff = None
        self.started = None
        self.restarts = 0

    def stop(self):
        self.stop_flag = True
        self._kill()

    def _kill(self):
        for p in (self.sl, self.ff):
            if p and p.poll() is None:
                try:
                    p.kill()
                except OSError:
                    pass

    def _start(self):
        sl = [tool("streamlink"), "--stdout", "--hls-live-edge", "3", "--stream-segment-threads", "2",
              "--retry-open", "3", "--stream-timeout", "60"]
        if self.platform == "twitch":
            sl += ["--twitch-disable-ads", "--twitch-low-latency"]
        sl += [self.url, R["quality"]]
        ff = [tool("ffmpeg"), "-hide_banner", "-loglevel", "error", "-i", "pipe:0", "-map", "0:v:0", "-map", "0:a:0?",
              "-c", "copy", "-f", "segment", "-segment_time", str(R["segment_seconds"]), "-reset_timestamps", "1",
              "-strftime", "1", str(self.dir / "%Y%m%d-%H%M%S.ts")]
        self.sl = subprocess.Popen(sl, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
        self.ff = subprocess.Popen(ff, stdin=self.sl.stdout, stdout=subprocess.DEVNULL,
                                   stderr=open(self.dir.parent / f"{self.dir.name}.ffmpeg.log", "ab"), creationflags=NO_WINDOW)
        self.sl.stdout.close()
        self.started = time.time()

    def newest(self):
        segs = sorted(self.dir.glob("*.ts"))
        return segs[-1] if segs else None

    def healthy(self):
        n = self.newest()
        return bool(n) and time.time() - n.stat().st_mtime < 30

    def prune(self):
        cutoff = time.time() - R["buffer_minutes"] * 60
        for p in self.dir.glob("*.ts"):
            try:
                if seg_time(p) < cutoff:
                    p.unlink()
            except (ValueError, OSError):
                pass

    def run(self):
        backoff = 5
        while not self.stop_flag:
            self._start()
            log("rec", f"{self.key}: recording ({R['quality'].split(',')[0]} preferred)")
            while not self.stop_flag:
                time.sleep(5)
                self.prune()
                if self.stop_flag:            # stopped on purpose (stream left the top list)
                    break
                if self.sl.poll() is not None or self.ff.poll() is not None:
                    err("rec", f"{self.key}: recorder exited (streamlink {self.sl.poll()}, ffmpeg {self.ff.poll()})")
                    break
                if time.time() - self.started > 60 and not self.healthy():
                    err("rec", f"{self.key}: no new segment for 30 s, restarting")
                    break
            self._kill()
            if self.stop_flag:
                break
            self.restarts += 1
            time.sleep(backoff)
            backoff = min(backoff * 2, 120)
            if self.healthy():
                backoff = 5
