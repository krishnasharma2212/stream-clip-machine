# GTA 6 clip machine: watches the biggest GTA 6 livestreams 24/7, cuts the moments chat explodes, edits them into Shorts, posts 5 a day on YouTube Shorts + Instagram Reels (+ TikTok later)

Everything is one command: `.\gta.cmd <cmd>` (= `.venv\Scripts\python -m gta <cmd>`; no args = help).
How it works and why: README.md (operations), RESEARCH.md (every design choice with sources), SETUP.md (new machine).

## When the user opens Claude Code here
- "is it working?" / "something broke" -> `.\gta.cmd status`, then `.\gta.cmd doctor`. Read `logs/gta.log` (tail)
  only if those don't explain it. Then follow README.md "When something breaks".
- "post now" -> `.\gta.cmd post-now`. "stop" -> `.\gta.cmd task remove` + stop the python process running `gta run`.
- Tuning (more/fewer posts, other streamers, length, styles) = config/settings.yaml; channel text = config/seo.yaml,
  then `.\gta.cmd channel-setup`. Restart after editing settings: stop `gta run`, the task restarts it in <=10 min.
- A streamer claims/strikes a video: add their login to `discovery.block` right away.

## Rules
- Never print or commit `.env` (extension token, AutoDM key). Never open `data/mcp*.json` (holds the token).
- Never post by hand outside the CLI (`gta publish` / `post-now` record what went where in data/state.sqlite).
- Browser work goes through gta/browser.py in a BACKGROUND tab (the user works on this machine; never focus Chrome).
  In a hidden tab Playwright locators hang, file inputs are "Not allowed" and key presses don't arrive: use the
  uploader/bg.js helpers (BG.prep / giveFile / typeInto / tap / until). uploader/NOTES.md has the verified facts.
- Don't read big files: data/clips/*/raw.mp4, data/buffer/, models/, node_modules/.
- Headless sessions started by the pipeline (triage / edit / publish fix) get their whole brief in the prompt
  (prompts/*.md); they don't need this file.

## Layout
gta/ (Python: discover, chat, detector, recorder, extract, transcribe, frames, render, tts, claude, pipeline,
publish, browser, fileserve, supervisor, cli) · uploader/ (browser scripts + instagram.mjs) · prompts/ (Claude
briefs) · config/ (settings.yaml, seo.yaml) · data/ (state.sqlite, buffer, clips/<id>/, jobs) · logs/
