# Upload script notes

The Claude fallback appends here what it found different from what `youtube_upload.js` / `tiktok_upload.js`
expect (button names, new dialogs). Fix the script, then delete the note.

Known facts (verified 2026-11-18, YouTube Studio, background tab through the Playwright Extension):
- The extension may not set file inputs (`DOM.setFileInputFiles` -> "Not allowed"): files go in via
  gta/fileserve.py + `BG.giveFile` (a real File put on the input with DataTransfer). Same for thumbnails.
- A hidden tab doesn't paint: `BG.prep` drives requestAnimationFrame by timer, else Studio's dialogs never open.
  Playwright locators (and so the MCP's click tools) hang in a hidden tab; the scripts use DOM + insertText only.
- Key presses don't reach a hidden tab: select text in the page, then `insertText` (BG.typeInto). Chip fields
  (tags, keywords) commit on a synthetic Enter keydown. Game-title suggestions need input + keyup events and a
  pointer/mouse "tap" sequence on the suggestion (`BG.tap`).
- Save/Next buttons: click the inner `<button>` of the `ytcp-button` host.
- The upload dialog's game autocomplete is often not ready while the video processes, so `youtube_fixup.js`
  sets Game title + remixing on the edit page right after publishing (worked on the test uploads).
- "Leave site?" prompts would freeze the tab: `BG.prep` blocks beforeunload handlers.
