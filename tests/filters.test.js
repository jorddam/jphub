// The articles page's filters (articles/filters.js): what each one keeps, the counts beside them, and the draw.

import { test, eq, ok } from "./harness.js";
import { TYPES, TOPICS, ja, matches, narrowed, active, passes, choices, facets, byDay, pick } from "../articles/filters.js";

const [ESSAY, REPORT] = TYPES, [FOOD, FAMILY] = TOPICS;
const recs = [
  { id: "a", jp: "台所の話", read: false, award: true, award_note: "Quietly devastating.", type: ESSAY, topic: FOOD },
  { id: "b", jp: "工場を歩く", read: true, award: false, type: REPORT, topic: FOOD },
  { id: "c", jp: "祖母の手紙", read: false, award: true, type: ESSAY, topic: FAMILY },
  { id: "d", jp: "新しい型", read: false, award: false, type: "対談 / Dialogue", topic: FAMILY },
  { id: "e", jp: "昔の記事", read: true, category: "エッセイ / Essay" },          // from before the fields: no award, type or topic
];
const state = over => ({ filter: "all", q: "", award: false, type: "", topic: "", ...over });
const ids = list => list.map(r => r.id).join("");

test("filters: each one narrows, and they combine", () => {
  eq(ids(facets(recs, state()).shown), "abcde", "nothing on");
  eq(ids(facets(recs, state({ award: true })).shown), "ac", "award");
  eq(ids(facets(recs, state({ type: ESSAY })).shown), "ac", "type");
  eq(ids(facets(recs, state({ topic: FOOD })).shown), "ab", "topic");
  eq(ids(facets(recs, state({ topic: FAMILY, filter: "unread" })).shown), "cd", "topic and unread");
  eq(ids(facets(recs, state({ award: true, type: ESSAY, topic: FAMILY })).shown), "c", "all three");
  eq(ids(facets(recs, state({ topic: FOOD, q: "工場" })).shown), "b", "topic and search");
  eq(ids(facets(recs, state({ award: true, type: REPORT })).shown), "", "nothing matches");
});

test("filters: a count is what choosing that control would show", () => {
  for (const s of [state(), state({ award: true }), state({ topic: FAMILY }), state({ filter: "unread", type: ESSAY }), state({ q: "の" })]) {
    const f = facets(recs, s);
    eq(f.all, facets(recs, { ...s, filter: "all" }).shown.length, "すべて");
    eq(f.unread, facets(recs, { ...s, filter: "unread" }).shown.length, "未読");
    eq(f.award, facets(recs, { ...s, award: true }).shown.length, "受賞");
    eq(f.type.all, facets(recs, { ...s, type: "" }).shown.length, "種類 すべて");
    for (const o of f.type.options) eq(o.n, facets(recs, { ...s, type: o.value }).shown.length, o.value);
    for (const o of f.topic.options) eq(o.n, facets(recs, { ...s, topic: o.value }).shown.length, o.value);
  }
});

test("filters: pickers keep the archive's order, and a value not listed comes last", () => {
  eq(choices(TYPES, recs, "type"), [...TYPES, "対談 / Dialogue"]);
  eq(choices(TOPICS, recs, "topic"), TOPICS);
  eq(TYPES.length, 8);
  eq(TOPICS.length, 8);
  eq(ja("体験・実験 / Tried it"), "体験・実験");
  eq(ja(null), "");
});

test("filters: search reads type, topic and the award note", () => {
  ok(matches(recs[0], "devastating"), "award note");
  ok(matches(recs[1], "reportage"), "type");
  ok(matches(recs[2], "family"), "topic");
  ok(!matches(recs[4], "reportage"));
});

test("filters: which states look through the whole history", () => {
  ok(!narrowed(state()) && !active(state()));
  ok(!narrowed(state({ filter: "unread" })) && active(state({ filter: "unread" })), "未読 alone stays with the months on the page");
  ok(!narrowed(state({ q: "x" })) && active(state({ q: "x" })));
  ok(!active(state({ q: "  " })));
  ok(narrowed(state({ award: true })) && narrowed(state({ type: ESSAY })) && narrowed(state({ topic: FOOD })));
  ok(passes(recs[4], state()) && !passes(recs[4], state({ award: true })) && passes(recs[4], state({ award: true }), "award"));
});

test("filters: the draw stays inside the list and does not repeat", () => {
  const list = recs.slice(0, 3);
  let last = null;
  for (let i = 0; i < 200; i++) {
    const got = pick(list, last);
    ok(list.includes(got) && got.id !== last?.id, "draw " + i);
    last = got;
  }
  eq(pick([recs[0]], recs[0]).id, "a", "the only match may come again");
  eq(pick([], recs[0]), null);
  eq(pick(list, null, () => 0.99).id, "c");
});

test("filters: the list by day keeps the order it was given", () => {
  const list = [{ id: "a", added: "2026-12-16T11:02:00Z" }, { id: "b", added: "2026-12-16T11:01:00Z" }, { id: "c", added: "2026-12-15T11:00:00Z" }, { id: "d" }];
  eq(byDay(list).map(([d, l]) => d + ":" + ids(l)), ["2026-12-16:ab", "2026-12-15:c", ":d"]);
  eq(byDay([]), []);
});
