// YouTube Studio upload in a BACKGROUND tab (uploader/bg.js helpers are pasted in front by gta/publish.py).
// JOB = {channel_id, video_url, cover_url, filename, title, description, tags[], playlist, game_title, category,
//        language, visibility, ai_used}. Returns {ok, url, id, checks, log, warn} or {ok:false, error, ...}.
// Why Studio and not the Data API: Studio sets the Gaming "Game title" (links the Short to the GTA VI game page)
// and the AI-use answer; the API can't. Element names verified on the live dialog 2026-11-18:
//   radios tp-yt-paper-radio-button[name=VIDEO_MADE_FOR_KIDS_NOT_MFK | VIDEO_PAID_PRODUCT_PLACEMENT_NO |
//   VIDEO_HAS_ALTERED_CONTENT_NO | REMIX_SOURCE_OPTION_OPT_IN | PUBLIC | PRIVATE | UNLISTED], #toggle-button
//   (advanced), input#text-input[aria-label=Tags], input#file-loader (thumbnail), #category ytcp-dropdown-trigger,
//   input[aria-label^="Game title"], #next-button, #done-button.
async (page) => {
  const JOB = __JOB__;
  const log = [], warn = [];
  const short = (e) => String(e && e.message || e).split("\n")[0].slice(0, 220);
  const step = async (name, fn, optional = false) => {
    try { const r = await fn(); log.push(r === undefined || r === true ? name : `${name}: ${r}`); }
    catch (e) { if (optional) warn.push(`${name}: ${short(e)}`); else throw new Error(`${name}: ${short(e)}`); }
  };
  const D = "ytcp-uploads-dialog";
  const clickBtn = (sel) => page.evaluate((sel) => {
    const h = document.querySelector(sel); if (!h) return false;
    (h.querySelector("button") || h).click(); return true;
  }, sel);
  const radio = async (name) => {
    const st = await page.evaluate(({ D, name }) => {
      const r = document.querySelector(`${D} tp-yt-paper-radio-button[name='${name}']`);
      if (!r) return null; r.click(); return true;
    }, { D, name });
    if (st === null) throw new Error(`radio ${name} not found`);
    await BG.sleep(page, 300);
    const now = await page.evaluate(({ D, name }) => document.querySelector(`${D} tp-yt-paper-radio-button[name='${name}']`)?.getAttribute("aria-checked"), { D, name });
    if (now !== "true") throw new Error(`radio ${name} didn't take`);
  };
  const pickOption = async (text) => {
    const r = await BG.tap(page, (text) => {
      const items = [...document.querySelectorAll("tp-yt-paper-listbox tp-yt-paper-item, ytcp-text-menu tp-yt-paper-item, [role=option]")]
        .filter((i) => i.getBoundingClientRect().width > 0);
      const it = items.find((i) => i.innerText.trim() === text) || items.find((i) => i.innerText.trim().startsWith(text));
      if (!it) return false;
      window.__gtaTap = it; return true;
    }, text);
    if (!r) { await page.keyboard.press("Escape"); throw new Error(`option '${text}' not found`); }
    await BG.sleep(page, 700);
    return r;
  };
  const openDropdown = async (finder, arg) => {
    const ok = await page.evaluate(finder, arg);
    if (!ok) throw new Error("dropdown not found");
    await BG.sleep(page, 900);
  };

  try {
    await BG.prep(page);
    await step("open upload dialog", async () => {
      await page.goto(`https://studio.youtube.com/channel/${JOB.channel_id}/videos/upload?d=ud`, { waitUntil: "domcontentloaded" });
      await BG.until(page, (D) => !!document.querySelector(`${D} input[type=file]`), D, 40000, "upload dialog");
    });

    await step("give file", async () => BG.giveFile(page, `${D} input[type=file]`, JOB.video_url, JOB.filename || "gta6.mp4", "video/mp4"));

    await step("details form", async () => {
      await BG.until(page, (D) => document.querySelectorAll(`${D} [contenteditable=true]`).length >= 2, D, 120000, "details form");
      const wall = await page.evaluate((D) => /daily upload limit|verify it.s you|reached the limit/i.test(document.querySelector(D)?.innerText || ""), D);
      if (wall) throw new Error("upload blocked: daily limit or phone verification needed");
      await BG.sleep(page, 1500);
    });

    const focusBox = ([D, label]) => {
      const el = [...document.querySelectorAll(`${D} [contenteditable=true]`)].find((e) => (e.getAttribute("aria-label") || "").toLowerCase().includes(label));
      if (!el) return false; el.focus(); return true;
    };
    await step("title", async () => {
      await BG.typeInto(page, focusBox, [D, "add a title"], JOB.title);
      const now = await page.evaluate(([D, l]) => [...document.querySelectorAll(`${D} [contenteditable=true]`)].find((e) => (e.getAttribute("aria-label") || "").toLowerCase().includes(l))?.innerText.trim(), [D, "add a title"]);
      if (now !== JOB.title.trim()) throw new Error(`title reads '${now}'`);
    });
    await step("description", async () => BG.typeInto(page, focusBox, [D, "tell viewers"], JOB.description));

    let videoUrl = null;
    await step("video link", async () => {
      videoUrl = await BG.until(page, (D) => [...document.querySelectorAll(`${D} a[href]`)].map((x) => x.href).find((h) => /youtu\.be\/|\/shorts\/|watch\?v=/.test(h)) || null, D, 60000, "video link");
      return videoUrl;
    }, true);

    if (JOB.cover_url) {
      await step("thumbnail", async () => {
        const r = await BG.giveFile(page, `${D} input#file-loader`, JOB.cover_url, "cover.jpg", "image/jpeg");
        await BG.sleep(page, 2500);
        return r;
      }, true);
    }

    if (JOB.playlist) {
      await step("playlist", async () => {
        await openDropdown((D) => {
          const t = [...document.querySelectorAll(`${D} ytcp-dropdown-trigger`)].find((x) => /playlist/i.test(x.getAttribute("aria-label") || ""));
          if (!t) return false; (t.querySelector("[role=button], div") || t).click(); return true;
        }, D);
        await BG.sleep(page, 800);
        const res = await page.evaluate((name) => {
          const dlg = [...document.querySelectorAll("ytcp-playlist-dialog")].find((d) => d.getBoundingClientRect().width > 0);
          if (!dlg) return "no dialog";
          const box = [...dlg.querySelectorAll("ytcp-checkbox-lit")].find((c) => (c.closest("li, label, div")?.innerText || c.parentElement?.innerText || "").trim().startsWith(name));
          if (!box) return "missing";
          const cb = box.querySelector("[role=checkbox]") || box;
          if (cb.getAttribute("aria-checked") !== "true") cb.click();
          return "checked";
        }, JOB.playlist);
        if (res === "missing") {
          await page.evaluate(() => { const b = [...document.querySelectorAll("ytcp-playlist-dialog ytcp-button")].find((x) => /new playlist/i.test(x.innerText)); (b?.querySelector("button") || b)?.click(); });
          await BG.sleep(page, 1000);
          await BG.tap(page, () => { const m = [...document.querySelectorAll("tp-yt-paper-item, [role=menuitem]")].find((x) => /new playlist/i.test(x.innerText) && x.getBoundingClientRect().width > 0); if (!m) return false; window.__gtaTap = m; return true; });
          await BG.sleep(page, 1200);
          await BG.typeInto(page, () => { const el = document.querySelector("ytcp-playlist-creation-dialog [contenteditable=true], ytcp-playlist-creation-dialog textarea"); if (!el) return false; el.focus(); return true; }, null, JOB.playlist);
          await page.evaluate(() => { const b = [...document.querySelectorAll("ytcp-playlist-creation-dialog ytcp-button")].find((x) => /^create$/i.test(x.innerText.trim())); (b?.querySelector("button") || b)?.click(); });
          await BG.sleep(page, 3000);
        }
        await page.evaluate(() => { const b = [...document.querySelectorAll("ytcp-playlist-dialog ytcp-button")].find((x) => /^done$/i.test(x.innerText.trim()) && x.getBoundingClientRect().width > 0); (b?.querySelector("button") || b)?.click(); });
        await BG.sleep(page, 800);
        return res === "missing" ? "created" : res;
      }, true);
    }

    await step("not made for kids", async () => radio("VIDEO_MADE_FOR_KIDS_NOT_MFK"));
    await step("show advanced", async () => {
      const open = await page.evaluate((D) => { const b = document.querySelector(`${D} #toggle-button`); return /hide advanced|show less/i.test(((b?.getAttribute("aria-label") || "") + " " + (b?.innerText || ""))); }, D);
      if (!open) { await clickBtn(`${D} #toggle-button`); await BG.sleep(page, 1500); }
    });
    await step("no paid promotion", async () => radio("VIDEO_PAID_PRODUCT_PLACEMENT_NO"), true);
    await step("AI use", async () => radio(JOB.ai_used ? "VIDEO_HAS_ALTERED_CONTENT_YES" : "VIDEO_HAS_ALTERED_CONTENT_NO"), true);

    if (JOB.tags && JOB.tags.length) {
      await step("tags", async () => {
        let len = 0; const keep = [];
        for (const t of JOB.tags) { const c = t.replace(/[<>,]/g, " ").trim(); if (!c || len + c.length + 1 > 480) continue; keep.push(c); len += c.length + 1; }
        const ok = await page.evaluate((D) => { const i = document.querySelector(`${D} input[aria-label='Tags']`); if (!i) return false; i.focus(); return true; }, D);
        if (!ok) throw new Error("tags input not found");
        await page.keyboard.insertText(keep.join(",") + ",");
        await page.evaluate(() => document.activeElement?.dispatchEvent(new Event("input", { bubbles: true, composed: true })));
        await BG.sleep(page, 700);
        return `${keep.length} tags`;
      }, true);
    }

    await step("language", async () => {
      const cur = await page.evaluate((D) => [...document.querySelectorAll(`${D} ytcp-dropdown-trigger`)].find((x) => /^\s*Video language/i.test(x.innerText))?.innerText.replace(/\s+/g, " "), D);
      if (cur && cur.includes(JOB.language)) return "already";
      await openDropdown((D) => { const t = [...document.querySelectorAll(`${D} ytcp-dropdown-trigger`)].find((x) => /^\s*Video language/i.test(x.innerText)); if (!t) return false; (t.querySelector("[role=button], div") || t).click(); return true; }, D);
      return pickOption(JOB.language);
    }, true);

    await step("category", async () => {
      const cur = await page.evaluate((D) => document.querySelector(`${D} #category ytcp-dropdown-trigger`)?.innerText.trim(), D);
      if (cur === JOB.category) return "already";
      await openDropdown((D) => { const t = document.querySelector(`${D} #category ytcp-dropdown-trigger`); if (!t) return false; (t.querySelector("[role=button], div") || t).click(); return true; }, D);
      return pickOption(JOB.category);
    }, true);

    if (JOB.game_title) {
      await step("game title", async () => {
        await BG.until(page, (D) => !!document.querySelector(`${D} input[aria-label^='Game title']`), D, 8000, "game title input");
        await BG.typeInto(page, (D) => { const i = document.querySelector(`${D} input[aria-label^='Game title']`); if (!i) return false; i.focus(); return true; }, D, JOB.game_title);
        await BG.sleep(page, 3000);
        const r = await BG.tap(page, (g) => {
          const items = [...document.querySelectorAll("tp-yt-paper-item")].filter((i) => i.getBoundingClientRect().width > 0 && i.innerText.trim().startsWith(g));
          const best = items.find((i) => /20\d\d/.test(i.innerText)) || items[0];
          if (!best) return false; window.__gtaTap = best; return true;
        }, JOB.game_title);
        if (!r) throw new Error("no suggestion for the game");
        await BG.sleep(page, 800);
        return r;
      }, true);
    }

    await step("remixing", async () => radio("REMIX_SOURCE_OPTION_OPT_IN"), true);

    for (let i = 1; i <= 3; i++) {
      await step(`next ${i}`, async () => { if (!(await clickBtn(`${D} #next-button`))) throw new Error("no Next button"); await BG.sleep(page, 1800); });
    }
    const checks = await page.evaluate((D) => (document.querySelector(`${D} ytcp-uploads-checks`)?.innerText || "").replace(/\s+/g, " ").slice(0, 300), D).catch(() => "");

    await step(`visibility ${JOB.visibility}`, async () => radio(JOB.visibility.toUpperCase()));
    if (!videoUrl) videoUrl = await page.evaluate((D) => [...document.querySelectorAll(`${D} a[href]`)].map((x) => x.href).find((h) => /youtu\.be\/|\/shorts\/|watch\?v=/.test(h)) || null, D);

    await step("publish", async () => {
      if (!(await clickBtn(`${D} #done-button`))) throw new Error("no Publish/Save button");
      await BG.sleep(page, 2500);
    });
    await step("confirm", async () => {
      const t = await BG.until(page, () => {
        const m = document.body.innerText.match(/Video published|Video saved|Video scheduled|still processing|is processing|Processing/i);
        return m ? m[0] : null;
      }, null, 90000, "publish confirmation");
      await page.evaluate(() => { const b = [...document.querySelectorAll("ytcp-button, button")].find((x) => /^close$/i.test((x.innerText || x.getAttribute("aria-label") || "").trim()) && x.getBoundingClientRect().width > 0); (b?.querySelector?.("button") || b)?.click(); });
      return t;
    }, true);

    const id = (videoUrl || "").match(/(?:youtu\.be\/|shorts\/|v=)([\w-]{11})/);
    return { ok: true, url: id ? `https://youtube.com/shorts/${id[1]}` : videoUrl, id: id ? id[1] : null, checks, log, warn };
  } catch (e) {
    const dialog = await page.evaluate((D) => (document.querySelector(D)?.innerText || "").replace(/\s+/g, " ").slice(0, 700), D).catch(() => null);
    return { ok: false, error: short(e), log, warn, url: page.url(), dialog };
  }
}
