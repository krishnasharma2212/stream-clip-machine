"""Chat spike detector: finds the moments chat exploded (RESEARCH.md, "Finding the moment").

Per stream, every second, over the last `window_seconds` of chat:
  rate      messages/s, compared with an EWMA baseline (mean + variance) that is frozen while a spike runs
  unique    different chatters (one spammer can't trigger; copy-paste waves from many people do count)
  reaction  share of messages that are reactions: laugh (KEKW, LMAO, 💀...), hype (W, Pog...), shock (WTF, NO WAY,
            ????), or "clip it" requests
  ask       (v2) "how did he do that?", "where is that?", "kaise kiya?", "kahan hai?": viewers who want to LEARN
A spike = z >= z_threshold AND rate >= ratio_threshold x baseline AND unique >= min AND reaction share >= min
(or 2+ "clip" requests), OR the audio watcher (see tick), OR the v2 curiosity watcher: ask_min_chatters+ different
people ask how / where in the same window (and at least ask_min_share of chat) while chat is a bit busier than
normal. Loud moments get clicks; moments with a secret (a trick, a hidden place, a mechanic) get watched to the end,
saved and shared, so each asker adds ask_weight to the score.
A spike runs until the rate falls back; spikes within merge_seconds are one moment.
Chat reacts ~reaction_delay after viewers saw it; the recording has about the viewers' latency, so
moment time ~= spike onset - reaction_delay, and the clip starts pre_seconds before that.
"""
import collections
import math
import re
import threading
import time

from .config import S

C = S["detector"]

LAUGH = {"kekw", "lul", "lulw", "omegalul", "icant", "kekl", "pepelaugh", "lol", "lmao", "lmfao", "rofl", "xd", "dead",
         "crying", "kek", "lmaoo", "lmaooo", "omegakek", "dying", "😂", "🤣", "💀", "☠️", "😭", "hahaha", "hahah"}
HYPE = {"pog", "pogchamp", "poggers", "pogu", "poggies", "letsgo", "w", "ww", "www", "wwww", "goat", "🐐", "🔥",
        "hype", "clap", "ez", "insane", "crazy", "sheesh", "+2", "peak", "cinema"}
SHOCK = {"wtf", "nah", "nahh", "nahhh", "bro", "monkas", "monkaw", "d:", "omg", "what", "huh", "😱", "😳", "aware",
         "noway", "l", "ll", "lll", "ratio", "yikes", "bruh", "💀"}
CLIP = re.compile(r"\bclip(ped|it| it| that| this)?\b", re.I)
# v2: questions that mean "I want to know how / where" (English + Hindi/Hinglish). Plain "?" doesn't count.
ASK = re.compile(
    r"\bhow\s+(did|do|does|to|tf|can|come|is that|was that|is this|did he|did she|u|you)\b|\bwait,? how\b|^\s*how\s*[?!]*\s*$"
    r"|\bhow\s*\?|\bwhere\s+(is|are|was|do|did|can|tf|that|this|to)\b|\bwhere'?s\b|^\s*where\s*[?!]*\s*$"
    r"|\bwhat\s+(car|gun|mod|button|key|setting|place|location|mission|glitch|trick|cheat|code)\b"
    r"|\b(tutorial|location|coords|cheat code|which button)\b"
    r"|\b(kaise|kese|kaisey|kaha+n?|kidhar|kidar|kaunsa|konsa|kaun sa)\b", re.I)
PATTERNS = [re.compile(p, re.I) for p in (r"^(ha){2,}h?$", r"^l(ma)+o+$", r"^w{2,}$", r"^\?{3,}$", r"^!{3,}$", r"^no+ ?way+$")]


def reaction_kind(text):
    """'laugh' | 'hype' | 'shock' | 'clip' | 'ask' | None for one chat message."""
    if CLIP.search(text):
        return "clip"
    if ASK.search(text):
        return "ask"
    toks = re.findall(r"[^\s]+", text.lower())[:12]
    for t in toks:
        t2 = t.strip(".,!?:;\"'()") or t
        if t2 in LAUGH or t in LAUGH:
            return "laugh"
        if t2 in HYPE:
            return "hype"
        if t2 in SHOCK or t in SHOCK:
            return "shock"
        if any(p.match(t) for p in PATTERNS):
            return "shock" if "?" in t or "!" in t else "laugh"
    if "no way" in text.lower():
        return "shock"
    return None


class StreamDetector:
    def __init__(self, key, lag):
        self.key = key
        self.lag = lag                         # seconds chat needs to arrive (Twitch ~2, YouTube ~8)
        self.msgs = collections.deque()        # (ts, author, kind, text)
        self.mean, self.var = None, None
        self.started = time.time()
        self.warm_rates = []                   # rates seen during warm-up: the baseline starts at their median
        self.warmed = False
        self.spike = None                      # running spike dict
        self.pending = None                    # finished spike waiting for merge window
        self.audio = collections.deque()       # (ts, dB) every 0.25 s of the recording (the audio watcher)
        self.lock = threading.Lock()

    def add(self, ts, author, text):
        with self.lock:
            self.msgs.append((ts, author, reaction_kind(text), text[:200]))

    def add_audio(self, pairs):
        """Loudness of the stream as recorded: [(wall-clock ts, dB), ...] (supervisor's audio thread)."""
        if not pairs:
            return
        with self.lock:
            self.audio.extend(pairs)
            while self.audio and self.audio[0][0] < pairs[-1][0] - 360:
                self.audio.popleft()

    def audio_jump(self, start, end):
        """dB the stream got louder in [start, end) than its own median of the last ~6 min (screams, laughing fits)."""
        with self.lock:
            allv = [d for _, d in self.audio]
            win = sorted(d for t, d in self.audio if start <= t < end)
        if len(allv) < 240 or len(win) < 8:
            return 0.0
        med = sorted(allv)[len(allv) // 2]
        return win[int(len(win) * 0.9)] - med

    def tick(self, now):
        """Returns a finished moment dict or None."""
        W = C["window_seconds"]
        end = now - self.lag
        start = end - W
        with self.lock:
            while self.msgs and self.msgs[0][0] < end - 120:
                self.msgs.popleft()
            win = [m for m in self.msgs if start <= m[0] < end]
        n = len(win)
        rate = n / W
        authors = {m[1] for m in win}
        kinds = collections.Counter(m[2] for m in win if m[2])
        react = sum(kinds.values()) / n if n else 0.0
        clips = kinds.get("clip", 0)
        askers = {m[1] for m in win if m[2] == "ask"}
        ask_share = kinds.get("ask", 0) / n if n else 0.0

        warm = now - self.started >= C["warmup_minutes"] * 60
        if not warm:
            self.warm_rates.append(rate)
        elif not self.warmed:              # robust start: median + spread of the warm-up, not the first second
            self.warmed = True
            r = sorted(self.warm_rates) or [rate]
            med = r[len(r) // 2]
            mad = sorted(abs(x - med) for x in r)[len(r) // 2]
            self.mean, self.var = med, max(1.4826 * mad, 0.25 * med, 0.1) ** 2
        if self.mean is None:
            self.mean, self.var = rate, max(rate, 0.05) ** 2
        std = max(math.sqrt(self.var), 0.15 * self.mean, 0.15)
        z = (rate - self.mean) / std
        chat_hot = (z >= C["z_threshold"] and rate >= C["ratio_threshold"] * max(self.mean, 0.05)
                    and len(authors) >= C["min_unique_chatters"] and (react >= C["min_reaction_share"] or clips >= 2))
        # second watcher: the streamer screams/laughs (loudness jump) while chat is at least clearly busier than normal.
        # Catches streams whose chat we only see filtered (YouTube "Top chat") or that are in slow mode.
        aj = self.audio_jump(end - W - 6, end)       # audio arrives a segment later than chat: wider window
        loud_hot = aj >= C.get("audio_jump_db", 12) and z >= C.get("audio_min_z", 1.5) and len(authors) >= 5
        # v2 curiosity watcher: a wave of different people asking how / where (questions are slower than LOL floods)
        ask_hot = (C.get("ask_enabled", True) and len(askers) >= C.get("ask_min_chatters", 5)
                   and ask_share >= C.get("ask_min_share", 0.08) and z >= C.get("ask_min_z", 0.8))
        hot = chat_hot or loud_hot or ask_hot

        if not hot or not warm:        # baseline learns only from normal chat
            a = 1.0 / (C["baseline_minutes"] * 60)
            if self.spike is None:
                d = rate - self.mean
                self.mean += a * d
                self.var = (1 - a) * (self.var + a * d * d)

        out = None
        if hot and warm:
            score = (self._score(z, react, len(authors), clips) + 0.1 * max(0.0, aj - 6)
                     + C.get("ask_weight", 0.25) * min(len(askers), 10))
            trig = "+".join(k for k, on in (("chat", chat_hot), ("audio", loud_hot), ("ask", ask_hot)) if on)
            if self.spike is None:
                self.spike = dict(onset_ts=end - W / 2, peak_ts=end - W / 2, end_ts=end, peak_score=score, peak_z=z,
                                  peak_rate=rate, base_rate=self.mean, peak_unique=len(authors), react=react,
                                  kinds=dict(kinds), clips=clips, sample=self._sample(win), audio_jump=round(aj, 1),
                                  trigger=trig, askers=len(askers), asks=self._asks(win))
            else:
                s = self.spike
                s["end_ts"] = end
                s["audio_jump"] = max(s.get("audio_jump", 0), round(aj, 1))
                if trig != s.get("trigger"):
                    s["trigger"] = "+".join(sorted(set(s["trigger"].split("+")) | set(trig.split("+"))))
                if len(askers) > s.get("askers", 0):
                    s.update(askers=len(askers), asks=self._asks(win))
                if score > s["peak_score"]:
                    s.update(peak_ts=end - W / 2, peak_score=score, peak_z=z, peak_rate=rate, peak_unique=len(authors),
                             react=react, kinds=dict(kinds), clips=max(s["clips"], clips), sample=self._sample(win))
        elif self.spike is not None and (rate < 1.3 * self.mean or end - self.spike["end_ts"] > 8):
            s, self.spike = self.spike, None
            if self.pending and s["onset_ts"] - self.pending["end_ts"] <= C["merge_seconds"]:
                p = self.pending              # same moment: keep the stronger peak, stretch the end
                p["end_ts"] = s["end_ts"]
                if s["peak_score"] > p["peak_score"]:
                    p.update({k: s[k] for k in ("peak_ts", "peak_score", "peak_z", "peak_rate", "peak_unique", "react",
                                                "kinds", "sample")})
                p["clips"] = max(p["clips"], s["clips"])
                p["trigger"] = "+".join(sorted(set(p["trigger"].split("+")) | set(s["trigger"].split("+"))))
                if s.get("askers", 0) > p.get("askers", 0):
                    p.update(askers=s["askers"], asks=s["asks"])
            else:
                out, self.pending = self.pending, s
        if self.pending and self.spike is None and end - self.pending["end_ts"] > C["merge_seconds"]:
            out = out or self.pending
            if out is self.pending:
                self.pending = None
        if out:
            out["moment_ts"] = out["onset_ts"] - C["reaction_delay_seconds"]
            out["duration"] = out["end_ts"] - out["onset_ts"]
        return out

    @staticmethod
    def _score(z, react, uniq, clips):
        return (min(z, 15) / 3) * (0.5 + 1.5 * react) * (math.log2(1 + uniq) / 4) + 0.3 * min(clips, 5)

    @staticmethod
    def _sample(win):
        """Up to 15 representative messages: most repeated first, then reactions."""
        cnt = collections.Counter(m[3].strip() for m in win)
        top = [f"{t} (x{c})" if c > 1 else t for t, c in cnt.most_common(15)]
        return top

    @staticmethod
    def _asks(win):
        """Up to 10 different how / where questions chat asked (the editor answers them in the clip)."""
        seen, out = set(), []
        for m in win:
            k = m[3].strip().lower()
            if m[2] == "ask" and k not in seen:
                seen.add(k)
                out.append(m[3].strip())
        return out[:10]

    def stats(self):
        return dict(mean=self.mean, var=self.var, msgs=len(self.msgs))
