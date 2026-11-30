// Opening the read-only copy of the data: a device with the passphrase, and no token, can read but not write.
//
// The copy is made by jobs/view_publish.py, which encrypts every file before it is published. The format is
// written there and here, and the two must agree (tests/view.test.js checks a file made by the job):
//
//   keys   master = PBKDF2-HMAC-SHA256(passphrase, salt, iterations), 32 bytes — this is what a device keeps
//          enc, mac, name = HMAC-SHA256(master, "jphub-view enc" | "jphub-view mac" | "jphub-view name")
//   file   "JV1" | flags (bit 0: gzip) | nonce (12 bytes) | AES-256-CTR(enc, body) | tag (32 bytes)
//          tag = HMAC(mac, "file\0" path "\0" header ciphertext)
//   name   hex(HMAC(name, path))[:32] + ".bin"
//   index  { v: 1, files: { path: nonce as hex } } at the path "@index"
//
// No page code here, so it runs in Node for the tests.

export const INDEX = "@index";
const te = new TextEncoder();

export const unb64 = s => Uint8Array.from(atob(s), c => c.charCodeAt(0));
export const b64 = bytes => btoa(String.fromCharCode(...bytes));          // for keys and salts, not whole files
const hex = bytes => Array.from(bytes, b => b.toString(16).padStart(2, "0")).join("");
function cat(...parts) {
  const out = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
  let at = 0;
  for (const p of parts) { out.set(p, at); at += p.length; }
  return out;
}

// The slow step, done once per device. Spaces around the phrase and full-width/half-width forms don't matter.
export async function deriveMaster(passphrase, salt, iterations) {
  const typed = te.encode(String(passphrase).trim().normalize("NFKC"));
  const base = await crypto.subtle.importKey("raw", typed, "PBKDF2", false, ["deriveBits"]);
  return new Uint8Array(await crypto.subtle.deriveBits({ name: "PBKDF2", hash: "SHA-256", salt, iterations }, base, 256));
}

const hmacKey = raw => crypto.subtle.importKey("raw", raw, { name: "HMAC", hash: "SHA-256" }, false, ["sign", "verify"]);
const sign = async (key, bytes) => new Uint8Array(await crypto.subtle.sign("HMAC", key, bytes));

export async function keysFrom(master) {
  const m = await hmacKey(master);
  const [enc, mac, name] = await Promise.all(["enc", "mac", "name"].map(label => sign(m, te.encode("jphub-view " + label))));
  return { enc: await crypto.subtle.importKey("raw", enc, "AES-CTR", false, ["decrypt"]), mac: await hmacKey(mac), name: await hmacKey(name) };
}

export async function nameOf(keys, path) {
  return hex((await sign(keys.name, te.encode(path))).subarray(0, 16)) + ".bin";
}

// Returns { bytes, hash }, or throws: a file that was changed, was made with another passphrase,
// or belongs at another path does not open.
export async function open(keys, path, file) {
  const refuse = () => Object.assign(new Error("this file does not open with this passphrase"), { code: "view_key" });
  if (!(file instanceof Uint8Array) || file.length < 48 || file[0] !== 0x4a || file[1] !== 0x56 || file[2] !== 0x31) throw refuse();
  const end = file.length - 32;
  if (!await crypto.subtle.verify("HMAC", keys.mac, file.subarray(end), cat(te.encode("file\0" + path + "\0"), file.subarray(0, end)))) throw refuse();
  const counter = new Uint8Array(16);
  counter.set(file.subarray(4, 16));
  let bytes = new Uint8Array(await crypto.subtle.decrypt({ name: "AES-CTR", counter, length: 32 }, keys.enc, file.subarray(16, end)));
  if (file[3] & 1) bytes = new Uint8Array(await new Response(new Blob([bytes]).stream().pipeThrough(new DecompressionStream("gzip"))).arrayBuffer());
  return { bytes, hash: hex(file.subarray(4, 16)) };
}
