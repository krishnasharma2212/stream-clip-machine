// Shared helpers for upload scripts that run in a BACKGROUND tab (Playwright MCP --background, extension mode).
// A hidden tab never paints, so: requestAnimationFrame is driven by a timer and the page is told it's visible
// (YouTube/TikTok dialogs wait for animation frames), and nothing uses Playwright locators (their waits poll on
// animation frames in Playwright's own isolated world and would hang). Everything is plain DOM + keyboard.
// publish.py pastes this file in front of each upload script.
const BG = {
  async prep(page) {
    await page.addInitScript(() => {
      if (window.__gtaBg) return;
      window.__gtaBg = true;
      window.requestAnimationFrame = (cb) => setTimeout(() => cb(performance.now()), 16);
      window.cancelAnimationFrame = (id) => clearTimeout(id);
      Object.defineProperty(document, "visibilityState", { get: () => "visible", configurable: true });
      Object.defineProperty(document, "hidden", { get: () => false, configurable: true });
      document.hasFocus = () => true;
      // no "Leave site?" prompts: a browser dialog would freeze the hidden tab
      const add = window.addEventListener;
      window.addEventListener = function (type, ...rest) { if (type === "beforeunload") return; return add.call(this, type, ...rest); };
      Object.defineProperty(window, "onbeforeunload", { get: () => null, set: () => {}, configurable: true });
    });
  },
  sleep: (page, ms) => page.waitForTimeout(ms),
  // poll a page function until it returns something truthy
  async until(page, fn, arg, ms = 30000, what = "condition") {
    const t = Date.now();
    while (Date.now() - t < ms) {
      const v = await page.evaluate(fn, arg).catch(() => null);
      if (v) return v;
      await page.waitForTimeout(400);
    }
    throw new Error(`timed out waiting for ${what}`);
  },
  // fetch a local file (served by gta/fileserve.py) and give it to an <input type=file> as a real File
  async giveFile(page, inputSelector, url, name, type) {
    const r = await fetch(url);
    if (!r.ok) throw new Error(`file server ${r.status}`);
    const b64 = Buffer.from(await r.arrayBuffer()).toString("base64");
    await page.evaluate(() => { window.__gtaChunks = []; });
    const CH = 2 * 1024 * 1024;
    for (let i = 0; i < b64.length; i += CH) {
      await page.evaluate((c) => window.__gtaChunks.push(c), b64.slice(i, i + CH));
    }
    return await page.evaluate(({ sel, name, type }) => {
      const parts = window.__gtaChunks.map((c) => { const s = atob(c); const u = new Uint8Array(s.length); for (let i = 0; i < s.length; i++) u[i] = s.charCodeAt(i); return u; });
      window.__gtaChunks = null;
      const file = new File(parts, name, { type });
      const input = typeof sel === "string" ? document.querySelector(sel) : null;
      if (!input) return "no input " + sel;
      const dt = new DataTransfer();
      dt.items.add(file);
      input.files = dt.files;
      input.dispatchEvent(new Event("input", { bubbles: true }));
      input.dispatchEvent(new Event("change", { bubbles: true }));
      return "ok " + file.size;
    }, { sel: inputSelector, name, type });
  },
  // focusFn: a page function (runs via CDP, so the site's CSP doesn't apply) that focuses the field and returns
  // true. Key presses don't reach a hidden tab (Ctrl+A/Delete do nothing), so the old text is selected in the
  // page and insertText replaces the selection; then input/keyup events tell the site something was typed.
  async typeInto(page, focusFn, arg, text) {
    const ok = await page.evaluate(focusFn, arg);
    if (!ok) throw new Error("field not found");
    await page.evaluate(() => {
      const el = document.activeElement;
      if (!el) return;
      if (el.isContentEditable) {
        const r = document.createRange(); r.selectNodeContents(el);
        const s = getSelection(); s.removeAllRanges(); s.addRange(r);
      } else if (el.select) el.select();
    });
    await page.keyboard.insertText(text);
    await page.evaluate(() => {
      const el = document.activeElement;
      if (!el) return;
      el.dispatchEvent(new Event("input", { bubbles: true, composed: true }));
      for (const t of ["keydown", "keyup"]) el.dispatchEvent(new KeyboardEvent(t, { bubbles: true, composed: true, key: "a", code: "KeyA" }));
    });
  },
  // A full pointer + mouse + click sequence (Polymer list items select on "tap", which a bare .click() can
  // skip). findFn is a page function that stores the element in window.__gtaTap and returns true.
  async tap(page, findFn, arg) {
    if (!(await page.evaluate(findFn, arg))) return false;
    return page.evaluate(() => {
      const c = window.__gtaTap; window.__gtaTap = null;
      if (!c) return false;
      const rc = c.getBoundingClientRect();
      const o = { bubbles: true, composed: true, cancelable: true, clientX: rc.x + 5, clientY: rc.y + 5, button: 0, buttons: 1, pointerId: 1, isPrimary: true };
      c.dispatchEvent(new PointerEvent("pointerdown", o)); c.dispatchEvent(new MouseEvent("mousedown", o));
      c.dispatchEvent(new PointerEvent("pointerup", { ...o, buttons: 0 })); c.dispatchEvent(new MouseEvent("mouseup", { ...o, buttons: 0 }));
      c.dispatchEvent(new MouseEvent("click", { ...o, buttons: 0 }));
      return (c.innerText || "").trim().replace(/\s+/g, " ").slice(0, 80) || true;
    });
  },
};
