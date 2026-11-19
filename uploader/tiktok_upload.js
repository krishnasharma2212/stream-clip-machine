// TikTok Studio upload in a BACKGROUND tab (bg.js helpers pasted in front by gta/publish.py).
// NOT YET RUN AGAINST A REAL ACCOUNT (no TikTok login when this was written): if a step fails, publish.py hands
// the job to the Claude fallback (prompts/publish_fix.md), which finishes it and notes what changed in
// uploader/NOTES.md. Fix the selectors here from those notes.
// JOB = {video_url, filename, caption, ai_label}. Returns {ok, url, log, warn} or {ok:false, error, ...}.
async (page) => {
  const JOB = __JOB__;
  const log = [], warn = [];
  const short = (e) => String(e && e.message || e).split("\n")[0].slice(0, 220);
  const step = async (name, fn, optional = false) => {
    try { const r = await fn(); log.push(r === undefined || r === true ? name : `${name}: ${r}`); }
    catch (e) { if (optional) warn.push(`${name}: ${short(e)}`); else throw new Error(`${name}: ${short(e)}`); }
  };
  try {
    await BG.prep(page);
    await step("open upload page", async () => {
      await page.goto("https://www.tiktok.com/tiktokstudio/upload?from=webapp", { waitUntil: "domcontentloaded" });
      const where = await BG.until(page, () => {
        if (/login/.test(location.pathname)) return "login";
        return document.querySelector("input[type=file]") ? "ok" : null;
      }, null, 45000, "upload page");
      if (where === "login") throw new Error("not logged in to TikTok in this Chrome profile");
    });
    await step("give file", () => BG.giveFile(page, "input[type=file]", JOB.video_url, JOB.filename || "gta6.mp4", "video/mp4"));
    await step("editor", () => BG.until(page, () => !!document.querySelector("div[contenteditable=true]"), null, 120000, "caption editor"));
    await step("caption", () => BG.typeInto(page, () => {
      const el = document.querySelector(".public-DraftEditor-content[contenteditable=true], div[contenteditable=true]");
      if (!el) return false; el.focus(); return true;
    }, null, JOB.caption));
    if (JOB.ai_label) {
      await step("AI-generated label", async () => {
        await page.evaluate(() => { const m = [...document.querySelectorAll("div, span, button")].find((x) => /^show more$/i.test((x.innerText || "").trim())); m?.click(); });
        await BG.sleep(page, 1200);
        const r = await page.evaluate(() => {
          const row = [...document.querySelectorAll("div")].find((d) => /AI-generated content/i.test(d.innerText || "") && d.querySelector("[role=switch], input[type=checkbox]"));
          const sw = row?.querySelector("[role=switch], input[type=checkbox]");
          if (!sw) return "switch not found";
          if (sw.getAttribute("aria-checked") !== "true" && !sw.checked) sw.click();
          return "on";
        });
        await BG.sleep(page, 1000);
        // a confirm dialog ("Turn on") may follow
        await page.evaluate(() => { const b = [...document.querySelectorAll("button")].find((x) => /^turn on$/i.test((x.innerText || "").trim())); b?.click(); });
        return r;
      }, true);
    }
    await step("wait for upload", () => BG.until(page, () => {
      const b = document.querySelector("button[data-e2e=post_video_button]") || [...document.querySelectorAll("button")].find((x) => /^post$/i.test((x.innerText || "").trim()));
      return b && !b.disabled && b.getAttribute("aria-disabled") !== "true" ? true : null;
    }, null, 300000, "Post button enabled (upload finished)"));
    await step("post", () => page.evaluate(() => {
      const b = document.querySelector("button[data-e2e=post_video_button]") || [...document.querySelectorAll("button")].find((x) => /^post$/i.test((x.innerText || "").trim()));
      b.click(); return true;
    }));
    await BG.sleep(page, 2500);
    // "Post now" confirmation shows up when TikTok's content check is still running
    await page.evaluate(() => { const b = [...document.querySelectorAll("button")].find((x) => /^post now$/i.test((x.innerText || "").trim())); b?.click(); });
    await step("confirm", () => BG.until(page, () => /manage your posts|your video (has been|is being) (uploaded|posted)|uploaded|posted/i.test(document.body.innerText) || /tiktokstudio\/content/.test(location.href) ? "posted" : null, null, 120000, "post confirmation"));
    return { ok: true, url: null, log, warn };
  } catch (e) {
    return { ok: false, error: short(e), log, warn, url: page.url() };
  }
}
