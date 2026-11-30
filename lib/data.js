// Reading and writing the private data repo.
//
// Three backends with the same interface:
//   github — the real one: GitHub's contents API with the token from Settings.
//   view   — a device with the passphrase and no token: the encrypted copy the view job publishes.
//            It reads everything and writes nothing.
//   dev    — on localhost: the dev server's /__data/ and /__run/ endpoints.
// Every read is cached in IndexedDB, so pages open with the last copy when offline.

import { local, setLocal } from "./core.js";
import * as V from "./view.js";

const isLocal = /^(localhost|127\.0\.0\.1)$/.test(location.hostname);
export const settings = () => local("jphub.gh", null);
export const viewSettings = () => local("jphub.view", null);       // { key }: made from the passphrase, on this device only
// On localhost, jphub.forceGithub or jphub.forceView (set by hand) try the real backends against the dev server.
const forced = local("jphub.forceGithub", false) || local("jphub.forceView", false);
export const mode = isLocal && !forced ? "dev" : settings()?.token ? "github" : viewSettings()?.key ? "view" : "none";
export const canWrite = mode === "dev" || mode === "github";
// What the corner of every page says about where the data comes from.
export const modeLabel = { dev: "サンプルデータ", github: "同期済み", view: "閲覧のみ", none: "未接続" }[mode];

// ---------- cache ----------
let dbp = null;
function db() {
  if (!dbp) dbp = new Promise((res, rej) => {
    const r = indexedDB.open("jphub", 1);
    r.onupgradeneeded = () => r.result.createObjectStore("cache", { keyPath: "path" });
    r.onsuccess = () => res(r.result);
    r.onerror = () => rej(r.error);
  }).catch(() => null);
  return dbp;
}
async function cacheGet(path) {
  const d = await db();
  if (!d) return null;
  return new Promise(res => {
    const rq = d.transaction("cache").objectStore("cache").get(path);
    rq.onsuccess = () => res(rq.result || null);
    rq.onerror = () => res(null);
  });
}
async function cachePut(rec) {
  const d = await db();
  if (!d) return;
  await new Promise(res => {
    const tx = d.transaction("cache", "readwrite");
    tx.objectStore("cache").put(rec);
    tx.oncomplete = tx.onerror = () => res();
  });
}

// ---------- backends ----------
const GH = "https://api.github.com/repos/";
function ghHeaders(accept) {
  return { Authorization: "Bearer " + settings().token, Accept: accept, "X-GitHub-Api-Version": "2022-11-28" };
}
const enc = path => path.split("/").map(encodeURIComponent).join("/");
const b64 = text => {
  const bytes = new TextEncoder().encode(text);
  let s = "";
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(s);
};

async function fetchFile(path, etag) {
  if (mode === "dev") {
    return fetch("/__data/" + enc(path), { headers: etag ? { "If-None-Match": etag } : {}, cache: "no-store" });
  }
  const headers = ghHeaders("application/vnd.github.raw+json");
  if (etag) headers["If-None-Match"] = etag;
  return fetch(GH + settings().repo + "/contents/" + enc(path), { headers, cache: "no-store" });
}

// ---------- view: the published read-only copy (format: view.js) ----------
// It is served from the same origin as the hub: a sibling Pages site, or the dev server's /__view/.
const VIEW_BASE = isLocal ? "/__view/" : "/jphub-view/";
const text = bytes => new TextDecoder().decode(bytes);
const keyError = () => Object.assign(new Error("nothing is published for this passphrase"), { code: "view_key" });
let viewKeys = null, viewIndex = null, viewIndexAt = 0;
const vkeys = () => viewKeys || (viewKeys = V.keysFrom(V.unb64(viewSettings().key)));

// One published file, opened: { bytes, hash }, or null when it isn't there.
async function viewFile(path, cache = "no-cache") {
  const keys = await vkeys();
  const res = await fetch(VIEW_BASE + await V.nameOf(keys, path), { cache });
  if (res.status === 404) return null;
  if (!res.ok) throw new Error("HTTP " + res.status);
  return V.open(keys, path, new Uint8Array(await res.arrayBuffer()));
}
// What is published: { path: hash }. A page reads several files at once; they share one fetch of the list.
// A change of passphrase shows up here: the list's own name comes from the key, so it is no longer found.
function viewList(fresh = true) {
  if (!viewIndex || (fresh && Date.now() - viewIndexAt > 3000)) {
    viewIndexAt = Date.now();
    const p = viewIndex = viewFile(V.INDEX).then(f => { if (!f) throw keyError(); keyGone = false; return JSON.parse(text(f.bytes)).files || {}; });
    p.catch(e => { if (e.code === "view_key") keyGone = true; if (viewIndex === p) viewIndex = null; });
  }
  return viewIndex;
}
let keyGone = false;
// What to call a saved copy that could not be refreshed: usually the network, sometimes a new passphrase.
export const staleLabel = () => keyGone ? "合言葉が変わりました（設定で入れ直す）" : "オフライン";
// A file is fetched again only when the list says it has changed.
async function viewRead(key, path) {
  const cached = await cacheGet(key);
  try {
    const hash = (await viewList())[path];
    if (!hash) return { data: null, at: Date.now(), stale: false, missing: true, status: 404 };
    if (cached?.etag === hash) return { data: cached.data, at: Date.now(), stale: false };
    const f = await viewFile(path);
    if (!f) throw new Error("listed, but not there yet");
    const rec = { path: key, etag: f.hash, data: JSON.parse(text(f.bytes)), at: Date.now() };
    cachePut(rec);
    return { data: rec.data, at: rec.at, stale: false };
  } catch (e) {
    if (cached) return { data: cached.data, at: cached.at, stale: true, error: e };
    throw e;
  }
}

// Turn the passphrase into this device's key and keep the key. Resolves with how many files it opens.
// Throws with code "view_none" when nothing is published yet, "view_key" when this is not the passphrase.
export async function enterPassphrase(phrase) {
  const res = await fetch(VIEW_BASE + "meta.json", { cache: "no-store" });
  if (res.status === 404) throw Object.assign(new Error("nothing is published yet"), { code: "view_none" });
  if (!res.ok) throw new Error("HTTP " + res.status);
  const meta = await res.json();
  const salt = V.unb64(String(meta.salt || ""));
  if (meta.v !== 1 || salt.length < 16 || !(meta.iter >= 100000 && meta.iter <= 5000000)) throw new Error("meta.json is not as expected");
  const master = await V.deriveMaster(phrase, salt, meta.iter);
  const keys = await V.keysFrom(master);
  const list = await fetch(VIEW_BASE + await V.nameOf(keys, V.INDEX), { cache: "no-store" });
  if (list.status === 404) throw keyError();
  if (!list.ok) throw new Error("HTTP " + list.status);
  const { bytes } = await V.open(keys, V.INDEX, new Uint8Array(await list.arrayBuffer()));
  setLocal("jphub.view", { key: V.b64(master) });
  return Object.keys(JSON.parse(text(bytes)).files || {}).length;
}
export function forgetPassphrase() { setLocal("jphub.view", null); }
// For Settings: does this device's key still open what is published? Resolves with the number of files.
export async function checkView() { return Object.keys(await viewList()).length; }

// Read a JSON file. Returns { data, at, stale }. data is null when the file doesn't exist.
export async function read(path) {
  if (mode === "view") return viewRead(path, path);
  const cached = await cacheGet(path);
  if (mode === "none") return { data: cached?.data ?? null, at: cached?.at, stale: true };
  try {
    const res = await fetchFile(path, cached?.etag);
    if (res.status === 304 && cached) {
      cached.at = Date.now();
      cachePut(cached);
      return { data: cached.data, at: cached.at, stale: false };
    }
    if (res.status === 404) return { data: null, at: Date.now(), stale: false };
    if (!res.ok) throw new Error("HTTP " + res.status);
    const data = await res.json();
    const rec = { path, etag: res.headers.get("ETag"), data, at: Date.now() };
    cachePut(rec);
    return { data, at: rec.at, stale: false };
  } catch (e) {
    if (cached) return { data: cached.data, at: cached.at, stale: true, error: e };
    throw e;
  }
}

// Read a JSON file from another of Jordan's private repos (read-only): Gyokan's and Kikitori's sync files.
// The same token covers them. In dev, a folder named _<repo> in the sample data stands in.
export async function readFrom(repo, path) {
  if (mode === "none") return { data: null, stale: true };
  // In the published copy the other repos' files sit in a folder named _<repo>, as in the sample data.
  if (mode === "view") return viewRead(repo + ":" + path, `_${repo.split("/").pop()}/${path}`).catch(() => ({ data: null, stale: true }));
  const key = repo + ":" + path;
  const cached = await cacheGet(key);
  try {
    let res;
    if (mode === "dev") res = await fetch(`/__data/_${repo.split("/").pop()}/${enc(path)}`, { cache: "no-store" });
    else {
      const headers = ghHeaders("application/vnd.github.raw+json");
      if (cached?.etag) headers["If-None-Match"] = cached.etag;
      res = await fetch(GH + repo + "/contents/" + enc(path), { headers, cache: "no-store" });
    }
    if (res.status === 304 && cached) return { data: cached.data, at: cached.at, stale: false };
    if (!res.ok) return { data: cached?.data ?? null, at: cached?.at, stale: !!cached, missing: res.status === 404, status: res.status };
    const data = await res.json();
    cachePut({ path: key, etag: res.headers.get("ETag"), data, at: Date.now() });
    return { data, at: Date.now(), stale: false };
  } catch (e) {
    return { data: cached?.data ?? null, at: cached?.at, stale: true };
  }
}

async function ghSha(path) {
  const res = await fetch(GH + settings().repo + "/contents/" + enc(path), { headers: ghHeaders("application/vnd.github+json"), cache: "no-store" });
  if (res.status === 404) return null;
  if (!res.ok) throw new Error("HTTP " + res.status);
  return (await res.json()).sha;
}

async function put(path, obj, sha, message) {
  const text = JSON.stringify(obj);
  if (mode === "dev") {
    const res = await fetch("/__data/" + enc(path), { method: "PUT", body: text });
    if (!res.ok) throw new Error("HTTP " + res.status);
    return;
  }
  const body = { message, content: b64(text) };
  if (sha) body.sha = sha;
  const res = await fetch(GH + settings().repo + "/contents/" + enc(path), {
    method: "PUT", headers: ghHeaders("application/vnd.github+json"), body: JSON.stringify(body) });
  if (!res.ok) { const err = new Error("HTTP " + res.status); err.status = res.status; throw err; }
}

// Add a new file (an outbox request). Fails if offline; the caller keeps it queued.
export async function create(path, obj) {
  if (!canWrite) throw new Error(mode === "view" ? "read-only" : "not connected");
  await put(path, obj, null, "request " + path.split("/").pop());
}

// Change a small state file: read the latest, apply change(data), write it back.
// If someone else wrote in between (409/422), re-read and try again.
export async function update(path, change) {
  if (!canWrite) throw new Error(mode === "view" ? "read-only" : "not connected");
  for (let attempt = 0; ; attempt++) {
    const sha = mode === "github" ? await ghSha(path) : null;
    const { data } = await read(path);
    const next = change(data);
    try {
      await put(path, next, sha, "update " + path);
      await cachePut({ path, etag: null, data: next, at: Date.now() });
      return next;
    } catch (e) {
      if (attempt >= 2 || ![409, 422].includes(e.status)) throw e;
    }
  }
}

// Ask a background job to run now. In dev it runs at once; on GitHub it starts the workflow.
export async function runJob(name) {
  if (mode === "dev") {
    const res = await fetch("/__run/" + name, { method: "POST" });
    if (!res.ok) throw new Error("job failed");
    return res.json();
  }
  if (mode === "github") {
    const res = await fetch(GH + settings().repo + "/actions/workflows/" + name + ".yml/dispatches", {
      method: "POST", headers: ghHeaders("application/vnd.github+json"), body: JSON.stringify({ ref: "main" }) });
    if (!res.ok) throw new Error("HTTP " + res.status);
  }
  return null;
}

// Run a job and wait until it has finished (on GitHub about half a minute), so the page can read
// what it wrote. Resolves true when the job succeeded, false when it failed or took too long.
export async function runJobAndWait(name, { timeout = 150000, gap = 6000 } = {}) {
  if (mode !== "github") { await runJob(name); return mode === "dev"; }
  const url = GH + settings().repo + "/actions/workflows/" + name + ".yml/runs?per_page=1";
  const latest = async () => {
    const res = await fetch(url, { headers: ghHeaders("application/vnd.github+json"), cache: "no-store" });
    return res.ok ? (await res.json()).workflow_runs?.[0] || null : null;
  };
  const before = (await latest())?.id;
  await runJob(name);
  for (const end = Date.now() + timeout; Date.now() < end;) {
    await new Promise(r => setTimeout(r, gap));
    const run = await latest().catch(() => null);      // a run newer than the one we saw before asking
    if (run && run.id !== before && run.status === "completed") return run.conclusion === "success";
  }
  return false;
}

// A URL for an image stored in the data repo (covers). On GitHub it is fetched with the token.
const blobs = new Map();
const IMAGE = { jpg: "image/jpeg", jpeg: "image/jpeg", png: "image/png", webp: "image/webp", gif: "image/gif" };
export async function imageURL(path) {
  if (mode === "dev") return "/__data/" + enc(path);
  if (mode === "none") return null;
  if (mode === "view") {
    if (!blobs.has(path)) blobs.set(path, (async () => {
      if (!(await viewList(false))[path]) return null;
      const f = await viewFile(path, "default");
      return f ? URL.createObjectURL(new Blob([f.bytes], { type: IMAGE[path.split(".").pop().toLowerCase()] || "application/octet-stream" })) : null;
    })().catch(() => null));
    return blobs.get(path);
  }
  if (!blobs.has(path)) blobs.set(path, fetchFile(path).then(async r => r.ok ? URL.createObjectURL(await r.blob()) : null).catch(() => null));
  return blobs.get(path);
}
