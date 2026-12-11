import { h, $, clear, icon, topbar, setSync, ago, dayKey, SHIFT, local, setLocal, toast } from "./lib/core.js";
import * as data from "./lib/data.js";
import { TYPES, loadLibrary, inUse, statusLabel } from "./lib/library.js";
import { loadArticles, articlesDue, fetchNewArticles, loadSteam } from "./lib/sources.js";
import { loadNotes } from "./lib/notes.js";
import { LINES, DEPOT, STATIONS, LAUNCH } from "./lib/stations.js";
import { ICONS } from "./lib/icons.js";

topbar("home", "./");

// ---------- いま: everything in use, drawn from each app's own data ----------
function row({ href, title, sub, side, pct, color }) {
  return h("li", {}, h("a", { class: "rowi", href },
    h("span", { class: "t", text: title }),
    side ? h("span", { class: "side" }, side) : null,
    sub ? h("span", { class: "sub", text: sub }) : null,
    pct != null ? h("span", { class: "bar", style: color ? { "--c": `var(${color})` } : null }, h("i", { style: { width: Math.round(pct) + "%" } })) : null));
}
function panel(mark, title, color, moreHref, moreText, rows, emptyText) {
  return h("section", { class: "panel", style: { "--c": `var(${color})` } },
    h("header", {}, h("span", { class: "lmark", text: mark }), h("h2", { text: title }),
      moreHref ? h("a", { class: "more", href: moreHref, text: moreText }) : null),
    rows.length ? h("ul", { class: "rows" }, rows) : h("p", { class: "empty", text: emptyText }));
}
const join = (...parts) => parts.filter(Boolean).join(" · ");
const pctOf = s => { const m = /^(\d+)%$/.exec(s || ""); return m ? +m[1] : null; };

function workRow(w, steam) {
  const href = `library/?t=${w.type.id}&w=${encodeURIComponent(w.id)}`;
  if (w.type.id === "manga") {
    const pct = pctOf(w.progress);
    return row({ href, title: w.title, sub: join(w.creator, w.level, pct != null ? `BookWalker ${pct}%` : null),
      side: w.vol ? ["巻 ", h("b", { text: w.vol }), w.volsTotal > 1 ? ` / ${w.volsTotal}` : ""] : null, pct, color: w.type.c });
  }
  if (w.type.id === "games") {
    const hrs = steam.h30[w.appid];
    return row({ href, title: w.title, sub: join(w.tier ? `Tier ${w.tier}` : null, w.platform || "Steam", w.pendingId ? "同期中" : null),
      side: hrs ? [h("b", { text: String(hrs) }), " 時間 / 30日"] : null });
  }
  return row({ href, title: w.title, sub: join(w.creator, w.level || w.site, w.pendingId ? "同期中" : null) });
}

function renderNow(lib, steam) {
  const box = clear($("#now"));
  if (lib.empty) {
    box.append(h("p", { class: "empty" }, "ライブラリのデータがまだありません。", h("a", { href: "settings/", text: "設定" }), "で接続してください。"));
    return;
  }
  const using = inUse(lib.works);
  for (const type of TYPES) {
    let rows = using.filter(w => w.type === type).map(w => workRow(w, steam));
    if (type.id === "games") {
      // Games Steam says you're playing that the sheet doesn't mark yet.
      const marked = new Set(using.filter(w => w.appid).map(w => w.appid));
      for (const appid of steam.playing) {
        if (marked.has(appid)) continue;
        const g = steam.games[appid];
        rows.push(row({ href: `library/?t=games&q=${encodeURIComponent(g.name)}`, title: g.name, sub: "Steamの記録から",
          side: [h("b", { text: String(steam.h30[appid]) }), " 時間 / 30日"] }));
      }
    }
    if (!rows.length) continue;
    box.append(panel(type.ja[0], `${type.ja} · ${rows.length}`, type.c, `library/?t=${type.id}`, "すべて →", rows));
  }
  if (!box.children.length) box.append(h("p", { class: "empty", text: "いま進行中のものはありません。" }));
}

function renderToday(articles, notes, checking) {
  const box = clear($("#today"));
  const read = articles.today.filter(a => a.read).length;
  // When today's five haven't arrived, say which day's these are instead of calling them today's.
  const day = new Date(articles.today[0]?.added || NaN);
  const name = articles.fresh || isNaN(day) ? "今日の5本" : `${day.getMonth() + 1}月${day.getDate()}日の5本`;
  box.append(panel("記", `${name} · ${read}/${articles.today.length} 既読${checking ? " · 新着を確認中…" : ""}`, "--m", "articles/", "読む →",
    articles.today.map(a => row({ href: "articles/", title: a.jp, sub: join(a.source, a.difficulty, a.length, a.read ? "既読" : null) })),
    "今日の記事はまだ届いていません。"));

  box.append(panel("ノ", "ノート", "--n", "notebook/", "開く →",
    notes.slice(0, 4).map(n => row({ href: `notebook/?n=${encodeURIComponent(n.id)}`, title: clip(n.head || "メモ", 40),
      sub: join(n.src, n.work && n.work !== n.head ? n.work : null, clip(n.gloss, 60)) })),
    "まだメモがありません。"));
}
const clip = (t, n) => { t = String(t || "").replace(/\s+/g, " ").trim(); return t.length > n ? t.slice(0, n) + "…" : t; };

// ---------- route map: stops, pins, last-opened times, departure board ----------
const isWindows = /Windows/i.test(navigator.userAgent || "");
const byId = new Map(STATIONS.map(s => [s.id, s]));
let pins = local("jphub.pins", []).filter(id => byId.has(id));
let opened = local("jphub.opened", {});
let editing = false;                  // ピンを編集: a press on a stop pins it instead of opening it

const hrefFor = s => s.kind === "pc" ? (isWindows ? LAUNCH + encodeURIComponent(s.launch) : null) : s.url;
const external = s => s.kind !== "hub";
const openedToday = id => !!opened[id] && dayKey(opened[id]) === dayKey();
const daysSince = id => opened[id] ? Math.floor((Date.now() - opened[id]) / 86400000) : Infinity;
const colorOf = s => ({ "--c": `var(--${s.line.toLowerCase()})` });
const onMap = s => !s.hidden && !s.in && s.line !== DEPOT;      // drawn as a stop on its line
const visited = s => s.group ? s.group.some(openedToday) : openedToday(s.id);
const roundel = s => h("span", { class: "rd" + (visited(s) ? " on" : "") }, icon(ICONS[s.id] || ICONS.library));
const PIN = '<path class="head" d="M9 3h6l-1 6 3 3v2H7v-2l3-3z"/><path d="M12 14v7"/>';
const pinMark = () => h("span", { class: "pm", "aria-hidden": "true" }, icon(PIN));
const meta = s => join(s.skill, s.level, s.note, s.kind === "pc" ? (isWindows ? "PC" : "Windowsで起動") : null);

// The one way a station becomes a link, on the map and in the drawers. While pins are being edited
// the same element is a toggle button.
function link(s, cls, kids) {
  const href = hrefFor(s);
  if (!href) return h("span", { class: cls + " off", title: join(s.en, "Windowsで起動できます") }, kids);
  const on = pins.includes(s.id);
  return h("a", { class: cls + (on ? " pinned" : "") + (openedToday(s.id) ? " on" : ""), href, "data-id": s.id, title: join(s.en, s.blurb),
    target: external(s) ? "_blank" : null, rel: external(s) ? "noopener" : null,
    role: editing ? "button" : null, "aria-pressed": editing ? String(on) : null }, kids);
}
const nameOf = s => h("span", { class: "nm" }, s.name, external(s) && hrefFor(s) ? h("span", { class: "ext", "aria-hidden": "true", text: "↗" }) : null, pinMark());

function stop(s) {
  if (s.group) {
    return h("li", { class: "stop grp", style: colorOf(s), title: join(s.en, s.blurb) },
      h("span", { class: "sl" }, roundel(s), h("span", { class: "nm", text: s.name }), h("span", { class: "mt", text: meta(s) })),
      h("ul", { class: "branch" }, s.group.map(id => byId.get(id)).filter(Boolean)
        .map(c => h("li", {}, link(c, "br", [h("span", { text: c.short || c.name }), pinMark()])))));
  }
  return h("li", { class: "stop", style: colorOf(s) },
    link(s, "sl", [roundel(s), nameOf(s), h("span", { class: "mt", text: meta(s) })]));
}
function line(mark, title, sub, color, list, cls) {
  return h("section", { class: "ln" + (cls ? " " + cls : ""), style: { "--lc": color } },
    h("header", { class: "lnh" }, h("span", { class: "lmark", text: mark }),
      h("div", {}, h("h3", { text: title }), sub ? h("p", { text: sub }) : null)),
    h("ol", { class: "stops" }, list.map(stop)));
}
function drawer(el, mark, title, sub, list) {
  el.hidden = !list.length;
  clear(el).append(
    h("summary", {}, h("span", { class: "lmark", text: mark }),
      h("span", { class: "dt" }, h("b", { text: title }), h("span", { text: sub })), h("span", { class: "chev", "aria-hidden": "true" })),
    h("ul", { class: "shelf" }, list.map(s => h("li", { style: colorOf(s) },
      link(s, "sh", [roundel(s), nameOf(s), h("span", { class: "mt", text: s.en })])))));
}

function departures() {
  const now = new Date(), hour = now.getHours();
  const out = [];
  const add = (id, why) => {
    const s = byId.get(id);
    if (!s || s.hidden || !hrefFor(s) || openedToday(id) || out.some(o => o.s === s)) return;
    out.push({ s, why });
  };
  add("articles", "今日の5本が届いています");
  if (hour >= 19 || hour < 4) add("yobanashi", "夜の屋上が開いています");
  if (daysSince("casefiles") >= 7) add("casefiles", "今週のケースファイル");
  // Then whatever has waited longest. A group offers one of its stations: the one opened last.
  const current = g => g.group.map(id => byId.get(id)).filter(Boolean).sort((a, b) => (opened[b.id] || 0) - (opened[a.id] || 0))[0];
  STATIONS.filter(s => onMap(s) && s.line !== "H").map(s => s.group ? current(s) : s).filter(Boolean)
    .map((s, i) => ({ s, i, t: opened[s.id] || 0 })).sort((a, b) => a.t - b.t || a.i - b.i)
    .forEach(({ s }) => {
      const d = daysSince(s.id);
      if (d === Infinity) add(s.id, "まだ乗っていません"); else if (d >= 3) add(s.id, `${d}日ぶり`);
    });
  return out.slice(0, 3);
}
function renderBoard() {
  const now = new Date();
  $("#clock").textContent = `${"日月火水木金土"[now.getDay()]}曜 ${String(now.getHours()).padStart(2, "0")}:${String(now.getMinutes()).padStart(2, "0")}`;
  const deps = departures();
  clear($("#blist")).append(...deps.map((d, i) => h("li", {}, h("a", { class: "dep", style: colorOf(d.s), href: hrefFor(d.s), "data-id": d.s.id,
    target: external(d.s) ? "_blank" : null, rel: external(d.s) ? "noopener" : null },
    h("span", { class: "ord", text: ["先発", "次発", "次々発"][i] }), h("span", { class: "rd" }, icon(ICONS[d.s.id] || ICONS.library)),
    h("span", { class: "txt" }, h("span", { class: "nm", text: d.s.name }), h("span", { class: "why", text: d.why })),
    h("span", { class: "go", text: external(d.s) ? "開く ↗" : "開く →" })))));
  $("#blist").hidden = !deps.length;
  $("#bempty").hidden = !!deps.length;
}
function renderStations() {
  $("#mapwrap").classList.toggle("editing", editing);
  $("#pinhint").hidden = !editing;
  const btn = $("#pinedit");
  btn.textContent = editing ? "完了" : "ピンを編集";
  btn.setAttribute("aria-pressed", String(editing));

  const map = clear($("#map"));
  const lists = LINES.map(L => STATIONS.filter(s => s.line === L.id && onMap(s)));
  // Every line shares one set of columns, so stops sit under each other: three wide, four when a line needs it.
  map.style.setProperty("--cols", String(Math.min(4, Math.max(3, pins.length, ...lists.map(l => l.length)))));
  if (pins.length) map.append(line("★", "ピン留め", null, "var(--ink)", pins.map(id => byId.get(id)), "pins"));
  for (const [i, L] of LINES.entries()) {
    const list = lists[i];
    if (!list.length) continue;
    const done = list.filter(visited).length;
    map.append(line(L.id, L.ja, L.sub + (L.id === "M" ? ` · 今日 ${done}/${list.length}` : ""), `var(--${L.id.toLowerCase()})`, list));
  }
  const depot = STATIONS.filter(s => s.line === DEPOT && !s.hidden);
  const resting = STATIONS.filter(s => s.hidden);
  drawer($("#depot"), "S", "書庫", `資料とリスト · ${depot.length}件`, depot);
  drawer($("#resting"), "休", "休止中", `いまは使っていない駅 · ${resting.length}件`, resting);
  renderBoard();
}

// Pins and last-opened times follow you across devices through state/hub.json.
let saveTimer = 0;
function saveState() {
  setLocal("jphub.pins", pins);
  setLocal("jphub.opened", opened);
  clearTimeout(saveTimer);
  if (!data.canWrite) return;          // a read-only device keeps its own pins and saves them nowhere else
  saveTimer = setTimeout(() => data.update("state/hub.json", remote => mergeState(remote, true)).catch(() => {}), 1500);
}
function mergeState(remote, mineWins) {
  const r = remote || {};
  const merged = { ...(r.opened || {}) };
  for (const [id, t] of Object.entries(opened)) merged[id] = Math.max(merged[id] || 0, t);
  return { pins: mineWins ? pins : (r.pins || pins), opened: merged, updatedAt: Date.now() };
}
document.addEventListener("click", e => {
  if (e.target.closest("#pinedit")) {
    editing = !editing;
    renderStations();
    return;
  }
  const a = e.target.closest("a[data-id]");
  if (!a) return;
  const id = a.dataset.id;
  if (editing && a.closest("#mapwrap")) {
    e.preventDefault();
    pins = pins.includes(id) ? pins.filter(x => x !== id) : [...pins, id];
    saveState();
    renderStations();
    $(`#mapwrap a[data-id="${CSS.escape(id)}"]`)?.focus();
    return;
  }
  setTimeout(() => { opened = { ...opened, [id]: Date.now() }; saveState(); renderStations(); }, 0);
});

// ---------- load ----------
async function load() {
  setSync("busy", "読み込み中…");
  try {
    const [lib, steam, articles, notebook, hub] = await Promise.all([
      loadLibrary(), loadSteam(), loadArticles(), loadNotes().catch(() => ({ notes: [] })),
      data.read("state/hub.json").catch(() => ({}))]);
    const notes = notebook.notes;
    if (hub.data) {
      const m = mergeState(hub.data, false);
      pins = (m.pins || []).filter(id => byId.has(id));
      opened = m.opened;
      setLocal("jphub.pins", pins);
      setLocal("jphub.opened", opened);
    }
    renderNow(lib, steam);
    renderToday(articles, notes);
    renderStations();
    // Today's five should be here by now and aren't: ask for them, and show them when they land.
    if (!asking && articlesDue(articles)) {
      asking = true;
      renderToday(articles, notes, true);
      fetchNewArticles(articles).catch(() => null).then(next => {
        asking = false;
        renderToday(next || articles, notes);
        if (next) toast("新しい記事が届きました");
      });
    }
    const label = lib.stale && data.mode !== "dev" && data.mode !== "none" ? data.staleLabel() : data.modeLabel;
    setSync(data.mode === "none" || lib.stale ? "bad" : "ok", `${label} · シート ${ago(lib.at)}`, refresh);
  } catch (e) {
    console.error(e);
    setSync("bad", "読み込めませんでした", load);
  }
}
let asking = false;
// 更新: copy the sheet and the Reading Feed again, wait for both, then read. One after the other,
// because the jobs share a queue on GitHub.
async function refresh() {
  if (!data.canWrite) return load();    // a read-only device can't start the jobs; it reads what is published
  setSync("busy", "更新中…（1分ほど）");
  for (const job of ["snapshot", "articles"]) {
    try { await data.runJobAndWait(job); } catch (e) { /* show what we have */ }
  }
  await load();
}

renderStations();
load();
setInterval(renderBoard, 60000);
