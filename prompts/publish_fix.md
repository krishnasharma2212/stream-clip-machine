# Finish a {platform} upload that the script couldn't complete

The scripted upload (`{script}`) failed:
```
{error}
```
You have the Playwright browser tools on the user's Chrome profile (already logged in to {platform}).

1. Check it isn't posted already: on the channel's content list, look for this exact title from the last hour.
   If it's there, don't upload again: just report its link.
2. Attach the video: call `browser_run_code_unsafe` with `filename` = `{attach}`. It opens the upload page and
   attaches the video file (the browser extension can't use normal file pickers, so never use
   browser_file_upload or click "Select files"). It returns "ok <bytes>".
3. Fill everything below with `browser_snapshot` + clicks/typing, then publish:
```json
{settings}
```
   (YouTube: title, description, not made for kids, Show more -> AI use "No", tags, language, category Gaming
   + Game title, then Next x3, visibility, Publish. TikTok: caption, the AI-generated content switch if
   `ai_label` is true, then Post.)
4. Never change channel settings, delete anything, or post anything else. Close your tab when done
   (`browser_tabs` action `close`).
5. Append 3-6 lines to `{notes}`: what differed from what the script expects (button names, new dialogs).

Last line of your reply, exactly one of: `PUBLISHED <video url>`  or  `FAILED <one-line reason>`
