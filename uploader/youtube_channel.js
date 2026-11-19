// One-time channel setup in YouTube Studio (background tab; bg.js helpers pasted in front by gta/publish.py).
// JOB = {channel_id, keywords[], description, defaults:{tags[], category, language}}.
// 1) Settings > Channel: keywords (replaces all), audience "not made for kids"
// 2) Settings > Upload defaults: tags, category, video + title language
// 3) Customization > Profile: channel description
async (page) => {
  const JOB = __JOB__;
  const log = [], warn = [];
  const short = (e) => String(e && e.message || e).split("\n")[0].slice(0, 200);
  const step = async (name, fn, optional = false) => {
    try { const r = await fn(); log.push(r === undefined || r === true ? name : `${name}: ${r}`); }
    catch (e) { if (optional) warn.push(`${name}: ${short(e)}`); else throw new Error(`${name}: ${short(e)}`); }
  };
  const vis = (el) => el && el.getBoundingClientRect().width > 0;
  const openSettings = async (item) => {
    await page.goto(`https://studio.youtube.com/channel/${JOB.channel_id}`, { waitUntil: "domcontentloaded" });
    await BG.until(page, () => !!document.querySelector("#settings-item"), null, 40000, "Studio");
    await page.evaluate(() => document.querySelector("#settings-item").click());
    await BG.until(page, (id) => { const m = document.querySelector(`li#${id}`); return m && m.getBoundingClientRect().width > 0; }, item, 20000, "settings");
    await page.evaluate((id) => document.querySelector(`li#${id}`).click(), item);
    await BG.sleep(page, 2000);
  };
  const tab = async (name) => {
    const ok = await page.evaluate((name) => { const t = [...document.querySelectorAll("tp-yt-paper-tab")].find((x) => x.getBoundingClientRect().width > 0 && x.innerText.trim() === name); if (!t) return false; t.click(); return true; }, name);
    if (!ok) throw new Error(`tab ${name} not found`);
    await BG.sleep(page, 1500);
  };
  const save = async () => {
    const st = await page.evaluate(() => { const b = [...document.querySelectorAll("ytcp-button#submit-button")].find((x) => x.getBoundingClientRect().width > 0); if (!b) return "no button"; if (b.hasAttribute("disabled")) return "nothing changed"; (b.querySelector("button") || b).click(); return "clicked"; });
    if (st === "clicked") {   // saved = Save turns disabled again or the dialog closes
      await BG.until(page, () => { const b = document.querySelector("ytcp-button#submit-button"); return !b || b.getBoundingClientRect().width === 0 || b.hasAttribute("disabled"); }, null, 30000, "save");
      await BG.sleep(page, 1500);
      return "saved";
    }
    return st;
  };
  const dropdownPick = async (labelRe, option) => {
    const opened = await page.evaluate(({ src, option }) => {
      const re = new RegExp(src, "i");
      const t = [...document.querySelectorAll("ytcp-dropdown-trigger")].find((x) => x.getBoundingClientRect().width > 0 && re.test(x.innerText.replace(/\s+/g, " ")));
      if (!t) return null;
      if (t.innerText.replace(/\s+/g, " ").includes(option)) return "already";
      (t.querySelector("[role=button], div") || t).click(); return "open";
    }, { src: labelRe, option });
    if (!opened) throw new Error(`dropdown ${labelRe} not found`);
    if (opened === "already") return "already";
    await BG.sleep(page, 900);
    const r = await BG.tap(page, (o) => { const it = [...document.querySelectorAll("tp-yt-paper-listbox tp-yt-paper-item, [role=option]")].find((i) => i.getBoundingClientRect().width > 0 && i.innerText.trim() === o); if (!it) return false; window.__gtaTap = it; return true; }, option);
    if (!r) { await page.keyboard.press("Escape"); throw new Error(`option ${option} not found`); }
    await BG.sleep(page, 700);
    return r;
  };
  const replaceChips = async (inputLabel, values) => {
    // remove existing chips in the same field, then type the new values comma-separated
    const removed = await page.evaluate((lab) => {
      const inp = [...document.querySelectorAll("input")].find((i) => (i.getAttribute("aria-label") || "") === lab && i.getBoundingClientRect().width > 0);
      if (!inp) return -1;
      const box = inp.closest("ytcp-chip-bar, ytcp-free-text-chip-bar, #chip-bar, .chip-bar") || inp.parentElement.parentElement;
      const delAll = [...(box.parentElement || document).querySelectorAll("[aria-label='Delete all'], ytcp-button")].find((b) => /delete all/i.test(b.getAttribute("aria-label") || b.innerText || ""));
      if (delAll) { (delAll.querySelector("button") || delAll).click(); return "all"; }
      const xs = [...box.querySelectorAll("[aria-label='Remove'], #delete-icon, ytcp-icon-button[icon*=clear]")];
      xs.forEach((x) => x.click());
      return xs.length;
    }, inputLabel);
    if (removed === -1) throw new Error(`${inputLabel} input not found`);
    await BG.sleep(page, 800);
    await page.evaluate((lab) => { const inp = [...document.querySelectorAll("input")].find((i) => (i.getAttribute("aria-label") || "") === lab && i.getBoundingClientRect().width > 0); inp.focus(); }, inputLabel);
    let len = 0; const keep = [];
    for (const v of values) { if (len + v.length + 3 > 495) break; keep.push(v); len += v.length + 3; }
    await page.keyboard.insertText(keep.join(","));
    // the chip bar commits on Enter (splitting on commas); key presses don't reach a hidden tab, so send the event
    await page.evaluate(() => { const el = document.activeElement; el.dispatchEvent(new Event("input", { bubbles: true, composed: true }));
      for (const t of ["keydown", "keypress", "keyup"]) el.dispatchEvent(new KeyboardEvent(t, { bubbles: true, composed: true, key: "Enter", code: "Enter", keyCode: 13, which: 13 })); });
    await BG.sleep(page, 1000);
    const chips = await page.evaluate((lab) => { const inp = [...document.querySelectorAll("input")].find((i) => (i.getAttribute("aria-label") || "") === lab && i.getBoundingClientRect().width > 0); const box = inp.closest("ytcp-chip-bar, ytcp-free-text-chip-bar"); return [...box.querySelectorAll("ytcp-chip, ytcp-free-text-chip")].map((c) => c.innerText.trim()); }, inputLabel);
    return `removed ${removed}, now ${chips.length}: ${chips.slice(0, 4).join(" | ")}...`;
  };

  try {
    await BG.prep(page);
    await step("open Settings > Channel", () => openSettings("channel"));
    await step("keywords", () => replaceChips("Keywords", JOB.keywords));
    await step("advanced tab", () => tab("Advanced settings"));
    await step("audience: not made for kids", () => page.evaluate(() => {
      const r = [...document.querySelectorAll("tp-yt-paper-radio-button")].find((x) => /not made for kids/i.test(x.innerText));
      if (!r) return "not found"; if (r.getAttribute("aria-checked") !== "true") r.click(); return "set";
    }));
    await step("save channel", save);

    await step("open Settings > Upload defaults", () => openSettings("uploads"));
    await step("default tags", () => replaceChips("Tags", JOB.defaults.tags), true);
    await step("defaults advanced tab", () => tab("Advanced settings"));
    await step("default category", () => dropdownPick("^\\s*Category", JOB.defaults.category), true);
    await step("default video language", () => dropdownPick("^\\s*Video language", JOB.defaults.language), true);
    await step("default title language", () => dropdownPick("^\\s*Title and description language", JOB.defaults.language), true);
    await step("save defaults", save);

    await step("profile description", async () => {
      await page.goto(`https://studio.youtube.com/channel/${JOB.channel_id}/editing/profile`, { waitUntil: "domcontentloaded" });
      await BG.until(page, () => [...document.querySelectorAll("[contenteditable=true], textarea")].some((e) => /channel|description|tell viewers/i.test(e.getAttribute("aria-label") || "")), null, 40000, "profile form");
      await BG.sleep(page, 1500);
      await BG.typeInto(page, () => {
        const el = [...document.querySelectorAll("[contenteditable=true], textarea")].find((e) => /tell viewers|description/i.test(e.getAttribute("aria-label") || ""));
        if (!el) return false; el.focus(); return true;
      }, null, JOB.description);
      await BG.sleep(page, 1000);
      const r = await page.evaluate(() => { const b = [...document.querySelectorAll("ytcp-button#publish-button, ytcp-button")].find((x) => x.getBoundingClientRect().width > 0 && /^publish$/i.test(x.innerText.trim())); if (!b) return "no publish button"; if (b.hasAttribute("disabled")) return "nothing changed"; (b.querySelector("button") || b).click(); return "published"; });
      await BG.sleep(page, 3500);
      return r;
    });
    return { ok: warn.length === 0, log, warn };
  } catch (e) {
    return { ok: false, error: short(e), log, warn, url: page.url() };
  }
}
