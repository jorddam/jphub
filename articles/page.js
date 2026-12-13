import { h, $, clear, topbar, setSync, ago, toast, local, setLocal } from "../lib/core.js";
import * as data from "../lib/data.js";
import { loadArticles, articlesDue, fetchNewArticles, loadArticleMonths, loadArticleMonth } from "../lib/sources.js";

topbar("articles");

const state = { filter: "all", q: "" };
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
const matches = (r, q) => [r.jp, r.en, r.source, r.author, r.hook, r.summary].some(v => String(v || "").toLowerCase().includes(q));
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

// タスクに追加: put an article on the task app's list (段取り Dandori, another page of this same site) for today or tomorrow.
// The task app takes what is left under "dandori.inbox" in this site's storage. Nothing else is shared with it.
function taskAdd(a, plus) {
  const d = new Date(); d.setDate(d.getDate() + plus);
  const date = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  try {
    const list = JSON.parse(localStorage.getItem("dandori.inbox") || "[]");
    list.push({ kind: "article", title: a.jp || a.en || a.url, date, url: a.url, ref: { id: a.id, source: a.source || "" } });
    localStorage.setItem("dandori.inbox", JSON.stringify(list));
    toast(plus ? "明日のタスクに追加しました" : "今日のタスクに追加しました");
  } catch { toast("タスクに追加できませんでした"); }
}
function taskMenu(x, y, a) {
  document.querySelector(".taskmenu")?.remove();
  const close = () => { menu.remove(); removeEventListener("pointerdown", away, true); removeEventListener("scroll", close, true); };
  const away = e => { if (!menu.contains(e.target)) close(); };
  const menu = h("div", { class: "taskmenu", role: "menu" },
    h("button", { type: "button", role: "menuitem", text: "今日のタスクに追加", onclick: () => { close(); taskAdd(a, 0); } }),
    h("button", { type: "button", role: "menuitem", text: "明日のタスクに追加", onclick: () => { close(); taskAdd(a, 1); } }));
  document.body.append(menu);
  menu.style.left = Math.max(8, Math.min(x, innerWidth - menu.offsetWidth - 8)) + "px";
  menu.style.top = Math.max(8, Math.min(y, innerHeight - menu.offsetHeight - 8)) + "px";
  setTimeout(() => { addEventListener("pointerdown", away, true); addEventListener("scroll", close, true); }, 0);
}
// Holding the title for half a second (or right-clicking it) opens the same menu as the ＋ タスク button. A hold never also opens the article.
function holdFor(el, a) {
  let timer = 0, held = false, x0 = 0, y0 = 0;
  const stop = () => clearTimeout(timer);
  el.addEventListener("pointerdown", e => { if (e.button) return; held = false; x0 = e.clientX; y0 = e.clientY; stop(); timer = setTimeout(() => { held = true; taskMenu(x0, y0, a); }, 500); });
  el.addEventListener("pointermove", e => { if (Math.abs(e.clientX - x0) > 10 || Math.abs(e.clientY - y0) > 10) stop(); });
  for (const ev of ["pointerup", "pointercancel", "pointerleave"]) el.addEventListener(ev, stop);
  el.addEventListener("contextmenu", e => { e.preventDefault(); stop(); if (!held) taskMenu(e.clientX, e.clientY, a); });
  el.addEventListener("click", e => { if (held) { held = false; e.preventDefault(); e.stopImmediatePropagation(); } }, true);
  return el;
}

function card(a) {
  const vocab = String(a.vocab || "").split("\n").map(s => s.trim()).filter(Boolean);
  return h("article", { class: "art" + (a.read ? " read" : "") },
    holdFor(h("h3", {}, h("a", { href: a.url, target: "_blank", rel: "noopener", text: a.jp })), a),
    a.en ? h("span", { class: "en", text: a.en }) : null,
    h("div", { class: "meta" }, a.source ? h("span", { class: "tag jp", text: a.source }) : null,
      a.category ? h("span", { class: "tag jp", text: a.category.split(" / ")[0] }) : null,
      a.difficulty ? h("span", { class: "tag", text: a.difficulty }) : null,
      a.length ? h("span", { class: "tag", text: a.length }) : null),
    a.hook ? h("p", { class: "hook", text: a.hook }) : null,
    vocab.length ? h("details", {}, h("summary", { text: `単語 ${vocab.length}` }), h("ul", { class: "vocab" }, vocab.map(v => h("li", { text: v })))) : null,
    h("div", { class: "foot2" },
      h("a", { class: "btn", href: a.url, target: "_blank", rel: "noopener", text: "読む ↗" }),
      h("button", { class: "btn", type: "button", text: "＋ タスク", onclick: e => { const r = e.currentTarget.getBoundingClientRect(); taskMenu(r.left, r.bottom + 6, a); } }),
      !data.canWrite ? (a.read ? h("span", { class: "tag jp", text: "既読" }) : null)
        : h("button", { class: "btn" + (a.read ? "" : " primary"), type: "button", text: a.read ? (a.pending ? "既読（同期中）" : "未読に戻す") : "既読にする",
          onclick: () => setRead(a, !a.read) })));
}

// ランダムに一本: draws one article from the whole history and shows its card first on the page, to read about it before
// opening it. The draw picks a month by how many articles it holds, then one article in it, and reads only that month's file.
// Pressing again draws another.
const drawn = new Map();      // month -> records read only for a draw; they are not added to the list below
let lucky = null;             // the article drawn last: its card is shown first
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
  let pick = null, failed = false;
  try {
    // Every month on record; before the list of months has arrived, the months already on the page.
    const pool = (months.length ? months : (feed.months || []).map(month => ({ month, count: feed.records.filter(r => monthOfRec(r) === month).length })))
      .filter(m => m.count > 0);
    for (let tries = 0; tries < 6 && !pick && pool.length; tries++) {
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
  if (!pick) return toast(failed ? "読み込めませんでした。少ししてからもう一度。" : "記事がまだありません。");
  lucky = pick;
  render();
  $("#top").scrollIntoView({ block: "start" });
}
$("#lucky").addEventListener("click", drawLucky);

async function openMonth(month) {
  older.set(month, await loadArticleMonth(month));
}
let opening = false;
async function openMore(all) {
  if (opening) return;
  opening = true;
  render();
  try {
    do { const m = nextMonth(); if (!m) break; await openMonth(m.month); } while (all);
  } catch (e) {
    console.error(e);
    toast("読み込めませんでした。少ししてからもう一度。");
  }
  opening = false;
  render();
}

function moreButton() {
  const m = nextMonth();
  if (!m) return null;
  const [y, mo] = m.month.split("-").map(Number);
  return h("div", { class: "more" },
    h("button", { class: "btn", type: "button", disabled: opening ? "" : null, text: opening ? "読み込み中…" : `${y}年${mo}月の記事（${m.count}本）`, onclick: () => openMore(false) }),
    h("button", { class: "btn", type: "button", disabled: opening ? "" : null, text: "すべての月を開く", onclick: () => openMore(true) }));
}

function render() {
  const q = state.q.trim().toLowerCase();
  const all = withPending(everything());
  const records = q ? all.filter(r => matches(r, q)) : all;
  const unread = records.filter(r => !r.read).length;
  clear($("#filters")).append(...[["all", "すべて", records.length], ["unread", "未読", unread]].map(([id, ja, n]) =>
    h("button", { class: "chip", type: "button", "aria-pressed": String(state.filter === id), onclick: () => { state.filter = id; render(); } },
      ja, h("span", { class: "n", text: n }))));
  const shown = records.filter(r => state.filter === "all" || !r.read);
  $("#count").textContent = feed.at ? `取得 ${ago(feed.at)}` : "";
  const days = clear($("#days"));
  if (lucky) {
    days.append(h("section", { class: "luckyone" },
      h("div", { class: "luckyh" }, h("h2", { class: "dayh", text: "ランダムの一本" }),
        h("button", { class: "linkish", type: "button", text: "閉じる", onclick: () => { lucky = null; render(); } })),
      h("div", { class: "arts" }, card(all.find(r => r.id === lucky.id) || withPending([lucky])[0]))));
  }
  if (!shown.length) days.append(h("p", { class: "empty", text: q ? "見つかりませんでした。" : records.length ? "未読はありません。" : "記事がまだありません。" }));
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
  searchTimer = setTimeout(() => { if (state.q.trim() && nextMonth()) openMore(true); else render(); }, 250);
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
    // Months already opened are read again, so a read mark shows there too.
    await Promise.all([...older.keys()].map(m => openMonth(m).catch(() => null)));
    // The article drawn at random is read again too, wherever its month is kept, so a read mark shows on its card.
    if (lucky) lucky = (await recordsOf(monthOfRec(lucky), true).catch(() => [])).find(r => r.id === lucky.id) || lucky;
    render();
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
