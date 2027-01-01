// Narrowing the articles: the search box, 未読, ★ 受賞, and the 種類 and 話題 pickers, in any combination.
// No page code here, so it runs in Node for the tests (tests/filters.test.js).

// The Type and Topic options of the Notion archive, in its order. A value the data has that is not
// listed (an option added in Notion later) still gets a place, after these.
export const TYPES = ["エッセイ / Essay", "ルポ / Reportage", "インタビュー / Interview", "解説 / Explainer", "評論 / Criticism",
  "体験・実験 / Tried it", "まとめ / Thread", "創作 / Fiction & humor"];
export const TOPICS = ["暮らし・食 / Life & food", "人生・家族 / Family & life stories", "仕事・社会 / Work & society",
  "科学・自然 / Science & nature", "本・ことば / Books & language", "音楽・映像・ゲーム / Arts & games",
  "土地・歴史 / Places & history", "ネット・技術 / Internet & tech"];

// "エッセイ / Essay" is shown as エッセイ.
export const ja = v => String(v || "").split(" / ")[0];

export const matches = (r, q) => [r.jp, r.en, r.source, r.author, r.hook, r.summary, r.type, r.topic, r.award_note]
  .some(v => String(v || "").toLowerCase().includes(q));

// state: { filter: "all" | "unread", q, award, type, topic }
// narrowed: one of the filters that look through the whole history is on (as a search does).
export const narrowed = s => !!(s.award || s.type || s.topic);
export const active = s => narrowed(s) || s.filter === "unread" || !!s.q.trim();

const TESTS = {
  q: (r, s) => !s.q.trim() || matches(r, s.q.trim().toLowerCase()),
  unread: (r, s) => s.filter !== "unread" || !r.read,
  award: (r, s) => !s.award || !!r.award,
  type: (r, s) => !s.type || r.type === s.type,
  topic: (r, s) => !s.topic || r.topic === s.topic,
};
// Does the article pass every filter that is on? skip names one to leave out.
export const passes = (r, s, skip) => Object.entries(TESTS).every(([name, test]) => name === skip || test(r, s));

// The choices of a picker: the fixed list, then anything else the records hold.
export function choices(fixed, records, key) {
  const extra = [...new Set(records.map(r => r[key]).filter(v => v && !fixed.includes(v)))].sort((a, b) => a.localeCompare(b, "ja"));
  return [...fixed, ...extra];
}

// What the toolbar shows. Each count is what choosing that control would leave on the page with the
// other filters as they are, so a number and the list it leads to always agree.
export function facets(records, s) {
  const count = (skip, test) => records.reduce((n, r) => n + (passes(r, s, skip) && test(r) ? 1 : 0), 0);
  const picker = (fixed, key) => ({ all: count(key, () => true),
    options: choices(fixed, records, key).map(value => ({ value, n: count(key, r => r[key] === value) })) });
  return {
    shown: records.filter(r => passes(r, s)),
    all: count("unread", () => true), unread: count("unread", r => !r.read), award: count("award", r => !!r.award),
    type: picker(TYPES, "type"), topic: picker(TOPICS, "topic"),
  };
}

// The list by the day each article was added, in the order given: [["2026-12-16", [records]], ...].
export function byDay(records) {
  const days = new Map();
  for (const r of records) { const d = (r.added || "").slice(0, 10); if (!days.has(d)) days.set(d, []); days.get(d).push(r); }
  return [...days];
}

// One article from the list at random; not the one drawn last, unless it is the only one.
export function pick(list, last, random = Math.random) {
  const pool = list.length > 1 && last ? list.filter(r => r.id !== last.id) : list;
  return pool.length ? pool[Math.floor(random() * pool.length)] : null;
}
