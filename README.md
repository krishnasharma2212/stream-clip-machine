<img src=".github/assets/banner.jpg" alt="Stream Clip Machine. A film editor's splicing bench in pink evening light, a strip of film mid-cut. Watches the stream, waits for chat to ask how did he do that, and cuts the answer." width="100%">

<h1 align="center">Stream Clip Machine</h1>

<p align="center">
One Windows laptop, running 24/7. It watches the biggest live GTA 6 streams, notices the moment chat asks<br><b>"how did he do that?"</b>, has Claude edit that moment into a captioned vertical Short, and posts up to 5 a day.
</p>

<p align="center">
  <img alt="Python 3.13" src="https://img.shields.io/badge/Python-3.13-2a1026?style=flat-square&logo=python&logoColor=ff7d8f">
  <img alt="Claude Code" src="https://img.shields.io/badge/editor-Claude_Code-2a1026?style=flat-square&logo=claude&logoColor=ff7d8f">
  <img alt="Windows" src="https://img.shields.io/badge/runs_on-one_Windows_laptop-2a1026?style=flat-square">
  <a href="LICENSE"><img alt="MIT license" src="https://img.shields.io/badge/license-MIT-2a1026?style=flat-square"></a>
</p>

<p align="center">
  <a href="#quick-start"><b>Quick start</b></a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="SETUP.md">Full setup</a> ·
  <a href="RESEARCH.md">Research behind it</a> ·
  <a href="#when-something-breaks">Fixes</a>
</p>

---

## It stopped chasing noise

Version 1 clipped the moments when chat got loudest. It ran for 13 days: **118 clips, 13,792 views.**

The lesson was in what other people's hits had in common. The GTA 6 clips with crores of views aren't streamers
screaming. Each one shows a **secret** the viewer can use: a hidden place, a car with no tracker, a trick the cops fall for.

So version 2 (3 December 2026) listens for a different signal: the moment chat starts asking *how* and *where*.

| | v1 | v2 |
|---|---|---|
| **What makes a moment** | chat gets loud (laughs, hype, shock) | also when chat asks how or where ("how did he...", "where is...", "kaise", "kahan"), even if it isn't loud |
| **Which clips win** | the loudest | the ones with a secret: triage names it, and it gets edited and posted first |
| **The edit** | hook and captions | adds a "HOW HE DID IT" card and a narrator who explains the trick |
| **Title and caption** | what happened | leads with the secret, e.g. "How he lost a 5-star wanted level in 3 seconds" |

People watch an explanation to the end, save it and share it. It also makes each clip your own work on top of the
stream, not a plain repost.

> **Hindi mein:** v1 shor dhoondhta tha. v2 sawaal dhoondhta hai. Jab chat puche "ye kaise kiya?" ya "ye kahan hai?",
> wahi clip kaatta hai, aur trick bhi samjhata hai.

<details>
<summary><b>Already running v1? How to update</b></summary>

<br>

`git pull`, then restart (`.\gta.cmd task remove`, `.\gta.cmd task install`). Nothing to reinstall. If you edited
`config/settings.yaml` and git asks, keep yours: v2 works with its defaults. The new knobs are `detector.ask_*`,
`candidates.secret_bonus` and `styles.secret_style`.

</details>

> [!IMPORTANT]
> **Only clip streamers who allow it.** Many welcome clips; some don't. Clipping campaigns (approved footage, paid per
> 1,000 views) are the safe route. Every video credits and links the streamer, and `discovery.block` keeps out anyone who
> says no or files a claim. Grand Theft Auto VI is a trademark of Rockstar Games / Take-Two; this project isn't affiliated
> with them or with any streamer.

## How it works

```mermaid
flowchart LR
    A["Discover<br/>top live streams"] --> B["Watch<br/>rolling recording + chat"]
    B --> C{"Detect<br/>chat spikes,<br/>or asks how / where"}
    C --> D["Cut<br/>35 s before,<br/>80 s after"]
    D --> E["Triage<br/>Claude Sonnet:<br/>is there a secret?"]
    E --> F["Edit<br/>Claude Opus:<br/>hook, captions, card, voice"]
    F --> G["Post<br/>Shorts + Reels"]
```

<details>
<summary><b>Each stage in detail</b></summary>

<br>

```
discover (5 min) -> top English GTA 6 streams on Twitch + YouTube Live (personality streamers first)
watch            -> each stream: rolling 8-min recording + live chat
detect (1 s)     -> chat speed vs its own normal, many different chatters, mostly reactions = a moment
                    + audio watcher: the streamer 12 dB+ louder than their normal while chat is busy = a moment
                    + v2 curiosity watcher: 5+ different people ask how / where / kaise / kahan = a moment
cut              -> 35 s before .. 80 s after the spike, from the recording (+ how loud the streamer got)
prepare          -> captions transcript (Whisper), English check, frame sheets
triage  (Claude Sonnet, batches) -> would a stranger watch it to the end? 6/10+ kept; v2: names the secret
                                    (trick / place / mechanic) if there is one, and those go first
edit    (Claude Opus, one clip)  -> 30-75 s cut, hook (streamer / narrator / text style, rotated; explainer
                                    when there's a secret), layout, captions, "how he did it" card + voice,
                                    title/description/tags; renders and checks the preview itself
post             -> one per platform per slot: YouTube via your logged-in Chrome (background tab, scripted, then
                    Game title "Grand Theft Auto VI" on the edit page), Instagram via an InstaAutoDM server (optional)
```

</details>

Why each part works this way, with sources: [RESEARCH.md](RESEARCH.md).

## What you need
- A Windows laptop that can stay on 24/7 (an NVIDIA GPU makes captions much faster; CPU works too).
- ~30 Mbps download for 4 streams at once, and a few GB of free disk (old moments are cleaned up automatically).
- Claude Code with a paid Claude plan (triage + editing run as Claude Code sessions).
- A YouTube channel, logged in to a Chrome profile for the bot, with the **Playwright Extension** installed.
- Optional: Instagram publishing through an InstaAutoDM server (`AUTODM_API_URL` / `AUTODM_API_KEY`),
  a free Twitch app key, TikTok.

## Quick start
```powershell
git clone https://github.com/krishnasharma2212/stream-clip-machine
cd stream-clip-machine
powershell -ExecutionPolicy Bypass -File .\setup.ps1     # add -Gpu on an NVIDIA laptop
claude                                                    # sign in once, then /exit
notepad .env                                              # fill it in: SETUP.md
.\gta.cmd doctor                                          # every line must say OK
.\gta.cmd task install                                    # keeps it running (starts at logon, restarts on crash)
```
Full walkthrough (Chrome profile, extension token, Instagram, TikTok): [SETUP.md](SETUP.md).
No Instagram server? Set `publish.instagram.enabled: false` in `config/settings.yaml`.
Your channel: put its ID in `config/seo.yaml` (`channel_id`) or `.env` (`YOUTUBE_CHANNEL_ID`).

## Everyday commands
```
.\gta.cmd status       what it's watching, moments today, what got posted (with links), next slot, errors
.\gta.cmd doctor       full check: tools, Claude login, Chrome extension + YouTube login, Instagram
.\gta.cmd list         moments and their state         .\gta.cmd report    views per hook style (A/B)
.\gta.cmd post-now     post the best waiting clip everywhere now
.\gta.cmd task install / remove     the Windows task that keeps it running
```
Each moment lives in `data/clips/<id>/`: raw.mp4, transcript, sheet.jpg, edit.json (Claude's decisions),
final.mp4, cover.jpg, preview.jpg. Logs: `logs/gta.log`; every Claude session: `logs/claude/`.

## Tuning it

Everything lives in `config/settings.yaml`. It follows GTA 6 out of the box; change `game.*` to follow another game.

<details>
<summary><b>All the settings worth knowing</b></summary>

<br>

- `game.*`: the game it follows. Change the name, Twitch category and YouTube queries to clip another game.
- `publish.per_day` / `slots_utc`: 5 a day at 10:00, 13:00, 16:00, 19:00, 22:00 US Eastern.
- `discovery.prefer` / `block`: streamers to favor / never clip (block anyone who files a claim).
- `discovery.max_streams`: how many streams are recorded at once (4 = ~30 Mbps download).
- `detector.*`: how big a chat spike must be. More moments: lower `z_threshold` (3.0) or `min_reaction_share`.
  v2 `ask_*`: how many people must ask how / where (`ask_min_chatters`, 5); `ask_enabled: false` = v1 behaviour.
- `candidates.secret_bonus`: how much a clip with a secret jumps the queue (1.5 points). `styles.secret_style`: its style.
- `clip.final_seconds`: final length (30-75 s). `styles.rotation`: hook styles in the A/B test.
- `claude.*`: which model does triage / edit / upload fixes.
- `publish.youtube.visibility`: public / unlisted / private.
- `cleanup.*`: moments are ~90 MB each (~2 GB/hour on a busy day). Every 5 min, thrown-away moments (dropped / failed /
  expired / rejected) lose their video 10 min after the decision (`media_after_min`); a rejected 5+/10 keeps it for
  `rescue_hours` (the editor may still use it in a dry spell). meta.json / transcript / edit.json stay 1 day for reports.
  `protect`: moment folders never deleted. An error is logged under `warn_free_gb` free.

Channel text, tags and description: `config/seo.yaml`, then `.\gta.cmd channel-setup`.

</details>

## When something breaks

The watchdog task checks every 20 min (supervisor alive, threads moving, recorders up, a post at every slot,
disk space). Healthy = no Claude call. If a problem is still there on the next check, one short Sonnet session
(low effort; max 3 a day, the same problem at most every 4 h) fixes it or says what you must do. Its last result
is the `watchdog:` line in `.\gta.cmd status`. Limits are in `claude.watchdog` in config/settings.yaml.

| `status` / `doctor` says | Fix |
|---|---|
| supervisor NOT RUNNING | `.\gta.cmd task install` (or run `.\gta.cmd run` in a window to see the error) |
| YouTube Studio FAIL / "wrong login" | Chrome isn't running, or `CHROME_PROFILE_DIR` in `.env` isn't the bot's profile, or the extension token changed (copy it again from the extension page into `.env`) |
| youtube `retry ... browser` | Chrome was closed: open it; the next slot retries |
| youtube `upload blocked: daily limit or phone verification` | verify the channel at youtube.com/verify; YouTube caps new channels' daily uploads |
| claude `FAILED ... limit` | Claude usage limit: it waits and retries; lower `publish.per_day` or the edit model if it keeps happening |
| instagram `code 10` | reconnect the Instagram account on the AutoDM server |
| instagram `missing a secret` / `402` | the AutoDM server isn't fully set up or is off; queued posts retry every <=2 h by themselves |
| no moments for hours | streams offline at night (normal) or chat thresholds too strict (`detector`) |
| a streamer complains / claims | add them to `discovery.block`; delete their videos in Studio |

Using Claude Code in this folder? [CLAUDE.md](CLAUDE.md) tells it how to check, tune and fix the machine.

## License

[MIT](LICENSE). The clips you make belong to the streamers: credit them, respect their clipping rules.

<sub>Made by <a href="https://www.krishnasharma.online">Krishna Sharma</a>. Banner photo generated with Google Flow (Nano Banana 3). The text on it is set in HTML.</sub>
