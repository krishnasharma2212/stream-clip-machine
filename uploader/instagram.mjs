// Instagram Reels publishing through an InstaAutoDM server's API (AUTODM_API_URL + AUTODM_API_KEY in .env).
// InstaAutoDM runs on Cloudflare Workers. Instagram fetches a Reel from a public URL,
// so the file is uploaded in parts to its R2 bucket (Workers take <= 100 MB per request), served at
// <AUTODM_API_URL>/api/reels/..., and deleted once published. The Instagram token never leaves the AutoDM server.
//   node uploader/instagram.mjs publish <file.mp4> --caption-file <txt> [--cover-ms 500] [--account <username>] [--test]
//   node uploader/instagram.mjs limit [--account <username>]
// Prints one JSON line: {"ok":true,"mediaId":..,"permalink":..} or {"ok":false,"error":..}.
import { closeSync, existsSync, openSync, readFileSync, readSync, statSync } from "node:fs";
import path from "node:path";

const BASE = (process.env.AUTODM_API_URL ?? "").replace(/\/+$/, "");
const KEY = process.env.AUTODM_API_KEY;
const args = process.argv.slice(2);
const flag = (n) => args.includes(`--${n}`);
const value = (n) => { const i = args.indexOf(`--${n}`); return i >= 0 ? args[i + 1] : undefined; };
const account = (value("account") ?? process.env.INSTAGRAM_ACCOUNT ?? "").replace(/^@/, "");
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const done = (obj) => { console.log(JSON.stringify(obj)); process.exit(obj.ok ? 0 : 1); };

async function api(method, route, body) {
  if (!BASE || !KEY) throw new Error("AUTODM_API_URL / AUTODM_API_KEY isn't set (.env)");
  const url = new URL(`${BASE}/api/v1/instagram${route}`);
  if (account) url.searchParams.set("account", account);
  const raw = body instanceof Uint8Array;
  for (let attempt = 0; ; attempt++) {
    let res;
    try {
      res = await fetch(url, {
        method,
        headers: { Authorization: `Bearer ${KEY}`, ...(body === undefined ? {} : { "Content-Type": raw ? "application/octet-stream" : "application/json" }) },
        body: body === undefined ? undefined : raw ? body : JSON.stringify(body),
      });
    } catch (e) {
      if (attempt < 3) { await sleep(2000 * (attempt + 1)); continue; }
      throw new Error(`network error on ${route}: ${e.message}`);
    }
    const text = await res.text();
    let json;
    try { json = JSON.parse(text); } catch {
      if (res.status >= 500 && attempt < 3) { await sleep(2000 * (attempt + 1)); continue; }
      throw new Error(`${res.status} from ${route}: ${text.slice(0, 300)}`);
    }
    if (!json.ok) {
      if (res.status >= 500 && res.status !== 502 && attempt < 3) { await sleep(2000 * (attempt + 1)); continue; }
      throw new Error(`${res.status} ${json.error}`);
    }
    return json.data;
  }
}

/** Uploads the file in parts; returns the public URL Instagram fetches it from. */
async function upload(file, size) {
  const begin = await api("POST", "/reels/upload", { filename: path.basename(file), size });
  const q = (extra) => `/reels/upload?key=${encodeURIComponent(begin.key)}&uploadId=${encodeURIComponent(begin.uploadId)}${extra}`;
  const parts = [];
  const fd = openSync(file, "r");
  try {
    for (let n = 1, offset = 0; offset < size; n++, offset += begin.partSize) {
      const length = Math.min(begin.partSize, size - offset);
      const chunk = new Uint8Array(length);
      readSync(fd, chunk, 0, length, offset);
      parts.push(await api("PUT", q(`&part=${n}`), chunk));
    }
    return (await api("POST", "/reels/upload/complete", { key: begin.key, uploadId: begin.uploadId, parts })).url;
  } catch (e) {
    await api("DELETE", q("")).catch(() => {});
    throw e;
  } finally {
    closeSync(fd);
  }
}

async function publish(file) {
  if (!existsSync(file)) throw new Error(`no file at ${file}`);
  const capFile = value("caption-file");
  if (!capFile || !existsSync(capFile)) throw new Error("pass --caption-file <txt>");
  const caption = readFileSync(capFile, "utf8").trim();
  const size = statSync(file).size;
  const cover = value("cover-ms");
  const videoUrl = await upload(file, size);
  const cleanup = () => api("DELETE", `/reels/upload?url=${encodeURIComponent(videoUrl)}`).catch(() => {});
  let containerId;
  try {
    containerId = String((await api("POST", "/reels", { videoUrl, caption, shareToFeed: true,
      thumbOffsetMs: cover === undefined ? undefined : Number(cover) })).containerId);
  } catch (e) { await cleanup(); throw e; }
  let status = {};
  for (let i = 0; i < 72; i++) {
    status = await api("GET", `/reels/${containerId}`);
    if (["FINISHED", "ERROR", "EXPIRED"].includes(status.statusCode)) break;
    await sleep(5000);
  }
  if (status.statusCode !== "FINISHED") { await cleanup(); throw new Error(`Instagram couldn't process the video: ${status.statusCode} ${status.status ?? ""}`.trim()); }
  if (flag("test")) { await cleanup(); return done({ ok: true, test: true, containerId }); }
  const pub = await api("POST", `/reels/${containerId}`, { videoUrl });
  done({ ok: true, mediaId: pub.mediaId, permalink: pub.permalink });
}

const [cmd, target] = args.filter((a, i) => !a.startsWith("--") && !["caption-file", "cover-ms", "account"].includes(args[i - 1]?.slice(2)));
try {
  if (cmd === "limit") done({ ok: true, ...(await api("GET", "/reels")) });
  else if (cmd === "publish" && target) await publish(path.resolve(target));
  else done({ ok: false, error: "usage: publish <file> --caption-file <txt> | limit" });
} catch (e) { done({ ok: false, error: String(e.message || e) }); }
