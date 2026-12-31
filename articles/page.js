import { h, $, clear, topbar, setSync, ago, toast, local, setLocal } from "../lib/core.js";
import * as data from "../lib/data.js";
import { loadArticles, articlesDue, fetchNewArticles, loadArticleMonths, loadArticleMonth, loadReaderIndex, loadReaderCopy } from "../lib/sources.js";
import { taskMenu, holdFor } from "../lib/tasks.js";
import { ja, narrowed, active, facets, pick as drawFrom } from "./filters.js";

topbar("articles");

// What narrows the list (filters.js). It is not kept between visits: the page opens on today's five,
// and a filter left on from last time would hide them.
const NONE = { filter: "all", q: "", award: false, type: "", topic: "" };
const state = { ...NONE };
let feed = { records: [] };
// The history beyond this month and last: the months on hand, and the ones opened so far.
let months = [];
const older = new Map();      // month -> records
const nextMonth = () => months.find(m => !(feed.months || []).includes(m.month) && !older.has(m.month));
const everything = () => {
  const seen = new Set(feed.records.map(r => r.id));
  const rest = [...older.values()].flat().filter(r => !seen.has(r.id));
  return rest.length ? [...feed.records, ...rest].sort((a, b) => (b.added || "").localeCompare(a.added || "")) : feed.records;
};
const PENDING = "jphub.readPending";

// Read marks sent but not yet confirmed. They show at once and clear when the feed agrees.
function withPending(records) {
  const p = local(PENDING, {});
  let changed = false;
  const out = records.map(r => {
    if (!(r.id in p)) return r;
    if (!!r.read === p[r.id]) { delete p[r.id]; changed = true; return r; }
    return { ...r, read: p[r.id], pending: true };
  });
  if (changed) setLocal(PENDING, p);
  return out;
}

async function setRead(rec, value) {
  const p = local(PENDING, {});
  p[rec.id] = value;
  setLocal(PENDING, p);
  render();
  const id = "o_" + new Date().toISOString().replace(/[-:.]/g, "").slice(0, 15) + "_" + Math.random().toString(36).slice(2, 6);
  try {
    await data.create(`outbox/pending/${id}.json`, { id, at: new Date().toISOString(), app: "articles", target: "articles",
      match: { id: rec.id }, set: { Read: value } });
    if (data.mode === "dev") await data.runJob("outbox");
  } catch (e) {
    delete p[rec.id];
    setLocal(PENDING, p);
    toast("送信できませんでした。オンラインになったらもう一度。");
  }
  await load();
}

// Inside Gyokan (its 記事 tab shows this page in a frame named gyokan-tab), an article that has a reading copy
// opens in Gyokan's own reader: this page reads the copy with its own sign-in and hands the text to the app
// around it, which is on the same origin. The link to the original page is always on the card as well.
const inGyokan = window.name === "gyokan-tab" && window.parent !== window;
let copies = { byRec: new Map(), byUrl: new Map() };
const copyOf = a => inGyokan ? copies.byRec.get(a.id) || copies.byUrl.get(a.url) || null : null;
let handing = false;
async function readInGyokan(a, entry) {
  if (handing) return;
  handing = true;
  toast("記事を開いています…", 8000);
  try {
    const doc = await loadReaderCopy(entry);
    if (!doc) throw new Error("the copy is not there");
    window.parent.postMessage({ type: "jphub:read", v: 1, article: { id: entry.id, url: a.url, title: a.jp || doc.title || "",
      source: a.source || doc.source || "", author: a.author || doc.author || "", date: (a.added || "").slice(0, 10),
      partial: !!doc.partial, html: doc.html, images: doc.images } }, location.origin);
    document.querySelector(".toast")?.remove();
  } catch (e) {
    console.error(e);
    toast("本文を読み込めませんでした。「Safariで開く」から読めます。", 5000);
  }
  handing = false;
}

// What the task app is given for an article (see lib/tasks.js).
const taskOf = a => ({ kind: "article", title: a.jp || a.en || a.url, url: a.url, ref: { id: a.id, source: a.source || "" } });

function card(a) {
  const vocab = String(a.vocab || "").split("\n").map(s => s.trim()).filter(Boolean);
  const copy = copyOf(a);
  // Articles sorted since 2026-12 show their kind of writing and subject; the ones not sorted yet keep the older category.
  const kinds = (a.type ? [a.type, a.topic] : [a.category]).filter(Boolean);
  return h("article", { class: "art" + (a.read ? " read" : "") + (a.award ? " awarded" : "") },
    holdFor(h("h3", {}, h("a", { href: a.url, target: "_blank", rel: "noopener", text: a.jp,
      onclick: copy ? e => { e.preventDefault(); readInGyokan(a, copy); } : null })), taskOf(a)),
    a.en ? h("span", { class: "en", text: a.en }) : null,
    h("div", { class: "meta" }, a.award ? h("span", { class: "tag jp award", text: "★ 受賞" }) : null,
      a.source ? h("span", { class: "tag jp", text: a.source }) : null,
      kinds.map(k => h("span", { class: "tag jp", text: ja(k) })),
      a.difficulty ? h("span", { class: "tag", text: a.difficulty }) : null,
      a.length ? h("span", { class: "tag", text: a.length }) : null),
    a.hook ? h("p", { class: "hook", text: a.hook }) : null,
    a.award && a.award_note ? h("p", { class: "awardnote" }, h("span", { class: "star", "aria-hidden": "true", text: "★" }), a.award_note) : null,
    vocab.length ? h("details", {}, h("summary", { text: `単語 ${vocab.length}` }), h("ul", { class: "vocab" }, vocab.map(v => h("li", { text: v })))) : null,
    h("div", { class: "foot2" },
      copy ? h("button", { class: "btn primary", type: "button", text: "行間で読む", onclick: () => readInGyokan(a, copy) }) : null,
      h("a", { class: "btn", href: a.url, target: "_blank", rel: "noopener", text: inGyokan ? "Safariで開く ↗" : "読む ↗" }),
      h("button", { class: "btn", type: "button", text: "＋ タスク", onclick: e => { const r = e.currentTarget.getBoundingClientRect(); taskMenu(r.left, r.bottom + 6, taskOf(a)); } }),
      !data.canWrite ? (a.read ? h("span", { class: "tag jp", text: "既読" }) : null)
        : h("button", { class: "btn" + (a.read || copy ? "" : " primary"), type: "button", text: a.read ? (a.pending ? "既読（同期中）" : "未読に戻す") : "既読にする",
          onclick: () => setRead(a, !a.read) })));
}

// ランダムに一本: draws one article from the whole history and shows its card first on the page, to read about it before
// opening it. The draw picks a month by how many articles it holds, then one article in it, and reads only that month's file.
// Pressing again draws another.
// With a search or any filter on (未読 too), the draw is from exactly the articles that match, in the whole history:
// every month is opened first, as a search does, and the list below is then the set drawn from.
const drawn = new Map();      // month -> records read only for a draw; they are not added to the list below
let lucky = null;             // the article drawn last: its card is shown first
let luckyWithin = false;      // it was drawn from a narrowed list
let drawing = false;
const monthOfRec = r => (r.added || "").slice(0, 7);
const hasLink = r => /^https?:\/\//i.test(r.url || "");
async function recordsOf(month, fresh) {
  if (older.has(month)) return older.get(month);
  if ((feed.months || []).includes(month)) return feed.records.filter(r => monthOfRec(r) === month);
  if (fresh || !drawn.has(month)) drawn.set(month, await loadArticleMonth(month));
  return drawn.get(month);
}
async function drawLucky() {
  if (drawing) return;
  drawing = true;
  const btn = $("#lucky");
  btn.disabled = true;
  const within = active(state);
  let pick = null, failed = false;
  try {
    if (within) {
      if (await openAll()) pick = drawFrom(facets(withPending(everything()), state).shown.filter(hasLink), lucky);
      else failed = true;
    }
    // Every month on record; before the list of months has arrived, the months already on the page.
    const pool = (months.length ? months : (feed.months || []).map(month => ({ month, count: feed.records.filter(r => monthOfRec(r) === month).length })))
      .filter(m => m.count > 0);
    for (let tries = 0; !within && tries < 6 && !pick && pool.length; tries++) {
      let n = Math.random() * pool.reduce((s, m) => s + m.count, 0);
      const m = pool.find(x => (n -= x.count) < 0) || pool[pool.length - 1];
      const list = (await recordsOf(m.month)).filter(r => hasLink(r) && r.id !== lucky?.id);
      if (list.length) pick = list[Math.floor(Math.random() * list.length)];
    }
  } catch (e) {
    console.error(e);
    failed = true;
  }
  drawing = false;
  btn.disabled = false;
  if (!pick) return toast(failed ? "読み込めませんでした。少ししてからもう一度。" : within ? "条件に合う記事がありません。" : "記事がまだありません。");
  lucky = pick;
  luckyWithin = within;
  render();
  $("#top").scrollIntoView({ block: "start" });
}
$("#lucky").addEventListener("click", drawLucky);

async function openMonth(month) {
  older.set(month, await loadArticleMonth(month));
}
let opening = null;           // the read under way; a second caller waits for the same one
function openMore(all) {
  if (opening) return opening;
  opening = Promise.resolve().then(async () => {
    try {
      do { const m = nextMonth(); if (!m) break; await openMonth(m.month); } while (all);
    } catch (e) {
      console.error(e);
      toast("読み込めませんでした。少ししてからもう一度。");
    }
    opening = null;
    render();
  });
  render();
  return opening;
}
// Every month on the page. False when some could not be read (openMore has said so).
async function openAll() {
  for (let had = -1; nextMonth() && older.size !== had;) { had = older.size; await openMore(true); }
  return !nextMonth();
}

function moreButton() {
  const m = nextMonth();
  if (!m) return null;
  const [y, mo] = m.month.split("-").map(Number);
  return h("div", { class: "more" },
    h("button", { class: "btn", type: "button", disabled: opening ? "" : null, text: opening ? "読み込み中…" : `${y}年${mo}月の記事（${m.count}本）`, onclick: () => openMore(false) }),
    h("button", { class: "btn", type: "button", disabled: opening ? "" : null, text: "すべての月を開く", onclick: () => openMore(true) }));
}

// A filter was changed. The ones that look through the whole history open every month first, as a search does.
const wide = () => narrowed(state) || !!state.q.trim();
function set(change) {
  Object.assign(state, change);
  if (wide() && nextMonth()) openMore(true); else render();
}
const chip = (label, n, on, change) => h("button", { class: "chip", type: "button", "aria-pressed": String(on), onclick: () => set(change) },
  label, h("span", { class: "n", text: n }));
// A picker's choices are made again only when a label or a count has changed, so an open list is left alone.
function fillPicker(el, label, facet, value) {
  const opts = [["", `${label} すべて`, facet.all], ...facet.options.map(o => [o.value, ja(o.value), o.n])];
  const made = JSON.stringify(opts);
  if (el.dataset.made !== made) {
    el.dataset.made = made;
    clear(el).append(...opts.map(([v, text, n]) => h("option", { value: v, text: `${text}（${n}）` })));
  }
  el.value = value;
  el.classList.toggle("on", !!value);
}
$("#ftype").addEventListener("change", e => set({ type: e.target.value }));
$("#ftopic").addEventListener("change", e => set({ topic: e.target.value }));
$("#reset").addEventListener("click", () => { $("#q").value = ""; set(NONE); });

function render() {
  const all = withPending(everything());
  const f = facets(all, state), shown = f.shown;
  clear($("#filters")).append(
    chip("すべて", f.all, state.filter === "all", { filter: "all" }),
    chip("未読", f.unread, state.filter === "unread", { filter: "unread" }),
    chip("★ 受賞", f.award, state.award, { award: !state.award }));
  fillPicker($("#ftype"), "種類", f.type, state.type);
  fillPicker($("#ftopic"), "話題", f.topic, state.topic);
  $("#reset").hidden = !active(state);
  $("#lucky").textContent = active(state) ? "この中からランダムに一本" : "ランダムに一本";
  $("#count").textContent = feed.at ? `取得 ${ago(feed.at)}` : "";
  const days = clear($("#days"));
  if (lucky) {
    days.append(h("section", { class: "luckyone" },
      h("div", { class: "luckyh" }, h("h2", { class: "dayh", text: luckyWithin ? "ランダムの一本（絞り込みの中から）" : "ランダムの一本" }),
        h("button", { class: "linkish", type: "button", text: "閉じる", onclick: () => { lucky = null; render(); } })),
      h("div", { class: "arts" }, card(all.find(r => r.id === lucky.id) || withPending([lucky])[0]))));
  }
  if (!shown.length) days.append(h("p", { class: "empty", text: opening && wide() ? "読み込み中…" : state.q.trim() ? "見つかりませんでした。"
    : narrowed(state) ? "条件に合う記事はありません。" : f.all ? "未読はありません。" : "記事がまだありません。" }));
  const byDay = new Map();
  for (const r of shown) { const d = (r.added || "").slice(0, 10); if (!byDay.has(d)) byDay.set(d, []); byDay.get(d).push(r); }
  for (const [d, list] of byDay) {
    const date = new Date(d + "T12:00:00");
    const label = isNaN(date) ? d : `${date.getMonth() + 1}月${date.getDate()}日（${"日月火水木金土"[date.getDay()]}）`;
    days.append(h("section", {}, h("h2", { class: "dayh", text: `${label} · ${list.filter(r => r.read).length}/${list.length} 既読` }),
      h("div", { class: "arts" }, list.map(card))));
  }
  const more = moreButton();
  if (more) days.append(more);
}

// Searching looks through the whole history, so it opens every month first.
let searchTimer = 0;
$("#q").addEventListener("input", e => {
  state.q = e.target.value;
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => set({}), 250);
});

function showSync() {
  if (checking) return setSync("busy", "新しい記事を確認中…（1分ほど）");
  setSync(data.mode === "none" || feed.stale ? "bad" : "ok", data.modeLabel, () => check(true));
}
async function load() {
  if (!checking) setSync("busy", "読み込み中…");
  try {
    feed = await loadArticles();
    months = await loadArticleMonths().catch(() => months);
    if (inGyokan) copies = await loadReaderIndex().catch(() => copies);
    // Months already opened are read again, so a read mark shows there too.
    await Promise.all([...older.keys()].map(m => openMonth(m).catch(() => null)));
    // The article drawn at random is read again too, wherever its month is kept, so a read mark shows on its card.
    if (lucky) lucky = (await recordsOf(monthOfRec(lucky), true).catch(() => [])).find(r => r.id === lucky.id) || lucky;
    // A filter chosen before the list of months arrived still gets the whole history.
    if (wide() && nextMonth()) openMore(true); else render();
    showSync();
  } catch (e) {
    console.error(e);
    setSync("bad", "読み込めませんでした", load);
  }
}

// Fetch the newest batch from the Reading Feed: the 更新 button, and on opening when today's five are missing.
let checking = false;
async function check(manual) {
  if (checking) return;
  if (!data.canWrite) return load();
  checking = true;
  showSync();
  let next = null, failed = false;
  try { next = await fetchNewArticles(feed); } catch (e) { console.error(e); failed = true; }
  checking = false;
  if (next) { feed = next; render(); toast("新しい記事が届きました"); }
  else if (failed) toast("確認できませんでした。少ししてからもう一度。");
  else if (manual) toast("新しい記事はまだありません");
  showSync();
}

load().then(() => { if (articlesDue(feed)) check(false); });
