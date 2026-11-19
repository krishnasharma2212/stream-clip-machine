# Research: why the machine works the way it does (2026-11-18)

GTA 6 launched 19 Nov 2026 (early access already live in New Zealand time on the 18th): on the 18th the Twitch
"Grand Theft Auto VI" category had ~3 million viewers, with Kai Cenat, xQc, IShowSpeed (YouTube), TheBurntPeanut,
Typical Gamer, TGG and others each at 40k-300k. Sources at the end.

## 1. Which streams to watch
- **Twitch**: the public GQL endpoint twitch.tv itself uses lists a category's streams sorted by viewers with no key
  (tested). Helix (official) needs a free app key; the code uses it when `TWITCH_CLIENT_ID/SECRET` are set.
- **YouTube Live**: yt-dlp on YouTube's own "Live" search filter gives live videos + concurrent viewers, no API quota
  (the Data API's search costs 100 units per call).
- **Kick**: skipped for now: its directory and chat need an app key and most big English GTA streams are on Twitch/YT.
- **Ranking**: concurrent viewers x 1.5 for personality streamers (`prefer` in settings: they talk, react, have a
  facecam, which is what clips well). Filters: English (stream tag + title words; Whisper re-checks every clip:
  Twitch's language tag was wrong for honeymad, tagged EN but streaming in Russian), no reruns/no-commentary
  walkthroughs, no restream channels ("Kai Cenat Live" on YouTube re-uploads Kai). Simulcasts count once.
  A watched stream is only replaced by one 30 % bigger, so recordings don't churn.

## 2. Finding the moment (the core)
- Practice and research agree: **chat velocity against the channel's own baseline** is the main highlight signal.
  A USPTO "chat based highlight algorithm" patent describes the shape (sharp rise at an unexpected event, peak, decay);
  LIGHTOR (SFU) initializes highlights from time-stamped chat; a York PhD thesis and open-source finders add emote
  weighting; practitioners use ~10 s windows and start clips ~30 s before the spike because chat reacts late.
- What we do (gta/detector.py), per stream, every second over a 10 s window:
  rate vs an EWMA baseline started from the warm-up median and frozen during spikes; z >= 3 AND >= 1.9x baseline;
  >= 10 different chatters (one spammer can't trigger; a copy-paste wave from many people does); >= 18 % of messages
  are reactions (laugh: KEKW/LMAO/💀..., hype: W/Pog..., shock: WTF/NO WAY/????..., or "clip it" requests).
  Spikes within 40 s merge. Moment time = spike onset - 4 s (chat's reaction delay).
- **Second watcher (audio)**: every finished 4 s recording segment is measured; when the streamer gets
  >= 12 dB louder than their own median of the last ~6 min (scream, laughing fit) while chat is at least clearly
  busier than normal (z >= 1.5), that's a moment too, even if chat alone wasn't enough. Needed because YouTube
  only gives the filtered "Top chat" (IShowSpeed: ~1-3 msgs/s at 280k viewers). Live: it caught IShowSpeed
  (+15.6 dB) and TheBurntPeanut (+18.5 dB) moments the chat rule missed. The jump is also shown at triage.
- Live test on 18 Nov: in 6 minutes it caught xQc's "BANANA BOY" laugh wave (81 chatters), a "HUH x24" wave
  (111 chatters) and a Kai Cenat moment with 179 chatters, 54 % reactions, chat 11x its normal speed.
- Optional third signal: viewer-made Twitch clips clustering (Helix with an app key); not needed to run.
- **Captions/transcripts**: under game music Whisper "small" lost most words (10 vs 42 on the same xQc clip);
  "medium" on CPU (~20 s per clip) or "large-v3-turbo" on an NVIDIA GPU (setup.ps1 -Gpu). It runs in a
  low-priority process so the chat reader never starves (Twitch drops slow readers).
- **Then judgment**: a chat spike is necessary, not sufficient (donations, raids, off-screen drama also spike).
  Claude (Sonnet) triages batches from transcript + what chat typed + loudness: "would a stranger watch this to the
  end?" (8-10 clear setup/payoff; 1-4 inside jokes/alerts/menus). Only 6+ get edited.

- Launch-day reality check (18 Nov, 21:50-22:45 IST): 14 moments detected on Kai Cenat, xQc, IShowSpeed,
  TheBurntPeanut, Typical Gamer; most were story-mission cutscenes or chat reacting to game dialogue, and triage
  rejected them (3-5/10) with correct reasons (checked by hand against frames + transcripts). The first keep
  (TheBurntPeanut, NPC with a gun -> WASTED -> jail) was edited by Claude (text style) and posted:
  https://youtube.com/shorts/FLKA_Id1wCc (public, Gaming, Game title Grand Theft Auto VI, 17 tags).
  If a day stays dry, after 6 h without a post the editor may also take 5/10 moments (and can still skip them).

## 3. Recording so the 20 s before the spike exists
Live streams can't be rewound reliably (VODs are often off or delayed), so every watched stream is recorded into
a rolling 8-minute buffer: streamlink (Twitch ads skipped) -> ffmpeg segment muxer, 4 s pieces, no re-encode.
A moment is cut out (stream copy) once its window is recorded: 35 s before to 80 s after the spike.
Cost: ~7.6 Mbps per stream at 1080p60 (measured), so 4 streams ~ 30 Mbps down; disk stays under ~2 GB.

## 4. Length: your 70-100 s vs what performs
- No official ideal length. YouTube compares a Short's retention with Shorts of similar length; a Short can run 3 min.
- Third-party analyses cluster the best performers at 20-60 s; under ~30 s often exceeds 100 % retention (replays),
  60 s+ needs ~80-90 % to do well; the advice that holds up: **cut where retention drops**.
- TikTok's Creator Rewards only pays videos over 1 minute.
- So: the raw cut keeps your window (20 s before the spike, ~100 s total, plus margin) and the editor makes the
  final **30-75 s**, as short as the story allows. `clip.final_seconds` in settings changes it (e.g. [61, 90] if
  TikTok money matters more later).

## 5. The hook (first 1-3 seconds)
- The swipe decision happens in the first second; action or a face reaction should be the first frame; big short
  text works; the opening frame and the first audio should promise the same thing; end while it's still hot (people
  replay). Test one variable at a time.
- Three hook styles, rotated clip by clip for the A/B test you asked for:
  **streamer**: the streamer's own best line/reaction (1-3 s) as a cold open (the IShowSpeed/Kai clip style), then
  the story; **narrator**: an offline AI narrator speaks one line of context/stakes over the first ~3 s while the game
  audio ducks; **text**: big hook text only. All three: word-by-word captions, the streamer credited on screen.
  `gta report` compares YouTube views per style once videos are a day old (after ~4 days there's enough).

## 6. The originality problem (important)
- **YouTube** (Creator Insider, 1 Oct 2026): Shorts reach goes down for channels that mainly re-upload others' clips
  without meaningful changes; "minor technical edits", crops and template changes don't count; own commentary,
  analysis, storytelling do. The reused-content monetization policy applies even with the creator's permission.
- **Instagram** (30 Apr 2026): identical reposts are replaced by the original in recommendations and aggregator
  accounts are removed from recommendations; Mosseri's advice: add voiceover/commentary or collab.
- **TikTok**: "unoriginal or reproduced content with no new or creative changes" is ineligible for the For You feed.
- What the machine does about it: every clip is re-told (hook + story cut + captions + end question), the narrator
  style adds spoken commentary, and the A/B report shows which style the algorithm rewards. Expect bare-clip reach to
  be capped; if `report` shows the narrator style winning, make it the only style (`styles.rotation`).
- Copyright: clips belong to the streamers; credit is in every video. A streamer can claim/strike: add them to
  `discovery.block` the same day. Three strikes remove a channel.

## 7. Uploading
- **YouTube: the browser, not the Data API.** The API can't set the Gaming "Game title" (which puts the Short on the
  GTA VI game page) or the new "AI use" answer, and unverified API projects upload private-only. Studio in the
  logged-in Chrome profile can do all of it.
- **How**: Playwright MCP in extension mode (your token, the bot's Chrome profile) with `--background`, so the tab never
  takes focus. Tested on the live Studio: a hidden tab doesn't paint (no animation frames), the extension may not set
  file inputs ("Not allowed"), and key presses don't reach it. So the scripts drive animation frames themselves, hand
  the video over as a real File fetched from a local server, select + insert text, send synthetic Enter/keyup, and
  "tap" list items. Test uploads (private) set: title, description, thumbnail, playlist, not-for-kids, no paid
  promotion, AI use No, 12 tags, English, Gaming, then on the edit page Game title "Grand Theft Auto VI (2026)" and
  Shorts remixing. Routine uploads use no Claude tokens; a failed one gets a Claude (Sonnet) session to finish it.
- **Instagram**: the InstaAutoDM API you already run (Meta Graph API with Instagram Login: the Reel goes to a
  temporary Blob, Instagram fetches it, publish, Blob deleted). Max 5 hashtags, 100 API posts/24 h.
- **TikTok**: the browser too (TikTok's API posts private-only until an app audit). Script ready, off until the
  account exists in the same Chrome profile.

## 8. YouTube SEO
- Titles are search hooks: streamer + what happens + "GTA 6", front-loaded (Shorts show ~40 characters).
- Description: 1-2 lines, credit + link, 3-5 hashtags (#GTA6 #<streamer> #GTAVI + specific); the first 3 show
  above the title.
- Tags matter little now; they catch spellings ("gta vi", "grand theft auto 6").
- Channel: keywords + description rewritten for GTA 6 clips, audience "not made for kids", upload defaults
  Gaming/English (done 18 Nov via `gta channel-setup`).
- Posting: 5 a day per platform at 10:00, 13:00, 16:00, 19:00, 22:00 US Eastern (most GTA viewers), never two in
  one slot, freshest strong moment first, nothing older than 30 h (GTA 6 news goes stale fast).

## 9. Which Claude does what
| Job | Model | Why |
|---|---|---|
| Triage (batches of up to 12 moments) | Sonnet, medium effort | judgment on text, cheap, structured JSON out |
| Edit (cut, hook, layout, captions, titles; renders + checks the preview) | Opus, high effort | the hook is the product |
| Upload fallback (only when the script fails) | Sonnet, medium | mechanical browser work |
Sessions run headless (`claude -p`), only the tools each job needs, no MCP except Playwright for the fallback,
permission mode dontAsk (nothing ever waits for a click). Subscription login of the machine.

## Sources
- GTA 6 date: [Rockstar Newswire](https://www.rockstargames.com/newswire/article/ak3ak31a49a221/grand-theft-auto-vi-is-now-set-to-launch-november-19-2026), [Yahoo Tech](https://tech.yahoo.com/gaming/articles/gta-6-releases-week-heres-110332150.html)
- Chat highlights: [USPTO chat-based highlight algorithm](https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/10972524), [LIGHTOR (SFU)](https://www2.cs.sfu.ca/~jnwang/papers/lightor.pdf), [York PhD thesis](https://etheses.whiterose.ac.uk/32406), [twitch highlight finder](https://github.imc.re/hougesen/twitch-highlight-finder), [Opus: clip when chat exploded](https://www.opus.pro/mcp/inspiration/clip-the-moments-your-live-chat-exploded), [stream-chat-summary docs](https://stream-chat-summary.pages.dev/docs/analysis/highlights/)
- Twitch chat/API: [IRC vs EventSub](https://dev.twitch.tv/docs/chat/irc-migration/), [anonymous justinfan](https://discuss.dev.twitch.com/t/anonymous-connection-using-justinfan/2046), [2026 scraping notes (GQL integrity)](https://dev.to/agenthustler/scraping-twitch-in-2026-live-streams-top-games-channel-data-without-login-46d)
- Shorts length/hooks: [bytecap length study](https://www.bytecap.io/research/best-youtube-shorts-length), [Subscribr](https://subscribr.ai/youtube-strategy/perfect-youtube-short-length-structure-hooks), [Eklipse 2-second hook](https://blog.eklipse.gg/beginner-guide-2/stream-hook-strategy-first-two-seconds.html), [OpenClip hook guide](https://openclip.app/guides/hook-optimization-guide)
- Originality: [SEJ: YouTube favors original Shorts](https://searchenginejournal.com/youtube-original-shorts-reposted-clips-reach/591774/), [OutlierKit: what clip channels should do](https://outlierkit.com/resources/youtube-shorts-original-content-update/), [vidIQ reused content](https://vidiq.com/blog/post/youtube-reused-content-policy-guide/), [TechCrunch/Engadget: Instagram aggregators](https://www.engadget.com/instagrams-algorithm-overhaul-will-reward-original-content-and-penalize-aggregators-130018977.html), [Tubefilter Apr 2026](https://tubefilter.com/2026/04/30/instagram-removes-algorithm-recommendations-repost-content-aggregator), [TikTok Integrity & Authenticity](https://www.tiktok.com/community-guidelines/en/integrity-authenticity/)
- YouTube API limits: [videos.insert (unverified projects private)](https://developers.google.cn/youtube/v3/docs/videos/insert?hl=zh-tw), [videos resource](https://developers.google.com/youtube/v3/docs/videos?hl=ja), [vidIQ game title field](https://vidiq.com/blog/post/how-to-add-video-game-title-youtube-description)
- Playwright MCP: [README / extension mode](https://github.com/microsoft/playwright-mcp)
