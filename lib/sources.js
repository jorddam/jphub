// What each app contributes to the home page. Every function reads that app's own data
// and returns plain items; none of them talk to each other.

import * as data from "./data.js";
import { SHIFT, local, setLocal } from "./core.js";

const monthOf = d => d.toISOString().slice(0, 7);
// When the hub's current day began (it turns over at 4 a.m.).
const dayStart = (now = Date.now()) => { const d = new Date(now - SHIFT); d.setHours(0, 0, 0, 0); return d.getTime() + SHIFT; };

// The daily five: the newest batch (records added on the latest day) and recent ones.
export async function loadArticles() {
  const now = new Date();
  const prev = new Date(now.getFullYear(), now.getMonth() - 1, 15);
  const files = await Promise.all([monthOf(now), monthOf(prev)].map(m => data.read(`snapshots/articles/${m}.json`).catch(() => ({}))));
  const records = files.flatMap(f => f.data?.records || []).sort((a, b) => (b.added || "").localeCompare(a.added || ""));
  const day = r => (r.added || "").slice(0, 10);
  const today = records.length ? records.filter(r => day(r) === day(records[0])) : [];
  // fresh: the newest batch was added during the hub's current day.
  const fresh = !!records.length && new Date(records[0].added).getTime() >= dayStart();
  return { records, today, fresh, at: files[0]?.data?.at, stale: files.some(f => f.stale), months: [monthOf(now), monthOf(prev)] };
}

// The whole history. The copy job keeps one file per month and never drops an article from it,
// and lists the months in index.json. Newest month first: [{ month: "2026-08", count }].
export async function loadArticleMonths() {
  const { data: index } = await data.read("snapshots/articles/index.json").catch(() => ({}));
  const months = Array.isArray(index?.months) ? index.months : [];
  return months.filter(m => /^\d{4}-\d{2}$/.test(m?.month || "")).sort((a, b) => b.month.localeCompare(a.month));
}
export async function loadArticleMonth(month) {
  const { data: file } = await data.read(`snapshots/articles/${month}.json`);
  return file?.records || [];
}

// Reading copies of the daily five: each article's text, saved by the reader job in snapshots/reader/.
// Which articles have one, by the archive's record id and by address. Empty until the job has run.
const COPY_FILE = /^\d{4}-\d{2}\/art-[A-Za-z0-9]{1,64}\.json$/;
export async function loadReaderIndex() {
  const { data: idx } = await data.read("snapshots/reader/index.json").catch(() => ({}));
  const list = (Array.isArray(idx?.articles) ? idx.articles : []).filter(a => a && typeof a.file === "string" && COPY_FILE.test(a.file));
  return { byRec: new Map(list.filter(a => a.rec).map(a => [a.rec, a])), byUrl: new Map(list.filter(a => a.url).map(a => [a.url, a])) };
}
// One copy: { id, url, title, source, author, date, partial, chars, html, images }, or null when it is not there.
// images: the copy's pictures, { "img/01.webp": base64 }, from the file beside the copy; {} when it has none
// or they cannot be read (the text is still worth having).
const PICS_FILE = /^\d{4}-\d{2}\/art-[A-Za-z0-9]{1,64}\.img\.json$/;
export async function loadReaderCopy(entry) {
  if (!COPY_FILE.test(entry?.file || "")) return null;
  const [copy, pics] = await Promise.all([
    data.read("snapshots/reader/" + entry.file),
    PICS_FILE.test(entry.img || "") ? data.read("snapshots/reader/" + entry.img).catch(() => null) : null,
  ]);
  const doc = copy.data;
  if (!doc || typeof doc.html !== "string") return null;
  const images = pics?.data?.images;
  return { ...doc, images: images && typeof images === "object" ? images : {} };
}

// The crawl writes the day's five to the Notion archive around 6 a.m. and a GitHub job copies them here.
// GitHub's own timer for that job can run hours late or skip a slot, so the hub asks for the copy
// itself: when today's batch should exist and isn't here, at most once every half hour.
const ASKED = "jphub.articlesAsked";
export function articlesDue(feed, now = Date.now()) {
  if (!data.canWrite || feed.fresh) return false;               // only a device with the token can start the job
  if (now < dayStart(now) + 2 * 3600 * 1000) return false;      // before 6 a.m. there is nothing to fetch yet
  return now - local(ASKED, 0) > 30 * 60 * 1000;
}

// Run the copy job, wait for it, and read again. Resolves with the new feed, or null when nothing changed.
export async function fetchNewArticles(feed) {
  setLocal(ASKED, Date.now());
  if (!await data.runJobAndWait("articles")) throw new Error("the articles job did not finish");
  const next = await loadArticles();
  return next.at !== feed.at || next.records.length !== feed.records.length ? next : null;
}

export async function loadSteam() {
  const { data: led } = await data.read("snapshots/steam/ledger.json").catch(() => ({}));
  if (!led) return { playing: [], h30: {}, games: {} };
  return { at: led.at, games: led.games || {}, h30: led.h30 || {}, playing: led.playing || [] };
}

// Per-game details from the game picker (level, text volume, pace, OCR fit…), keyed by Steam app id.
export async function loadGameMeta() {
  const { data: d } = await data.read("static/games/meta.json").catch(() => ({}));
  return d?.games || {};
}

export async function loadJournal() {
  const { data: j } = await data.read("snapshots/notion/journal.json").catch(() => ({}));
  return (j?.entries || []).slice().sort((a, b) => (b.date || "").localeCompare(a.date || ""));
}

export async function loadHiroicho() {
  const { data: d } = await data.read("snapshots/notion/hiroicho.json").catch(() => ({}));
  return d?.cards || [];
}

export async function loadGrammar() {
  const { data: d } = await data.read("snapshots/bunkei/points.json").catch(() => ({}));
  return d?.points || [];
}

export async function loadShelf() {
  const { data: d } = await data.read("snapshots/shelf/items.json").catch(() => ({}));
  const items = d?.items || [];
  const picks = items.filter(i => i.rec && i.status === "next").sort((a, b) =>
    (a.rec.slot || "").localeCompare(b.rec.slot || "") || (a.rec.rank || 9) - (b.rec.rank || 9));
  return { items, picks, at: d?.at };
}
