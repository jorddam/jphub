// タスクに追加: put something from the hub on the task app's list (段取り Dandori, another page of this same site) for today or tomorrow.
// The task app takes what is left under "dandori.inbox" in this site's storage. Nothing else is shared with it.
// An item is { kind: "article" | "game", title, url?, ref? }; the task app keeps the address so the task can open it again.

import { h, toast } from "./core.js";

export function taskAdd(item, plus) {
  const d = new Date(); d.setDate(d.getDate() + plus);
  const date = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  try {
    const list = JSON.parse(localStorage.getItem("dandori.inbox") || "[]");
    list.push({ ...item, date });
    localStorage.setItem("dandori.inbox", JSON.stringify(list));
    toast(plus ? "明日のタスクに追加しました" : "今日のタスクに追加しました");
  } catch { toast("タスクに追加できませんでした"); }
}

export function taskMenu(x, y, item) {
  document.querySelector(".taskmenu")?.remove();
  const close = () => { menu.remove(); removeEventListener("pointerdown", away, true); removeEventListener("scroll", close, true); };
  const away = e => { if (!menu.contains(e.target)) close(); };
  const menu = h("div", { class: "taskmenu", role: "menu" },
    h("button", { type: "button", role: "menuitem", text: "今日のタスクに追加", onclick: () => { close(); taskAdd(item, 0); } }),
    h("button", { type: "button", role: "menuitem", text: "明日のタスクに追加", onclick: () => { close(); taskAdd(item, 1); } }));
  document.body.append(menu);
  menu.style.left = Math.max(8, Math.min(x, innerWidth - menu.offsetWidth - 8)) + "px";
  menu.style.top = Math.max(8, Math.min(y, innerHeight - menu.offsetHeight - 8)) + "px";
  setTimeout(() => { addEventListener("pointerdown", away, true); addEventListener("scroll", close, true); }, 0);
}

// Holding an element for half a second (or right-clicking it) opens the menu. A hold never also does what a tap on the element does.
// item may be a function, for when the thing held is only known at that moment.
export function holdFor(el, item) {
  let timer = 0, held = false, x0 = 0, y0 = 0;
  const get = () => typeof item === "function" ? item() : item;
  const stop = () => clearTimeout(timer);
  el.addEventListener("pointerdown", e => { if (e.button) return; held = false; x0 = e.clientX; y0 = e.clientY; stop(); timer = setTimeout(() => { held = true; taskMenu(x0, y0, get()); }, 500); });
  el.addEventListener("pointermove", e => { if (Math.abs(e.clientX - x0) > 10 || Math.abs(e.clientY - y0) > 10) stop(); });
  for (const ev of ["pointerup", "pointercancel", "pointerleave"]) el.addEventListener(ev, stop);
  el.addEventListener("contextmenu", e => { e.preventDefault(); stop(); if (!held) taskMenu(e.clientX, e.clientY, get()); });
  el.addEventListener("click", e => { if (held) { held = false; e.preventDefault(); e.stopImmediatePropagation(); } }, true);
  return el;
}
