// Second pass on a just-uploaded video's edit page (background tab, bg.js helpers pasted in front):
// sets Category + Game title + Shorts remixing when the upload dialog couldn't (its game autocomplete and the
// remix option often aren't ready while the video is still processing). Verified working 2026-11-18.
// JOB = {video_id, category, game_title}. Returns {ok, log, warn}.
async (page) => {
  const JOB = __JOB__;
  const log = [], warn = [];
  const short = (e) => String(e && e.message || e).split("\n")[0].slice(0, 200);
  const openAdvanced = () => page.evaluate(() => {
    const b = document.querySelector("#toggle-button");
    const t = (b?.getAttribute("aria-label") || "") + " " + (b?.innerText || "");
    if (b && !/hide advanced|show less/i.test(t)) (b.querySelector("button") || b).click();
  });
  try {
    await BG.prep(page);
    await page.goto(`https://studio.youtube.com/video/${JOB.video_id}/edit`, { waitUntil: "domcontentloaded" });
    await BG.until(page, () => document.querySelectorAll("[contenteditable=true]").length >= 2, null, 45000, "edit form");
    await BG.sleep(page, 2000);
    await openAdvanced();
    await BG.sleep(page, 1500);

    const cat = await page.evaluate(() => document.querySelector("#category ytcp-dropdown-trigger")?.innerText.trim());
    if (cat !== JOB.category) {
      await page.evaluate(() => { const t = document.querySelector("#category ytcp-dropdown-trigger"); (t.querySelector("[role=button], div") || t).click(); });
      await BG.sleep(page, 900);
      const r = await BG.tap(page, (c) => { const it = [...document.querySelectorAll("tp-yt-paper-listbox tp-yt-paper-item, [role=option]")].find((i) => i.getBoundingClientRect().width > 0 && i.innerText.trim() === c); if (!it) return false; window.__gtaTap = it; return true; }, JOB.category);
      log.push(`category: ${r}`);
      await BG.sleep(page, 1500);
    } else log.push("category: already");

    if (JOB.game_title) {
      const cur = await page.evaluate(() => document.querySelector("input[aria-label^='Game title']")?.value || "");
      if (cur.startsWith(JOB.game_title)) log.push("game: already");
      else {
        let picked = false;
        for (let attempt = 0; attempt < 2 && !picked; attempt++) {
          await page.evaluate(() => { const i = document.querySelector("input[aria-label^='Game title']"); i.focus(); i.select(); });
          await page.keyboard.insertText(JOB.game_title);
          await page.evaluate(() => {
            const i = document.querySelector("input[aria-label^='Game title']");
            i.dispatchEvent(new Event("input", { bubbles: true, composed: true }));
            for (const t of ["keydown", "keyup"]) i.dispatchEvent(new KeyboardEvent(t, { bubbles: true, composed: true, key: "I", code: "KeyI" }));
          });
          const t0 = Date.now();
          while (!picked && Date.now() - t0 < 8000) {
            await BG.sleep(page, 700);
            picked = await BG.tap(page, (g) => {
              const items = [...document.querySelectorAll("tp-yt-paper-item")].filter((i) => i.getBoundingClientRect().width > 0 && i.innerText.trim().startsWith(g));
              const best = items.find((i) => /20\d\d/.test(i.innerText)) || items[0];
              if (!best) return false; window.__gtaTap = best; return true;
            }, JOB.game_title);
          }
        }
        if (picked) log.push(`game: ${picked}`); else warn.push("game: no suggestion");
        await BG.sleep(page, 1000);
      }
    }

    const remix = await page.evaluate(() => { const r = document.querySelector("tp-yt-paper-radio-button[name='REMIX_SOURCE_OPTION_OPT_IN']"); if (!r) return "not offered"; if (r.getAttribute("aria-checked") !== "true") r.click(); return "on"; });
    log.push(`remix: ${remix}`);

    const dirty = await page.evaluate(() => { const h = document.querySelector("ytcp-button#save"); return h && !h.hasAttribute("disabled"); });
    if (dirty) {
      await page.evaluate(() => { const h = document.querySelector("ytcp-button#save"); (h.querySelector("button") || h).click(); });
      await BG.until(page, () => { const h = document.querySelector("ytcp-button#save"); return h && h.hasAttribute("disabled"); }, null, 20000, "save");
      log.push("saved");
    } else log.push("nothing to save");
    return { ok: warn.length === 0, log, warn };
  } catch (e) {
    return { ok: false, error: short(e), log, warn };
  }
}
