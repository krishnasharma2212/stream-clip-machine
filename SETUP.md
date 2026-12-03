# Setting up the 24/7 laptop

**From the transfer zip** (`GTA6Cllips-transfer.zip`): unzip anywhere (e.g. `C:\GTA6Cllips`). It already holds
`.env`, the post history (`data/state.sqlite`) and the clips waiting to post; clip paths fix themselves for the
new folder. Do steps 1, 2.2-2.4 (new Chrome profile = new extension token + profile dir in `.env`), then 4.
Turn the old laptop off (`.\gta.cmd task remove` there) so the two never post the same slot.

Clone the repo (or copy the folder: `node_modules`, `.venv`, `data`, `logs`, `models` can be left out, setup rebuilds
them). `.env` holds the keys and is never committed: `setup.ps1` creates it from `.env.example`.

## 1. Install (15-30 min, mostly downloads)
```powershell
cd <folder>
powershell -ExecutionPolicy Bypass -File .\setup.ps1        # add -Gpu on an NVIDIA laptop
claude                                                       # sign in once with your Claude account, then /exit
```
setup.ps1 installs Python 3.13, Node, ffmpeg, uv, Claude Code, the Python + Node packages, the narrator voice
model and the caption model, and sets the laptop to never sleep on AC power.

## 2. Chrome (this is what uploads)
1. Make a Chrome profile for the bot and log in to your YouTube channel's Google account in it.
   Later, log in to TikTok in the same profile.
2. Install the **Playwright Extension** from the Chrome Web Store in that profile.
3. Open the extension's status page, copy the token into `.env` -> `PLAYWRIGHT_MCP_EXTENSION_TOKEN=`.
4. `chrome://version` -> "Profile Path" -> the last folder name (e.g. `Profile 3`) into `.env` -> `CHROME_PROFILE_DIR=`.
5. Your channel's ID (Studio -> Settings -> Channel -> Advanced settings) into `config/seo.yaml` -> `channel_id`
   (or `.env` -> `YOUTUBE_CHANNEL_ID=`). Edit the rest of `config/seo.yaml` to match your channel, then
   `.\gta.cmd channel-setup` writes keywords, description and upload defaults into Studio.
6. Keep Chrome running (the uploads happen in a background tab: it never takes focus). Tip: Chrome settings ->
   "Continue running background apps when Google Chrome is closed": on.

## 3. Instagram (optional)
Instagram Reels go out through an InstaAutoDM server (Meta Graph API with Instagram Login; the Instagram token stays
on that server). Put its URL, API key and the connected Instagram username in `.env` (`AUTODM_API_URL`,
`AUTODM_API_KEY`, `INSTAGRAM_ACCOUNT`). If the Instagram login expires, reconnect the account on that server.
No server? Set `publish: instagram: {enabled: false}` in `config/settings.yaml`.

## 4. Check, then start
```powershell
.\gta.cmd doctor          # every line must say OK
.\gta.cmd task install    # Windows tasks: keep `gta run` alive (logon + every 10 min) + watchdog (every 20 min)
.\gta.cmd status          # a minute later: what it's watching
```
First day: watch `.\gta.cmd status` a few times; the first clip needs ~10-20 min (warm-up, a real moment,
triage, edit), and posts go out at the next slot (10:00/13:00/16:00/19:00/22:00 US Eastern).

## 5. TikTok (when the account exists)
Log in to TikTok in the same Chrome profile, then in `config/settings.yaml` set `publish: tiktok: {enabled: true}`.
The first TikTok upload is the real test of `uploader/tiktok_upload.js`; if TikTok's page differs, the Claude
fallback finishes the post and writes what changed into `uploader/NOTES.md`.

## Optional
- Twitch app key (dev.twitch.tv/console/apps, "Client Credentials") in `.env`: official API + viewer-clip signal.
- More streams: `discovery.max_streams` (each ~7.6 Mbps download at 1080p60).
- `.\gta.cmd report` after 4 days: which hook style wins; keep only that one in `styles.rotation`.
- Another game: change `game.*` in `config/settings.yaml` (name, Twitch category, YouTube queries, Studio game title).
