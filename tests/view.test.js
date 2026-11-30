// The read-only copy: files made by the job (jobs/view_publish.py) must open here, and nothing else may.
// The two files below were made by the job with the passphrase and salt given; jobs/tests/test_view.py
// checks that the job still makes exactly these bytes.

import { test, eq, ok } from "./harness.js";
import { deriveMaster, keysFrom, nameOf, open, unb64, b64 } from "../lib/view.js";

const V = {
  passphrase: "test passphrase カナ 一二三", salt: "AAECAwQFBgcICQoLDA0ODw==", iter: 1000,
  master: "RklFtiylAwuk+hsDTleHb5HPR2Wy7ZitWVIdkbUD0rc=",
  json: { path: "snapshots/library/ebooks.json", name: "52a746498a2d464bd5dd89cfb658e129.bin",
    file: "SlYxAbha+hjO2dS5Rf+DYaJn+stKMFNV3IqJ2XGxUuZfErgkxIiX+woTpigJaz9o0afpeCHyvOazLG/AnzsKNIl5rTxTVmZLbQK9KEDJFkQ2zVMEV24VaLr5kcFlya0sd9GeIbAj8MoyV7SfnjOvBWqDbAo93/fC612ex1sXHcEnoxTw9g==",
    data: { title: "吾輩は猫である", rows: [1, 2, 3], note: "x".repeat(200) } },
  bin: { path: "covers/ebooks/a.jpg", name: "a4c1a4e488b49a683fecdbb9f1de67b4.bin",
    file: "SlYxAJ911M+GTuXdPmHrpJNkL0keV3A/lHD4LPBMH3NsMtHZw+qeab3WzCR4iktwpHDYEiEIgfAU7rsQ/NTTLpYY2QK+WEabB8pCLH2lvZ9D7P6zdwtmSkVBRnh1AnPzCx6ntc3fMbNkN/1QUCfDhWOSBpgOd8T7AELVVLQu8A7FN4mraZ6UD13XHu3H0s91BNsiO+PKzRBobxf6Pf11jalao3+3FIUslGVhb/0BW7FFIFBiL/fkOpvlz7rKA4WS/94KraO9RDniLrZz6WCyb7lrsFbZoxNVlmJ0pWprBQn04xjBRlkDM5JoD/C8g87TwluTmbB6CCyjeho7X1GyVvweGQPgrgbGVclr0l3RXK7DpCzxLFMhGR7fLvtB9IPs7luGiIMZyAhfo/SRtXyWcoaPPDdd0Fi/Nlk8IUBa/Koz7FHYmjUNTMZDWa0dh2ZIZnSXB8XSWKEKAZvCM5Pw9cG9GwYTQf32Ji96bVXNe9y649uNXGj1SF3Unb3Zd+zMyNRDoUK9G2mfR6wJ2e1EuqsXrcfPC9if4jugMZEmQa+3LeswuotJBW8/NVS2yt2SUFLrSKX18ObLheHyOHq0wbneCXUHzp9t3FMl78lCStafXbBBEWfh8FVOUjoomMshufg7VibtG1gkbgFdIavnkJQ/c11MJ+FdkP/IXdzYYPrU+dMT/kNykeN8k6CtdsLqMB00lc4EhbF+8NLsJDZ8xEdFQfMH3aLnhT0WCzQdjGc=" },
};
const keys = async (phrase = V.passphrase) => keysFrom(await deriveMaster(phrase, unb64(V.salt), V.iter));
const refused = async promise => { try { await promise; return false; } catch (e) { return e.code === "view_key"; } };

test("view: the passphrase gives the same key as the job's", async () => {
  eq(b64(await deriveMaster(V.passphrase, unb64(V.salt), V.iter)), V.master);
});
test("view: spaces around the phrase and half-width or full-width forms don't change the key", async () => {
  eq(b64(await deriveMaster("  test passphrase ｶﾅ 一二三　", unb64(V.salt), V.iter)), V.master);
});
test("view: a file's published name comes from its path and the key", async () => {
  const k = await keys();
  eq(await nameOf(k, V.json.path), V.json.name);
  eq(await nameOf(k, V.bin.path), V.bin.name);
});
test("view: a JSON file made by the job opens to the same data", async () => {
  const { bytes, hash } = await open(await keys(), V.json.path, unb64(V.json.file));
  eq(JSON.parse(new TextDecoder().decode(bytes)), V.json.data);
  eq(hash.length, 24, "the nonce, as the index lists it");
});
test("view: an image made by the job opens to the same bytes", async () => {
  const { bytes } = await open(await keys(), V.bin.path, unb64(V.bin.file));
  eq(bytes.length, 512);
  ok(bytes.every((b, i) => b === i % 256), "every byte as it was");
});
test("view: another passphrase opens nothing", async () => {
  ok(await refused(open(await keys("test passphrase カナ 一二四"), V.json.path, unb64(V.json.file))));
});
test("view: a file that was changed is refused", async () => {
  const k = await keys();
  for (const at of [3, 10, 20, unb64(V.json.file).length - 1]) {
    const file = unb64(V.json.file);
    file[at] ^= 1;
    ok(await refused(open(k, V.json.path, file)), "byte " + at);
  }
  ok(await refused(open(k, V.json.path, unb64(V.json.file).subarray(0, 40))), "cut short");
});
test("view: a file put at another path is refused", async () => {
  ok(await refused(open(await keys(), "snapshots/library/manga.json", unb64(V.json.file))));
});
