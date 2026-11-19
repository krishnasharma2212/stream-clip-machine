"""Finds the biggest live GTA 6 streams and decides which ones to watch.

Twitch: public GQL (what twitch.tv itself uses; no key needed, tested 2026-11-18), or Helix when TWITCH_CLIENT_ID/
SECRET are set. YouTube: yt-dlp on YouTube's own "Live" search filter (no API quota). Kick: not yet (its chat and
directory need an app key; most big English GTA streams are on Twitch/YouTube).
Ranking: concurrent viewers x 1.5 for personality streamers in settings `prefer`; English only; no reruns or
no-commentary walkthroughs. A watched stream is only replaced by one `switch_margin` bigger (no churn).
"""
import json
import re
import subprocess
import time
import urllib.parse
import urllib.request

from . import db
from .config import NO_WINDOW, S, env, tool
from .log import err, log

GQL_CLIENT = "kimne78kx3ncx6brgo4mv6wki5h1ko"   # twitch.tv web client id (public)
D = S["discovery"]

_STOP = {
    "en": {"the", "and", "playing", "first", "time", "with", "in", "my", "is", "for", "day", "live", "we", "i", "to", "it"},
    "xx": {"de", "la", "el", "los", "las", "con", "por", "jogando", "pela", "primeira", "vez", "mit", "und", "auf", "der",
           "die", "das", "ich", "il", "per", "di", "le", "les", "des", "et", "na", "no", "do", "da", "em", "que", "y",
           "para", "una", "uno", "ein", "eine", "tage", "stunden", "jour", "prima", "giocando", "directo", "aus"},
}


def english_title(title):
    if re.search(r"[Ѐ-ӿ؀-ۿऀ-ॿ぀-ヿ一-鿿가-힯]", title or ""):
        return False   # Cyrillic, Arabic, Devanagari, Japanese, Chinese, Korean
    words = re.findall(r"[a-zà-ÿ]+", (title or "").lower())
    en = sum(w in _STOP["en"] for w in words)
    xx = sum(w in _STOP["xx"] for w in words)
    return xx <= en or xx < 2


def _blocked_title(title):
    t = (title or "").lower()
    return any(b in t for b in D.get("title_block", []))


# ---------- Twitch ----------
def _gql(query, variables):
    req = urllib.request.Request("https://gql.twitch.tv/gql", data=json.dumps({"query": query, "variables": variables}).encode(),
                                 headers={"Client-ID": GQL_CLIENT, "Content-Type": "application/json"})
    r = json.loads(urllib.request.urlopen(req, timeout=20).read())
    if r.get("errors"):
        raise RuntimeError(f"twitch gql: {r['errors'][:1]}")
    return r["data"]


_helix_token = {"t": None, "exp": 0}


def helix(path, params):
    cid, sec = env("TWITCH_CLIENT_ID"), env("TWITCH_CLIENT_SECRET")
    if not (cid and sec):
        return None
    if time.time() > _helix_token["exp"] - 300:
        body = f"client_id={cid}&client_secret={sec}&grant_type=client_credentials".encode()
        tok = json.loads(urllib.request.urlopen(urllib.request.Request("https://id.twitch.tv/oauth2/token", data=body), timeout=20).read())
        _helix_token.update(t=tok["access_token"], exp=time.time() + tok["expires_in"])
    qs = "&".join(f"{k}={urllib.parse.quote(str(v))}" for k, vs in params.items() for v in (vs if isinstance(vs, list) else [vs]))
    req = urllib.request.Request(f"https://api.twitch.tv/helix/{path}?{qs}",
                                 headers={"Client-ID": cid, "Authorization": f"Bearer {_helix_token['t']}"})
    return json.loads(urllib.request.urlopen(req, timeout=20).read())



def twitch_streams(category, first=40):
    q = """query($name:String!,$first:Int!){ game(name:$name){ id streams(first:$first, options:{sort:VIEWER_COUNT}){
           edges{ node{ id type viewersCount title language broadcaster{ id login displayName } } } } } }"""
    g = _gql(q, {"name": category, "first": first})["game"]
    out = []
    for e in (g or {}).get("streams", {}).get("edges", []):
        n = e["node"]
        b = n["broadcaster"] or {}
        if not b.get("login") or (n.get("type") or "live") != "live":
            continue
        out.append(dict(key=f"twitch:{b['login']}", platform="twitch", channel=b["login"], display=b.get("displayName") or b["login"],
                        url=f"https://www.twitch.tv/{b['login']}", title=n.get("title") or "", viewers=n.get("viewersCount") or 0,
                        lang=(n.get("language") or "").lower(), user_id=b.get("id")))
    return out


# ---------- YouTube ----------
def youtube_streams(queries, per_query=20):
    seen, out = set(), []
    for qtext in queries:
        url = f"https://www.youtube.com/results?search_query={urllib.parse.quote_plus(qtext)}&sp=EgJAAQ%253D%253D"
        r = subprocess.run([tool("yt-dlp"), "--flat-playlist", "-J", "--playlist-end", str(per_query), url],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
                           creationflags=NO_WINDOW)
        if r.returncode != 0:
            raise RuntimeError(f"yt-dlp search failed: {r.stderr[-300:]}")
        for e in json.loads(r.stdout).get("entries", []):
            if e.get("live_status") != "is_live" or e["id"] in seen:
                continue
            seen.add(e["id"])
            name = e.get("channel") or e.get("uploader") or "?"
            out.append(dict(key=f"youtube:{e['id']}", platform="youtube", channel=name, display=name,
                            url=f"https://www.youtube.com/watch?v={e['id']}", title=e.get("title") or "",
                            viewers=e.get("concurrent_view_count") or e.get("view_count") or 0, lang="",
                            channel_id=e.get("channel_id")))
    return out


# ---------- ranking ----------
def _norm(name):
    return re.sub(r"[^a-z0-9_]", "", (name or "").lower())


def rank(streams):
    prefer = {_norm(p) for p in D.get("prefer", [])}
    block = {_norm(b) for b in D.get("block", [])}
    langs = set(D.get("languages", ["en"]))
    good = []
    for s in streams:
        n = _norm(s["channel"])
        if n in block or _blocked_title(s["title"]):
            continue
        if s["viewers"] < D["min_viewers"].get(s["platform"], 0):
            continue
        if s["platform"] == "twitch" and s["lang"] and s["lang"] not in langs:
            continue
        if "en" in langs and not english_title(s["title"]):
            continue
        # unofficial restream / clip channels ("Kai Cenat Live", "xQc Clips"): never clip a re-uploader
        if s["platform"] == "youtube" and n not in prefer and any(p in n for p in prefer if len(p) >= 4):
            continue
        s["rank"] = s["viewers"] * (1.5 if n in prefer else 1.0)
        good.append(s)
    good.sort(key=lambda s: -s["rank"])
    seen, out = set(), []          # simulcasts (same streamer on Twitch + YouTube): keep the bigger one
    for s in good:
        n = _norm(s["channel"])
        if n not in seen:
            seen.add(n)
            out.append(s)
    return out


def choose(ranked, watching_keys):
    """Top max_streams, but keep a watched stream unless a newcomer beats it by switch_margin."""
    n, margin = D["max_streams"], D.get("switch_margin", 1.3)
    by_key = {s["key"]: s for s in ranked}
    keep = [by_key[k] for k in watching_keys if k in by_key]
    pick = sorted(keep, key=lambda s: -s["rank"])[:n]
    for s in ranked:
        if s in pick:
            continue
        if len(pick) < n:
            pick.append(s)
            continue
        weakest = min(pick, key=lambda p: p["rank"])
        if s["rank"] > weakest["rank"] * margin:
            pick.remove(weakest)
            pick.append(s)
    return sorted(pick, key=lambda s: -s["rank"])


def scan():
    """All live GTA 6 streams we may watch, ranked. Saves them to the streams table."""
    found = []
    g = S["game"]
    if "twitch" in D["platforms"]:
        try:
            found += twitch_streams(g["twitch_category"])
        except Exception as e:
            err("discover", f"twitch: {e}")
    if "youtube" in D["platforms"]:
        try:
            found += youtube_streams(g["youtube_queries"])
        except Exception as e:
            err("discover", f"youtube: {e}")
    now = time.time()
    for s in found:
        db.x("""INSERT INTO streams(key,platform,channel,display,url,title,viewers,lang,first_seen,last_seen)
                VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(key) DO UPDATE SET title=excluded.title,
                viewers=excluded.viewers, last_seen=excluded.last_seen""",
             s["key"], s["platform"], s["channel"], s["display"], s["url"], s["title"], s["viewers"], s["lang"], now, now)
    ranked = rank(found)
    log("discover", f"{len(found)} live, {len(ranked)} eligible: " +
        ", ".join(f"{s['display']}({s['platform'][0]}) {s['viewers']:,}" for s in ranked[:8]))
    return ranked
